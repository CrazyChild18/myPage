"""Read-only cutover check on a restored PostgreSQL copy. Prints aggregate counts only."""

import argparse
import json
from pathlib import Path

from backend.database import SCHEMA_MIGRATIONS, connection
from backend.events import zone


def report(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    db.execute("SET LOCAL statement_timeout = '30s'")
    version = db.execute("SELECT max(version) AS version FROM schema_migrations").fetchone()["version"]
    if version not in {v for v, _ in SCHEMA_MIGRATIONS}:
        raise ValueError("无法识别数据库版本，请先核对源库及迁移记录")

    def count(query):
        return db.execute("SELECT count(*) AS n FROM (" + query + ") AS sample").fetchone()["n"]

    totals = {"trips": count("SELECT 1 FROM trips WHERE deleted_at IS NULL")}
    for table in ("nodes", "stays", "attachments", "expenses", "checklist_items", "trip_members"):
        totals[table] = count(
            f"SELECT 1 FROM {table} a JOIN trips t ON a.trip_id=t.id WHERE a.deleted_at IS NULL AND t.deleted_at IS NULL"
        )
    totals["expense_base"] = (
        db.execute("""SELECT COALESCE(sum(e.base_amount),0)::text AS total FROM expenses e
        JOIN trips t ON t.id=e.trip_id WHERE e.deleted_at IS NULL AND t.deleted_at IS NULL""").fetchone()[
            "total"
        ]
    )
    issues = {}
    issues["missing_owner"] = count("""SELECT 1 FROM trips t WHERE t.deleted_at IS NULL AND NOT EXISTS
        (SELECT 1 FROM trip_members m JOIN users u ON m.user_id=u.id WHERE m.trip_id=t.id AND m.role='owner'
         AND m.user_id=t.owner_id AND m.state='active' AND m.deleted_at IS NULL AND u.deleted_at IS NULL AND u.status='active')""")
    issues["duplicate_cost_targets"] = count("""SELECT 1 FROM expenses WHERE deleted_at IS NULL
        AND (stay_id IS NOT NULL OR node_id IS NOT NULL)
        GROUP BY trip_id,stay_id IS NOT NULL,COALESCE(stay_id,node_id) HAVING count(*)>1""")
    issues["unsupported_coordinates"] = (
        count("""SELECT 1 FROM nodes WHERE deleted_at IS NULL AND coord_system='bd09'
        UNION ALL SELECT 1 FROM lodgings WHERE deleted_at IS NULL AND coord_system='bd09'""")
    )
    zones = db.execute("""SELECT timezone AS name FROM trips UNION SELECT timezone FROM nodes
        UNION SELECT departure_timezone FROM nodes UNION SELECT arrival_timezone FROM nodes
        UNION SELECT timezone FROM stays UNION SELECT timezone FROM lodgings""").fetchall()
    issues["invalid_timezones"] = 0
    for row in zones:
        if row["name"]:
            try:
                zone(row["name"])
            except ValueError:
                issues["invalid_timezones"] += 1
    if version >= 6:
        issues["missing_events"] = count("""WITH legacy AS (
            SELECT trip_id,'node-'||id AS event FROM nodes WHERE deleted_at IS NULL
            UNION ALL SELECT trip_id,'stay-'||id FROM stays WHERE deleted_at IS NULL
        ) SELECT 1 FROM legacy l JOIN trips t ON t.id=l.trip_id AND t.deleted_at IS NULL
        WHERE NOT EXISTS (SELECT 1 FROM itinerary_items i JOIN placements p ON p.item_id=i.id
          WHERE i.trip_id=l.trip_id AND i.id=l.event AND i.deleted_at IS NULL)""")
        issues["orphaned_costs"] = count("""SELECT 1 FROM expenses e JOIN trips t ON t.id=e.trip_id
            WHERE e.deleted_at IS NULL AND t.deleted_at IS NULL AND e.item_id IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM itinerary_items i WHERE e.item_type='itinerary_item'
            AND i.id=e.item_id AND i.trip_id=e.trip_id AND i.deleted_at IS NULL)""")
        # In v10 a removed item's pictures remain available as references for undo.
        retained = "OR a.purpose IN ('photo','reference')" if version >= 10 else ""
        issues["orphaned_attachments"] = (
            count(f"""SELECT 1 FROM attachments a JOIN trips t ON t.id=a.trip_id
            WHERE a.deleted_at IS NULL AND t.deleted_at IS NULL AND NOT (
             (a.owner_type='trip' AND a.owner_id=a.trip_id)
             OR (a.owner_type='itinerary_item' AND EXISTS(SELECT 1 FROM itinerary_items i
                 WHERE i.id=a.owner_id AND i.trip_id=a.trip_id AND (i.deleted_at IS NULL {retained})))
             OR (a.owner_type='expense' AND EXISTS(SELECT 1 FROM expenses e
                 WHERE e.id=a.owner_id AND e.trip_id=a.trip_id AND e.deleted_at IS NULL)))""")
        )
    if version >= 9:
        issues["misclassified_receipts"] = count("""SELECT 1 FROM attachments a
            JOIN expenses e ON e.attachment_id=a.id
            WHERE a.purpose<>'attachment' AND a.deleted_at IS NULL AND e.deleted_at IS NULL""")
    return dict(version=version, totals=totals, issues=issues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare", type=Path, help="check latest schema and compare to the pre-migration JSON"
    )
    args = parser.parse_args()
    with connection() as db:
        data = report(db)
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        data["changed"] = [
            key for key, value in data["totals"].items() if before["totals"].get(key) != value
        ]
        data["issues"]["wrong_version"] = int(data["version"] != SCHEMA_MIGRATIONS[-1][0])
    print(json.dumps(data, indent=2))
    if any(data["issues"].values()) or data.get("changed"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
