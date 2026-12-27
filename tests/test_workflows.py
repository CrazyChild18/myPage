"""Run in a new schema on a local disposable PostgreSQL, never the application schema."""

import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import psycopg
from PIL import Image
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pypdf import PdfWriter

from backend import events

DSN = os.environ.get("VOYAGE_TEST_DATABASE_URL")
DAY = "2030-06-04"
FIELDS = dict(
    type="activity",
    title="湖边散步",
    date=DAY,
    time="09:00",
    end_time="11:30",
    stops=[dict(name="湖畔", lat=47.53, lng=8.2, city="苏黎世")],
)
CREATE = dict(op="create", fields=FIELDS)


class Dates(unittest.TestCase):
    def test_spring_gap_not_silently_shifted(self):
        with self.assertRaisesRegex(ValueError, "夏令时"):
            events.instant("2026-03-08", "02:30", "America/New_York")

    def test_local_midnight(self):
        self.assertEqual(
            events.instant("2030-06-04", "00:10", "Asia/Shanghai").isoformat(),
            "2030-06-03T16:10:00+00:00",
        )


@unittest.skipUnless(DSN, "set VOYAGE_TEST_DATABASE_URL to a local disposable PostgreSQL database")
class Workflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        host = conninfo_to_dict(DSN).get("host", "")
        if not (host in ("localhost", "127.0.0.1", "::1") or host.startswith("/")):
            raise RuntimeError("A local test database is required")
        schema = "vp_test_" + uuid4().hex
        with psycopg.connect(DSN) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

        def clean():
            with psycopg.connect(DSN) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

        cls.addClassCleanup(clean)
        cls.secret = uuid4().hex
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        env = patch.dict(
            os.environ,
            dict(
                DATABASE_URL=make_conninfo(DSN, options="-csearch_path=" + schema),
                UPLOAD_DIR=tmp.name,
                SECRET_KEY=uuid4().hex,
                SESSION_COOKIE_SECURE="0",
                BOOTSTRAP_USERNAME="trial",
                BOOTSTRAP_PASSWORD=cls.secret,
                PUBLIC_ORIGIN="",
                ENABLE_AMAP="0",
                SEED_DEMO="0",
                PYTHON_DOTENV_DISABLED="1",
                GOOGLE_MAPS_API_KEY="",
                GOOGLE_MAPS_BROWSER_KEY="",
                TENCENT_MAP_SERVICE_KEY="",
                TENCENT_MAP_SERVICE_SK="",
                TENCENT_MAP_KEY="",
                VITE_GOOGLE_MAPS_BROWSER_KEY="",
                TENCENT_MAP_JS_KEY="",
            ),
        )
        env.start()
        cls.addClassCleanup(env.stop)
        from backend import app, assistant

        cls.api = app
        cls.bridge = assistant.bridge
        cls.app = app.app
        cls.app.testing = True
        cls.owner = cls.client()
        cls.login(cls.owner)
        result = cls.owner.post(
            "/api/admin/users", json=dict(username="alice", password=cls.secret, nickname="小艾")
        )
        assert result.status_code == 201, result.json
        cls.alice_id = result.json["user"]["id"]
        cls.alice = cls.client()
        cls.login(cls.alice, "alice")

    @classmethod
    def client(cls):
        c = cls.app.test_client()
        c.environ_base["HTTP_X_VOYAGE_CLIENT"] = "web"
        return c

    @classmethod
    def login(cls, c, username="trial", native=False):
        response = c.post(
            "/api/auth/login",
            json=dict(username=username, password=cls.secret, client="native" if native else "web"),
        )
        assert response.status_code == 200, response.json
        return response.json

    def create(self, c=None):
        result = (c or self.owner).post(
            "/api/trips",
            json=dict(
                title="湖区之行",
                trip_region="overseas",
                timezone="Europe/Zurich",
                start_date=DAY,
                end_date="2030-06-09",
            ),
        )
        self.assertEqual(result.status_code, 201, result.json)
        return "/api/trips/" + result.json["slug"]

    def setUp(self):
        self.path = self.create()

    def bundle(self):
        resp = self.owner.get(self.path + "/bundle")
        self.assertEqual(resp.status_code, 200, resp.json)
        return resp.json

    def write(self, suffix, data, method="POST", status=None):
        data = {"expected_revision": self.bundle()["revision"], **data}
        response = self.owner.open(self.path + suffix, method=method, json=data)
        self.assertIn(
            response.status_code, (200, 201, 204) if status is None else (status,), response.json
        )
        return response.json

    def save(self, *changes, status=200, **kwargs):
        return self.write("/itinerary", dict(changes=list(changes), **kwargs), "PUT", status)

    def test_cookie_logout_and_session(self):
        anonymous = self.client()
        self.assertEqual(anonymous.get("/api/auth/session").json, {"user": None})
        self.assertEqual(anonymous.get("/api/trips").status_code, 401)
        self.login(anonymous)
        self.assertEqual(
            anonymous.post("/api/auth/logout", headers={"Origin": "https://other.example"}).status_code,
            403,
        )
        self.assertEqual(anonymous.post("/api/auth/logout").status_code, 200)
        self.assertEqual(anonymous.get("/api/trips").status_code, 401)
        self.assertEqual(self.owner.get("/api/trips").status_code, 200)

    def test_native_logout_only_this_device(self):
        c = self.client()
        token = self.login(c, native=True)["token"]
        header = dict(Authorization="Bearer " + token)
        self.assertEqual(c.get("/api/trips").status_code, 401)
        self.assertEqual(c.get(self.path + "/bundle", headers=header).status_code, 200)
        self.assertEqual(c.post("/api/auth/logout", headers=header).status_code, 200)
        self.assertEqual(c.get("/api/auth/me", headers=header).status_code, 401)
        self.assertEqual(self.owner.get("/api/auth/me").status_code, 200)

    def test_private_trips_even_for_admin(self):
        private = self.create(self.alice)
        self.assertEqual(self.owner.get(private + "/bundle").status_code, 404)
        self.assertEqual(self.alice.get(self.path + "/bundle").status_code, 404)
        self.assertNotIn(private.split("/")[-1], [r["slug"] for r in self.owner.get("/api/trips").json])
        self.assertEqual(self.alice.get("/api/admin/users").status_code, 403)
        self.write("/members", dict(name="小艾", user_id=self.alice_id, role="viewer"))
        self.assertEqual(self.alice.get(self.path + "/bundle").json["role"], "viewer")
        self.assertEqual(
            self.alice.put(self.path + "/itinerary", json=dict(changes=[CREATE])).status_code, 403
        )

    def test_etag_and_since(self):
        url = self.path + "/bundle"
        r = self.owner.get(url)
        etag = r.headers["ETag"]
        self.assertTrue(self.owner.get(url + "?since=" + str(r.json["revision"])).json["notModified"])
        self.assertEqual(self.owner.get(url, headers={"If-None-Match": etag}).status_code, 304)
        self.save(CREATE)
        new = self.owner.get(url, headers={"If-None-Match": etag})
        self.assertNotEqual(new.headers["ETag"], etag)
        self.assertEqual(new.json["anchor"], [8.2, 47.53])
        entry = next(t for t in self.owner.get("/api/trips").json if t["slug"] == new.json["slug"])
        self.assertEqual(entry["revision"], new.json["revision"])

    def test_atomic_rollback(self):
        original = self.bundle()["revision"]
        self.save(CREATE, dict(op="create", fields={**FIELDS, "title": ""}), status=400)
        after = self.bundle()
        self.assertEqual(after["itinerary_items"], [])
        self.assertEqual(after["revision"], original)

    def test_retry_deduplication(self):
        rev = self.bundle()["revision"]
        result = self.save(CREATE, op_id="trial1")
        self.assertEqual(self.save(CREATE, op_id="trial1", expected_revision=rev), result)
        self.save(CREATE, CREATE, op_id="trial1", expected_revision=rev, status=409)
        self.assertEqual(len(self.bundle()["itinerary_items"]), 1)

    def test_concurrent_writers_serialize(self):
        clients = [self.client(), self.client()]
        for c in clients:
            self.login(c)
        payload = dict(expected_revision=self.bundle()["revision"], changes=[CREATE])

        def send(c):
            return c.put(self.path + "/itinerary", json=payload).status_code

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(send, clients)), [200, 409])
        self.assertEqual(len(self.bundle()["itinerary_items"]), 1)

    def test_copy_uses_local_time_and_not_costs(self):
        self.save(dict(op="create", fields={**FIELDS, "expense": {"amount": "28.50"}}))
        result = self.owner.post(self.path + "/copy", json=dict(start_date="2030-12-08", title="冬天"))
        self.assertEqual(result.status_code, 201, result.json)
        trip = self.owner.get("/api/trips/" + result.json["slug"] + "/bundle").json
        item = trip["itinerary_items"][0]
        self.assertEqual((item["time"], item["date"]), ("09:00", "2030-12-08"))
        self.assertEqual(trip["expenses"]["expenses"], [])
        self.assertNotEqual(item["id"], self.bundle()["itinerary_items"][0]["id"])

    def test_project_expense_lifecycle(self):
        iid = self.save(dict(op="create", fields={**FIELDS, "expense": {"amount": "101.23"}}))["ids"][0]
        self.assertEqual(float(self.bundle()["total"]), 101.23)
        self.save(dict(op="update", id=iid, fields=dict(expense={"amount": "202.45"})))
        self.assertEqual(float(self.bundle()["total"]), 202.45)
        self.save(dict(op="delete", id=iid))
        self.assertEqual(float(self.bundle()["total"]), 0)

    def upload(self, buf, name, status=201, **fields):
        buf.seek(0)
        data = dict(file=(buf, name), expected_revision=str(self.bundle()["revision"]), **fields)
        resp = self.owner.post(self.path + "/attachments", data=data)
        self.assertEqual(resp.status_code, status, resp.json)
        return resp.json

    def test_item_gallery_keeps_document_images_and_pdfs_separate(self):
        meal = dict(
            op="create", fields={**FIELDS, "title": "山顶餐厅", "details": {"activity_subtype": "meal"}}
        )
        first, second = self.save(meal, CREATE)["ids"]
        target = dict(owner_type="itinerary_item", owner_id=first)

        def image(name, **kwargs):
            buf = BytesIO()
            Image.new("RGB", (36, 48), "green").save(buf, format="JPEG")
            return self.upload(buf, name, **kwargs)

        a = image("餐厅.jpg", **target)
        b = image("菜单.jpg", **target, purpose="photo")
        c = image("湖边.jpg", owner_type="itinerary_item", owner_id=second)
        ticket = image("票据.jpg", **target, purpose="attachment")
        doc = PdfWriter()
        doc.add_blank_page(width=600, height=850)
        data = BytesIO()
        doc.write(data)
        pdf = self.upload(data, "订单.pdf", **target)
        self.upload(BytesIO(b"%PDF-1.7"), "订单.pdf", 400, **target, purpose="photo")
        image("行程.jpg", purpose="photo", status=400)

        def photos():
            return {i["id"]: [f["id"] for f in i["photos"]] for i in self.bundle()["itinerary_items"]}

        self.assertEqual(photos(), {first: [a["id"], b["id"]], second: [c["id"]]})
        self.assertEqual(self.bundle()["attachments"], [ticket, pdf])
        self.assertEqual(self.owner.get(self.path + "/attachments").json, [ticket, pdf])
        self.assertEqual(
            self.owner.get(
                self.path + "/attachments", query_string=dict(purpose="photo", **target)
            ).json,
            [a, b],
        )
        self.write("/attachments/" + pdf["id"], dict(purpose="photo"), "PUT", 404)
        path = "/attachments/" + a["id"]
        rev = self.bundle()["revision"]
        self.write(path, dict(purpose="attachment"), "PUT")
        self.assertEqual(photos()[first], [b["id"]])
        self.assertEqual(self.bundle()["attachments"][0]["url"], a["url"])
        self.write(path, dict(purpose="photo", expected_revision=rev), "PUT", 409)
        self.write(path, dict(purpose="photo"), "PUT")
        self.write("/members", dict(name="小艾", user_id=self.alice_id, role="viewer"))
        self.assertEqual(
            self.alice.put(self.path + path, json=dict(purpose="attachment")).status_code, 403
        )
        self.assertEqual(len(self.alice.get(self.path + "/bundle").json["attachments"]), 2)
        self.write(path, {}, "DELETE")
        self.assertEqual(photos()[first], [b["id"]])
        self.save(dict(op="delete", id=second))
        retired = self.bundle()
        self.assertEqual(retired["attachments"], [ticket, pdf])
        self.assertEqual([f["id"] for f in retired["reference_images"]], [c["id"]])
        self.assertEqual(self.owner.get(self.path + "/attachments").json, [ticket, pdf])
        self.assertEqual(
            self.owner.get(self.path + "/attachments?purpose=reference").json,
            retired["reference_images"],
        )
        self.write("/attachments/" + c["id"], dict(purpose="photo"), "PUT", 404)
        self.write("/attachments/" + pdf["id"], dict(purpose="reference"), "PUT", 404)
        self.save(dict(op="delete", id=first))
        self.assertEqual(self.bundle()["attachments"], [ticket, pdf])

    def test_travel_documents_never_become_automatic_covers(self):
        buf = BytesIO()
        Image.new("RGB", (32, 48), "teal").save(buf, format="PNG")
        ticket = self.upload(BytesIO(buf.getvalue()), "确认单.png", purpose="attachment")
        art = self.upload(BytesIO(buf.getvalue()), "沿途风景.png", purpose="attachment")
        self.assertEqual(self.bundle()["cover_image_url"], "")
        self.write("", dict(cover_attachment_id=ticket["id"]), "PUT", 400)
        path = "/attachments/" + art["id"]
        self.write(path, dict(purpose="photo"), "PUT", 404)
        self.write(path, dict(purpose="reference"), "PUT")
        trip = self.bundle()
        self.assertEqual(trip["attachments"], [ticket])
        self.assertEqual(trip["reference_images"][0]["url"], art["url"])
        self.assertEqual(trip["cover_image_url"], "")
        self.write("", dict(cover_attachment_id=art["id"]), "PUT")
        self.assertEqual(self.bundle()["cover_image_url"], art["url"])
        response = self.owner.get(ticket["url"] + "?download=1")
        self.assertEqual(response.data, buf.getvalue())
        response.close()
        self.write(path, dict(purpose="attachment"), "PUT")
        self.assertEqual(self.bundle()["reference_images"], [])
        self.assertEqual(self.bundle()["cover_image_url"], "")

    def test_display_picture_can_be_archived_without_hiding_a_receipt(self):
        iid = self.save(dict(op="create", fields={**FIELDS, "expense": {"amount": "12"}}))["ids"][0]
        target = dict(owner_type="itinerary_item", owner_id=iid)
        buf = BytesIO()
        Image.new("RGB", (46, 50), "teal").save(buf, format="JPEG")
        receipt = self.upload(BytesIO(buf.getvalue()), "收据.jpg", purpose="attachment", **target)
        art = self.upload(buf, "景点.jpg", purpose="photo", **target)
        from backend.database import connection

        with connection() as db:
            db.execute("UPDATE expenses SET attachment_id=? WHERE item_id=?", (receipt["id"], iid))
        self.write("/attachments/" + receipt["id"], dict(purpose="reference"), "PUT", 404)
        self.write("/attachments/" + art["id"], dict(purpose="reference"), "PUT")
        trip = self.bundle()
        self.assertEqual(trip["itinerary_items"][0]["photos"], [])
        self.assertEqual([f["id"] for f in trip["reference_images"]], [art["id"]])
        self.assertEqual([f["id"] for f in trip["attachments"]], [receipt["id"]])
        self.assertTrue(trip["attachments"][0]["is_receipt"])

    def test_attachment_access(self):
        doc = PdfWriter()
        doc.add_blank_page(width=600, height=850)
        doc.add_blank_page(width=600, height=850)
        buf = BytesIO()
        doc.write(buf)
        f = self.upload(buf, "车票.pdf")
        self.assertEqual(f["page_count"], 2)
        response = self.owner.get(f["url"])
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertIn(self.alice.get(f["url"]).status_code, (403, 404))
        self.write("/attachments/" + f["id"], {}, "DELETE")
        self.assertEqual(self.owner.get(f["url"]).status_code, 404)
        self.upload(BytesIO(b"invalid"), "invalid.pdf", 400)

    def test_image_access(self):
        buf = BytesIO()
        Image.new("RGB", (40, 50), "green").save(buf, format="JPEG")
        original = buf.getvalue()
        f = self.upload(buf, "绿.jpg")
        self.assertEqual((f["width"], f["height"]), (40, 50))
        download = self.owner.get(f["url"] + "?download=1")
        self.assertEqual(download.data, original)
        download.close()
        self.upload(BytesIO(original), "fake.png", 400)
        resp = self.owner.get(f["url"])
        self.assertEqual(resp.status_code, 200)
        resp.close()
        self.assertIn(self.alice.get(f["url"]).status_code, (403, 404))

    def ask(self, changes, stream=False):
        def run(payload):
            yield dict(
                type="final", session_id="local", text=json.dumps({"answer": "可以", "changes": changes})
            )

        with (
            patch.object(self.bridge, "ready", return_value=True),
            patch.object(self.bridge, "run", side_effect=run),
        ):
            r = self.owner.post(
                self.path + "/assistant/chat" + ("" if stream else "?format=json"),
                json=dict(message="安排一下"),
            )
            self.assertEqual(r.status_code, 200)
            if stream:
                self.assertIn(b"event: done", r.data)
                self.assertIn(b"event: proposal", r.data)
                return
            return next(x["data"]["id"] for x in r.json if x["event"] == "proposal")

    def test_assistant_confirmation_and_undo(self):
        changes = [
            dict(entity="itinerary_item", op="create", fields=FIELDS),
            dict(entity="expense", op="create", fields=dict(title="早餐", amount="25", spent_date=DAY)),
            dict(entity="checklist_item", op="create", fields=dict(title="相机", category="personal")),
        ]
        self.ask(changes, True)
        pid = self.ask(changes)
        self.assertEqual(self.bundle()["itinerary_items"], [])
        endpoint = "/assistant/proposals/" + pid
        self.write(endpoint + "/apply", {}, status=400)
        self.write(endpoint + "/apply", {"confirm": True})
        trip = self.bundle()
        self.assertEqual(len(trip["itinerary_items"]), 1)
        self.assertEqual(len(trip["checklist"]["items"]), 1)
        self.assertEqual(float(trip["total"]), 25)
        self.write(endpoint + "/undo", {})
        trip = self.bundle()
        self.assertEqual(trip["itinerary_items"], [])
        self.assertEqual(trip["checklist"]["items"], [])
        self.assertEqual(float(trip["total"]), 0)
        self.write(endpoint + "/undo", {}, status=409)

    def test_assistant_delete_restores_cost(self):
        iid = self.save(dict(op="create", fields={**FIELDS, "expense": {"amount": "30"}}))["ids"][0]
        pid = self.ask([dict(entity="itinerary_item", op="delete", id=iid)])
        endpoint = "/assistant/proposals/" + pid
        self.write(endpoint + "/apply", {"confirm": True})
        self.assertEqual(float(self.bundle()["total"]), 0)
        self.write(endpoint + "/undo", {})
        self.assertEqual(float(self.bundle()["total"]), 30)

    def test_stale_proposals_cannot_write(self):
        pid = self.ask([dict(CREATE, entity="itinerary_item")])
        self.save(CREATE)
        url = self.path + "/assistant/proposals/" + pid + "/apply"
        self.assertEqual(self.alice.post(url, json={}).status_code, 404)
        self.write("/assistant/proposals/" + pid + "/apply", {}, status=409)
        self.write("/assistant/proposals/" + pid + "/reject", {})
        self.assertEqual(len(self.bundle()["itinerary_items"]), 1)

    def test_new_trip_is_private_and_not_applied_twice(self):
        changes = [
            dict(
                entity="trip",
                op="create",
                fields=dict(
                    title="杭州",
                    start_date=DAY,
                    end_date="2030-06-06",
                    timezone="Asia/Shanghai",
                    trip_region="domestic",
                ),
            ),
            dict(CREATE, entity="itinerary_item"),
        ]

        def run(payload):
            yield dict(
                type="final", session_id="local", text=json.dumps({"answer": "草稿", "changes": changes})
            )

        with (
            patch.object(self.bridge, "ready", return_value=True),
            patch.object(self.bridge, "run", side_effect=run),
        ):
            resp = self.owner.post("/api/assistant/chat?format=json", json={"message": "创建新行程"})
            mid = next(x["data"]["id"] for x in resp.json if x["event"] == "proposal")
        url = "/api/assistant/proposals/" + mid
        self.assertEqual(self.owner.post(url + "/apply", json={}).status_code, 400)
        self.assertEqual(self.alice.post(url + "/apply", json={"confirm": True}).status_code, 404)
        created = self.owner.post(url + "/apply", json={"confirm": True}).json
        dest = "/api/trips/" + created["created_slug"]
        self.assertEqual(self.owner.post(url + "/apply", json={"confirm": True}).status_code, 404)
        self.assertEqual(self.alice.get(dest).status_code, 404)
        self.assertEqual(self.owner.get(dest).json["map_provider"], "tencent")
        body = {"expected_revision": created["revision"], "confirm": True}
        self.assertEqual(self.owner.post(dest + url[4:] + "/undo", json=body).status_code, 409)
        self.assertEqual(self.owner.post(url + "/undo", json=body).status_code, 200)
        self.assertEqual(self.owner.get(dest).status_code, 404)

    def test_unconfirmed_changes_and_wrong_context(self):
        from backend.proposals import normalize

        self.assertEqual(normalize([dict(CREATE, entity="itinerary_item")], {"role": "viewer"}), [])
        with self.assertRaises(ValueError):
            normalize([dict(CREATE, entity="itinerary_item")], {})
        with self.assertRaises(ValueError):
            normalize([dict(CREATE, entity="member")], {"role": "owner"})
        with self.assertRaises(ValueError):
            normalize(
                [dict(op="create", entity="itinerary_item", fields={**FIELDS, "expense": None})],
                {"role": "editor"},
            )

    def test_flight_transfer_is_explicit_and_survives_roundtrip(self):
        a = dict(name="机场甲", lat=39, lng=110)
        b = dict(name="机场乙", lat=37, lng=113, role="transfer")
        c = dict(name="机场丙", lat=34, lng=117)
        fields = {**FIELDS, "type": "transport", "details": dict(mode="flight"), "stops": [a, b, c]}
        iid = self.save(dict(op="create", fields=fields))["ids"][0]
        self.save(dict(op="update", id=iid, fields=dict(title="改名")))
        row = self.bundle()["itinerary_items"][0]
        self.assertEqual([s["role"] for s in row["stops"]], ["origin", "transfer", "destination"])
        self.assertEqual(len(row["routes"]), 2)
        self.save(dict(op="update", id=iid, fields=dict(stops=[b, c])), status=400)
        self.save(dict(op="update", id=iid, fields=dict(stops=[a, {**b, "name": ""}, c])), status=400)
        self.save(dict(op="create", fields={**fields, "details": {"mode": "train"}}), status=400)
        self.save(dict(op="update", id=iid, fields=dict(stops=[a, c])))
        self.assertEqual(len(self.bundle()["itinerary_items"][0]["routes"]), 1)
        self.save(dict(op="update", id=iid, fields=dict(stops=[a, {**b, "role": "stop"}, c])))
        row = self.bundle()["itinerary_items"][0]
        self.assertEqual(row["stops"][1]["role"], "stop")
        self.assertEqual([(r["from_stop"], r["to_stop"]) for r in row["routes"]], [(0, 2)])
        self.save(dict(op="update", id=iid, fields=dict(stops=[a, b, c])))
        self.assertEqual(len(self.bundle()["itinerary_items"][0]["routes"]), 2)

    def test_ticket_times_fields_and_copy(self):
        flight = {
            **FIELDS,
            "type": "transport",
            "timezone": "Asia/Shanghai",
            "time": "23:40",
            "end_timezone": "Asia/Tokyo",
            "end_date": "2030-06-05",
            "end_time": "03:10",
            "details": dict(
                mode="flight", service_number="VP12", seat="14A", baggage="20kg", travel_class="经济舱"
            ),
            "stops": [dict(name="出发", lat=31, lng=121), dict(name="抵达", lat=35, lng=139)],
        }
        iid = self.save(dict(op="create", fields=flight))["ids"][0]
        self.save(dict(op="update", id=iid, fields={"details": {"seat": "12A"}}))
        row = self.bundle()["itinerary_items"][0]
        self.assertEqual(row["elapsed_minutes"], 150)
        self.assertEqual(row["details"]["baggage"], "20kg")
        self.assertEqual(row["details"]["seat"], "12A")
        self.assertTrue(row["routes"][0]["approximate"])
        self.assertGreater(len(row["routes"][0]["geometry"]), 2)
        result = self.owner.post(self.path + "/copy", json=dict(start_date="2030-07-01"))
        clone = self.owner.get("/api/trips/" + result.json["slug"] + "/bundle").json["itinerary_items"][
            0
        ]
        self.assertFalse(clone["details"].get("baggage"))
        self.assertEqual(clone["details"]["service_number"], "VP12")
        self.save(dict(op="update", id=iid, fields={"details": {"travel_class": "x" * 81}}), status=400)
        self.save(dict(op="update", id=iid, fields={"details": {"baggage": ""}}))
        self.assertFalse(self.bundle()["itinerary_items"][0]["details"].get("baggage"))

    def test_no_route_provider_still_saves_a_transport(self):
        ride = {
            **FIELDS,
            "type": "transport",
            "details": {"mode": "walk"},
            "stops": [dict(name="甲", lat=47.1, lng=8.6), dict(name="乙", lat=47.11, lng=8.7)],
        }
        with patch.object(self.api.maps.maps, "route", side_effect=ValueError("no provider")):
            self.save(dict(op="create", fields=ride))
        route = self.bundle()["itinerary_items"][0]["routes"][0]
        self.assertTrue(route["approximate"])
        self.assertGreater(route["distance_m"], 0)

    def test_assistant_undo_checklist_and_expense_update(self):
        self.write("/expenses", {"title": "冰淇淋", "amount": "3.5", "spent_date": DAY})
        member = self.bundle()["members"][0]["id"]
        self.write(
            "/checklist/items", {"title": "护照", "member_ids": [member], "category": "documents"}
        )
        original = self.bundle()
        cost = original["expenses"]["expenses"][0]
        item = original["checklist"]["items"][0]
        self.write("/checklist/items/" + item["id"] + "/members/" + member, {"confirmed": True}, "PUT")
        mid = self.ask(
            [
                dict(op="update", entity="expense", id=cost["id"], fields={"amount": "9.50"}),
                dict(op="update", entity="checklist_item", id=item["id"], fields={"title": "身份证"}),
            ]
        )
        url = "/assistant/proposals/" + mid
        self.write(url + "/apply", dict(confirm=True))
        self.assertEqual(float(self.bundle()["total"]), 9.5)
        self.write(url + "/undo", {})
        restored = self.bundle()
        self.assertEqual(float(restored["total"]), 3.5)
        restored_item = restored["checklist"]["items"][0]
        self.assertEqual(restored_item["title"], "护照")
        self.assertIsNotNone(restored_item["members"][0]["confirmed_at"])

    def test_retired_worker_is_not_the_react_shell(self):
        response = self.client().get("/voyage-sw.js")
        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "application/javascript")
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertIn(b"registration.unregister()", response.data)
        finally:
            response.close()

    def test_admin_cannot_suspend_the_only_current_account(self):
        uid = self.owner.get("/api/auth/me").json["user"]["id"]
        for action in (
            {"status": "pending"},
            {"status": "disabled"},
            {"is_admin": False},
            {"is_admin": "false"},
        ):
            self.assertEqual(self.owner.patch("/api/admin/users/" + uid, json=action).status_code, 400)
        self.assertEqual(self.owner.get("/api/admin/users").status_code, 200)

    def test_event_invalid_inputs_roll_back_earlier_commands(self):
        for value in (
            dict(details=[1]),
            dict(stops=[{"lat": {}, "lng": 7}]),
            dict(status=[]),
            dict(sort_order={}),
            dict(type=["activity"]),
            dict(type="lodging", details={"guests": 0}),
        ):
            self.save(CREATE, dict(op="create", fields={**FIELDS, **value}), status=400)
            self.assertEqual(self.bundle()["itinerary_items"], [])

    def test_public_keys_are_separate_from_web_service_keys(self):
        with (
            patch.object(self.api.maps.providers, "TENCENT_MAP_SERVICE_SK", "private-signing-secret"),
            patch.multiple(
                self.api.maps,
                GOOGLE_MAPS_API_KEY="private-service",
                TENCENT_MAP_SERVICE_KEY="private-service",
                GOOGLE_MAPS_BROWSER_KEY="browser",
                TENCENT_MAP_JS_KEY="browser",
                ENABLE_AMAP=False,
            ),
            patch.dict(os.environ, GOOGLE_MAPS_JS_ENABLED="1"),
        ):
            result = self.owner.get("/api/map-providers")
            self.assertEqual(result.json["public_keys"], dict(google="browser", tencent="browser"))
            self.assertNotIn(b"private-service", result.data)
            self.assertNotIn(b"private-signing-secret", result.data)
            with patch.dict(os.environ, GOOGLE_MAPS_JS_ENABLED="0"):
                self.assertEqual(self.owner.get("/api/map-providers").json["public_keys"]["google"], "")
        self.assertEqual(self.client().get("/api/map-providers").status_code, 401)

    def test_tencent_search_reverse_and_routing_use_wgs84(self):
        from backend import providers
        from backend.coordinates import wgs84_to_gcj02

        p = (30.249, 120.143)
        lat, lng = wgs84_to_gcj02(*p)
        sample = dict(title="湖畔", id="poi", location=dict(lat=lat, lng=lng), ad_info=dict(city="杭州"))
        route = dict(distance=142, duration=2.5, polyline=[lat, lng, 1000, 0, 0, 0])
        with (
            patch.object(self.api.maps.maps, "throttle"),
            patch.object(providers, "tencent_request") as call,
        ):
            call.return_value = {"data": [sample, {"location": None}]}
            url = "/api/geocode/search?provider=tencent&q=湖畔&city=杭州"
            rows = self.owner.get(url).json
            self.assertEqual(len(rows), 1)
            self.assertAlmostEqual(rows[0]["lat"], p[0], places=4)
            self.assertEqual(call.call_args.args[1]["boundary"], "region(杭州,0)")
            self.assertEqual(self.owner.get(url).json, rows)
            self.assertEqual(call.call_count, 1)
            call.return_value = dict(result=dict(address="杭州湖畔"))
            address = self.owner.get(f"/api/geocode/reverse?provider=tencent&lat={p[0]}&lng={p[1]}").json
            self.assertEqual(address["display_name"], "杭州湖畔")
            self.assertEqual(call.call_args.args[1]["location"], f"{lat},{lng}")
            call.return_value = dict(result=dict(routes=[route]))
            result = self.api.maps.maps.route("tencent", (*p, p[0] + 0.001, p[1]), "walk")
            self.assertEqual(result["duration_seconds"], 150)
            self.assertEqual(result["coord_system"], "wgs84")
            self.assertEqual(len(result["geometry"]), 2)
            self.assertAlmostEqual(result["geometry"][1][0], p[0] + 0.001, places=4)

    def test_day_transfer_membership_cache_and_mode(self):
        from backend import providers

        second = {
            **FIELDS,
            "time": "12:00",
            "end_time": "13:30",
            "stops": [dict(name="公园", lat=47.55, lng=8.3)],
        }
        a, b = self.save(CREATE, dict(op="create", fields=second))["ids"]
        url = self.path + f"/leg?from={a}&to={b}"
        self.assertEqual(self.alice.get(url).status_code, 404)
        self.assertEqual(self.owner.get(url + "&mode=ferry").status_code, 400)
        self.assertFalse(self.owner.get(url).json["available"])
        other = self.create()
        self.assertEqual(self.owner.get(other + f"/leg?from={a}&to={b}").status_code, 404)
        self.write("/members", dict(name="小艾", user_id=self.alice_id, role="viewer"))
        rev = self.bundle()["revision"]
        route = dict(
            geometry=[[47.53, 8.2], [47.55, 8.3]],
            duration_seconds=120,
            distance_meters=100,
            coord_system="wgs84",
        )
        with (
            patch.object(self.api.maps, "GOOGLE_MAPS_API_KEY", "test"),
            patch.object(self.api.maps.maps, "throttle"),
            patch.object(providers, "google_route", return_value=route) as call,
        ):
            result = self.alice.get(url + "&mode=transit")
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual(result.json["duration_s"], 120)
            self.assertEqual(result.json, self.owner.get(url + "&mode=transit").json)
            call.assert_called_once_with(47.53, 8.2, 47.55, 8.3, "transit")
            call.side_effect = TimeoutError()
            self.assertFalse(self.owner.get(url + "&mode=walk").json["available"])
        self.assertEqual(self.bundle()["revision"], rev)
        self.save(
            dict(op="update", id=a, fields=dict(onward_mode="transit", time="09:15", end_time="11:45"))
        )
        self.save(dict(op="update", id=a, fields=dict(onward_mode="ferry")), status=400)
        self.save(dict(op="update", id=a, fields=dict(title="早上散步")))
        first = next(i for i in self.bundle()["itinerary_items"] if i["id"] == a)
        self.assertEqual(
            (first["onward_mode"], first["time"], first["end_time"]), ("transit", "09:15", "11:45")
        )

    def test_transit_adapters_combine_walk_and_bus(self):
        from backend import providers

        part = dict(
            walking=dict(steps=[dict(polyline="121,38;121.01,38.01")]),
            bus=dict(buslines=[dict(polyline="121.01,38.01;121.02,38.02")]),
        )
        data = dict(route=dict(transits=[dict(duration="600", distance="2000", segments=[part])]))
        with patch.object(providers, "amap_request", return_value=data):
            result = providers.amap_transit(38, 121, 38.02, 121.02, "大连", "大连")
            self.assertEqual(result["duration_seconds"], 600)
            self.assertEqual(result["geometry"], [[38, 121], [38.01, 121.01], [38.02, 121.02]])
        steps = [
            dict(polyline=[38, 121, 10000, 10000]),
            dict(lines=[dict(polyline=[38.01, 121.01, 10000, 10000])]),
        ]
        data = dict(result=dict(routes=[dict(duration=10, distance=2000, steps=steps)]))
        with patch.object(providers, "tencent_request", return_value=data):
            result = providers.tencent_route(38, 121, 38.02, 121.02, "transit")
            self.assertEqual(result["duration_seconds"], 600)
            self.assertEqual(len(result["geometry"]), 3)

    def test_route_budget_and_manual_retry_preserve_known_segments(self):
        from backend import providers

        ride = {
            **FIELDS,
            "type": "transport",
            "details": {"mode": "walk"},
            "stops": [dict(name=str(i), lat=47.1 + i * 0.01, lng=8.6) for i in range(11)],
        }

        def route(a, b, c, d, _mode):
            return dict(
                geometry=[[a, b], [c, d]], duration_seconds=60, distance_meters=100, coord_system="wgs84"
            )

        with (
            patch.object(self.api.maps.maps, "throttle"),
            patch.object(providers, "google_route", side_effect=route) as call,
        ):
            self.save(dict(op="create", fields=ride))
            self.assertEqual(call.call_count, 8)
            parts = self.bundle()["itinerary_items"][0]["routes"]
            self.assertEqual(sum(s["approximate"] for s in parts), 2)
            report = self.write("/routes", {})
            self.assertEqual(report["retained"], 2)
            self.assertEqual(report["updated"], 8)
            self.assertEqual(report["approximate"], 0)
            call.side_effect = TimeoutError()
            report = self.write("/routes", {})
            self.assertEqual(report["retained"], 10)
            self.assertFalse(
                any(s["approximate"] for s in self.bundle()["itinerary_items"][0]["routes"])
            )

    def test_nested_batch_copy_and_detach(self):
        parent = dict(**CREATE, client_id="local-park")
        meal = dict(
            op="create",
            fields={
                **FIELDS,
                "title": "午饭",
                "time": "10:00",
                "end_time": "10:40",
                "parent_item_id": "local-park",
                "details": {"activity_subtype": "meal"},
            },
        )
        child, group = self.save(meal, parent)["ids"]
        items = self.bundle()["itinerary_items"]
        self.assertFalse(any(i.get("overlaps_with") for i in items))
        self.assertEqual(next(i for i in items if i["id"] == child)["parent_item_id"], group)
        result = self.owner.post(self.path + "/copy", json=dict(start_date="2030-07-01"))
        self.assertEqual(result.status_code, 201, result.json)
        clone = self.owner.get("/api/trips/" + result.json["slug"] + "/bundle").json["itinerary_items"]
        copied = next(r for r in clone if r["parent_item_id"])
        self.assertIn(copied["parent_item_id"], {r["id"] for r in clone} - {group, child, copied["id"]})
        self.save(dict(op="delete", id=group), status=400)
        self.assertEqual(len(self.bundle()["itinerary_items"]), 2)
        self.save(
            dict(op="delete", id=group), dict(op="update", id=child, fields=dict(parent_item_id=None))
        )
        self.assertIsNone(self.bundle()["itinerary_items"][0]["parent_item_id"])

    def test_time_containment_is_not_implicit_and_siblings_still_conflict(self):
        group = self.save(CREATE)["ids"][0]
        part = {**FIELDS, "time": "10:00", "end_time": "11:00"}
        child = self.save(dict(op="create", fields=part))["ids"][0]
        self.assertTrue(all(i.get("overlaps_with") for i in self.bundle()["itinerary_items"]))
        sibling = self.save(
            dict(op="update", id=child, fields=dict(parent_item_id=group)),
            dict(op="create", fields={**part, "parent_item_id": group, "time": "10:45"}),
        )["ids"][1]
        items = {i["id"]: i for i in self.bundle()["itinerary_items"]}
        self.assertNotIn("overlaps_with", items[group])
        self.assertEqual(items[child]["overlaps_with"], sibling)
        self.assertEqual(items[sibling]["overlaps_with"], child)
        before = self.bundle()["revision"]
        self.save(dict(op="update", id=group, fields=dict(end_time="10:15")), status=400)
        self.save(dict(op="update", id=group, fields=dict(parent_item_id=child)), status=400)
        self.assertEqual(self.bundle()["revision"], before)

    def test_rescheduling_parent_preserves_child_times_and_link(self):
        parent = self.save(CREATE)["ids"][0]
        fields = {**FIELDS, "parent_item_id": parent, "time": "10:00", "end_time": "10:40"}
        child = self.save(dict(op="create", fields=fields))["ids"][0]
        self.save(dict(op="update", id=parent, fields=dict(time="09:30", end_time="12:00")))
        self.save(dict(op="update", id=parent, fields=dict(time="10:15")), status=400)
        items = {i["id"]: i for i in self.bundle()["itinerary_items"]}
        self.assertEqual(items[parent]["time"], "09:30")
        self.assertEqual(items[child]["parent_item_id"], parent)
        self.assertEqual((items[child]["time"], items[child]["end_time"]), ("10:00", "10:40"))

    def test_nested_times_use_instants_and_strict_duration(self):
        parent = self.save(CREATE)["ids"][0]
        # The summer visit in Zurich runs 16:00–18:30 in Tokyo.
        part = {
            **FIELDS,
            "parent_item_id": parent,
            "timezone": "Asia/Tokyo",
            "time": "16:30",
            "end_time": "17:00",
        }
        child = self.save(dict(op="create", fields=part))["ids"][0]
        for values in (
            dict(time="16:00", end_time="18:30"),
            dict(time="15:59"),
            dict(status="unscheduled"),
        ):
            self.save(dict(op="update", id=child, fields=values), status=400)
        self.save(
            dict(op="update", id=parent, fields=dict(details=dict(activity_subtype="meal"))), status=400
        )
        self.assertEqual(len(self.bundle()["itinerary_items"]), 2)

    def test_bad_group_references_are_atomic(self):
        alias = dict(**CREATE, client_id="local-trip")
        self.save(alias, alias, status=400)
        for target in ("local-trip", "not-in-this-trip", 123):
            self.save(CREATE, dict(op="create", fields={**FIELDS, "parent_item_id": target}), status=400)
        self.assertFalse(self.bundle()["itinerary_items"])
        foreign = self.save(CREATE)["ids"][0]
        self.path = self.create()
        self.save(
            dict(op="create", fields={**FIELDS, "parent_item_id": foreign, "time": "10:00"}), status=400
        )
        self.assertFalse(self.bundle()["itinerary_items"])

    def test_only_real_time_overlaps_are_reported(self):
        # Zurich 09:00–11:30 and Tokyo 16:30–17:00 overlap in June.
        tokyo = {**FIELDS, "timezone": "Asia/Tokyo", "time": "16:30", "end_time": "17:00"}
        adjacent = {**FIELDS, "time": "11:30", "end_time": "12:00"}
        lodging = {**FIELDS, "type": "lodging"}
        self.save(
            CREATE,
            *(
                dict(op="create", fields=row)
                for row in (tokyo, adjacent, lodging, {**FIELDS, "status": "cancelled"})
            ),
        )
        items = self.bundle()["itinerary_items"]
        hits = [x for x in items if x.get("overlaps_with")]
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0]["overlaps_with"], hits[1]["id"])
        self.assertEqual(hits[1]["overlaps_with"], hits[0]["id"])
        self.assertEqual({x["timezone"] for x in hits}, {"Asia/Tokyo", "Europe/Zurich"})

    def test_references_come_from_actual_tool_and_are_saved_on_answer(self):
        tool_client = self.client()
        callback_headers = {}
        wiki = dict(query={"search": [dict(pageid=111, title="旅行", snippet="旅行资料")]})

        def run(payload):
            callback_headers.update(Authorization="Tool " + payload["token"])
            for _ in range(2):
                tool = tool_client.post(
                    "/api/assistant/tool",
                    headers=callback_headers,
                    json=dict(name="search_web", args=dict(query="旅行")),
                )
                self.assertEqual(tool.status_code, 200)
            yield dict(
                type="final",
                session_id="local",
                text=json.dumps(
                    {"answer": "相关资料如下", "sources": [{"url": "https://model.example"}]}
                ),
            )

        with (
            patch.object(self.bridge, "ready", return_value=True),
            patch.object(self.bridge, "run", side_effect=run),
            patch("backend.assistant.json_request", return_value=wiki),
            patch.dict(os.environ, BRAVE_SEARCH_API_KEY=""),
        ):
            response = self.owner.post(
                "/api/assistant/chat?format=json", json=dict(message="介绍旅行")
            ).json
        text = next(x["data"] for x in response if x["event"] == "text")
        sources = [{"title": "旅行", "url": "https://zh.wikipedia.org/?curid=111"}]
        self.assertEqual(text["sources"], sources)
        thread = response[-1]["data"]["thread_id"]
        history = self.owner.get("/api/assistant/threads/" + thread).json
        self.assertEqual([row["sources"] for row in history], [[], sources])
        self.assertEqual(
            tool_client.post(
                "/api/assistant/tool", headers=callback_headers, json=dict(name="get_trip_context")
            ).status_code,
            403,
        )

    def test_legacy_bootstrap_never_changes_an_existing_password(self):
        from backend.auth import bootstrap_admin_from_env
        from backend.database import connection

        with connection() as db, patch.dict(os.environ, BOOTSTRAP_PASSWORD=uuid4().hex):
            before = db.execute("SELECT password_hash FROM users WHERE username='trial'").fetchone()
            bootstrap_admin_from_env(db)
            self.assertEqual(
                before, db.execute("SELECT password_hash FROM users WHERE username='trial'").fetchone()
            )

    def test_bound_member_transfer_and_revocation(self):
        self.write("/members", dict(name="访客", role="editor"), status=400)
        member = self.write(
            "/members", dict(name="小艾", user_id=self.alice_id, role="editor", state="invited")
        )
        target = "/members/" + member["id"]
        self.assertEqual(self.alice.get(self.path + "/bundle").status_code, 404)
        self.write(target + "/transfer-owner", {}, status=409)
        self.write(target, dict(state="active"), "PUT")
        self.write(target, dict(user_id=""), "PUT", 409)
        self.write(target + "/transfer-owner", {})
        current = self.bundle()
        self.assertEqual(current["role"], "editor")
        self.assertEqual(self.alice.get(self.path + "/bundle").json["role"], "owner")
        self.write(target, {}, "DELETE", 403)
        old = next(m["id"] for m in current["members"] if m["role"] == "editor")
        self.assertEqual(
            self.alice.delete(
                self.path + "/members/" + old, json=dict(expected_revision=current["revision"])
            ).status_code,
            204,
        )
        self.assertEqual(self.owner.get(self.path + "/bundle").status_code, 404)
