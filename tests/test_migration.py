"""Rehearse the deployed v3 -> new event schema in a disposable namespace."""

import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from backend import database

DSN = os.environ.get("VOYAGE_TEST_DATABASE_URL")


@unittest.skipUnless(DSN, "set VOYAGE_TEST_DATABASE_URL to a local PostgreSQL server")
class Migration(unittest.TestCase):
    def setUp(self):
        host = conninfo_to_dict(DSN).get("host", "")
        if not (host in ("localhost", "127.0.0.1", "::1") or host.startswith("/")):
            raise RuntimeError("Expected a local test database")
        name = "vp_legacy_" + uuid4().hex
        with psycopg.connect(DSN) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))

        def drop():
            with psycopg.connect(DSN) as conn:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))

        self.addCleanup(drop)
        self.enterContext(
            patch.dict(os.environ, DATABASE_URL=make_conninfo(DSN, options="-csearch_path=" + name))
        )
        with patch.object(database, "SCHEMA_MIGRATIONS", database.SCHEMA_MIGRATIONS[:1]):
            database.migrate_database()
        with database.connection() as db:
            db.execute("INSERT INTO users (id,status) VALUES ('owner','active')")
            db.execute("""INSERT INTO trips(id,slug,title,owner_id,start_date,end_date,timezone)
              VALUES ('one','one','样例','owner','2030-02-01','2030-02-20','Asia/Shanghai')""")
            db.execute(
                """INSERT INTO trip_members(id,trip_id,user_id,role) VALUES ('tm','one','owner','owner')"""
            )
            db.execute("""INSERT INTO nodes (id,trip_id,title,type,start_date,start_time,departure_place,departure_timezone,
                arrival_date,arrival_time,arrival_place,arrival_timezone,transport_mode)
                VALUES ('flight','one','跨夜','transport','2030-02-01','23:30','北京','Asia/Shanghai',
                    '2030-02-02','09:00','东京','Asia/Tokyo','flight')""")
            db.execute(
                "INSERT INTO nodes (id,trip_id,title,type) VALUES ('later','one','灵感','activity')"
            )
            db.execute(
                """INSERT INTO lodgings(id,trip_id,name,lat,lng) VALUES ('hotel','one','旅馆',35.6,139.7)"""
            )
            for i in range(8):
                db.execute(
                    """INSERT INTO stays (id,trip_id,lodging_id,check_in_date,check_in_time,check_out_date,
                    check_out_time,guests,room_type) VALUES (?,'one','hotel',DATE '2030-02-02'+?,'13:00',
                    DATE '2030-02-03'+?,'11:00',2,'双床')""",
                    (str(i), i * 2, i * 2),
                )
                db.execute(
                    """INSERT INTO expenses(id,trip_id,stay_id,amount,title,category)
                     VALUES (?,'one',?,?,'房费','accommodation')""",
                    (str(i), str(i), 100 + i),
                )
            for kind, link in [("node", "flight"), ("lodging", "hotel"), ("stay", "2"), ("trip", "one")]:
                db.execute(
                    """INSERT INTO attachments(id,trip_id,owner_type,owner_id,kind,storage_key)
                    VALUES (?,'one',?,?,'image',?)""",
                    (kind, kind, link, kind + ".webp"),
                )

    def test_cutover_report_reads_only_and_checks_links(self):
        from scripts.audit_migration import report

        with database.connection() as db:
            before = report(db)
            self.assertEqual(
                db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"], "on"
            )
        self.assertFalse(any(before["issues"].values()), before["issues"])
        database.migrate_database()
        with database.connection() as db:
            after = report(db)
        self.assertEqual(before["totals"], after["totals"])
        self.assertFalse(any(after["issues"].values()), after["issues"])

    def test_audit_detects_existing_duplicate_costs(self):
        from scripts.audit_migration import report

        with database.connection() as db:
            db.execute(
                "INSERT INTO expenses(id,trip_id,stay_id,amount,title) VALUES('duplicate','one','0',12,'早餐')"
            )
        with database.connection() as db:
            self.assertEqual(report(db)["issues"]["duplicate_cost_targets"], 1)

    def test_upgrade_preserves_links_times_and_total(self):
        database.migrate_database()
        database.migrate_database()
        with database.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM stays").fetchone()["count"], 8)
            self.assertEqual(db.execute("SELECT count(*) FROM itinerary_items").fetchone()["count"], 10)
            self.assertEqual(
                db.execute("""SELECT count(*) FROM attachments a JOIN itinerary_items i
                    ON i.id=a.owner_id AND i.trip_id=a.trip_id WHERE owner_type='itinerary_item'""").fetchone()[
                    "count"
                ],
                3,
            )
            totals = db.execute("""SELECT count(*) AS n,sum(e.base_amount) AS paid FROM expenses e JOIN itinerary_items i
                ON e.item_id=i.id AND e.trip_id=i.trip_id WHERE e.item_type='itinerary_item' AND i.type='lodging'""").fetchone()
            self.assertEqual(totals, dict(n=8, paid=828))
            from backend.events import read

            flight = read(db, "one", "node-flight")[0]
            self.assertEqual(
                (flight["time"], flight["end_time"], flight["span_end_day_index"]), ("23:30", "09:00", 2)
            )
            self.assertEqual(read(db, "one", "node-later")[0]["status"], "unscheduled")

    def test_item_images_become_photos_but_receipts_and_trip_files_do_not(self):
        with database.connection() as db:
            db.execute("UPDATE expenses SET attachment_id='stay' WHERE id='2'")
            db.execute("UPDATE nodes SET cover_attachment_id='node' WHERE id='flight'")
        database.migrate_database()
        from backend.files import trip_files

        with database.connection() as db:
            files = list(trip_files(db, "one"))
        self.assertEqual(files[0]["id"], "node")
        self.assertEqual([f["id"] for f in files if f["is_receipt"]], ["stay"])
        self.assertEqual({f["id"] for f in files if f["purpose"] == "photo"}, {"node", "lodging"})
        self.assertEqual({f["id"] for f in files if f["purpose"] == "attachment"}, {"trip", "stay"})

    def test_v10_preserves_purposes_and_allows_only_images_as_references(self):
        with patch.object(database, "SCHEMA_MIGRATIONS", database.SCHEMA_MIGRATIONS[:-1]):
            database.migrate_database()
        with database.connection() as db:
            before = db.execute("SELECT id,storage_key,purpose FROM attachments ORDER BY id").fetchall()
        database.migrate_database()
        database.migrate_database()
        with database.connection() as db:
            self.assertEqual(
                db.execute("SELECT id,storage_key,purpose FROM attachments ORDER BY id").fetchall(),
                before,
            )
            db.execute("UPDATE attachments SET purpose='reference' WHERE id='trip'")
        with self.assertRaises(psycopg.errors.CheckViolation), database.connection() as db:
            db.execute("UPDATE attachments SET kind='pdf' WHERE id='trip'")

    def test_reference_can_link_to_retired_item_but_not_a_missing_one(self):
        from scripts.audit_migration import report

        database.migrate_database()
        with database.connection() as db:
            db.execute("UPDATE itinerary_items SET deleted_at=now() WHERE id='node-flight'")
        with database.connection() as db:
            self.assertEqual(report(db)["issues"]["orphaned_attachments"], 0)
        with database.connection() as db:
            db.execute("UPDATE attachments SET owner_id='missing' WHERE id='node'")
        with database.connection() as db:
            self.assertEqual(report(db)["issues"]["orphaned_attachments"], 1)

    def test_partial_upgrade_is_rolled_back(self):
        with database.connection() as db:
            db.execute("UPDATE trips SET timezone='invalid'")
        with self.assertRaises(ValueError):
            database.migrate_database()
        with database.connection() as db:
            self.assertEqual(
                db.execute("SELECT max(version) FROM schema_migrations").fetchone()["max"], 3
            )
            self.assertIsNone(db.execute("SELECT to_regclass('itinerary_items') AS t").fetchone()["t"])
            self.assertEqual(db.execute("SELECT count(*) FROM expenses").fetchone()["count"], 8)
