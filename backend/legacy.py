"""Optional demonstration data. Never used to upgrade an existing database."""

import datetime
import re
import uuid
from pathlib import Path
from urllib.parse import urlparse

from backend.access import parse_date_value, trip_row
from backend.checklist import CHECKLIST_MEMBER_COLORS
from backend.seed_data import EDGES, NODES, TRIP
from backend.settings import (
    ALLOWED_IMAGE_EXTENSIONS,
    DEFAULT_OWNER_ID,
    DEFAULT_OWNER_NAME,
)

EDGE_TRANSPORT_TYPES = {
    "walk",
    "car",
    "taxi",
    "transit",
    "bus",
    "subway",
    "train",
    "high_speed_rail",
    "ferry",
    "other",
}
ACTIVITY_SUBTYPES = {
    "sightseeing",
    "meal",
    "shopping",
    "leisure",
    "tour",
    "ticketed_event",
    "layover",
    "errand",
    "buffer",
    "other",
}
LEGACY_ACTIVITY_SUBTYPES = {
    "sightseeing": "sightseeing",
    "restaurant": "meal",
    "shopping": "shopping",
    "leisure": "leisure",
    "transfer": "layover",
    "hotel": "other",
}


def normalize_activity_subtype(node_type, activity_subtype):
    subtype = str(activity_subtype or "").strip()
    if subtype in ACTIVITY_SUBTYPES:
        return subtype
    legacy = LEGACY_ACTIVITY_SUBTYPES.get(str(node_type or "").strip())
    return legacy or "sightseeing"


def trip_day_for_date(trip_start_date, value):
    try:
        start = datetime.date.fromisoformat(str(trip_start_date))
        current = datetime.date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return 0
    return max(1, (current - start).days + 1)


def parse_accommodation_range(dates_text, trip_start_date):
    year = int(str(trip_start_date or datetime.date.today().year)[:4])
    matches = re.findall(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", str(dates_text or ""))
    if len(matches) < 2:
        return None
    start_month, start_day = [int(value) for value in matches[0]]
    end_month, end_day = [int(value) for value in matches[1]]
    try:
        check_in = datetime.date(year, start_month, start_day).isoformat()
        check_out = datetime.date(year, end_month, end_day).isoformat()
    except ValueError:
        return None
    return {
        "check_in_date": check_in,
        "check_out_date": check_out,
        "check_in_day": trip_day_for_date(trip_start_date, check_in),
        "check_out_day": trip_day_for_date(trip_start_date, check_out),
    }


def parse_time_value(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime.time):
        return value
    if isinstance(value, datetime.datetime):
        return value.time().replace(microsecond=0)
    text = str(value).strip()
    if not text:
        return None
    if ":" in text:
        hour, minute = text.split(":", 1)
        try:
            return datetime.time(int(hour), int(minute[:2]))
        except (TypeError, ValueError):
            return None
    return datetime.time.fromisoformat(text)


def seed_storage_url(url, owner_type, owner_id):
    return f"{str(url).strip()}#{owner_type}-{owner_id}"


def ensure_attachment(db, trip_id, owner_type, owner_id, url, sort_order=0):
    url = str(url or "").strip()
    if not url:
        return None
    existing = db.execute(
        """SELECT id FROM attachments
        WHERE owner_type = ? AND owner_id = ? AND storage_key = ? AND deleted_at IS NULL""",
        (owner_type, owner_id, url),
    ).fetchone()
    if existing:
        return existing["id"]
    attachment_id = f"att-{uuid.uuid4().hex[:12]}"
    filename = Path(urlparse(url).path).name or f"{owner_type}-{owner_id}"
    kind = "image"
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        kind = "pdf"
    elif extension and extension not in ALLOWED_IMAGE_EXTENSIONS:
        kind = "file"
    db.execute(
        """INSERT INTO attachments
        (id, trip_id, owner_type, owner_id, kind, original_name, storage_key, mime_type, size_bytes, sort_order)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'application/octet-stream', 0, ?)""",
        (attachment_id, trip_id, owner_type, owner_id, kind, filename, url, int(sort_order)),
    )
    return attachment_id


def sync_owner_attachments(db, trip_id, owner_type, owner_id, urls):
    urls = [str(url).strip() for url in (urls or []) if str(url).strip()]
    wanted = set(urls)
    existing = db.execute(
        """SELECT id, storage_key FROM attachments
        WHERE owner_type = ? AND owner_id = ? AND kind = 'image' AND deleted_at IS NULL""",
        (owner_type, owner_id),
    ).fetchall()
    for row in existing:
        if row["storage_key"] not in wanted:
            db.execute(
                "UPDATE attachments SET deleted_at = now(), updated_at = now() WHERE id = ?",
                (row["id"],),
            )
    for index, url in enumerate(urls):
        row = db.execute(
            """SELECT id FROM attachments
            WHERE owner_type = ? AND owner_id = ? AND kind = 'image'
              AND storage_key = ? AND deleted_at IS NULL""",
            (owner_type, owner_id, url),
        ).fetchone()
        if row:
            db.execute(
                "UPDATE attachments SET sort_order = ?, updated_at = now() WHERE id = ?",
                (index, row["id"]),
            )
        else:
            ensure_attachment(db, trip_id, owner_type, owner_id, url, index)


def best_lodging_node(db, trip_id, stay):
    text = " ".join(str(stay.get(key, "")) for key in ("name", "address", "details")).lower()
    rows = db.execute(
        """SELECT id, title, description, city, address, lat, lng, timezone
        FROM nodes WHERE trip_id = ? AND deleted_at IS NULL AND type = 'activity'""",
        (trip_id,),
    ).fetchall()
    if not rows:
        return None
    scored = []
    for row in rows:
        row_text = " ".join(
            str(row.get(key) or "") for key in ("title", "description", "city", "address")
        ).lower()
        score = 0
        for token in re.findall(r"[\w一-鿿]+", text):
            if len(token) >= 2 and token in row_text:
                score += len(token)
        scored.append((score, row))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1] if scored and scored[0][0] > 0 else rows[0]


