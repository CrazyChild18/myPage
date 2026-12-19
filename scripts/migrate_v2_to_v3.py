#!/usr/bin/env python3
"""VoyagePlanner v2 -> v3 migration.

Runs inside the existing `voyageplanner` app container (which has psycopg and
can reach the Postgres container). It creates a *fresh* staging database
`voyageplanner_v3`, applies schema-v3.sql, copies every v2 row, and preserves
the old database untouched.

Usage:
    python /data/migration/migrate_v2_to_v3.py

Environment:
    DATABASE_URL   v2 connection URL (already set in the app container)
    UPLOAD_DIR     v2 uploads directory (default /data/uploads)
    V3_DB          target database name (default voyageplanner_v3)
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import mimetypes
import os
import re
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

BASE_DIR = Path("/data/migration")
SCHEMA_FILE = BASE_DIR / "schema-v3.sql"
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "/data/uploads"))
TARGET_DB = os.environ.get("V3_DB", "voyageplanner_v3")
OWNER_USER_ID = "user-liyunkai"
OWNER_NICKNAME = "黎耘恺"
TZ_BY_TRIP = {
    "iceland-2026": "Atlantic/Reykjavik",
    "大连3日游-b5460a": "Asia/Shanghai",
}
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
MIME_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/svg+xml": ".svg",
}


def log(msg: str) -> None:
    print(msg, flush=True)


def sha1(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()


def text(value) -> str:
    return "" if value is None else str(value)


def parse_date(value) -> dt.date | None:
    value = text(value).strip()
    if not value:
        return None
    return dt.date.fromisoformat(value)


def parse_time(value) -> dt.time | None:
    value = text(value).strip()
    if not value:
        return None
    parts = value.split(":")
    if len(parts) == 2:
        return dt.time(int(parts[0]), int(parts[1]))
    if len(parts) == 3:
        return dt.time(int(parts[0]), int(parts[1]), int(parts[2]))
    raise ValueError(f"bad time: {value!r}")


def parse_epoch(value) -> dt.datetime | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return dt.datetime.fromtimestamp(number, tz=dt.timezone.utc)


def parse_duration_seconds(value) -> int | None:
    value = text(value).strip()
    if not value:
        return None
    hours = re.search(r"(\d+(?:\.\d+)?)\s*(?:小时|h|H)", value)
    minutes = re.search(r"(\d+(?:\.\d+)?)\s*(?:分钟|分|min|m)", value)
    if not hours and not minutes:
        raise ValueError(f"unknown duration: {value!r}")
    total = 0.0
    if hours:
        total += float(hours.group(1)) * 3600
    if minutes:
        total += float(minutes.group(1)) * 60
    return int(round(total))


def parse_distance_meters(value) -> int | None:
    value = text(value).strip()
    if not value:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)\s*(km|m|公里|米)", value, re.IGNORECASE)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2).lower()
    if unit in ("km", "公里"):
        amount *= 1000
    return int(round(amount))


def parse_price(value) -> Decimal | None:
    value = text(value).strip()
    if not value:
        return None
    numbers = re.findall(r"\d+(?:\.\d+)?", value.replace(",", ""))
    if not numbers:
        return None
    total = sum((Decimal(n) for n in numbers), Decimal("0"))
    return total.quantize(Decimal("0.01"))


def insert_rows(conn, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    columns = list(rows[0].keys())
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.Identifier(c) for c in columns),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    )
    values = [tuple(row[c] for c in columns) for row in rows]
    with conn.cursor() as cur:
        cur.executemany(query, values)


def make_headers() -> dict[str, str]:
    return {"User-Agent": BROWSER_UA, "Accept": "image/*,*/*;q=0.8"}


def download_image(url: str) -> tuple[bytes, str, str]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, headers=make_headers())
    with opener.open(request, timeout=45) as response:
        data = response.read()
        content_type = (response.headers.get_content_type() or "").lower()
        final_url = response.geturl()
    return data, content_type, final_url


def extension_for(url: str, content_type: str) -> str:
    if content_type in MIME_EXT:
        return MIME_EXT[content_type]
    suffix = Path(url.split("?", 1)[0]).suffix.lower()
    if suffix in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"):
        return ".jpg" if suffix == ".jpeg" else suffix
    return ".img"


def attachment_id(owner_type: str, owner_id: str, key: str) -> str:
    return "attachment-" + sha1(f"{owner_type}:{owner_id}:{key}")[:16]


def main() -> int:
    if TARGET_DB in ("voyageplanner", "postgres", "template0", "template1"):
        raise SystemExit(f"refusing to drop protected database: {TARGET_DB}")
    if not SCHEMA_FILE.exists():
        raise SystemExit(f"missing schema file: {SCHEMA_FILE}")
    if not UPLOAD_DIR.exists():
        raise SystemExit(f"missing uploads directory: {UPLOAD_DIR}")

    source_url = os.environ.get("DATABASE_URL")
    if not source_url:
        raise SystemExit("DATABASE_URL is not set")
    source_params = conninfo_to_dict(source_url)
    source_db = source_params.get("dbname")
    if not source_db:
        raise SystemExit("DATABASE_URL has no database name")

    admin_params = dict(source_params)
    admin_params["dbname"] = "postgres"
    target_params = dict(source_params)
    target_params["dbname"] = TARGET_DB

    log(f"source db: {source_db}  target db: {TARGET_DB}")

    # Recreate the staging database from scratch.
    with psycopg.connect(**admin_params, autocommit=True) as admin:
        admin.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                sql.Identifier(TARGET_DB)
            )
        )
        admin.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TARGET_DB))
        )
    log("target database created")

    schema_sql = SCHEMA_FILE.read_text(encoding="utf-8")
    with psycopg.connect(**target_params) as target:
        target.execute(schema_sql)
        target.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version integer PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        target.commit()
    log("schema-v3 applied")

    with psycopg.connect(**source_params, row_factory=dict_row) as source, \
         psycopg.connect(**target_params, row_factory=dict_row) as target:
        # ------------------------------------------------------------------
        # Read source rows
        # ------------------------------------------------------------------
        src_trips = source.execute("SELECT * FROM trips ORDER BY slug").fetchall()
        src_nodes = source.execute("SELECT * FROM nodes ORDER BY id").fetchall()
        src_edges = source.execute("SELECT * FROM edges ORDER BY id").fetchall()
        src_lodgings = source.execute("SELECT * FROM lodgings ORDER BY id").fetchall()
        src_stays = source.execute("SELECT * FROM stays ORDER BY id").fetchall()
        src_check_items = source.execute(
            "SELECT * FROM checklist_items ORDER BY id"
        ).fetchall()
        src_check_members = source.execute(
            "SELECT * FROM checklist_members ORDER BY trip_slug, sort_order, id"
        ).fetchall()
        src_check_assignments = source.execute(
            "SELECT * FROM checklist_item_members ORDER BY item_id, member_id"
        ).fetchall()
        src_routes = source.execute(
            "SELECT * FROM route_segments ORDER BY id"
        ).fetchall()
        src_geocodes = source.execute(
            "SELECT * FROM geocode_cache ORDER BY cache_key"
        ).fetchall()
        src_migrations = source.execute(
            "SELECT version, applied_at FROM schema_migrations ORDER BY version"
        ).fetchall()

        nodes_by_id = {n["id"]: n for n in src_nodes}
        lodgings_by_id = {l["id"]: l for l in src_lodgings}
        trips_by_slug = {t["slug"]: t for t in src_trips}

        # ------------------------------------------------------------------
        # 1. users
        # ------------------------------------------------------------------
        insert_rows(
            target,
            "users",
            [
                {
                    "id": OWNER_USER_ID,
                    "nickname": OWNER_NICKNAME,
                    "avatar_url": "",
                    "phone": None,
                    "status": "active",
                    "is_admin": True,
                }
            ],
        )

        # ------------------------------------------------------------------
        # 2. trips
        # ------------------------------------------------------------------
        today = dt.date.today()

        def trip_status(start: dt.date | None, end: dt.date | None) -> str:
            if start is None or end is None:
                return "planning"
            if today > end:
                return "completed"
            if today >= start:
                return "ongoing"
            if (start - today).days <= 30:
                return "upcoming"
            return "planning"

        trip_rows = []
        for t in src_trips:
            start = parse_date(t["start_date"])
            end = parse_date(t["end_date"])
            trip_rows.append(
                {
                    "id": t["slug"],
                    "slug": t["slug"],
                    "owner_id": OWNER_USER_ID,
                    "title": text(t["title"]),
                    "subtitle": text(t["subtitle"]),
                    "summary": text(t["summary"]),
                    "origin": text(t["origin"]),
                    "car": text(t["car"]),
                    "travelers": int(t["travelers"] or 0),
                    "cover_attachment_id": None,
                    "start_date": start,
                    "end_date": end,
                    "timezone": TZ_BY_TRIP.get(t["slug"], "Asia/Shanghai"),
                    "trip_region": text(t["trip_region"]) or "overseas",
                    "map_provider": text(t["map_provider"]) or "google",
                    "coord_system": text(t["coord_system"]) or "wgs84",
                    "status": trip_status(start, end),
                    "visibility": "private",
                    "is_template": False,
                    "published_at": None,
                    "template_source_trip_id": None,
                }
            )
        insert_rows(target, "trips", trip_rows)

        # ------------------------------------------------------------------
        # 3. trip_members
        # ------------------------------------------------------------------
        members_by_trip: dict[str, list[dict]] = {}
        for member in src_check_members:
            members_by_trip.setdefault(member["trip_slug"], []).append(member)

        member_rows: list[dict] = []
        owner_by_trip: dict[str, dict] = {}
        member_ids_by_trip: dict[str, set[str]] = {}
        for trip in src_trips:
            trip_id = trip["slug"]
            old_members = members_by_trip.get(trip_id, [])
            owner = next((m for m in old_members if m["name"] == "黎"), None)
            if owner is None:
                owner_id = "member-" + sha1(f"owner:{trip_id}")[:12]
                owner = {
                    "id": owner_id,
                    "trip_slug": trip_id,
                    "name": "黎",
                    "avatar_url": "",
                    "avatar_color": "#4f46e5",
                    "sort_order": 0,
                    "created_at": None,
                }
                old_members = [owner] + old_members
                members_by_trip[trip_id] = old_members
            owner_by_trip[trip_id] = owner
            member_ids_by_trip[trip_id] = {m["id"] for m in old_members}
            for m in old_members:
                is_owner = m["id"] == owner["id"]
                member_rows.append(
                    {
                        "id": m["id"],
                        "trip_id": trip_id,
                        "user_id": OWNER_USER_ID if is_owner else None,
                        "name": text(m["name"]),
                        "avatar_url": text(m.get("avatar_url")),
                        "avatar_color": text(m.get("avatar_color")) or "#4f46e5",
                        "role": "owner" if is_owner else "editor",
                        "state": "active",
                        "sort_order": int(m.get("sort_order") or 0),
                        "created_at": m.get("created_at")
                        or dt.datetime.now(tz=dt.timezone.utc),
                    }
                )
        insert_rows(target, "trip_members", member_rows)

        # ------------------------------------------------------------------
        # 4. lodgings
        # ------------------------------------------------------------------
        lodging_rows = []
        for l in src_lodgings:
            lodging_rows.append(
                {
                    "id": l["id"],
                    "trip_id": l["trip_slug"],
                    "name": text(l["name"]),
                    "address": text(l["address"]),
                    "city": text(l["city"]),
                    "lat": l["lat"],
                    "lng": l["lng"],
                    "timezone": text(l["timezone"]) or None,
                    "notes": text(l["notes"]),
                    "place_provider": text(l["place_provider"]) or None,
                    "provider_place_id": text(l["provider_place_id"]) or None,
                    "coord_system": text(l["coord_system"]) or "wgs84",
                    "cover_attachment_id": None,
                }
            )
        insert_rows(target, "lodgings", lodging_rows)

        # ------------------------------------------------------------------
        # 5. stays
        # ------------------------------------------------------------------
        stay_rows = []
        for s in src_stays:
            lodging = lodgings_by_id[s["lodging_id"]]
            stay_rows.append(
                {
                    "id": s["id"],
                    "trip_id": s["trip_slug"],
                    "lodging_id": s["lodging_id"],
                    "check_in_date": parse_date(s["check_in_date"]),
                    "check_in_time": parse_time(s["check_in_time"]),
                    "check_out_date": parse_date(s["check_out_date"]),
                    "check_out_time": parse_time(s["check_out_time"]),
                    "timezone": text(lodging["timezone"]) or None,
                    "guests": int(s["guests"]) if s["guests"] and int(s["guests"]) > 0 else None,
                    "room_type": text(s["room_type"]),
                    "booking_site": text(lodging["booking_site"]),
                    "reservation_no": text(lodging["reservation_no"]),
                    "status": text(s["status"]) or "planned",
                    "notes": text(s["notes"]),
                }
            )
        insert_rows(target, "stays", stay_rows)

        # ------------------------------------------------------------------
        # 6. nodes
        # ------------------------------------------------------------------
        node_rows = []
        node_type_map: dict[str, str] = {}
        for n in src_nodes:
            v2_type = text(n["type"])
            is_transport = v2_type == "transport"
            if is_transport:
                v3_type = "transport"
                activity_subtype = None
            elif v2_type == "hotel":
                v3_type = "activity"
                activity_subtype = "other"
            else:
                v3_type = "activity"
                activity_subtype = text(n["activity_subtype"]) or None
            node_type_map[n["id"]] = v3_type
            row = {
                "id": n["id"],
                "trip_id": n["trip_slug"],
                "title": text(n["title"]),
                "description": text(n["description"]),
                "type": v3_type,
                "activity_subtype": activity_subtype,
                "start_date": parse_date(n["date"]),
                "start_time": parse_time(n["time"]),
                "end_date": parse_date(n["end_date"]),
                "end_time": parse_time(n["end_time"]),
                "timezone": text(n["timezone"]) or None,
                "city": text(n["city"]),
                "address": text(n["address"]),
                "lat": n["lat"],
                "lng": n["lng"],
                "place_provider": text(n["place_provider"]) or None,
                "provider_place_id": text(n["provider_place_id"]) or None,
                "coord_system": text(n["coord_system"]) or "wgs84",
                "status": text(n["status"]) or "planned",
                "cover_attachment_id": None,
                "transport_mode": text(n["transport_mode"]) or None if is_transport else None,
                "service_number": text(n["service_number"]) or None if is_transport else None,
                "departure_place": text(n["departure_place"]) or None if is_transport else None,
                "departure_lat": n["departure_lat"] if is_transport else None,
                "departure_lng": n["departure_lng"] if is_transport else None,
                "departure_provider": text(n["departure_place_provider"]) or None if is_transport else None,
                "departure_provider_place_id": text(n["departure_provider_place_id"]) or None if is_transport else None,
                "departure_timezone": text(n["departure_timezone"]) or None if is_transport else None,
                "arrival_date": parse_date(n["arrival_date"]) if is_transport else None,
                "arrival_time": parse_time(n["arrival_time"]) if is_transport else None,
                "arrival_place": text(n["arrival_place"]) or None if is_transport else None,
                "arrival_lat": n["arrival_lat"] if is_transport else None,
                "arrival_lng": n["arrival_lng"] if is_transport else None,
                "arrival_provider": text(n["arrival_place_provider"]) or None if is_transport else None,
                "arrival_provider_place_id": text(n["arrival_provider_place_id"]) or None if is_transport else None,
                "arrival_timezone": text(n["arrival_timezone"]) or None if is_transport else None,
                "duration_seconds": parse_duration_seconds(n["duration"]),
            }
            node_rows.append(row)
        insert_rows(target, "nodes", node_rows)

        # ------------------------------------------------------------------
        # 7. edges
        # ------------------------------------------------------------------
        edge_rows = []
        for e in src_edges:
            edge_rows.append(
                {
                    "id": e["id"],
                    "trip_id": e["trip_slug"],
                    "source_node_id": e["source"],
                    "target_node_id": e["target"],
                    "source_anchor": text(e["source_anchor"]) or "place",
                    "target_anchor": text(e["target_anchor"]) or "place",
                    "link_kind": text(e["link_kind"]) or "connection",
                    "transport_type": text(e["transport_type"]) or "car",
                    "route_preference": text(e["route_preference"]) or "recommended",
                    "is_manual": bool(e["is_manual"]),
                    "is_locked": bool(e["is_locked"]),
                    "display_status": text(e["display_status"]) or "visible",
                    "sort_order": int(e["sort_order"] or 0),
                }
            )
        insert_rows(target, "edges", edge_rows)

        # ------------------------------------------------------------------
        # 8. checklist_items + assignments
        # ------------------------------------------------------------------
        checklist_rows = []
        for item in src_check_items:
            checklist_rows.append(
                {
                    "id": item["id"],
                    "trip_id": item["trip_slug"],
                    "title": text(item["title"]),
                    "category": text(item["category"]) or "other",
                    "notes": text(item["notes"]),
                    "link_url": text(item["link_url"]),
                    "due_date": parse_date(item["due_date"]),
                    "sort_order": int(item["sort_order"] or 0),
                    "created_by_member_id": None,
                    "created_at": item["created_at"]
                    or dt.datetime.now(tz=dt.timezone.utc),
                }
            )
        insert_rows(target, "checklist_items", checklist_rows)

        assignment_rows = []
        for a in src_check_assignments:
            assignment_rows.append(
                {
                    "item_id": a["item_id"],
                    "member_id": a["member_id"],
                    "confirmed_at": a["confirmed_at"],
                }
            )
        insert_rows(target, "checklist_assignments", assignment_rows)

        # ------------------------------------------------------------------
        # 9. attachments (images, car image, legacy accommodations JSON)
        # ------------------------------------------------------------------
        attachment_rows: list[dict] = []
        node_image_ids: dict[str, list[str]] = {}
        lodging_image_ids: dict[str, list[str]] = {}
        trip_car_ids: dict[str, str] = {}
        missing_files: list[str] = []

        def image_attachment(
            owner_type: str,
            owner_id: str,
            trip_id: str,
            url: str,
            sort_order: int,
            uploaded_by: str,
        ) -> str:
            if url.startswith("/uploads/"):
                storage_key = url[len("/uploads/") :]
                path = UPLOAD_DIR / storage_key
                exists = path.exists()
                if not exists:
                    missing_files.append(storage_key)
                size_bytes = path.stat().st_size if exists else 0
                mime_type = mimetypes.guess_type(storage_key)[0] or ""
                original_name = storage_key
            elif url.startswith("http://") or url.startswith("https://"):
                data, content_type, final_url = download_image(url)
                ext = extension_for(final_url, content_type)
                owner_hash = sha1(owner_id)[:8]
                url_hash = sha1(url)[:12]
                safe_type = owner_type
                storage_key = (
                    f"legacy-{url_hash}-{safe_type}-{owner_hash}-{sort_order}{ext}"
                )
                path = UPLOAD_DIR / storage_key
                path.write_bytes(data)
                size_bytes = len(data)
                mime_type = content_type or mimetypes.guess_type(final_url)[0] or ""
                base = Path(final_url.split("?", 1)[0]).name or "image"
                original_name = base if Path(base).suffix else base + ext
            else:
                raise ValueError(f"unsupported image url: {url!r}")

            row = {
                "id": attachment_id(owner_type, owner_id, url),
                "trip_id": trip_id,
                "owner_type": owner_type,
                "owner_id": owner_id,
                "kind": "image",
                "storage_key": storage_key,
                "original_name": original_name,
                "mime_type": mime_type,
                "size_bytes": size_bytes,
                "width": None,
                "height": None,
                "page_count": None,
                "caption": "",
                "sort_order": sort_order,
                "uploaded_by_member_id": uploaded_by,
            }
            attachment_rows.append(row)
            return row["id"]

        def file_attachment(
            owner_type: str,
            owner_id: str,
            trip_id: str,
            storage_key: str,
            original_name: str,
            data: bytes,
            mime_type: str,
            caption: str,
            sort_order: int,
            uploaded_by: str,
        ) -> str:
            path = UPLOAD_DIR / storage_key
            path.write_bytes(data)
            row = {
                "id": attachment_id(owner_type, owner_id, storage_key),
                "trip_id": trip_id,
                "owner_type": owner_type,
                "owner_id": owner_id,
                "kind": "file",
                "storage_key": storage_key,
                "original_name": original_name,
                "mime_type": mime_type,
                "size_bytes": len(data),
                "width": None,
                "height": None,
                "page_count": None,
                "caption": caption,
                "sort_order": sort_order,
                "uploaded_by_member_id": uploaded_by,
            }
            attachment_rows.append(row)
            return row["id"]

        for n in src_nodes:
            urls = json.loads(n["image_urls"] or "[]")
            if not isinstance(urls, list):
                urls = []
            ids = []
            for index, url in enumerate(urls):
                ids.append(
                    image_attachment(
                        "node",
                        n["id"],
                        n["trip_slug"],
                        url,
                        index,
                        owner_by_trip[n["trip_slug"]]["id"],
                    )
                )
            node_image_ids[n["id"]] = ids

        for l in src_lodgings:
            urls = json.loads(l["image_urls"] or "[]")
            if not isinstance(urls, list):
                urls = []
            ids = []
            for index, url in enumerate(urls):
                ids.append(
                    image_attachment(
                        "lodging",
                        l["id"],
                        l["trip_slug"],
                        url,
                        index,
                        owner_by_trip[l["trip_slug"]]["id"],
                    )
                )
            lodging_image_ids[l["id"]] = ids

        for t in src_trips:
            car_url = text(t["car_image_url"]).strip()
            if car_url:
                trip_car_ids[t["slug"]] = image_attachment(
                    "trip",
                    t["slug"],
                    t["slug"],
                    car_url,
                    0,
                    owner_by_trip[t["slug"]]["id"],
                )

        for t in src_trips:
            accommodations = text(t["accommodations"])
            if accommodations:
                storage_key = f"legacy-accommodations-{t['slug']}.json"
                file_attachment(
                    "trip",
                    t["slug"],
                    t["slug"],
                    storage_key,
                    "accommodations.json",
                    accommodations.encode("utf-8"),
                    "application/json",
                    "v2 accommodations 原样保留（旧版住宿计划）",
                    1000,
                    owner_by_trip[t["slug"]]["id"],
                )

        insert_rows(target, "attachments", attachment_rows)

        # ------------------------------------------------------------------
        # 10. covers
        # ------------------------------------------------------------------
        for n in src_nodes:
            ids = node_image_ids.get(n["id"], [])
            if ids:
                target.execute(
                    "UPDATE nodes SET cover_attachment_id = %s WHERE id = %s",
                    (ids[0], n["id"]),
                )
        for l in src_lodgings:
            ids = lodging_image_ids.get(l["id"], [])
            if ids:
                target.execute(
                    "UPDATE lodgings SET cover_attachment_id = %s WHERE id = %s",
                    (ids[0], l["id"]),
                )

        def node_cover_id(node: dict) -> str | None:
            urls = json.loads(node["image_urls"] or "[]")
            if not urls:
                return None
            return node_image_ids.get(node["id"], [None])[0]

        for t in src_trips:
            trip_id = t["slug"]
            trip_nodes = [n for n in src_nodes if n["trip_slug"] == trip_id]

            def sort_key(n: dict):
                return (
                    1 if n["status"] == "unscheduled" else 0,
                    n["day"],
                    n["time"],
                    n["title"],
                )

            trip_nodes_sorted = sorted(trip_nodes, key=sort_key)
            scheduled = [
                n
                for n in trip_nodes_sorted
                if n["status"] != "unscheduled" and int(n["day"] or 0) > 0
            ]
            map_nodes = (
                [n for n in scheduled if n["type"] != "transport"]
                or [n for n in trip_nodes_sorted if n["type"] != "transport"]
                or trip_nodes_sorted
            )
            cover_node = next((n for n in map_nodes if node_cover_id(n)), None)
            cover_id = node_cover_id(cover_node) if cover_node else None
            if cover_id is None:
                cover_id = trip_car_ids.get(trip_id)
            if cover_id:
                target.execute(
                    "UPDATE trips SET cover_attachment_id = %s WHERE id = %s",
                    (cover_id, trip_id),
                )

        # ------------------------------------------------------------------
        # 11. expenses from stays.price
        # ------------------------------------------------------------------
        expense_rows = []
        for s in src_stays:
            price = text(s["price"]).strip()
            amount = parse_price(price)
            if amount is None:
                continue
            lodging = lodgings_by_id[s["lodging_id"]]
            owner = owner_by_trip[s["trip_slug"]]
            notes = ""
            if not re.fullmatch(r"\d+(?:\.\d+)?", price.replace(",", "")):
                notes = f"原 stays.price 记录：{price}"
            expense_rows.append(
                {
                    "id": "expense-" + sha1(f"stay-price:{s['id']}")[:12],
                    "trip_id": s["trip_slug"],
                    "category": "accommodation",
                    "title": f"住宿 · {text(lodging['name'])}",
                    "amount": amount,
                    "currency": "CNY",
                    "exchange_rate": Decimal("1"),
                    "base_currency": "CNY",
                    "spent_date": parse_date(s["check_in_date"]),
                    "paid_by_member_id": owner["id"],
                    "status": "planned",
                    "notes": notes,
                    "stay_id": s["id"],
                    "node_id": None,
                    "attachment_id": None,
                    "created_by_member_id": owner["id"],
                }
            )
        insert_rows(target, "expenses", expense_rows)

        # ------------------------------------------------------------------
        # 12. route_segments + fallback for edges without cache
        # ------------------------------------------------------------------
        route_rows = []
        for r in src_routes:
            try:
                geometry = json.loads(r["geometry_json"] or "[]")
            except json.JSONDecodeError:
                geometry = []
            if not isinstance(geometry, list):
                geometry = []
            # v2 stores [lat, lng]; v3 uses GeoJSON-like [lng, lat].
            converted = []
            for point in geometry:
                if (
                    isinstance(point, (list, tuple))
                    and len(point) >= 2
                    and isinstance(point[0], (int, float))
                    and isinstance(point[1], (int, float))
                ):
                    converted.append([point[1], point[0]])
            route_rows.append(
                {
                    "id": r["id"],
                    "trip_id": r["trip_slug"],
                    "link_type": r["link_type"],
                    "link_id": r["link_id"],
                    "provider": r["provider"],
                    "travel_mode": r["travel_mode"],
                    "origin_lat": r["origin_lat"],
                    "origin_lng": r["origin_lng"],
                    "destination_lat": r["destination_lat"],
                    "destination_lng": r["destination_lng"],
                    "request_fingerprint": text(r["request_fingerprint"]),
                    "geometry": Jsonb(converted),
                    "coord_system": r["coord_system"],
                    "distance_meters": r["distance_meters"],
                    "duration_seconds": r["duration_seconds"],
                    "distance_text": text(r["distance_text"]),
                    "duration_text": text(r["duration_text"]),
                    "status": r["status"],
                    "expires_at": parse_epoch(r["expires_at"]),
                    "error_message": text(r["error_message"]),
                    "requested_at": parse_epoch(r["requested_at"]),
                }
            )

        cached_edge_ids = {
            (r["trip_slug"], r["link_id"])
            for r in src_routes
            if r["link_type"] == "edge"
        }

        def anchor_coords(node: dict, anchor: str) -> tuple[float | None, float | None]:
            if anchor == "departure":
                lat, lng = node.get("departure_lat"), node.get("departure_lng")
            elif anchor == "arrival":
                lat, lng = node.get("arrival_lat"), node.get("arrival_lng")
            else:
                lat, lng = node.get("lat"), node.get("lng")
            if lat is None or lng is None:
                lat, lng = node.get("lat"), node.get("lng")
            return lat, lng

        fallback_count = 0
        for e in src_edges:
            if (e["trip_slug"], e["id"]) in cached_edge_ids:
                continue
            # Preserve edge.duration / edge.distance as a stale route segment.
            source_node = nodes_by_id[e["source"]]
            target_node = nodes_by_id[e["target"]]
            origin_lat, origin_lng = anchor_coords(source_node, text(e["source_anchor"]) or "place")
            dest_lat, dest_lng = anchor_coords(target_node, text(e["target_anchor"]) or "place")
            if None in (origin_lat, origin_lng, dest_lat, dest_lng):
                raise SystemExit(
                    f"edge {e['id']} has no endpoint coordinates and no route cache"
                )
            trip = trips_by_slug[e["trip_slug"]]
            transport_type = text(e["transport_type"]) or "car"
            travel_mode = "drive" if transport_type in ("car", "taxi") else transport_type
            route_rows.append(
                {
                    "id": "route-" + sha1(f"legacy-edge:{e['id']}")[:12],
                    "trip_id": e["trip_slug"],
                    "link_type": "edge",
                    "link_id": e["id"],
                    "provider": "manual",
                    "travel_mode": travel_mode,
                    "origin_lat": origin_lat,
                    "origin_lng": origin_lng,
                    "destination_lat": dest_lat,
                    "destination_lng": dest_lng,
                    "request_fingerprint": f"legacy-edge:{e['id']}",
                    "geometry": Jsonb(
                        [[origin_lng, origin_lat], [dest_lng, dest_lat]]
                    ),
                    "coord_system": text(trip["coord_system"]) or "wgs84",
                    "distance_meters": parse_distance_meters(e["distance"]),
                    "duration_seconds": parse_duration_seconds(e["duration"]),
                    "distance_text": text(e["distance"]),
                    "duration_text": text(e["duration"]),
                    "status": "stale",
                    "expires_at": None,
                    "error_message": "",
                    "requested_at": None,
                }
            )
            fallback_count += 1

        insert_rows(target, "route_segments", route_rows)

        # ------------------------------------------------------------------
        # 13. geocode_cache
        # ------------------------------------------------------------------
        geocode_rows = []
        for g in src_geocodes:
            try:
                payload = json.loads(g["payload"])
            except (json.JSONDecodeError, TypeError):
                payload = {"raw": g["payload"]}
            geocode_rows.append(
                {
                    "cache_key": g["cache_key"],
                    "payload": Jsonb(payload),
                    "expires_at": parse_epoch(g["expires_at"])
                    or dt.datetime.now(tz=dt.timezone.utc),
                }
            )
        insert_rows(target, "geocode_cache", geocode_rows)

        # ------------------------------------------------------------------
        # 14. schema_migrations
        # ------------------------------------------------------------------
        migration_rows = []
        seen_versions = set()
        for m in src_migrations:
            migration_rows.append(
                {"version": m["version"], "applied_at": m["applied_at"]}
            )
            seen_versions.add(m["version"])
        if 3 not in seen_versions:
            migration_rows.append(
                {"version": 3, "applied_at": dt.datetime.now(tz=dt.timezone.utc)}
            )
        insert_rows(target, "schema_migrations", migration_rows)

        target.commit()

        # ------------------------------------------------------------------
        # 15. Verification
        # ------------------------------------------------------------------
        def count(table: str) -> int:
            return target.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]

        expected = {
            "users": 1,
            "trips": len(src_trips),
            "trip_members": len(member_rows),
            "lodgings": len(src_lodgings),
            "stays": len(src_stays),
            "nodes": len(src_nodes),
            "edges": len(src_edges),
            "checklist_items": len(src_check_items),
            "checklist_assignments": len(src_check_assignments),
            "attachments": len(attachment_rows),
            "expenses": len(expense_rows),
            "route_segments": len(route_rows),
            "geocode_cache": len(src_geocodes),
            "schema_migrations": len(migration_rows),
        }
        log("row counts:")
        for table, want in expected.items():
            got = count(table)
            log(f"  {table}: {got} (expected {want})")
            if got != want:
                raise SystemExit(f"count mismatch: {table} {got} != {want}")

        # Trips fields
        for t in src_trips:
            row = target.execute(
                "SELECT * FROM trips WHERE id = %s", (t["slug"],)
            ).fetchone()
            if row["title"] != t["title"] or row["slug"] != t["slug"]:
                raise SystemExit(f"trip mismatch: {t['slug']}")
            if parse_date(t["start_date"]) != row["start_date"] or parse_date(t["end_date"]) != row["end_date"]:
                raise SystemExit(f"trip date mismatch: {t['slug']}")
            if row["origin"] != text(t["origin"]) or row["car"] != text(t["car"]):
                raise SystemExit(f"trip content mismatch: {t['slug']}")

        # Nodes fields
        for n in src_nodes:
            row = target.execute("SELECT * FROM nodes WHERE id = %s", (n["id"],)).fetchone()
            if row is None or row["title"] != n["title"]:
                raise SystemExit(f"node missing/mismatch: {n['id']}")
            want_type = "transport" if n["type"] == "transport" else "activity"
            if row["type"] != want_type:
                raise SystemExit(f"node type mismatch: {n['id']}")
            if row["start_date"] != parse_date(n["date"]) or row["start_time"] != parse_time(n["time"]):
                raise SystemExit(f"node time mismatch: {n['id']}")
            if row["duration_seconds"] is not None and n["duration"] and row["duration_seconds"] != parse_duration_seconds(n["duration"]):
                raise SystemExit(f"node duration mismatch: {n['id']}")

        # Edges fields
        for e in src_edges:
            row = target.execute("SELECT * FROM edges WHERE id = %s", (e["id"],)).fetchone()
            if row is None or row["source_node_id"] != e["source"] or row["target_node_id"] != e["target"]:
                raise SystemExit(f"edge mismatch: {e['id']}")

        # Checklist and assignments
        for item in src_check_items:
            row = target.execute("SELECT * FROM checklist_items WHERE id = %s", (item["id"],)).fetchone()
            if row is None or row["title"] != item["title"] or row["category"] != item["category"]:
                raise SystemExit(f"checklist mismatch: {item['id']}")
        for a in src_check_assignments:
            row = target.execute(
                "SELECT 1 FROM checklist_assignments WHERE item_id = %s AND member_id = %s",
                (a["item_id"], a["member_id"]),
            ).fetchone()
            if row is None:
                raise SystemExit(f"assignment missing: {a['item_id']} {a['member_id']}")

        # Attachments: every original image reference has an attachment.
        for n in src_nodes:
            urls = json.loads(n["image_urls"] or "[]")
            node_count = target.execute(
                "SELECT count(*) AS n FROM attachments WHERE owner_type='node' AND owner_id=%s AND kind='image'",
                (n["id"],),
            ).fetchone()["n"]
            if node_count != len(urls):
                raise SystemExit(f"node attachment mismatch: {n['id']} {node_count} != {len(urls)}")
        for l in src_lodgings:
            urls = json.loads(l["image_urls"] or "[]")
            lodging_count = target.execute(
                "SELECT count(*) AS n FROM attachments WHERE owner_type='lodging' AND owner_id=%s AND kind='image'",
                (l["id"],),
            ).fetchone()["n"]
            if lodging_count != len(urls):
                raise SystemExit(f"lodging attachment mismatch: {l['id']} {lodging_count} != {len(urls)}")

        # Every attachment file exists (except the pre-existing missing image).
        missing_in_target = []
        for row in target.execute(
            "SELECT storage_key FROM attachments ORDER BY id"
        ).fetchall():
            if not (UPLOAD_DIR / row["storage_key"]).exists():
                missing_in_target.append(row["storage_key"])
        if missing_in_target:
            log("attachments with missing files: " + ", ".join(missing_in_target))

        # Route geometry: every source route has matching point count after swap.
        for r in src_routes:
            row = target.execute(
                "SELECT geometry FROM route_segments WHERE id = %s", (r["id"],)
            ).fetchone()
            source_geometry = json.loads(r["geometry_json"] or "[]")
            if row is None or len(row["geometry"]) != len(source_geometry):
                raise SystemExit(f"route geometry mismatch: {r['id']}")

        # Geocode semantic equality
        for g in src_geocodes:
            row = target.execute(
                "SELECT payload FROM geocode_cache WHERE cache_key = %s",
                (g["cache_key"],),
            ).fetchone()
            if row is None or row["payload"] != json.loads(g["payload"]):
                raise SystemExit(f"geocode mismatch: {g['cache_key']}")

        log(f"fallback route segments for edges without cache: {fallback_count}")
        log(f"missing v2 image files: {len(missing_files)}")
        for name in missing_files:
            log(f"  missing: {name}")
        log("verification passed")

        # A small human-readable summary useful in logs.
        summary = target.execute(
            """
            SELECT
                (SELECT count(*) FROM trips) AS trips,
                (SELECT count(*) FROM nodes) AS nodes,
                (SELECT count(*) FROM edges) AS edges,
                (SELECT count(*) FROM lodgings) AS lodgings,
                (SELECT count(*) FROM stays) AS stays,
                (SELECT count(*) FROM checklist_items) AS checklist_items,
                (SELECT count(*) FROM checklist_assignments) AS checklist_assignments,
                (SELECT count(*) FROM attachments) AS attachments,
                (SELECT count(*) FROM route_segments) AS route_segments,
                (SELECT count(*) FROM geocode_cache) AS geocode_cache
            """
        ).fetchone()
        log("summary: " + json.dumps(summary, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"MIGRATION FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