def reset_trip(db):
    slug = TRIP["slug"]
    existing = trip_row(db, slug)
    if existing:
        db.execute("DELETE FROM trips WHERE id = ?", (existing["id"],))
    trip_id = slug
    title = TRIP["title"]
    text = f"{slug} {title}".lower()
    if "iceland" in text or "冰岛" in text:
        timezone = "Atlantic/Reykjavik"
    elif TRIP.get("trip_region") == "domestic":
        timezone = "Asia/Shanghai"
    else:
        timezone = "UTC"
    db.execute(
        """INSERT INTO trips
        (id, slug, owner_id, title, subtitle, summary, origin, car, travelers, start_date, end_date,
        timezone, trip_region, map_provider, coord_system, status, visibility)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planning', 'private')""",
        (
            trip_id,
            slug,
            DEFAULT_OWNER_ID,
            title,
            TRIP["subtitle"],
            TRIP["summary"],
            TRIP["origin"],
            TRIP["car"],
            max(1, int(TRIP["travelers"])),
            parse_date_value(TRIP["start_date"]),
            parse_date_value(TRIP["end_date"]),
            timezone,
            TRIP.get("trip_region", "overseas"),
            TRIP.get("map_provider", "google"),
            TRIP.get("coord_system", "wgs84"),
        ),
    )
    db.execute(
        """INSERT INTO trip_members (id, trip_id, user_id, name, role, state, sort_order)
        VALUES (?, ?, ?, ?, 'owner', 'active', 0)""",
        (f"tm-{trip_id}-owner", trip_id, DEFAULT_OWNER_ID, DEFAULT_OWNER_NAME),
    )
    for index in range(1, max(1, int(TRIP["travelers"]))):
        db.execute(
            """INSERT INTO trip_members (id, trip_id, name, role, state, sort_order, avatar_color)
            VALUES (?, ?, ?, 'editor', 'active', ?, ?)""",
            (
                f"tm-{trip_id}-{index + 1}",
                trip_id,
                f"成员{index + 1}",
                index,
                CHECKLIST_MEMBER_COLORS[index % len(CHECKLIST_MEMBER_COLORS)],
            ),
        )

    node_rows = []
    for item in NODES:
        raw_type = str(item.get("type") or "activity").strip()
        v3_type = "transport" if raw_type == "transport" else "activity"
        if v3_type == "transport":
            activity_subtype = None
        elif raw_type == "hotel":
            activity_subtype = "other"
        else:
            activity_subtype = normalize_activity_subtype(raw_type, item.get("activity_subtype"))
        status = str(item.get("status") or "planned").strip()
        if status not in {"planned", "ongoing", "completed", "unscheduled", "cancelled"}:
            status = "planned"
        unscheduled = status == "unscheduled"
        start_date = None if unscheduled else parse_date_value(item.get("date"))
        start_time = None if unscheduled else parse_time_value(item.get("time"))
        end_date = (
            None
            if unscheduled
            else parse_date_value(item.get("end_date") or item.get("arrival_date") or item.get("date"))
        )
        end_time = (
            None
            if unscheduled
            else parse_time_value(item.get("end_time") or item.get("arrival_time") or item.get("time"))
        )
        node_rows.append(
            {
                "id": item["id"],
                "trip_id": trip_id,
                "title": item["title"],
                "description": item.get("description", ""),
                "type": v3_type,
                "activity_subtype": activity_subtype,
                "start_date": start_date,
                "start_time": start_time,
                "end_date": end_date,
                "end_time": end_time,
                "timezone": item.get("timezone") or timezone,
                "city": item.get("city", ""),
                "address": item.get("address", ""),
                "lat": float(item["lat"]),
                "lng": float(item["lng"]),
                "place_provider": item.get("place_provider") or "manual",
                "provider_place_id": item.get("provider_place_id") or "",
                "coord_system": item.get("coord_system") or "wgs84",
                "status": status,
                "transport_mode": item.get("transport_mode"),
                "service_number": item.get("service_number") or "",
                "departure_place": item.get("departure_place") or "",
                "departure_lat": item.get("departure_lat"),
                "departure_lng": item.get("departure_lng"),
                "departure_provider": item.get("departure_place_provider") or "manual",
                "departure_provider_place_id": item.get("departure_provider_place_id") or "",
                "departure_timezone": item.get("departure_timezone") or "",
                "arrival_date": None if unscheduled else parse_date_value(item.get("arrival_date")),
                "arrival_time": None if unscheduled else parse_time_value(item.get("arrival_time")),
                "arrival_place": item.get("arrival_place") or "",
                "arrival_lat": item.get("arrival_lat"),
                "arrival_lng": item.get("arrival_lng"),
                "arrival_provider": item.get("arrival_place_provider") or "manual",
                "arrival_provider_place_id": item.get("arrival_provider_place_id") or "",
                "arrival_timezone": item.get("arrival_timezone") or "",
                "duration_seconds": item.get("duration_seconds"),
            }
        )
    db.executemany(
        """INSERT INTO nodes (
            id, trip_id, title, description, type, activity_subtype,
            start_date, start_time, end_date, end_time, timezone,
            city, address, lat, lng,
            place_provider, provider_place_id, coord_system, status,
            transport_mode, service_number,
            departure_place, departure_lat, departure_lng,
            departure_provider, departure_provider_place_id, departure_timezone,
            arrival_date, arrival_time, arrival_place, arrival_lat, arrival_lng,
            arrival_provider, arrival_provider_place_id, arrival_timezone,
            duration_seconds
        ) VALUES (
            :id, :trip_id, :title, :description, :type, :activity_subtype,
            :start_date, :start_time, :end_date, :end_time, :timezone,
            :city, :address, :lat, :lng,
            :place_provider, :provider_place_id, :coord_system, :status,
            :transport_mode, :service_number,
            :departure_place, :departure_lat, :departure_lng,
            :departure_provider, :departure_provider_place_id, :departure_timezone,
            :arrival_date, :arrival_time, :arrival_place, :arrival_lat, :arrival_lng,
            :arrival_provider, :arrival_provider_place_id, :arrival_timezone,
            :duration_seconds
        )""",
        node_rows,
    )
    node_ids = {item["id"] for item in NODES}
    edge_rows = []
    for index, item in enumerate(EDGES):
        if item["source"] not in node_ids or item["target"] not in node_ids:
            continue
        transport_type = str(item.get("transport_type") or "car").strip()
        if transport_type not in EDGE_TRANSPORT_TYPES:
            transport_type = "car"
        edge_rows.append(
            {
                "id": item["id"],
                "trip_id": trip_id,
                "source_node_id": item["source"],
                "target_node_id": item["target"],
                "transport_type": transport_type,
                "sort_order": index,
            }
        )
    if edge_rows:
        db.executemany(
            """INSERT INTO edges
            (id, trip_id, source_node_id, target_node_id, transport_type, sort_order)
            VALUES (:id, :trip_id, :source_node_id, :target_node_id, :transport_type, :sort_order)""",
            edge_rows,
        )

    node_cover = None
    for item in NODES:
        image_url = str(item.get("image_url") or "").strip()
        if not image_url:
            continue
        attachment_id = ensure_attachment(
            db,
            trip_id,
            "node",
            item["id"],
            seed_storage_url(image_url, "node", item["id"]),
            0,
        )
        if attachment_id:
            db.execute(
                "UPDATE nodes SET cover_attachment_id = ? WHERE id = ?", (attachment_id, item["id"])
            )
            if node_cover is None and item.get("status") != "unscheduled":
                node_cover = attachment_id
    car_image = str(TRIP.get("car_image_url") or "").strip()
    car_attachment = None
    if car_image:
        car_attachment = ensure_attachment(
            db,
            trip_id,
            "trip",
            trip_id,
            seed_storage_url(car_image, "trip", trip_id),
            0,
        )
    if node_cover or car_attachment:
        db.execute(
            "UPDATE trips SET cover_attachment_id = ? WHERE id = ?",
            (node_cover or car_attachment, trip_id),
        )

    for accommodation in TRIP.get("accommodations") or []:
        if not isinstance(accommodation, dict) or not accommodation.get("name"):
            continue
        matched = best_lodging_node(db, trip_id, accommodation)
        lodging_id = f"lodging-{uuid.uuid4().hex[:12]}"
        image_urls = (
            [str(accommodation.get("image_url")).strip()] if accommodation.get("image_url") else []
        )
        db.execute(
            """INSERT INTO lodgings
            (id, trip_id, name, address, city, lat, lng, timezone, notes,
            place_provider, provider_place_id, coord_system)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                lodging_id,
                trip_id,
                str(accommodation.get("name", "")).strip(),
                str(accommodation.get("address", "")).strip(),
                str(matched["city"] if matched else "").strip(),
                float(matched["lat"] if matched else 0),
                float(matched["lng"] if matched else 0),
                str(matched["timezone"] if matched else "").strip() or timezone,
                str(accommodation.get("details", "")).strip(),
                "manual",
                "",
                "wgs84",
            ),
        )
        sync_owner_attachments(
            db,
            trip_id,
            "lodging",
            lodging_id,
            [seed_storage_url(url, "lodging", lodging_id) for url in image_urls],
        )
        date_range = parse_accommodation_range(accommodation.get("dates", ""), TRIP["start_date"])
        if not date_range:
            continue
        db.execute(
            """INSERT INTO stays
            (id, trip_id, lodging_id, check_in_date, check_in_time, check_out_date, check_out_time,
            timezone, guests, room_type, booking_site, reservation_no, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?)""",
            (
                f"stay-{uuid.uuid4().hex[:12]}",
                trip_id,
                lodging_id,
                parse_date_value(date_range["check_in_date"]),
                parse_time_value("18:00"),
                parse_date_value(date_range["check_out_date"]),
                parse_time_value("11:00"),
                timezone,
                None,
                "",
                "",
                "",
                str(accommodation.get("details", "")).strip(),
            ),
        )
