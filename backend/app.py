import datetime
import json
import math
import mimetypes
import os
import re
import threading
import time
import uuid
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlencode, urlparse
from urllib.request import Request, urlopen

from psycopg.types.json import Jsonb
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory, session
from flask_compress import Compress
from PIL import Image, ImageOps
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from backend.database import connection, migrate_database
from backend.seed_data import EDGES, NODES, TRIP


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent


load_dotenv(PROJECT_DIR / ".env", override=False)


def project_path(value, default):
    path = Path(value) if value else Path(default)
    return path if path.is_absolute() else PROJECT_DIR / path


DIST_DIR = PROJECT_DIR / "dist"
UPLOAD_DIR = project_path(os.environ.get("UPLOAD_DIR"), BASE_DIR / "uploads")
AMAP_WEB_SERVICE_KEY = os.environ.get("AMAP_WEB_SERVICE_KEY", "")
TENCENT_MAP_SERVICE_KEY = (
    os.environ.get("TENCENT_MAP_SERVICE_KEY")
    or os.environ.get("TENCENT_MAP_KEY", "")
)
TENCENT_MAP_JS_KEY = os.environ.get("TENCENT_MAP_JS_KEY", "")
GOOGLE_MAPS_BROWSER_KEY = os.environ.get("GOOGLE_MAPS_BROWSER_KEY", "")
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY") or os.environ.get("GOOGLE_PLACES_API_KEY", "")
OVERSEAS_GEOCODE_PROVIDER = os.environ.get("OVERSEAS_GEOCODE_PROVIDER", "nominatim").lower()
DEFAULT_DOMESTIC_MAP_PROVIDER = (
    os.environ.get("DEFAULT_DOMESTIC_MAP_PROVIDER", "tencent").strip().lower()
)
if DEFAULT_DOMESTIC_MAP_PROVIDER not in {"amap", "tencent"}:
    DEFAULT_DOMESTIC_MAP_PROVIDER = "tencent"
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
ALLOWED_ATTACHMENT_EXTENSIONS = ALLOWED_IMAGE_EXTENSIONS | {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".csv", ".zip",
}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
GEOCODE_CACHE_TTL = 24 * 60 * 60
REVERSE_CACHE_TTL = 7 * 24 * 60 * 60
ROUTE_CACHE_TTL = 29 * 24 * 60 * 60
MAX_LODGING_CONNECTION_METERS = 800_000
GEOCODE_CACHE = {}
EDGE_TRANSPORT_TYPES = {"walk", "car", "taxi", "transit", "bus", "subway", "train", "high_speed_rail", "ferry", "other"}
EDGE_ROUTE_PREFERENCES = {"recommended", "fastest", "shortest", "avoid_tolls", "avoid_highways"}
EDGE_DISPLAY_STATUSES = {"visible", "hidden"}
EDGE_ANCHORS = {"place", "departure", "arrival"}
EDGE_LINK_KINDS = {"connection", "transport_leg"}
ACTIVITY_SUBTYPES = {"sightseeing", "meal", "shopping", "leisure", "tour", "ticketed_event", "layover", "errand", "buffer", "other"}
LEGACY_ACTIVITY_SUBTYPES = {
    "sightseeing": "sightseeing",
    "restaurant": "meal",
    "shopping": "shopping",
    "leisure": "leisure",
    "transfer": "layover",
    "hotel": "other",
}
AIRPORT_COORDINATES = {
    "北京首都机场": (40.0801, 116.5847),
    "首都机场": (40.0801, 116.5847),
    "阿什哈巴德机场": (37.9868, 58.3610),
    "伊斯坦布尔机场": (41.2753, 28.7519),
    "凯斯楚普机场": (55.6180, 12.6561),
    "凯夫拉维克机场": (63.9850, -22.6056),
    "里加机场": (56.9236, 23.9711),
    "新乌兰巴托国际机场": (47.6469, 106.8198),
}

app = Flask(__name__, static_folder=str(DIST_DIR), static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = MAX_ATTACHMENT_BYTES
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or "voyageplanner-dev-secret-change-me"
app.config["SESSION_COOKIE_NAME"] = "voyageplanner_session"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = datetime.timedelta(days=int(os.environ.get("SESSION_DAYS", "30")))
app.config["COMPRESS_MIMETYPES"] = [
    "application/json",
    "application/javascript",
    "text/css",
    "text/html",
    "text/javascript",
    "text/plain",
    "image/svg+xml",
]
app.config["COMPRESS_MIN_SIZE"] = 500
Compress(app)


@app.after_request
def set_delivery_headers(response):
    path = request.path
    if path.startswith("/assets/") or path.startswith("/uploads/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path == "/" or path.endswith("/index.html"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.before_request
def guard_trip_write():
    """Every mutating route under a trip requires editor or owner membership."""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None
    slug = (request.view_args or {}).get("slug")
    if not slug:
        return None
    if request.endpoint == "copy_trip":
        # Copying only needs view access; the new trip is owned by the caller.
        return None
    if not actor_user_id():
        return jsonify({"error": "\u8bf7\u5148\u767b\u5f55"}), 401
    with connection() as db:
        trip = trip_row(db, slug)
        if trip and not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
    return None


@app.errorhandler(RequestEntityTooLarge)
def image_too_large(_error):
    return jsonify({"error": "附件不能超过 20 MB"}), 413


def point_in_mainland_china(lat, lng):
    return 72.004 <= lng <= 137.8347 and 0.8293 <= lat <= 55.8271


DEFAULT_OWNER_ID = "user-liyunkai"
DEFAULT_OWNER_NAME = "黎耘恺"


def ensure_default_owner(db):
    """The NAS deployment has a single trusted owner; keep that account active."""
    db.execute(
        "INSERT INTO users (id, nickname, status) VALUES (?, ?, 'active') "
        "ON CONFLICT (id) DO NOTHING",
        (DEFAULT_OWNER_ID, DEFAULT_OWNER_NAME),
    )
    db.execute(
        "UPDATE users SET status = 'active' WHERE id = ? AND status = 'pending'",
        (DEFAULT_OWNER_ID,),
    )


def bootstrap_admin_from_env(db):
    """Optionally give the NAS owner a username/password on first boot."""
    username = os.environ.get("BOOTSTRAP_USERNAME", "").strip()
    password = os.environ.get("BOOTSTRAP_PASSWORD", "")
    if not username or not password:
        return
    if len(password) < 8:
        raise RuntimeError("BOOTSTRAP_PASSWORD must be at least 8 characters")
    existing = db.execute(
        "SELECT id, username, password_hash FROM users WHERE id = ?",
        (DEFAULT_OWNER_ID,),
    ).fetchone()
    if existing and existing.get("username"):
        return
    clash = db.execute(
        "SELECT id FROM users WHERE lower(username) = lower(?) AND id <> ? AND deleted_at IS NULL",
        (username, DEFAULT_OWNER_ID),
    ).fetchone()
    if clash:
        raise RuntimeError(f"BOOTSTRAP_USERNAME is already used by {clash['id']}")
    db.execute(
        """UPDATE users SET username = ?, password_hash = ?, status = 'active',
        is_admin = true, updated_at = now() WHERE id = ?""",
        (username, generate_password_hash(password), DEFAULT_OWNER_ID),
    )


def init_database():
    migrate_database(retries=30, retry_delay=2)
    with connection() as db:
        ensure_default_owner(db)
        bootstrap_admin_from_env(db)
        count = db.execute(
            "SELECT COUNT(*) AS count FROM trips WHERE deleted_at IS NULL"
        ).fetchone()["count"]
        if count == 0:
            reset_trip(db)


def airport_coordinates(place):
    normalized = str(place or "").strip()
    for name, coordinates in AIRPORT_COORDINATES.items():
        if name in normalized:
            return coordinates
    return None


def migrate_journey_routes(db):
    db.execute(
        """UPDATE nodes SET type = 'transfer'
        WHERE type = 'leisure' AND (title LIKE '%转机%' OR title LIKE '%中转%')"""
    )
    flights = db.execute(
        """SELECT id, departure_place, arrival_place, departure_lat, departure_lng, arrival_lat, arrival_lng
        FROM nodes WHERE type = 'transport' AND transport_mode = 'flight'"""
    ).fetchall()
    for flight in flights:
        departure = airport_coordinates(flight["departure_place"])
        arrival = airport_coordinates(flight["arrival_place"])
        db.execute(
            """UPDATE nodes SET
            departure_lat = COALESCE(departure_lat, ?), departure_lng = COALESCE(departure_lng, ?),
            arrival_lat = COALESCE(arrival_lat, ?), arrival_lng = COALESCE(arrival_lng, ?)
            WHERE id = ?""",
            (
                departure[0] if departure else None,
                departure[1] if departure else None,
                arrival[0] if arrival else None,
                arrival[1] if arrival else None,
                flight["id"],
            ),
        )


def normalize_activity_subtype(node_type, activity_subtype):
    subtype = str(activity_subtype or "").strip()
    if subtype in ACTIVITY_SUBTYPES:
        return subtype
    legacy = LEGACY_ACTIVITY_SUBTYPES.get(str(node_type or "").strip())
    return legacy or "sightseeing"


def normalize_node_type(node_type):
    value = str(node_type or "").strip()
    if value == "transport":
        return "transport"
    return "activity"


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


def date_text(value):
    if value is None or value == "":
        return ""
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()[:10]
    return str(value)[:10]


def human_time(value):
    if value is None or value == "":
        return ""
    if isinstance(value, datetime.time):
        return value.strftime("%H:%M")
    if isinstance(value, datetime.datetime):
        return value.strftime("%H:%M")
    text = str(value)
    return text[:5] if len(text) >= 5 and text[2] == ":" else text


def parse_date_value(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, datetime.datetime):
        return value.date()
    return datetime.date.fromisoformat(str(value)[:10])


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


def trip_row(db, slug):
    return db.execute(
        "SELECT * FROM trips WHERE slug = ? AND deleted_at IS NULL",
        (slug,),
    ).fetchone()


def trip_id_for_slug(db, slug):
    row = trip_row(db, slug)
    return row["id"] if row else None


def is_hotel_like(title):
    text = str(title or "")
    return any(token in text for token in ("酒店", "旅馆", "民宿", "木屋", "住宿", "Hotel", "Hostel", "Apart", "Cabin", "Lodge"))


def seed_storage_url(url, owner_type, owner_id):
    return f"{str(url).strip()}#{owner_type}-{owner_id}"


def public_image_url(storage_key):
    key = str(storage_key or "").strip()
    if not key:
        return ""
    key = key.split("#", 1)[0]
    if key.startswith("http://") or key.startswith("https://") or key.startswith("/"):
        return key
    if key.startswith("data:"):
        return key
    return f"/uploads/{key}"


def image_urls_from_source(source):
    urls = []
    for key in ("image_url", "image_urls"):
        value = source.get(key)
        if isinstance(value, str):
            value = [value]
        if isinstance(value, list):
            for item in value:
                text = str(item or "").strip()
                if text:
                    urls.append(text)
    return list(dict.fromkeys(urls))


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


def image_urls_from_owner(db, owner_type, owner_id, cover_attachment_id=None):
    rows = db.execute(
        """SELECT id, storage_key FROM attachments
        WHERE owner_type = ? AND owner_id = ? AND kind = 'image' AND deleted_at IS NULL
        ORDER BY sort_order, created_at, id""",
        (owner_type, owner_id),
    ).fetchall()
    urls = [public_image_url(row["storage_key"]) for row in rows]
    if cover_attachment_id:
        cover = next(
            (
                public_image_url(row["storage_key"])
                for row in rows
                if row["id"] == cover_attachment_id
            ),
            None,
        )
        if cover and cover in urls:
            urls.remove(cover)
            urls.insert(0, cover)
    return urls


ATTACHMENT_OWNER_TABLES = {
    "node": "nodes",
    "lodging": "lodgings",
    "stay": "stays",
    "expense": "expenses",
}


def attachment_owner_exists(db, trip_id, owner_type, owner_id):
    if owner_type == "trip":
        return owner_id == trip_id
    table = ATTACHMENT_OWNER_TABLES.get(owner_type)
    if not table:
        return False
    return bool(
        db.execute(
            f"SELECT 1 FROM {table} WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (owner_id, trip_id),
        ).fetchone()
    )


def attachment_api(row):
    return {
        "id": row["id"],
        "owner_type": row["owner_type"],
        "owner_id": row["owner_id"],
        "kind": row["kind"],
        "url": public_image_url(row["storage_key"]),
        "original_name": row.get("original_name") or "",
        "mime_type": row.get("mime_type") or "",
        "size_bytes": int(row.get("size_bytes") or 0),
        "width": row.get("width"),
        "height": row.get("height"),
        "page_count": row.get("page_count"),
        "caption": row.get("caption") or "",
        "sort_order": int(row.get("sort_order") or 0),
    }


def delete_attachment_file(storage_key):
    key = str(storage_key or "").split("#", 1)[0]
    if not key.startswith("/uploads/"):
        return False
    if local_upload_filename(key):
        return delete_local_upload(key)
    upload_root = UPLOAD_DIR.resolve()
    target = (upload_root / key.removeprefix("/uploads/")).resolve()
    try:
        target.relative_to(upload_root)
    except ValueError:
        return False
    if not target.is_file():
        return False
    try:
        target.unlink()
        return True
    except OSError as error:
        app.logger.warning("Failed to delete attachment %s: %s", target.name, error)
        return False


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
        row_text = " ".join(str(row.get(key) or "") for key in ("title", "description", "city", "address")).lower()
        score = 0
        for token in re.findall(r"[\w\u4e00-\u9fff]+", text):
            if len(token) >= 2 and token in row_text:
                score += len(token)
        scored.append((score, row))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1] if scored and scored[0][0] > 0 else rows[0]


def cost_summary_from_expenses(db, trip_id, expenses):
    if not expenses:
        return None
    base_total = Decimal("0")
    amount_total = Decimal("0")
    for expense in expenses:
        base_total += Decimal(str(expense.get("base_amount") or "0"))
        amount_total += Decimal(str(expense.get("amount") or "0"))
    first = expenses[0]
    category = expense_category_by_ref(db, trip_id, first.get("category_id"))
    return {
        "amount": f"{amount_total:.2f}",
        "currency": first.get("currency") or "CNY",
        "exchange_rate": str(first.get("exchange_rate") or "1"),
        "base_amount": f"{base_total:.2f}",
        "base_currency": first.get("base_currency") or "CNY",
        "category_id": first.get("category_id") or "",
        "category_name": category["name"] if category else "",
        "spent_date": date_text(first.get("spent_date")),
        "notes": first.get("notes") or "",
    }


def item_cost_rows(db, trip_id, item_type, item_id):
    return db.execute(
        """SELECT * FROM expenses
        WHERE trip_id = ? AND item_type = ? AND item_id = ? AND deleted_at IS NULL
        ORDER BY created_at, id""",
        (trip_id, item_type, item_id),
    ).fetchall()


def node_row_to_api(db, row, trip, cost_by_node=None):
    title = row.get("title") or ""
    if row.get("type") == "transport":
        node_type = "transport"
        activity_subtype = ""
    elif is_hotel_like(title):
        node_type = "hotel"
        activity_subtype = row.get("activity_subtype") or "other"
    else:
        node_type = "activity"
        activity_subtype = row.get("activity_subtype") or "sightseeing"
    start_date = row.get("start_date")
    end_date = row.get("end_date")
    arrival_date = row.get("arrival_date")
    start_time = row.get("start_time")
    arrival_time = row.get("arrival_time")
    end_time = row.get("end_time") or arrival_time
    day = int(row.get("day") or 0) if row.get("day") is not None else 0
    end_day = day
    if end_date and start_date:
        end_day = day + max(0, (end_date - start_date).days) if day else 0
    if arrival_date and start_date:
        end_day = day + max(0, (arrival_date - start_date).days) if day else 0
    elif arrival_time and start_time and arrival_time < start_time:
        end_day = day + 1 if day else 0
    image_urls = image_urls_from_owner(db, "node", row["id"], row.get("cover_attachment_id"))
    cost_rows = cost_by_node.get(row["id"]) if cost_by_node else None
    if cost_rows is None:
        cost_rows = item_cost_rows(db, row["trip_id"], "node", row["id"])
    return {
        "id": row["id"],
        "title": title,
        "description": row.get("description") or "",
        "type": node_type,
        "activity_subtype": activity_subtype,
        "time": human_time(start_time),
        "day": day,
        "date": date_text(start_date),
        "end_time": human_time(end_time),
        "end_day": end_day,
        "end_date": date_text(end_date or arrival_date or start_date),
        "timezone": row.get("timezone") or trip.get("timezone") or "",
        "city": row.get("city") or "",
        "address": row.get("address") or "",
        "lat": float(row["lat"]) if row.get("lat") is not None else 0,
        "lng": float(row["lng"]) if row.get("lng") is not None else 0,
        "status": row.get("status") or "planned",
        "image_url": image_urls[0] if image_urls else "",
        "image_urls": image_urls,
        "transport_mode": row.get("transport_mode") or "",
        "departure_place": row.get("departure_place") or "",
        "arrival_place": row.get("arrival_place") or "",
        "departure_timezone": row.get("departure_timezone") or "",
        "arrival_timezone": row.get("arrival_timezone") or "",
        "arrival_time": human_time(arrival_time),
        "arrival_date": date_text(arrival_date),
        "service_number": row.get("service_number") or "",
        "duration": format_duration(row.get("duration_seconds")),
        "departure_lat": row.get("departure_lat"),
        "departure_lng": row.get("departure_lng"),
        "arrival_lat": row.get("arrival_lat"),
        "arrival_lng": row.get("arrival_lng"),
        "place_provider": row.get("place_provider") or "manual",
        "provider_place_id": row.get("provider_place_id") or "",
        "coord_system": row.get("coord_system") or "wgs84",
        "departure_place_provider": row.get("departure_provider") or "manual",
        "departure_provider_place_id": row.get("departure_provider_place_id") or "",
        "arrival_place_provider": row.get("arrival_provider") or "manual",
        "arrival_provider_place_id": row.get("arrival_provider_place_id") or "",
        "cost": cost_summary_from_expenses(db, row["trip_id"], cost_rows),
    }


def lodging_row_to_api(db, row, trip):
    urls = image_urls_from_owner(db, "lodging", row["id"], row.get("cover_attachment_id"))
    return {
        "id": row["id"],
        "name": row["name"],
        "address": row.get("address") or "",
        "city": row.get("city") or "",
        "lat": float(row["lat"]) if row.get("lat") is not None else 0,
        "lng": float(row["lng"]) if row.get("lng") is not None else 0,
        "timezone": row.get("timezone") or trip.get("timezone") or "",
        "image_url": urls[0] if urls else "",
        "image_urls": urls,
        "booking_site": "",
        "reservation_no": "",
        "notes": row.get("notes") or "",
        "place_provider": row.get("place_provider") or "manual",
        "provider_place_id": row.get("provider_place_id") or "",
        "coord_system": row.get("coord_system") or "wgs84",
    }


def stay_row_to_api(db, row, trip, price_by_stay, cost_by_stay=None):
    urls = image_urls_from_owner(db, "stay", row["id"], row.get("cover_attachment_id"))
    prices = price_by_stay.get(row["id"], [])
    price = ""
    if prices:
        try:
            total = sum(Decimal(str(value)) for value in prices)
            price = f"{total:.2f}"
        except Exception:
            price = str(prices[0])
    cost_rows = cost_by_stay.get(row["id"]) if cost_by_stay else None
    if cost_rows is None:
        cost_rows = item_cost_rows(db, row["trip_id"], "stay", row["id"])
    return {
        "id": row["id"],
        "lodging_id": row["lodging_id"],
        "check_in_day": int(row.get("check_in_day") or 0),
        "check_in_date": date_text(row.get("check_in_date")),
        "check_in_time": human_time(row.get("check_in_time")),
        "check_out_day": int(row.get("check_out_day") or 0),
        "check_out_date": date_text(row.get("check_out_date")),
        "check_out_time": human_time(row.get("check_out_time")),
        "guests": int(row["guests"]) if row.get("guests") is not None else 0,
        "room_type": row.get("room_type") or "",
        "booking_site": row.get("booking_site") or "",
        "reservation_no": row.get("reservation_no") or "",
        "price": price,
        "status": row.get("status") or "planned",
        "notes": row.get("notes") or "",
        "image_urls": urls,
        "cost": cost_summary_from_expenses(db, row["trip_id"], cost_rows),
    }


def node_api_by_id(db, node_id):
    row = db.execute(
        "SELECT * FROM nodes_with_day WHERE id = ? AND deleted_at IS NULL", (node_id,)
    ).fetchone()
    if not row:
        return None
    trip = db.execute("SELECT * FROM trips WHERE id = ?", (row["trip_id"],)).fetchone()
    return node_row_to_api(db, row, trip, {node_id: item_cost_rows(db, row["trip_id"], "node", node_id)})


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
                f"\u6210\u5458{index + 1}",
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
        end_date = None if unscheduled else parse_date_value(item.get("end_date") or item.get("arrival_date") or item.get("date"))
        end_time = None if unscheduled else parse_time_value(item.get("end_time") or item.get("arrival_time") or item.get("time"))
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
            db.execute("UPDATE nodes SET cover_attachment_id = ? WHERE id = ?", (attachment_id, item["id"]))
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
        image_urls = [str(accommodation.get("image_url")).strip()] if accommodation.get("image_url") else []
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


def row_to_edge(row):
    item = dict(row)
    item["source"] = item.pop("source_node_id")
    item["target"] = item.pop("target_node_id")
    item["transportType"] = item.pop("transport_type")
    item["sourceAnchor"] = item.pop("source_anchor", "place")
    item["targetAnchor"] = item.pop("target_anchor", "place")
    item["linkKind"] = item.pop("link_kind", "connection")
    item["routePreference"] = item.pop("route_preference", "recommended")
    item["isManual"] = bool(item.pop("is_manual", False))
    item["isLocked"] = bool(item.pop("is_locked", False))
    item["displayStatus"] = item.pop("display_status", "visible")
    for key in ("trip_id", "created_at", "updated_at", "deleted_at", "revision", "sort_order"):
        item.pop(key, None)
    return item


def encode_polyline(points, precision=5):
    factor = 10 ** precision
    encoded = []
    previous_lat = 0
    previous_lng = 0

    def append_value(value):
        shifted = value << 1
        if value < 0:
            shifted = ~shifted
        while shifted >= 0x20:
            encoded.append(chr((0x20 | (shifted & 0x1F)) + 63))
            shifted >>= 5
        encoded.append(chr(shifted + 63))

    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        lat = int(round(float(point[0]) * factor))
        lng = int(round(float(point[1]) * factor))
        append_value(lat - previous_lat)
        append_value(lng - previous_lng)
        previous_lat = lat
        previous_lng = lng
    return "".join(encoded)


def row_to_route_segment(row):
    item = dict(row)
    geometry = item.pop("geometry", None)
    if isinstance(geometry, str):
        try:
            geometry = json.loads(geometry)
        except json.JSONDecodeError:
            geometry = []
    if not isinstance(geometry, list):
        geometry = []
    points = []
    for point in geometry:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            points.append([point[1], point[0]])
    item["geometryEncoded"] = encode_polyline(points)
    item["linkType"] = item.pop("link_type")
    item["linkId"] = item.pop("link_id")
    item["travelMode"] = item.pop("travel_mode")
    item.pop("geometry_format", None)
    item["geometryFormat"] = "encoded_polyline"
    item["coordSystem"] = item.pop("coord_system")
    item["distanceMeters"] = item.pop("distance_meters")
    item["durationSeconds"] = item.pop("duration_seconds")
    item["distanceText"] = item.pop("distance_text")
    item["durationText"] = item.pop("duration_text")
    status = item.pop("status")
    item["status"] = {"stale": "fallback", "error": "failed"}.get(status, status)
    expires = item.pop("expires_at")
    item["expiresAt"] = expires.timestamp() if hasattr(expires, "timestamp") else (expires or 0)
    item["errorMessage"] = item.pop("error_message")
    requested = item.pop("requested_at")
    item["requestedAt"] = requested.timestamp() if hasattr(requested, "timestamp") else (requested or 0)
    for key in ("trip_id", "created_at", "updated_at", "deleted_at", "revision", "request_fingerprint"):
        item.pop(key, None)
    return item


def route_segments_for_trip(db, slug):
    trip_id = trip_id_for_slug(db, slug)
    if not trip_id:
        return []
    return [
        row_to_route_segment(row)
        for row in db.execute(
            """SELECT * FROM route_segments WHERE trip_id = ? ORDER BY link_type, link_id""",
            (trip_id,),
        )
    ]


def serialize_trip(db, slug, include_route_segments=True):
    trip = trip_row(db, slug)
    if not trip:
        return None
    result = dict(trip)
    result["start_date"] = date_text(result.get("start_date"))
    result["end_date"] = date_text(result.get("end_date"))
    car_urls = image_urls_from_owner(db, "trip", trip["id"], trip.get("cover_attachment_id"))
    result["car_image_url"] = car_urls[0] if car_urls else ""
    result["nodes"] = [
        node_row_to_api(db, row, trip)
        for row in db.execute(
            """SELECT * FROM nodes_with_day
            WHERE trip_id = ? AND deleted_at IS NULL
            ORDER BY CASE WHEN status = 'unscheduled' THEN 1 ELSE 0 END,
            COALESCE(day, 0), COALESCE(start_time, '00:00'::time), title""",
            (trip["id"],),
        ).fetchall()
    ]
    segments = route_segments_for_trip(db, slug) if include_route_segments else []
    segment_by_edge = {item["linkId"]: item for item in segments if item["linkType"] == "edge"}
    edges = []
    for row in db.execute(
        """SELECT * FROM edges WHERE trip_id = ? AND deleted_at IS NULL ORDER BY sort_order, id""",
        (trip["id"],),
    ).fetchall():
        item = row_to_edge(row)
        segment = segment_by_edge.get(item["id"])
        item["distance"] = segment.get("distanceText") if segment and segment.get("distanceText") else None
        item["duration"] = segment.get("durationText") if segment and segment.get("durationText") else None
        edges.append(item)
    result["edges"] = edges
    result["routeSegments"] = segments

    expense_rows = db.execute(
        """SELECT * FROM expenses
        WHERE trip_id = ? AND deleted_at IS NULL
        AND (item_id IS NOT NULL OR stay_id IS NOT NULL)
        ORDER BY created_at, id""",
        (trip["id"],),
    ).fetchall()
    price_by_stay = {}
    cost_by_node = {}
    cost_by_stay = {}
    for expense in expense_rows:
        if expense.get("item_type") == "node" and expense.get("item_id"):
            cost_by_node.setdefault(expense["item_id"], []).append(expense)
        if expense.get("item_type") == "stay" and expense.get("item_id"):
            cost_by_stay.setdefault(expense["item_id"], []).append(expense)
            if expense.get("amount") is not None:
                price_by_stay.setdefault(expense["item_id"], []).append(expense["amount"])
        elif expense.get("stay_id") and expense.get("amount") is not None:
            price_by_stay.setdefault(expense["stay_id"], []).append(expense["amount"])

    stay_rows = db.execute(
        """SELECT * FROM stays_with_day
        WHERE trip_id = ? AND deleted_at IS NULL
        ORDER BY check_in_date, check_in_time, id""",
        (trip["id"],),
    ).fetchall()
    stays = [stay_row_to_api(db, row, trip, price_by_stay, cost_by_stay) for row in stay_rows]
    result["stays"] = stays

    lodging_rows = db.execute(
        """SELECT * FROM lodgings WHERE trip_id = ? AND deleted_at IS NULL ORDER BY name""",
        (trip["id"],),
    ).fetchall()
    primary_stay = {}
    for row in stay_rows:
        if row.get("status") == "cancelled":
            continue
        primary_stay.setdefault(row["lodging_id"], row)
    lodgings = []
    for row in lodging_rows:
        item = lodging_row_to_api(db, row, trip)
        stay = primary_stay.get(row["id"])
        if stay:
            item["booking_site"] = stay.get("booking_site") or ""
            item["reservation_no"] = stay.get("reservation_no") or ""
        lodgings.append(item)
    result["lodgings"] = lodgings

    lodging_by_id = {item["id"]: item for item in lodgings}
    result["accommodations"] = [
        {
            "name": lodging_by_id.get(stay["lodging_id"], {}).get("name", "\u4f4f\u5bbf\u5f85\u8865\u5145"),
            "dates": f"{stay['check_in_date']} \u5165\u4f4f\uff0c{stay['check_out_date']} \u9000\u623f",
            "address": lodging_by_id.get(stay["lodging_id"], {}).get("address", ""),
            "details": lodging_by_id.get(stay["lodging_id"], {}).get("notes", "") or stay.get("notes", ""),
            "image_url": lodging_by_id.get(stay["lodging_id"], {}).get("image_url", ""),
        }
        for stay in stays
        if stay.get("status") != "cancelled"
    ]
    return result
KNOWN_TRIP_CENTERS = (
    ("iceland", 65.0, -18.0),
    ("\u51b0\u5c9b", 65.0, -18.0),
    ("dalian", 38.9, 121.6),
    ("\u5927\u8fde", 38.9, 121.6),
)


def known_trip_center(trip):
    label = f"{trip.get('slug', '')} {trip.get('title', '')}".lower()
    for token, lat, lng in KNOWN_TRIP_CENTERS:
        if token in label:
            return lat, lng
    return None

@app.get("/api/health")
def health():
    with connection() as db:
        db.execute("SELECT 1").fetchone()
    return jsonify({"status": "ok", "database": "postgresql"})


@app.get("/api/map-providers")
def map_providers():
    with connection() as db:
        rows = db.execute(
            """SELECT id, label, coord_system, region, sort_order
            FROM map_providers
            WHERE is_enabled = true
            ORDER BY sort_order, id"""
        ).fetchall()
    providers = []
    for row in rows:
        item = dict(row)
        item["sort_order"] = item.pop("sort_order")
        providers.append(item)
    return jsonify(
        {
            "defaults": {
                "domestic": DEFAULT_DOMESTIC_MAP_PROVIDER,
                "overseas": "google",
            },
            "providers": providers,
            "public_keys": {
                "tencent": TENCENT_MAP_JS_KEY,
                "google": GOOGLE_MAPS_BROWSER_KEY,
            },
        }
    )


@app.get("/api/trips")
def list_trips():
    with connection() as db:
        actor = actor_user_id()
        trips = []
        for row in db.execute(
            """SELECT t.slug FROM trips t
            WHERE t.deleted_at IS NULL
              AND (
                t.visibility IN ('link', 'public')
                OR t.owner_id = ?
                OR EXISTS (
                  SELECT 1 FROM trip_members m
                  WHERE m.trip_id = t.id AND m.user_id = ?
                    AND m.deleted_at IS NULL AND m.state = 'active'
                )
              )
            ORDER BY t.start_date DESC""",
            (actor, actor),
        ).fetchall():
            trip = serialize_trip(db, row["slug"], include_route_segments=False)
            if not trip:
                continue
            nodes = trip.pop("nodes", [])
            trip.pop("edges", None)
            trip.pop("lodgings", None)
            trip.pop("stays", None)
            trip.pop("routeSegments", None)
            scheduled_nodes = [
                node for node in nodes
                if node["status"] != "unscheduled" and node["day"] > 0
            ]
            map_nodes = (
                [node for node in scheduled_nodes if node["type"] != "transport"]
                or [node for node in nodes if node["type"] != "transport"]
                or nodes
            )
            cover_node = next(
                (node for node in map_nodes if node.get("image_url")),
                next((node for node in nodes if node.get("image_url")), None),
            )
            known_center = known_trip_center(trip)
            if known_center:
                center_lat, center_lng = known_center
            elif map_nodes:
                center_lat = sum(node["lat"] for node in map_nodes) / len(map_nodes)
                center_lng = sum(node["lng"] for node in map_nodes) / len(map_nodes)
            else:
                center_lat = 0
                center_lng = 0
            trip.update(
                {
                    "node_count": len(nodes),
                    "day_count": max((node["day"] for node in scheduled_nodes), default=0),
                    "center_lat": center_lat,
                    "center_lng": center_lng,
                    "cover_image_url": cover_node["image_url"] if cover_node else trip.get("car_image_url", ""),
                    "cities": list(dict.fromkeys(node["city"] for node in nodes if node.get("city")))[:5],
                }
            )
            trips.append(trip)
    return jsonify(trips)


@app.post("/api/trips")
def create_trip():
    payload = request.get_json(force=True)
    title = str(payload.get("title", "")).strip()
    start_date = str(payload.get("start_date", "")).strip()
    end_date = str(payload.get("end_date", "")).strip()
    if not title or not start_date or not end_date:
        return jsonify({"error": "请填写旅行名称、开始日期和结束日期"}), 400
    try:
        start_value = parse_date_value(start_date)
        end_value = parse_date_value(end_date)
    except ValueError:
        return jsonify({"error": "日期格式无效"}), 400
    if end_value < start_value:
        return jsonify({"error": "结束日期不能早于开始日期"}), 400
    slug_base = "".join(char.lower() if char.isalnum() else "-" for char in title).strip("-") or "trip"
    slug = f"{slug_base}-{uuid.uuid4().hex[:6]}"
    trip_region = str(payload.get("trip_region", "overseas")).strip()
    if trip_region not in ("domestic", "overseas"):
        trip_region = "overseas"
    map_provider = (
        DEFAULT_DOMESTIC_MAP_PROVIDER if trip_region == "domestic" else "google"
    )
    coord_system = "gcj02" if map_provider in {"amap", "tencent"} else "wgs84"
    timezone_name = "Asia/Shanghai" if trip_region == "domestic" else "Atlantic/Reykjavik"
    travelers = max(1, int(payload.get("travelers", 1) or 1))
    trip_id = slug
    actor_id = actor_user_id()
    with connection() as db:
        ensure_default_owner(db)
        actor = active_user_row(db, actor_id)
        if not actor:
            return jsonify({"error": "用户不存在，请先登录"}), 401
        db.execute(
            """INSERT INTO trips
            (id, slug, owner_id, title, subtitle, summary, origin, car, travelers,
             start_date, end_date, timezone, trip_region, map_provider, coord_system,
             status, visibility)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planning', 'private')""",
            (
                trip_id,
                slug,
                actor_id,
                title,
                str(payload.get("subtitle", "")).strip() or "新的旅行计划",
                str(payload.get("summary", "")).strip() or "这段旅行正在规划中。",
                str(payload.get("origin", "")).strip(),
                str(payload.get("car", "")).strip() or "待补充",
                travelers,
                start_value,
                end_value,
                timezone_name,
                trip_region,
                map_provider,
                coord_system,
            ),
        )
        db.execute(
            """INSERT INTO trip_members (id, trip_id, user_id, name, role, sort_order)
            VALUES (?, ?, ?, ?, 'owner', 0)""",
            (
                f"tm-{uuid.uuid4().hex[:12]}",
                trip_id,
                actor_id,
                actor.get("nickname") or DEFAULT_OWNER_NAME,
            ),
        )
        for index in range(travelers - 1):
            db.execute(
                """INSERT INTO trip_members (id, trip_id, name, role, state, avatar_color, sort_order)
                VALUES (?, ?, ?, 'editor', 'active', ?, ?)""",
                (
                    f"tm-{uuid.uuid4().hex[:12]}",
                    trip_id,
                    f"成员{index + 2}",
                    CHECKLIST_MEMBER_COLORS[(index + 1) % len(CHECKLIST_MEMBER_COLORS)],
                    index + 1,
                ),
            )
        ensure_expense_defaults(db, trip_id)
        trip = serialize_trip(db, slug)
    return jsonify(trip), 201


COPY_SKIP_COLUMNS = {
    "id", "trip_id", "created_at", "updated_at", "deleted_at",
    "revision", "cover_attachment_id",
}


def shift_record_date(value, days):
    if value is None or not days:
        return value
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value + datetime.timedelta(days=days)
    return value


def insert_copied_row(db, table, row, replacements):
    data = {
        key: value
        for key, value in dict(row).items()
        if key not in COPY_SKIP_COLUMNS
    }
    data.update(replacements)
    columns = ", ".join(data)
    placeholders = ", ".join(["?"] * len(data))
    db.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
        tuple(data.values()),
    )


@app.post("/api/trips/<slug>/copy")
def copy_trip(slug):
    payload = request.get_json(silent=True) or {}
    with connection() as db:
        source = trip_row(db, slug)
        if not source or not can_view_trip(db, slug):
            return jsonify({"error": "Trip not found"}), 404
        ensure_default_owner(db)
        actor_id = actor_user_id()
        actor = active_user_row(db, actor_id)
        if not actor:
            return jsonify({"error": "\u7528\u6237\u4e0d\u5b58\u5728\uff0c\u8bf7\u5148\u767b\u5f55"}), 401

        source_start = source.get("start_date")
        source_end = source.get("end_date")
        start_text = str(payload.get("start_date", "")).strip()
        end_text = str(payload.get("end_date", "")).strip()
        try:
            if source_start:
                new_start = parse_date_value(start_text) if start_text else source_start
                if source_end:
                    new_end = new_start + (source_end - source_start)
                else:
                    new_end = new_start
            else:
                if not start_text or not end_text:
                    return jsonify({"error": "\u6e90\u884c\u7a0b\u6ca1\u6709\u65e5\u671f\uff0c\u8bf7\u540c\u65f6\u63d0\u4f9b\u5f00\u59cb\u548c\u7ed3\u675f\u65e5\u671f"}), 400
                new_start = parse_date_value(start_text)
                new_end = parse_date_value(end_text)
        except ValueError:
            return jsonify({"error": "\u65e5\u671f\u683c\u5f0f\u65e0\u6548"}), 400
        if not new_start or not new_end or new_end < new_start:
            return jsonify({"error": "\u7ed3\u675f\u65e5\u671f\u4e0d\u80fd\u65e9\u4e8e\u5f00\u59cb\u65e5\u671f"}), 400

        date_shift = (new_start - source_start).days if source_start else 0
        title = str(payload.get("title", "")).strip() or f"{source.get('title') or '\u65c5\u884c'} \u526f\u672c"
        try:
            travelers = max(1, int(payload.get("travelers", source.get("travelers") or 1) or 1))
        except (TypeError, ValueError):
            return jsonify({"error": "\u51fa\u884c\u4eba\u6570\u65e0\u6548"}), 400

        slug_base = "".join(
            char.lower() if char.isalnum() else "-" for char in title
        ).strip("-") or "trip"
        new_slug = f"{slug_base}-{uuid.uuid4().hex[:6]}"
        new_trip_id = new_slug
        db.execute(
            """INSERT INTO trips
            (id, slug, owner_id, title, subtitle, summary, origin, car, travelers,
             start_date, end_date, timezone, trip_region, map_provider, coord_system,
             status, visibility, is_template, template_source_trip_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'planning', 'private', false, ?)""",
            (
                new_trip_id,
                new_slug,
                actor_id,
                title,
                source.get("subtitle") or "",
                source.get("summary") or "",
                source.get("origin") or "",
                source.get("car") or "",
                travelers,
                new_start,
                new_end,
                source.get("timezone") or "Asia/Shanghai",
                source.get("trip_region") or "overseas",
                source.get("map_provider") or "google",
                source.get("coord_system") or "wgs84",
                source["id"],
            ),
        )
        db.execute(
            """INSERT INTO trip_members (id, trip_id, user_id, name, role, sort_order)
            VALUES (?, ?, ?, ?, 'owner', 0)""",
            (
                f"tm-{uuid.uuid4().hex[:12]}",
                new_trip_id,
                actor_id,
                actor.get("nickname") or DEFAULT_OWNER_NAME,
            ),
        )

        lodging_rows = db.execute(
            """SELECT * FROM lodgings
            WHERE trip_id = ? AND deleted_at IS NULL ORDER BY id""",
            (source["id"],),
        ).fetchall()
        lodging_map = {}
        for row in lodging_rows:
            new_id = f"lodging-{uuid.uuid4().hex[:12]}"
            lodging_map[row["id"]] = new_id
            insert_copied_row(db, "lodgings", row, {
                "id": new_id,
                "trip_id": new_trip_id,
            })

        node_rows = db.execute(
            """SELECT * FROM nodes
            WHERE trip_id = ? AND deleted_at IS NULL ORDER BY id""",
            (source["id"],),
        ).fetchall()
        node_map = {}
        for row in node_rows:
            new_id = f"node-{uuid.uuid4().hex[:12]}"
            node_map[row["id"]] = new_id
            replacements = {
                "id": new_id,
                "trip_id": new_trip_id,
                "status": "unscheduled" if row.get("status") == "unscheduled" else "planned",
            }
            for field in ("start_date", "end_date", "arrival_date"):
                replacements[field] = shift_record_date(row.get(field), date_shift)
            insert_copied_row(db, "nodes", row, replacements)

        stay_rows = db.execute(
            """SELECT * FROM stays
            WHERE trip_id = ? AND deleted_at IS NULL ORDER BY id""",
            (source["id"],),
        ).fetchall()
        for row in stay_rows:
            lodging_id = lodging_map.get(row.get("lodging_id"))
            if not lodging_id:
                continue
            replacements = {
                "id": f"stay-{uuid.uuid4().hex[:12]}",
                "trip_id": new_trip_id,
                "lodging_id": lodging_id,
                "check_in_date": shift_record_date(row.get("check_in_date"), date_shift),
                "check_out_date": shift_record_date(row.get("check_out_date"), date_shift),
                "status": "planned",
            }
            insert_copied_row(db, "stays", row, replacements)

        edge_rows = db.execute(
            """SELECT * FROM edges
            WHERE trip_id = ? AND deleted_at IS NULL ORDER BY sort_order, id""",
            (source["id"],),
        ).fetchall()
        for row in edge_rows:
            source_id = node_map.get(row.get("source_node_id"))
            target_id = node_map.get(row.get("target_node_id"))
            if not source_id or not target_id:
                continue
            insert_copied_row(db, "edges", row, {
                "id": f"edge-{uuid.uuid4().hex[:12]}",
                "trip_id": new_trip_id,
                "source_node_id": source_id,
                "target_node_id": target_id,
            })

        ensure_expense_defaults(db, new_trip_id)
        copied = serialize_trip(db, new_slug)
    return jsonify(copied), 201


SYNC_REVISION_TABLES = (
    "trips", "trip_members", "lodgings", "stays", "nodes", "edges",
    "checklist_items", "expenses", "reminders", "attachments",
    "expense_categories", "expense_buckets",
)


def trip_revision(db, trip_id):
    revisions = []
    for table in SYNC_REVISION_TABLES:
        column = "id" if table == "trips" else "trip_id"
        row = db.execute(
            f"SELECT COALESCE(MAX(revision), 0) AS value FROM {table} WHERE {column} = ?",
            (trip_id,),
        ).fetchone()
        revisions.append(int(row["value"] or 0))
    for query in (
        """SELECT COALESCE(MAX(ca.revision), 0) AS value
        FROM checklist_assignments ca
        JOIN checklist_items ci ON ci.id = ca.item_id
        WHERE ci.trip_id = ?""",
        """SELECT COALESCE(MAX(es.revision), 0) AS value
        FROM expense_shares es
        JOIN expenses e ON e.id = es.expense_id
        WHERE e.trip_id = ?""",
    ):
        row = db.execute(query, (trip_id,)).fetchone()
        revisions.append(int(row["value"] or 0))
    return max(revisions or [0])


@app.get("/api/trips/<slug>/bundle")
def get_trip_bundle(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "\u65e0\u6743\u8bbf\u95ee\u8be5\u884c\u7a0b"}), 403
        revision = trip_revision(db, trip["id"])
        etag = f'"{revision}"'
        if request.headers.get("If-None-Match") == etag:
            return "", 304
        try:
            since = int(request.args.get("since", "0"))
        except (TypeError, ValueError):
            return jsonify({"error": "since \u65e0\u6548"}), 400
        since = max(0, since)
        if since >= revision:
            response = jsonify({"revision": revision, "notModified": True})
            response.headers["ETag"] = etag
            return response

        result = serialize_trip(db, slug, include_route_segments=False)
        result["members"] = [
            member_api(row)
            for row in db.execute(
                """SELECT * FROM trip_members
                WHERE trip_id = ? AND deleted_at IS NULL
                ORDER BY sort_order, created_at, id""",
                (trip["id"],),
            ).fetchall()
        ]
        result["checklist"] = serialize_checklist(db, slug)
        result["expenses"] = list_expenses_payload(db, slug)
        result["attachments"] = [
            attachment_api(row)
            for row in db.execute(
                """SELECT * FROM attachments
                WHERE trip_id = ? AND deleted_at IS NULL
                ORDER BY sort_order, created_at, id""",
                (trip["id"],),
            ).fetchall()
        ]
        result["revision"] = revision
    response = jsonify(result)
    response.headers["ETag"] = etag
    return response


@app.get("/api/trips/<slug>")
def get_trip(slug):
    include_routes = request.args.get("include_routes", "1").strip().lower() not in {"0", "false", "no", "off"}
    with connection() as db:
        if not can_view_trip(db, slug):
            return jsonify({"error": "Trip not found"}), 404
        trip = serialize_trip(db, slug, include_route_segments=include_routes)
    return jsonify(trip) if trip else (jsonify({"error": "Trip not found"}), 404)


@app.get("/api/trips/<slug>/route-segments")
def get_trip_route_segments(slug):
    with connection() as db:
        if not db.execute("SELECT 1 FROM trips WHERE slug = ?", (slug,)).fetchone():
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "Trip not found"}), 404
        segments = route_segments_for_trip(db, slug)
    return jsonify(segments)


def nominatim_request(path, params):
    url = f"https://nominatim.openstreetmap.org/{path}?{urlencode(params)}"
    req = Request(url, headers={"User-Agent": "VoyagePlanner/1.0 (personal travel planner)"})
    with urlopen(req, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


@app.get("/api/geocode/search-legacy")
def geocode_search():
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify([])
    try:
        results = nominatim_request(
            "search",
            {"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 6, "accept-language": "zh-CN,en"},
        )
    except Exception:
        return jsonify({"error": "地点搜索服务暂时不可用"}), 502
    return jsonify(
        [
            {
                "name": item.get("name") or item["display_name"].split(",")[0],
                "display_name": item["display_name"],
                "lat": float(item["lat"]),
                "lng": float(item["lon"]),
                "city": next(
                    (
                        item.get("address", {}).get(key)
                        for key in ("city", "town", "village", "municipality", "county", "state")
                        if item.get("address", {}).get(key)
                    ),
                    "",
                ),
            }
            for item in results
        ]
    )


@app.get("/api/geocode/reverse-legacy")
def geocode_reverse():
    try:
        lat = float(request.args["lat"])
        lng = float(request.args["lng"])
        item = nominatim_request(
            "reverse",
            {"lat": lat, "lon": lng, "format": "jsonv2", "addressdetails": 1, "accept-language": "zh-CN,en"},
        )
    except (KeyError, ValueError):
        return jsonify({"error": "无效坐标"}), 400
    except Exception:
        return jsonify({"error": "地址查询服务暂时不可用"}), 502
    address = item.get("address", {})
    city = next((address.get(key) for key in ("city", "town", "village", "municipality", "county", "state") if address.get(key)), "")
    return jsonify({"display_name": item.get("display_name", ""), "city": city})


def cached_geocode(key, ttl, loader):
    serialized_key = json.dumps(key, ensure_ascii=False, separators=(",", ":"))
    cached = GEOCODE_CACHE.get(key)
    if cached and time.monotonic() - cached[0] < ttl:
        return cached[1]

    with connection() as db:
        stored = db.execute(
            "SELECT payload FROM geocode_cache WHERE cache_key = ? AND expires_at > now()",
            (serialized_key,),
        ).fetchone()
    if stored:
        value = stored["payload"]
        if isinstance(value, str):
            value = json.loads(value)
        GEOCODE_CACHE[key] = (time.monotonic(), value)
        return value

    value = loader()
    if len(GEOCODE_CACHE) >= 500:
        GEOCODE_CACHE.pop(next(iter(GEOCODE_CACHE)))
    GEOCODE_CACHE[key] = (time.monotonic(), value)
    expires_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=ttl)
    with connection() as db:
        db.execute(
            """INSERT INTO geocode_cache (cache_key, payload, expires_at)
            VALUES (?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET payload=excluded.payload, expires_at=excluded.expires_at""",
            (serialized_key, Jsonb(value), expires_at),
        )
    return value


def should_bypass_cache():
    value = request.args.get("cache", "").strip().lower()
    return value in {"0", "false", "no", "off"}


def json_request(url, params, headers=None):
    req = Request(
        f"{url}?{urlencode(params)}",
        headers=headers or {"User-Agent": "VoyagePlanner/1.0 (personal travel planner)"},
    )
    with urlopen(req, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


def json_post_request(url, payload, headers=None):
    req = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **(headers or {}),
        },
        method="POST",
    )
    with urlopen(req, timeout=8) as response:
        return json.loads(response.read().decode("utf-8"))


def amap_request(path, params):
    if not AMAP_WEB_SERVICE_KEY:
        raise RuntimeError("AMAP_WEB_SERVICE_KEY is not configured")
    result = json_request(
        f"https://restapi.amap.com/v3/{path}",
        {**params, "key": AMAP_WEB_SERVICE_KEY},
    )
    if result.get("status") != "1":
        raise RuntimeError(result.get("info") or "Amap request failed")
    return result


def tencent_request(path, params):
    if not TENCENT_MAP_SERVICE_KEY:
        raise RuntimeError("TENCENT_MAP_SERVICE_KEY is not configured")
    result = json_request(
        f"https://apis.map.qq.com/ws/{path}",
        {**params, "key": TENCENT_MAP_SERVICE_KEY, "output": "json"},
    )
    if result.get("status") != 0:
        raise RuntimeError(result.get("message") or "Tencent Map request failed")
    return result


def decode_tencent_polyline(values):
    """Decode Tencent direction polyline: lat,lng pairs followed by deltas / 1e6."""
    numbers = [float(value) for value in (values or [])]
    if len(numbers) < 2:
        return []
    points = [[numbers[0], numbers[1]]]
    lat = numbers[0]
    lng = numbers[1]
    for index in range(2, len(numbers) - 1, 2):
        lat += numbers[index] / 1_000_000
        lng += numbers[index + 1] / 1_000_000
        points.append([lat, lng])
    return dedupe_geometry(points)


def tencent_text_search(query, lat=None, lng=None, region_code=""):
    boundary = "region(全国,0)"
    if lat is not None and lng is not None:
        boundary = f"nearby({lat},{lng},50000)"
    result = tencent_request(
        "place/v1/search",
        {
            "keyword": query,
            "boundary": boundary,
            "page_size": 8,
            "page_index": 1,
        },
    )
    payload = []
    for item in result.get("data", []):
        location = item.get("location") or {}
        try:
            gcj_lat = float(location.get("lat"))
            gcj_lng = float(location.get("lng"))
        except (TypeError, ValueError):
            continue
        item_lat, item_lng = gcj02_to_wgs84(gcj_lat, gcj_lng)
        city = ""
        ad_info = item.get("ad_info") or {}
        if isinstance(ad_info, dict):
            city = str(ad_info.get("city") or ad_info.get("province") or "")
        payload.append(
            {
                "name": str(item.get("title") or ""),
                "display_name": " · ".join(
                    part for part in (city, str(item.get("address") or "")) if part
                ),
                "lat": item_lat,
                "lng": item_lng,
                "city": city,
                "provider": "tencent",
                "provider_place_id": str(item.get("id") or ""),
                "coord_system": "wgs84",
            }
        )
    return payload


def tencent_reverse(lat, lng):
    gcj_lat, gcj_lng = wgs84_to_gcj02(lat, lng)
    result = tencent_request(
        "geocoder/v1/",
        {
            "location": f"{gcj_lat},{gcj_lng}",
            "get_poi": 0,
        },
    )
    item = result.get("result") or {}
    component = item.get("address_component") or {}
    return {
        "display_name": str(item.get("address") or ""),
        "city": str(component.get("city") or component.get("province") or ""),
        "provider": "tencent",
        "coord_system": "wgs84",
    }


def google_text_search(query, lat=None, lng=None, region_code=""):
    if not GOOGLE_MAPS_API_KEY:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")
    payload = {
        "textQuery": query,
        "languageCode": "zh-CN",
        "maxResultCount": 8,
    }
    if region_code:
        payload["regionCode"] = region_code.upper()
    if lat is not None and lng is not None:
        payload["locationBias"] = {
            "circle": {
                "center": {"latitude": lat, "longitude": lng},
                "radius": 50000.0,
            }
        }
    result = json_post_request(
        "https://places.googleapis.com/v1/places:searchText",
        payload,
        {
            "X-Goog-Api-Key": GOOGLE_MAPS_API_KEY,
            "X-Goog-FieldMask": ",".join(
                [
                    "places.id",
                    "places.displayName",
                    "places.formattedAddress",
                    "places.location",
                    "places.addressComponents",
                ]
            ),
        },
    )
    payload = []
    for item in result.get("places", []):
        location = item.get("location") or {}
        lat_value = location.get("latitude")
        lng_value = location.get("longitude")
        if lat_value is None or lng_value is None:
            continue
        components = item.get("addressComponents") or []
        city = next(
            (
                component.get("longText", "")
                for component in components
                if any(kind in component.get("types", []) for kind in ("locality", "administrative_area_level_1", "country"))
            ),
            "",
        )
        payload.append(
            {
                "name": (item.get("displayName") or {}).get("text") or query,
                "display_name": item.get("formattedAddress") or "",
                "lat": float(lat_value),
                "lng": float(lng_value),
                "city": city,
                "provider": "google",
                "provider_place_id": item.get("id", ""),
                "coord_system": "wgs84",
            }
        )
    return payload


def google_reverse(lat, lng):
    if not GOOGLE_MAPS_API_KEY:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")
    result = json_request(
        "https://maps.googleapis.com/maps/api/geocode/json",
        {"latlng": f"{lat},{lng}", "language": "zh-CN", "key": GOOGLE_MAPS_API_KEY},
    )
    if result.get("status") not in ("OK", "ZERO_RESULTS"):
        raise RuntimeError(result.get("error_message") or result.get("status") or "Google geocode failed")
    item = next(iter(result.get("results", [])), {})
    components = item.get("address_components") or []
    city = next(
        (
            component.get("long_name", "")
            for component in components
            if any(kind in component.get("types", []) for kind in ("locality", "administrative_area_level_1", "country"))
        ),
        "",
    )
    return {
        "display_name": item.get("formatted_address", ""),
        "city": city,
        "provider": "google",
        "provider_place_id": item.get("place_id", ""),
        "coord_system": "wgs84",
    }


def outside_china(lat, lng):
    return not (72.004 <= lng <= 137.8347 and 0.8293 <= lat <= 55.8271)


def coordinate_delta(lat, lng):
    x = lng - 105.0
    y = lat - 35.0
    lat_delta = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    lat_delta += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    lat_delta += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    lat_delta += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    lng_delta = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    lng_delta += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    lng_delta += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    lng_delta += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    rad_lat = lat / 180.0 * math.pi
    magic = 1 - 0.00669342162296594323 * math.sin(rad_lat) ** 2
    sqrt_magic = math.sqrt(magic)
    lat_delta = (lat_delta * 180.0) / ((6335552.717000426 / (magic * sqrt_magic)) * math.pi)
    lng_delta = (lng_delta * 180.0) / ((6378245.0 / sqrt_magic) * math.cos(rad_lat) * math.pi)
    return lat_delta, lng_delta


def wgs84_to_gcj02(lat, lng):
    if outside_china(lat, lng):
        return lat, lng
    lat_delta, lng_delta = coordinate_delta(lat, lng)
    return lat + lat_delta, lng + lng_delta


def gcj02_to_wgs84(lat, lng):
    if outside_china(lat, lng):
        return lat, lng
    converted_lat, converted_lng = wgs84_to_gcj02(lat, lng)
    return lat * 2 - converted_lat, lng * 2 - converted_lng


def haversine_meters(origin_lat, origin_lng, destination_lat, destination_lng):
    radius_meters = 6371000
    lat1 = math.radians(origin_lat)
    lat2 = math.radians(destination_lat)
    delta_lat = math.radians(destination_lat - origin_lat)
    delta_lng = math.radians(destination_lng - origin_lng)
    a = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lng / 2) ** 2
    return int(2 * radius_meters * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def format_distance(meters):
    if meters is None:
        return ""
    if meters >= 1000:
        return f"{meters / 1000:.1f} km"
    return f"{int(meters)} m"


def format_duration(seconds):
    if seconds is None:
        return ""
    minutes = max(1, round(seconds / 60))
    if minutes >= 60:
        hours = minutes // 60
        remainder = minutes % 60
        return f"{hours}小时{remainder}分" if remainder else f"{hours}小时"
    return f"{minutes}分钟"


def parse_google_duration(value):
    text = str(value or "")
    if text.endswith("s"):
        try:
            return int(float(text[:-1]))
        except ValueError:
            return None
    return None


def decode_google_polyline(value):
    coordinates = []
    index = 0
    lat = 0
    lng = 0
    while index < len(value):
        result = 0
        shift = 0
        while True:
            byte = ord(value[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        lat += ~(result >> 1) if result & 1 else result >> 1

        result = 0
        shift = 0
        while True:
            byte = ord(value[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        lng += ~(result >> 1) if result & 1 else result >> 1
        coordinates.append([lat / 1e5, lng / 1e5])
    return coordinates


def great_circle_geometry(origin_lat, origin_lng, destination_lat, destination_lng):
    start_phi = math.radians(origin_lat)
    start_lambda = math.radians(origin_lng)
    end_phi = math.radians(destination_lat)
    end_lambda = math.radians(destination_lng)
    start = [
        math.cos(start_phi) * math.cos(start_lambda),
        math.cos(start_phi) * math.sin(start_lambda),
        math.sin(start_phi),
    ]
    end = [
        math.cos(end_phi) * math.cos(end_lambda),
        math.cos(end_phi) * math.sin(end_lambda),
        math.sin(end_phi),
    ]
    omega = math.acos(max(-1, min(1, sum(start[index] * end[index] for index in range(3)))))
    if not math.isfinite(omega) or omega < 1e-6:
        return [[origin_lat, origin_lng], [destination_lat, destination_lng]]
    previous_lng = origin_lng
    path = []
    for index in range(33):
        t = index / 32
        a = math.sin((1 - t) * omega) / math.sin(omega)
        b = math.sin(t * omega) / math.sin(omega)
        x = a * start[0] + b * end[0]
        y = a * start[1] + b * end[1]
        z = a * start[2] + b * end[2]
        lat = math.degrees(math.atan2(z, math.sqrt(x * x + y * y)))
        lng = math.degrees(math.atan2(y, x))
        while lng - previous_lng > 180:
            lng -= 360
        while lng - previous_lng < -180:
            lng += 360
        previous_lng = lng
        path.append([lat, lng])
    return path


def route_mode(value):
    mode = str(value or "").strip()
    if mode in ("walk",):
        return "walk"
    if mode in ("flight",):
        return "flight"
    if mode in ("train", "high_speed_rail", "subway", "bus", "transit"):
        return "transit"
    if mode in ("ferry",):
        return "other"
    return "drive"


def edge_anchor_point(row, prefix, anchor):
    anchor = anchor if anchor in EDGE_ANCHORS else "place"
    if anchor == "departure":
        lat = row[f"{prefix}_departure_lat"]
        lng = row[f"{prefix}_departure_lng"]
        if lat is not None and lng is not None:
            return float(lat), float(lng)
    if anchor == "arrival":
        lat = row[f"{prefix}_arrival_lat"]
        lng = row[f"{prefix}_arrival_lng"]
        if lat is not None and lng is not None:
            return float(lat), float(lng)
    return float(row[f"{prefix}_lat"]), float(row[f"{prefix}_lng"])


def node_anchor_point(node, anchor):
    anchor = anchor if anchor in EDGE_ANCHORS else "place"
    if anchor == "departure" and node["departure_lat"] is not None and node["departure_lng"] is not None:
        return float(node["departure_lat"]), float(node["departure_lng"])
    if anchor == "arrival" and node["arrival_lat"] is not None and node["arrival_lng"] is not None:
        return float(node["arrival_lat"]), float(node["arrival_lng"])
    return float(node["lat"]), float(node["lng"])


def parse_minutes(value):
    if isinstance(value, datetime.time):
        return value.hour * 60 + value.minute
    if isinstance(value, datetime.datetime):
        return value.hour * 60 + value.minute
    try:
        hour, minute = str(value or "00:00").split(":", 1)
        return max(0, min(23 * 60 + 59, int(hour) * 60 + int(minute)))
    except (ValueError, TypeError):
        return 0


def date_delta_days(start, end):
    if not start or not end:
        return None
    if isinstance(start, datetime.datetime):
        start = start.date()
    if isinstance(end, datetime.datetime):
        end = end.date()
    if isinstance(start, datetime.date) and isinstance(end, datetime.date):
        return (end - start).days
    try:
        start_year, start_month, start_day = [int(item) for item in str(start).split("-")]
        end_year, end_month, end_day = [int(item) for item in str(end).split("-")]
    except ValueError:
        return None
    try:
        return (datetime.date(end_year, end_month, end_day) - datetime.date(start_year, start_month, start_day)).days
    except ValueError:
        return None


def event_entry_day(node):
    return int(node["day"] or 0)


def event_exit_day(node):
    if node["type"] == "transport":
        arrival_date = node.get("arrival_date")
        if arrival_date:
            delta = date_delta_days(node.get("date") or node.get("start_date"), arrival_date)
            if delta is not None:
                return max(int(node["day"] or 0), int(node["day"] or 0) + max(0, delta))
        arrival_time = node.get("arrival_time")
        if arrival_time and parse_minutes(arrival_time) < parse_minutes(node.get("time") or node.get("start_time")):
            return int(node["day"] or 0) + 1
    end_day = node.get("end_day")
    if end_day and int(end_day) >= int(node["day"] or 0):
        return int(end_day)
    end_date = node.get("end_date")
    if end_date:
        delta = date_delta_days(node.get("date") or node.get("start_date"), end_date)
        if delta is not None:
            return max(int(node["day"] or 0), int(node["day"] or 0) + max(0, delta))
    return int(node["day"] or 0)


def event_entry_anchor(node):
    return "departure" if node["type"] == "transport" else "place"


def event_exit_anchor(node):
    return "arrival" if node["type"] == "transport" else "place"


def event_entry_absolute(node):
    return (event_entry_day(node) - 1) * 24 * 60 + parse_minutes(node.get("time") or node.get("start_time"))


def event_exit_absolute(node):
    if node["type"] == "transport":
        return (event_exit_day(node) - 1) * 24 * 60 + parse_minutes(
            node.get("arrival_time") or node.get("end_time") or node.get("time") or node.get("start_time")
        )
    return (event_exit_day(node) - 1) * 24 * 60 + parse_minutes(
        node.get("end_time") or node.get("time") or node.get("start_time")
    )


def default_connection_transport_type(source_point, target_point):
    distance = haversine_meters(source_point[0], source_point[1], target_point[0], target_point[1])
    return "walk" if distance < 2000 else "car"


def lodging_connection_id(kind, day, stay_id, lodging_id, node_id):
    return f"lodging-{kind}:D{int(day)}:{stay_id}:{lodging_id}:{node_id}"


def route_fingerprint(provider, travel_mode, origin_lat, origin_lng, destination_lat, destination_lng):
    return json.dumps(
        {
            "provider": provider,
            "travel_mode": travel_mode,
            "origin": [round(origin_lat, 6), round(origin_lng, 6)],
            "destination": [round(destination_lat, 6), round(destination_lng, 6)],
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def google_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode):
    if not GOOGLE_MAPS_API_KEY:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")
    google_mode = {
        "walk": "WALK",
        "drive": "DRIVE",
        "transit": "TRANSIT",
    }.get(travel_mode)
    if not google_mode:
        raise RuntimeError(f"Google route mode not supported: {travel_mode}")
    result = json_post_request(
        "https://routes.googleapis.com/directions/v2:computeRoutes",
        {
            "origin": {"location": {"latLng": {"latitude": origin_lat, "longitude": origin_lng}}},
            "destination": {"location": {"latLng": {"latitude": destination_lat, "longitude": destination_lng}}},
            "travelMode": google_mode,
            "languageCode": "zh-CN",
            "units": "METRIC",
        },
        {
            "X-Goog-Api-Key": GOOGLE_MAPS_API_KEY,
            "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline",
        },
    )
    route = next(iter(result.get("routes", [])), None)
    if not route:
        raise RuntimeError("Google route returned no route")
    encoded = (route.get("polyline") or {}).get("encodedPolyline", "")
    geometry = decode_google_polyline(encoded) if encoded else []
    if len(geometry) < 2:
        raise RuntimeError("Google route returned no geometry")
    distance_meters = int(route.get("distanceMeters") or 0) or None
    duration_seconds = parse_google_duration(route.get("duration"))
    return {
        "provider": "google",
        "geometry": geometry,
        "coord_system": "wgs84",
        "geometry_format": "latlng_json",
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "distance_text": format_distance(distance_meters),
        "duration_text": format_duration(duration_seconds),
        "status": "fresh",
        "error_message": "",
    }


def dedupe_geometry(points):
    geometry = []
    for point in points:
        if not geometry or geometry[-1] != point:
            geometry.append(point)
    return geometry


def amap_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode):
    if travel_mode not in ("walk", "drive"):
        raise RuntimeError(f"Amap route mode not supported: {travel_mode}")
    origin_gcj_lat, origin_gcj_lng = wgs84_to_gcj02(origin_lat, origin_lng)
    destination_gcj_lat, destination_gcj_lng = wgs84_to_gcj02(destination_lat, destination_lng)
    result = amap_request(
        "direction/walking" if travel_mode == "walk" else "direction/driving",
        {
            "origin": f"{origin_gcj_lng},{origin_gcj_lat}",
            "destination": f"{destination_gcj_lng},{destination_gcj_lat}",
            "extensions": "base",
        },
    )
    route = result.get("route") or {}
    path = next(iter(route.get("paths", [])), None)
    if not path:
        raise RuntimeError("Amap route returned no route")
    points = []
    for step in path.get("steps", []):
        for item in str(step.get("polyline", "")).split(";"):
            if not item or "," not in item:
                continue
            lng_text, lat_text = item.split(",", 1)
            points.append([float(lat_text), float(lng_text)])
    geometry = dedupe_geometry(points)
    if len(geometry) < 2:
        raise RuntimeError("Amap route returned no geometry")
    distance_meters = int(float(path.get("distance") or 0)) or None
    duration_seconds = int(float(path.get("duration") or 0)) or None
    return {
        "provider": "amap",
        "geometry": geometry,
        "coord_system": "gcj02",
        "geometry_format": "latlng_json",
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "distance_text": format_distance(distance_meters),
        "duration_text": format_duration(duration_seconds),
        "status": "fresh",
        "error_message": "",
    }


def tencent_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode):
    if travel_mode not in ("walk", "drive"):
        raise RuntimeError(f"Tencent route mode not supported: {travel_mode}")
    origin_gcj_lat, origin_gcj_lng = wgs84_to_gcj02(origin_lat, origin_lng)
    destination_gcj_lat, destination_gcj_lng = wgs84_to_gcj02(
        destination_lat, destination_lng
    )
    result = tencent_request(
        f"direction/v1/{'walking' if travel_mode == 'walk' else 'driving'}/",
        {
            "from": f"{origin_gcj_lat},{origin_gcj_lng}",
            "to": f"{destination_gcj_lat},{destination_gcj_lng}",
        },
    )
    routes = (result.get("result") or {}).get("routes") or []
    route = routes[0] if routes else None
    if not route:
        raise RuntimeError("Tencent route returned no route")
    geometry = decode_tencent_polyline(route.get("polyline") or [])
    if len(geometry) < 2:
        raise RuntimeError("Tencent route returned no geometry")
    distance_meters = int(route.get("distance") or 0) or None
    duration_minutes = route.get("duration")
    duration_seconds = (
        int(float(duration_minutes) * 60) if duration_minutes is not None else None
    )
    return {
        "provider": "tencent",
        "geometry": geometry,
        "coord_system": "gcj02",
        "geometry_format": "latlng_json",
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "distance_text": format_distance(distance_meters),
        "duration_text": format_duration(duration_seconds),
        "status": "fresh",
        "error_message": "",
    }


def fallback_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode, error_message="", duration_text=""):
    distance_meters = haversine_meters(origin_lat, origin_lng, destination_lat, destination_lng)
    if travel_mode == "flight":
        geometry = great_circle_geometry(origin_lat, origin_lng, destination_lat, destination_lng)
        geometry_format = "great_circle"
        status = "fresh"
    else:
        geometry = [[origin_lat, origin_lng], [destination_lat, destination_lng]]
        geometry_format = "latlng_json"
        status = "failed" if error_message else "fallback"
    return {
        "provider": "manual",
        "geometry": geometry,
        "coord_system": "wgs84",
        "geometry_format": geometry_format,
        "distance_meters": distance_meters,
        "duration_seconds": None,
        "distance_text": format_distance(distance_meters),
        "duration_text": duration_text,
        "status": status,
        "error_message": str(error_message)[:500],
    }


def route_payload(provider, origin_lat, origin_lng, destination_lat, destination_lng, travel_mode, duration_text=""):
    if travel_mode == "flight":
        return fallback_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode, duration_text=duration_text)
    if provider == "google":
        return google_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode)
    if provider == "amap":
        return amap_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode)
    if provider == "tencent":
        return tencent_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode)
    raise RuntimeError(f"Route provider not supported: {provider}")


def upsert_route_segment(db, slug, link_type, link_id, provider, travel_mode, origin_lat, origin_lng, destination_lat, destination_lng, duration_text=""):
    fingerprint = route_fingerprint(provider, travel_mode, origin_lat, origin_lng, destination_lat, destination_lng)
    trip_id = trip_id_for_slug(db, slug)
    if not trip_id:
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    existing = db.execute(
        """SELECT * FROM route_segments
        WHERE trip_id = ? AND link_type = ? AND link_id = ?""",
        (trip_id, link_type, link_id),
    ).fetchone()
    if existing and existing["request_fingerprint"] == fingerprint and existing["expires_at"] > now and existing["status"] == "fresh":
        return dict(existing)
    try:
        payload = route_payload(provider, origin_lat, origin_lng, destination_lat, destination_lng, travel_mode, duration_text)
    except Exception as error:
        payload = fallback_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode, str(error), duration_text)
    segment_id = existing["id"] if existing else f"route-{uuid.uuid4().hex[:12]}"
    geometry = [
        [float(point[1]), float(point[0])]
        for point in (payload.get("geometry") or [])
        if isinstance(point, (list, tuple)) and len(point) >= 2
    ]
    stored_status = {"failed": "error", "fallback": "stale"}.get(payload["status"], payload["status"])
    if stored_status not in {"fresh", "stale", "error"}:
        stored_status = "fresh"
    db.execute(
        """INSERT INTO route_segments
        (id, trip_id, link_type, link_id, provider, travel_mode, origin_lat, origin_lng, destination_lat, destination_lng,
        request_fingerprint, geometry, coord_system, distance_meters, duration_seconds,
        distance_text, duration_text, status, expires_at, error_message, requested_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(trip_id, link_type, link_id) DO UPDATE SET
        id=excluded.id,
        provider=excluded.provider,
        travel_mode=excluded.travel_mode,
        origin_lat=excluded.origin_lat,
        origin_lng=excluded.origin_lng,
        destination_lat=excluded.destination_lat,
        destination_lng=excluded.destination_lng,
        request_fingerprint=excluded.request_fingerprint,
        geometry=excluded.geometry,
        coord_system=excluded.coord_system,
        distance_meters=excluded.distance_meters,
        duration_seconds=excluded.duration_seconds,
        distance_text=excluded.distance_text,
        duration_text=excluded.duration_text,
        status=excluded.status,
        expires_at=excluded.expires_at,
        error_message=excluded.error_message,
        requested_at=excluded.requested_at""",
        (
            segment_id,
            trip_id,
            link_type,
            link_id,
            payload["provider"],
            travel_mode,
            origin_lat,
            origin_lng,
            destination_lat,
            destination_lng,
            fingerprint,
            json.dumps(geometry, ensure_ascii=False, separators=(",", ":")),
            payload["coord_system"],
            payload["distance_meters"],
            payload["duration_seconds"],
            payload["distance_text"],
            payload["duration_text"],
            stored_status,
            now + datetime.timedelta(seconds=ROUTE_CACHE_TTL),
            payload["error_message"],
            now,
        ),
    )
    return db.execute(
        "SELECT * FROM route_segments WHERE trip_id = ? AND link_type = ? AND link_id = ?",
        (trip_id, link_type, link_id),
    ).fetchone()


def refresh_route_segments(db, slug):
    trip = trip_row(db, slug)
    provider = (trip["map_provider"] if trip else "google") or "google"
    trip_id = trip["id"] if trip else None
    if not trip_id:
        return
    edges = db.execute(
        """SELECT e.id, e.transport_type, e.source_anchor, e.target_anchor,
        source.lat AS source_lat, source.lng AS source_lng,
        source.departure_lat AS source_departure_lat, source.departure_lng AS source_departure_lng,
        source.arrival_lat AS source_arrival_lat, source.arrival_lng AS source_arrival_lng,
        target.lat AS target_lat, target.lng AS target_lng,
        target.departure_lat AS target_departure_lat, target.departure_lng AS target_departure_lng,
        target.arrival_lat AS target_arrival_lat, target.arrival_lng AS target_arrival_lng
        FROM edges e
        JOIN nodes source ON source.id = e.source_node_id
        JOIN nodes target ON target.id = e.target_node_id
        WHERE e.trip_id = ? AND e.deleted_at IS NULL AND e.display_status != 'hidden'""",
        (trip_id,),
    ).fetchall()
    for edge in edges:
        source_lat, source_lng = edge_anchor_point(edge, "source", edge["source_anchor"])
        target_lat, target_lng = edge_anchor_point(edge, "target", edge["target_anchor"])
        segment = upsert_route_segment(
            db,
            slug,
            "edge",
            edge["id"],
            provider,
            route_mode(edge["transport_type"]),
            source_lat,
            source_lng,
            target_lat,
            target_lng,
            "",
        )

    transports = db.execute(
        """SELECT id, transport_mode, departure_lat, departure_lng, arrival_lat, arrival_lng, duration_seconds
        FROM nodes
        WHERE trip_id = ? AND type = 'transport' AND deleted_at IS NULL
        AND departure_lat IS NOT NULL AND departure_lng IS NOT NULL
        AND arrival_lat IS NOT NULL AND arrival_lng IS NOT NULL""",
        (trip_id,),
    ).fetchall()
    for node in transports:
        upsert_route_segment(
            db,
            slug,
            "transport_node",
            node["id"],
            provider,
            route_mode(node["transport_mode"]),
            node["departure_lat"],
            node["departure_lng"],
            node["arrival_lat"],
            node["arrival_lng"],
            format_duration(node.get("duration_seconds")),
        )

    refresh_lodging_route_segments(db, slug, provider)

    db.execute(
        """DELETE FROM route_segments
        WHERE trip_id = ? AND link_type = 'edge'
        AND link_id NOT IN (SELECT id FROM edges WHERE trip_id = ? AND deleted_at IS NULL)""",
        (trip_id, trip_id),
    )
    db.execute(
        """DELETE FROM route_segments
        WHERE trip_id = ? AND link_type = 'edge'
        AND link_id IN (SELECT id FROM edges WHERE trip_id = ? AND display_status = 'hidden')""",
        (trip_id, trip_id),
    )
    db.execute(
        """DELETE FROM route_segments
        WHERE trip_id = ? AND link_type = 'transport_node'
        AND link_id NOT IN (SELECT id FROM nodes WHERE trip_id = ? AND type = 'transport' AND deleted_at IS NULL)""",
        (trip_id, trip_id),
    )


def refresh_lodging_route_segments(db, slug, provider):
    trip_id = trip_id_for_slug(db, slug)
    if not trip_id:
        return
    nodes = list(db.execute(
        """SELECT id, title, type, day, start_date AS date, start_time AS time,
        end_date, end_time,
        lat, lng, transport_mode, departure_lat, departure_lng, arrival_lat, arrival_lng,
        arrival_time, arrival_date
        FROM nodes_with_day
        WHERE trip_id = ? AND deleted_at IS NULL
        AND status != 'unscheduled' AND COALESCE(day, 0) > 0
        AND start_time IS NOT NULL AND type != 'hotel'""",
        (trip_id,),
    ))
    nodes.sort(key=lambda node: (event_entry_absolute(node), event_exit_absolute(node), node["title"]))

    first_by_day = {}
    last_by_day = {}
    for node in nodes:
        entry_day = event_entry_day(node)
        exit_day = event_exit_day(node)
        if entry_day > 0:
            current = first_by_day.get(entry_day)
            if current is None or event_entry_absolute(node) < event_entry_absolute(current):
                first_by_day[entry_day] = node
        if exit_day > 0:
            current = last_by_day.get(exit_day)
            if current is None or event_exit_absolute(node) > event_exit_absolute(current):
                last_by_day[exit_day] = node

    stays = db.execute(
        """SELECT s.id AS stay_id, sw.check_in_day, sw.check_out_day,
        l.id AS lodging_id, l.lat AS lodging_lat, l.lng AS lodging_lng
        FROM stays s
        JOIN stays_with_day sw ON sw.id = s.id
        JOIN lodgings l ON l.id = s.lodging_id AND l.trip_id = s.trip_id
        WHERE s.trip_id = ? AND s.status != 'cancelled' AND s.deleted_at IS NULL""",
        (trip_id,),
    ).fetchall()

    generated_ids = []

    def add_lodging_connection(kind, day, stay, node, source_point, target_point):
        distance_meters = haversine_meters(source_point[0], source_point[1], target_point[0], target_point[1])
        if distance_meters < 80 or distance_meters > MAX_LODGING_CONNECTION_METERS:
            return
        link_id = lodging_connection_id(kind, day, stay["stay_id"], stay["lodging_id"], node["id"])
        transport_type = default_connection_transport_type(source_point, target_point)
        upsert_route_segment(
            db,
            slug,
            "lodging_connection",
            link_id,
            provider,
            route_mode(transport_type),
            source_point[0],
            source_point[1],
            target_point[0],
            target_point[1],
        )
        generated_ids.append(link_id)

    for stay in stays:
        check_in_day = int(stay["check_in_day"] or 0)
        check_out_day = int(stay["check_out_day"] or 0)
        if check_in_day <= 0 or check_out_day <= check_in_day:
            continue
        lodging_point = (float(stay["lodging_lat"]), float(stay["lodging_lng"]))

        for day in range(check_in_day + 1, check_out_day + 1):
            first = first_by_day.get(day)
            if not first:
                continue
            add_lodging_connection(
                "start",
                day,
                stay,
                first,
                lodging_point,
                node_anchor_point(first, event_entry_anchor(first)),
            )

        for day in range(check_in_day, check_out_day):
            last = last_by_day.get(day)
            if not last:
                continue
            add_lodging_connection(
                "end",
                day,
                stay,
                last,
                node_anchor_point(last, event_exit_anchor(last)),
                lodging_point,
            )

    if generated_ids:
        placeholders = ",".join("?" for _ in generated_ids)
        db.execute(
            f"""DELETE FROM route_segments
            WHERE trip_id = ? AND link_type = 'lodging_connection'
            AND link_id NOT IN ({placeholders})""",
            (trip_id, *generated_ids),
        )
    else:
        db.execute(
            "DELETE FROM route_segments WHERE trip_id = ? AND link_type = 'lodging_connection'",
            (trip_id,),
        )


def refresh_edge_route(db, slug, edge_id):
    trip = trip_row(db, slug)
    provider = (trip["map_provider"] if trip else "google") or "google"
    trip_id = trip["id"] if trip else None
    if not trip_id:
        return None
    edge = db.execute(
        """SELECT e.id, e.transport_type, e.display_status, e.source_anchor, e.target_anchor,
        source.lat AS source_lat, source.lng AS source_lng,
        source.departure_lat AS source_departure_lat, source.departure_lng AS source_departure_lng,
        source.arrival_lat AS source_arrival_lat, source.arrival_lng AS source_arrival_lng,
        target.lat AS target_lat, target.lng AS target_lng,
        target.departure_lat AS target_departure_lat, target.departure_lng AS target_departure_lng,
        target.arrival_lat AS target_arrival_lat, target.arrival_lng AS target_arrival_lng
        FROM edges e
        JOIN nodes source ON source.id = e.source_node_id
        JOIN nodes target ON target.id = e.target_node_id
        WHERE e.trip_id = ? AND e.id = ?""",
        (trip_id, edge_id),
    ).fetchone()
    if not edge:
        return None
    if edge["display_status"] == "hidden":
        db.execute(
            "DELETE FROM route_segments WHERE trip_id = ? AND link_type = 'edge' AND link_id = ?",
            (trip_id, edge_id),
        )
        return None
    source_lat, source_lng = edge_anchor_point(edge, "source", edge["source_anchor"])
    target_lat, target_lng = edge_anchor_point(edge, "target", edge["target_anchor"])
    segment = upsert_route_segment(
        db,
        slug,
        "edge",
        edge["id"],
        provider,
        route_mode(edge["transport_type"]),
        source_lat,
        source_lng,
        target_lat,
        target_lng,
        "",
    )
    return segment


def invalidate_node_routes(db, slug, node_id):
    trip_id = trip_id_for_slug(db, slug)
    if not trip_id:
        return
    db.execute(
        """DELETE FROM route_segments
        WHERE trip_id = ? AND (
            (link_type = 'transport_node' AND link_id = ?)
            OR (link_type = 'edge' AND link_id IN (
                SELECT id FROM edges WHERE trip_id = ? AND (source_node_id = ? OR target_node_id = ?)
            ))
            OR link_type = 'lodging_connection'
        )""",
        (trip_id, node_id, trip_id, node_id, node_id),
    )


def amap_text(value):
    return value if isinstance(value, str) else ""


def nominatim_search(query):
    results = nominatim_request(
        "search",
        {"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 6, "accept-language": "zh-CN,en"},
    )
    return [
        {
            "name": item.get("name") or item["display_name"].split(",")[0],
            "display_name": item["display_name"],
            "lat": float(item["lat"]),
            "lng": float(item["lon"]),
            "city": next(
                (
                    item.get("address", {}).get(key)
                    for key in ("city", "town", "village", "municipality", "county", "state")
                    if item.get("address", {}).get(key)
                ),
                "",
            ),
            "provider": "osm",
            "coord_system": "wgs84",
        }
        for item in results
    ]


def photon_display_name(properties):
    return ", ".join(
        dict.fromkeys(
            str(properties.get(key, "")).strip()
            for key in ("name", "street", "city", "county", "state", "country")
            if str(properties.get(key, "")).strip()
        )
    )


def photon_search(query):
    result = json_request("https://photon.komoot.io/api/", {"q": query, "limit": 6, "lang": "en"})
    payload = []
    for feature in result.get("features", []):
        properties = feature.get("properties", {})
        coordinates = feature.get("geometry", {}).get("coordinates", [])
        if len(coordinates) < 2:
            continue
        payload.append(
            {
                "name": properties.get("name") or properties.get("city") or query,
                "display_name": photon_display_name(properties),
                "lat": float(coordinates[1]),
                "lng": float(coordinates[0]),
                "city": properties.get("city") or properties.get("county") or properties.get("state") or "",
                "provider": "osm",
                "coord_system": "wgs84",
            }
        )
    return payload


def overseas_search(query):
    if OVERSEAS_GEOCODE_PROVIDER == "photon":
        return photon_search(query)
    try:
        return nominatim_search(query)
    except Exception:
        return photon_search(query)


def overseas_reverse(lat, lng):
    if OVERSEAS_GEOCODE_PROVIDER != "photon":
        try:
            item = nominatim_request(
                "reverse",
                {"lat": lat, "lon": lng, "format": "jsonv2", "addressdetails": 1, "accept-language": "zh-CN,en"},
            )
            address = item.get("address", {})
            city = next((address.get(key) for key in ("city", "town", "village", "municipality", "county", "state") if address.get(key)), "")
            return {"display_name": item.get("display_name", ""), "city": city, "provider": "osm", "coord_system": "wgs84"}
        except Exception:
            pass
    result = json_request("https://photon.komoot.io/reverse", {"lat": lat, "lon": lng, "lang": "en"})
    feature = next(iter(result.get("features", [])), {})
    properties = feature.get("properties", {})
    return {
        "display_name": photon_display_name(properties),
        "city": properties.get("city") or properties.get("county") or properties.get("state") or "",
        "provider": "osm",
        "coord_system": "wgs84",
    }


@app.get("/api/geocode/search")
def hybrid_geocode_search():
    query = request.args.get("q", "").strip()
    provider = request.args.get("provider", "google").strip().lower()
    region_code = request.args.get("region", "").strip()
    bias_lat = request.args.get("lat", "").strip()
    bias_lng = request.args.get("lng", "").strip()
    try:
        bias_lat_value = float(bias_lat) if bias_lat else None
        bias_lng_value = float(bias_lng) if bias_lng else None
    except ValueError:
        bias_lat_value = None
        bias_lng_value = None
    if len(query) < 2:
        return jsonify([])
    try:
        bypass_cache = should_bypass_cache()
        if provider == "amap":
            def load_amap_results():
                return amap_request(
                    "place/text",
                    {"keywords": query, "offset": 6, "page": 1, "extensions": "base"},
                ).get("pois", [])

            results = load_amap_results() if bypass_cache else cached_geocode(
                ("search", "amap", query.casefold()),
                GEOCODE_CACHE_TTL,
                load_amap_results,
            )
            payload = []
            for item in results:
                location = amap_text(item.get("location"))
                if not location or "," not in location:
                    continue
                lng, lat = (float(part) for part in location.split(",", 1))
                lat, lng = gcj02_to_wgs84(lat, lng)
                city = amap_text(item.get("cityname")) or amap_text(item.get("pname"))
                address = amap_text(item.get("address"))
                payload.append(
                    {
                        "name": amap_text(item.get("name")),
                        "display_name": " · ".join(part for part in (city, address) if part),
                        "lat": lat,
                        "lng": lng,
                        "city": city,
                        "provider": "amap",
                        "provider_place_id": amap_text(item.get("id")),
                        "coord_system": "wgs84",
                    }
                )
            return jsonify(payload)

        if provider == "tencent":
            cache_key = (
                "search",
                "tencent",
                query.casefold(),
                round(bias_lat_value, 1) if bias_lat_value is not None else None,
                round(bias_lng_value, 1) if bias_lng_value is not None else None,
            )
            loader = lambda: tencent_text_search(query, bias_lat_value, bias_lng_value, region_code)
            return jsonify(loader() if bypass_cache else cached_geocode(
                cache_key,
                GEOCODE_CACHE_TTL,
                loader,
            ))

        if provider == "google":
            cache_key = (
                "search",
                "google",
                query.casefold(),
                region_code.upper(),
                round(bias_lat_value, 1) if bias_lat_value is not None else None,
                round(bias_lng_value, 1) if bias_lng_value is not None else None,
            )
            loader = lambda: google_text_search(query, bias_lat_value, bias_lng_value, region_code)
            return jsonify(loader() if bypass_cache else cached_geocode(
                cache_key,
                GEOCODE_CACHE_TTL,
                loader,
            ))

        cache_key = ("search", "osm", OVERSEAS_GEOCODE_PROVIDER, query.casefold())
        loader = lambda: overseas_search(query)
        return jsonify(loader() if bypass_cache else cached_geocode(
            cache_key,
            GEOCODE_CACHE_TTL,
            loader,
        ))
    except RuntimeError as error:
        return jsonify({"error": str(error)}), 502
    except Exception:
        return jsonify({"error": "地点搜索服务暂时不可用"}), 502


@app.get("/api/geocode/reverse")
def hybrid_geocode_reverse():
    try:
        lat = float(request.args["lat"])
        lng = float(request.args["lng"])
        provider = request.args.get("provider", "google").strip().lower()
        cache_key = ("reverse", provider, round(lat, 4), round(lng, 4))
        if provider == "amap":
            gcj_lat, gcj_lng = wgs84_to_gcj02(lat, lng)
            item = cached_geocode(
                cache_key,
                REVERSE_CACHE_TTL,
                lambda: amap_request(
                    "geocode/regeo",
                    {"location": f"{gcj_lng},{gcj_lat}", "extensions": "base"},
                ).get("regeocode", {}),
            )
            component = item.get("addressComponent", {})
            city = amap_text(component.get("city")) or amap_text(component.get("province"))
            return jsonify(
                {
                    "display_name": amap_text(item.get("formatted_address")),
                    "city": city,
                    "provider": "amap",
                    "coord_system": "wgs84",
                }
            )

        if provider == "tencent":
            return jsonify(cached_geocode(
                cache_key,
                REVERSE_CACHE_TTL,
                lambda: tencent_reverse(lat, lng),
            ))

        if provider == "google":
            return jsonify(cached_geocode(
                cache_key,
                REVERSE_CACHE_TTL,
                lambda: google_reverse(lat, lng),
            ))

        return jsonify(cached_geocode(
            ("reverse", provider, OVERSEAS_GEOCODE_PROVIDER, round(lat, 4), round(lng, 4)),
            REVERSE_CACHE_TTL,
            lambda: overseas_reverse(lat, lng),
        ))
    except (KeyError, ValueError):
        return jsonify({"error": "无效坐标"}), 400
    except RuntimeError as error:
        return jsonify({"error": str(error)}), 502
    except Exception:
        return jsonify({"error": "地址查询服务暂时不可用"}), 502


def local_upload_filename(url):
    parsed = urlparse(str(url).strip())
    if parsed.scheme or parsed.netloc:
        return None
    path = unquote(parsed.path)
    if not path.startswith("/uploads/"):
        return None
    filename = path.removeprefix("/uploads/")
    if not filename or "/" in filename or "\\" in filename:
        return None
    if Path(filename).suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
        return None
    return filename


def local_upload_referenced(db, url):
    filename = url.removeprefix("/uploads/") if url.startswith("/uploads/") else url
    row = db.execute(
        """SELECT 1 FROM attachments
        WHERE deleted_at IS NULL
        AND (
            storage_key = ? OR storage_key = ?
            OR storage_key LIKE ? OR storage_key LIKE ?
        )
        LIMIT 1""",
        (url, filename, f"{url}#%", f"{filename}#%"),
    ).fetchone()
    return bool(row)


def delete_local_upload(url):
    filename = local_upload_filename(url)
    if not filename:
        return False
    upload_root = UPLOAD_DIR.resolve()
    target = (upload_root / filename).resolve()
    try:
        target.relative_to(upload_root)
    except ValueError:
        return False
    targets = [target]
    if filename.endswith("-1280.webp"):
        stem = filename.removesuffix("-1280.webp")
        targets.extend(upload_root / f"{stem}-{size}.webp" for size in (320, 640))
    deleted = False
    for candidate in targets:
        if not candidate.is_file():
            continue
        try:
            candidate.unlink()
            deleted = True
        except OSError as error:
            app.logger.warning("Failed to delete upload %s: %s", candidate.name, error)
    return deleted


def save_image_variants(image, slug):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{slug}-{uuid.uuid4().hex}"
    with Image.open(image.stream) as opened:
        opened.seek(0)
        source = ImageOps.exif_transpose(opened)
        if source.mode not in {"RGB", "RGBA"}:
            source = source.convert("RGBA" if "transparency" in source.info else "RGB")
        for max_width in (320, 640, 1280):
            rendered = source.copy()
            rendered.thumbnail((max_width, max_width * 2), Image.Resampling.LANCZOS)
            rendered.save(
                UPLOAD_DIR / f"{stem}-{max_width}.webp",
                format="WEBP",
                quality=82,
                method=6,
            )
    return f"/uploads/{stem}-1280.webp"


def delete_unreferenced_uploads(urls):
    deleted = []
    with connection() as db:
        for url in sorted(set(urls)):
            if local_upload_filename(url) and not local_upload_referenced(db, url):
                if delete_local_upload(url):
                    deleted.append(url)
    return deleted


@app.post("/api/trips/<slug>/images")
def upload_trip_image(slug):
    with connection() as db:
        if not db.execute("SELECT 1 FROM trips WHERE slug = ?", (slug,)).fetchone():
            return jsonify({"error": "Trip not found"}), 404

    image = request.files.get("image")
    if not image or not image.filename:
        return jsonify({"error": "请选择图片文件"}), 400

    extension = Path(secure_filename(image.filename)).suffix.lower()
    if extension not in ALLOWED_IMAGE_EXTENSIONS:
        return jsonify({"error": "仅支持 JPG、PNG、WebP 或 GIF 图片"}), 400

    try:
        url = save_image_variants(image, slug)
    except (OSError, ValueError) as error:
        app.logger.warning("Failed to process upload %s: %s", image.filename, error)
        return jsonify({"error": "图片无法读取或格式不受支持"}), 400
    return jsonify({"url": url}), 201


@app.delete("/api/trips/<slug>/images")
def delete_trip_image(slug):
    payload = request.get_json(silent=True) or {}
    url = str(payload.get("url", "")).strip()
    if not local_upload_filename(url):
        return jsonify({"error": "只能删除本项目上传的图片"}), 400

    with connection() as db:
        if not db.execute("SELECT 1 FROM trips WHERE slug = ?", (slug,)).fetchone():
            return jsonify({"error": "Trip not found"}), 404
        if local_upload_referenced(db, url):
            return jsonify({"deleted": False})

    return jsonify({"deleted": delete_local_upload(url)})


@app.get("/api/trips/<slug>/attachments")
def list_trip_attachments(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "\u65e0\u6743\u8bbf\u95ee\u8be5\u884c\u7a0b"}), 403
        conditions = ["trip_id = ?", "deleted_at IS NULL"]
        params = [trip["id"]]
        owner_type = request.args.get("owner_type", "").strip()
        owner_id = request.args.get("owner_id", "").strip()
        if owner_type:
            conditions.append("owner_type = ?")
            params.append(owner_type)
        if owner_id:
            conditions.append("owner_id = ?")
            params.append(owner_id)
        rows = db.execute(
            f"""SELECT * FROM attachments
            WHERE {' AND '.join(conditions)}
            ORDER BY sort_order, created_at, id""",
            tuple(params),
        ).fetchall()
    return jsonify([attachment_api(row) for row in rows])


@app.post("/api/trips/<slug>/attachments")
def upload_trip_attachment(slug):
    owner_type = request.form.get("owner_type", "trip").strip() or "trip"
    owner_id = request.form.get("owner_id", "").strip()
    caption = request.form.get("caption", "").strip()[:300]
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        if owner_type not in {"trip", "node", "lodging", "stay", "expense"}:
            return jsonify({"error": "\u9644\u4ef6\u5f52\u5c5e\u7c7b\u578b\u65e0\u6548"}), 400
        if owner_type == "trip":
            owner_id = trip["id"]
        if not owner_id:
            return jsonify({"error": "\u8bf7\u6307\u5b9a\u9644\u4ef6\u5f52\u5c5e\u9879\u76ee"}), 400
        if not attachment_owner_exists(db, trip["id"], owner_type, owner_id):
            return jsonify({"error": "Attachment owner not found"}), 404
        member = actor_member(db, trip["id"])
        trip_id = trip["id"]
        uploaded_by_member_id = member["id"] if member else None

    file = request.files.get("file") or request.files.get("attachment")
    if not file or not file.filename:
        return jsonify({"error": "\u8bf7\u9009\u62e9\u6587\u4ef6"}), 400
    original_name = Path(file.filename).name
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
        return jsonify({"error": "\u4e0d\u652f\u6301\u7684\u6587\u4ef6\u7c7b\u578b"}), 400
    kind = "image" if extension in ALLOWED_IMAGE_EXTENSIONS else "pdf" if extension == ".pdf" else "file"
    mime_type = file.mimetype or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    size_bytes = 0

    try:
        if kind == "image":
            url = save_image_variants(file, slug)
            size_bytes = 0
        else:
            data = file.read(MAX_ATTACHMENT_BYTES + 1)
            if len(data) > MAX_ATTACHMENT_BYTES:
                return jsonify({"error": "\u9644\u4ef6\u4e0d\u80fd\u8d85\u8fc7 20 MB"}), 413
            if not data:
                return jsonify({"error": "\u6587\u4ef6\u4e3a\u7a7a"}), 400
            attachment_dir = UPLOAD_DIR / "attachments"
            attachment_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{slug}-{uuid.uuid4().hex}{extension}"
            target = attachment_dir / filename
            target.write_bytes(data)
            url = f"/uploads/attachments/{filename}"
            size_bytes = len(data)
    except (OSError, ValueError) as error:
        app.logger.warning("Failed to process attachment %s: %s", original_name, error)
        return jsonify({"error": "\u6587\u4ef6\u65e0\u6cd5\u8bfb\u53d6\u6216\u683c\u5f0f\u4e0d\u53d7\u652f\u6301"}), 400

    attachment_id = f"att-{uuid.uuid4().hex[:12]}"
    try:
        with connection() as db:
            next_order = db.execute(
                """SELECT COALESCE(MAX(sort_order), -1) + 1 AS value
                FROM attachments WHERE trip_id = ? AND owner_type = ? AND owner_id = ?
                  AND deleted_at IS NULL""",
                (trip_id, owner_type, owner_id),
            ).fetchone()["value"]
            db.execute(
                """INSERT INTO attachments
                (id, trip_id, owner_type, owner_id, kind, storage_key, original_name,
                 mime_type, size_bytes, caption, sort_order, uploaded_by_member_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    attachment_id,
                    trip_id,
                    owner_type,
                    owner_id,
                    kind,
                    url,
                    original_name,
                    mime_type,
                    size_bytes,
                    caption,
                    int(next_order),
                    uploaded_by_member_id,
                ),
            )
            row = db.execute(
                "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
            ).fetchone()
    except Exception:
        delete_attachment_file(url)
        raise
    return jsonify(attachment_api(row)), 201


@app.delete("/api/trips/<slug>/attachments/<attachment_id>")
def delete_trip_attachment(slug, attachment_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        existing = db.execute(
            """SELECT * FROM attachments
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (attachment_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Attachment not found"}), 404
        db.execute(
            """UPDATE attachments SET deleted_at = now(), updated_at = now()
            WHERE id = ? AND trip_id = ?""",
            (attachment_id, trip["id"]),
        )
        still_used = db.execute(
            """SELECT 1 FROM attachments
            WHERE storage_key = ? AND deleted_at IS NULL LIMIT 1""",
            (existing["storage_key"],),
        ).fetchone()
        storage_key = existing["storage_key"]
    if not still_used:
        delete_attachment_file(storage_key)
    return "", 204


@app.get("/uploads/<path:filename>")
def uploaded_image(filename):
    return send_from_directory(UPLOAD_DIR, filename)


MAP_PROVIDER_IDS = {"amap", "apple", "baidu", "google", "manual", "tencent", "osm", "photon"}
TRANSPORT_MODES = {"flight", "high_speed_rail", "train", "car", "bus", "subway", "ferry", "other"}


def normalize_provider(value, default="manual"):
    provider = str(value or "").strip().lower()
    return provider if provider in MAP_PROVIDER_IDS else default


def normalize_transport_mode(value):
    mode = str(value or "").strip().lower()
    if not mode:
        return None
    return mode if mode in TRANSPORT_MODES else "other"


def parse_duration_seconds(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return max(0, int(value)) or None
    text = str(value).strip()
    if not text:
        return None
    match = re.fullmatch(r"(\d+):(\d{2})(?::(\d{2}))?", text)
    if match:
        hours = int(match.group(1))
        minutes = int(match.group(2))
        seconds = int(match.group(3) or 0)
        return hours * 3600 + minutes * 60 + seconds or None
    days = re.search(r"(\d+(?:\.\d+)?)\s*(?:天|d|D)", text)
    hours = re.search(r"(\d+(?:\.\d+)?)\s*(?:小时|时|h|H)", text)
    minutes = re.search(r"(\d+(?:\.\d+)?)\s*(?:分钟|分|m|M)", text)
    seconds = re.search(r"(\d+(?:\.\d+)?)\s*(?:秒|s|S)", text)
    if not any((days, hours, minutes, seconds)):
        return None
    total = 0.0
    if days:
        total += float(days.group(1)) * 86400
    if hours:
        total += float(hours.group(1)) * 3600
    if minutes:
        total += float(minutes.group(1)) * 60
    if seconds:
        total += float(seconds.group(1))
    return int(total) or None


def duration_between(start_date, start_time, end_date, end_time):
    if not all((start_date, start_time, end_date, end_time)):
        return None
    try:
        start = datetime.datetime.fromisoformat(f"{date_text(start_date)}T{human_time(start_time)}")
        end = datetime.datetime.fromisoformat(f"{date_text(end_date)}T{human_time(end_time)}")
    except ValueError:
        return None
    seconds = int((end - start).total_seconds())
    return seconds if seconds > 0 else None


def node_payload(payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    required = ("title", "type", "lat", "lng", "status")
    if any(source.get(key) in (None, "") for key in required):
        raise ValueError("Missing required node fields")
    raw_node_type = str(source.get("type") or "").strip()
    node_type = normalize_node_type(raw_node_type)
    is_hotel_node = raw_node_type == "hotel" or (
        not raw_node_type and is_hotel_like(source.get("title"))
    )
    activity_subtype = (
        None
        if node_type == "transport"
        else "other" if is_hotel_node else normalize_activity_subtype(raw_node_type, source.get("activity_subtype"))
    )
    status = str(source["status"]).strip()
    is_unscheduled_point = node_type != "transport" and status == "unscheduled"
    if node_type == "transport" and status == "unscheduled":
        status = "planned"
    if status not in {"planned", "ongoing", "completed", "unscheduled", "cancelled"}:
        raise ValueError("Unsupported node status")

    raw_date = source.get("date") if source.get("date") not in (None, "") else source.get("start_date")
    raw_time = source.get("time") if source.get("time") not in (None, "") else source.get("start_time")
    raw_end_date = source.get("end_date") if source.get("end_date") not in (None, "") else source.get("arrival_date")
    raw_end_time = source.get("end_time") if source.get("end_time") not in (None, "") else source.get("arrival_time")
    if raw_end_date in (None, ""):
        raw_end_date = raw_date
    if raw_end_time in (None, ""):
        raw_end_time = raw_time
    if not is_unscheduled_point and (raw_date in (None, "") or raw_time in (None, "")):
        raise ValueError("Missing required schedule fields")

    start_date = None if is_unscheduled_point else parse_date_value(raw_date)
    start_time = None if is_unscheduled_point else parse_time_value(raw_time)
    end_date = None if is_unscheduled_point else parse_date_value(raw_end_date)
    end_time = None if is_unscheduled_point else parse_time_value(raw_end_time)
    if not is_unscheduled_point and (start_date is None or start_time is None or end_date is None or end_time is None):
        raise ValueError("Invalid node schedule")

    duration_seconds = parse_duration_seconds(source.get("duration"))
    if duration_seconds is None:
        duration_seconds = parse_duration_seconds(source.get("duration_seconds"))
    if duration_seconds is None:
        duration_seconds = duration_between(start_date, start_time, end_date, end_time)

    lat = float(source["lat"])
    lng = float(source["lng"])
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError("Invalid node coordinates")
    coord_system = str(source.get("coord_system", "wgs84")).strip().lower() or "wgs84"
    if coord_system not in {"wgs84", "gcj02", "bd09"}:
        coord_system = "wgs84"
    image_source = (
        payload
        if existing is not None and any(key in payload for key in ("image_url", "image_urls"))
        else source
    )
    image_urls = image_urls_from_source(image_source)

    fields = {
        "title": str(source["title"]).strip(),
        "description": str(source.get("description", "")).strip(),
        "type": node_type,
        "activity_subtype": activity_subtype,
        "start_date": start_date,
        "start_time": start_time,
        "end_date": end_date,
        "end_time": end_time,
        "timezone": str(source.get("timezone", "")).strip() or None,
        "city": str(source.get("city", "")).strip(),
        "address": str(source.get("address", "")).strip(),
        "lat": lat,
        "lng": lng,
        "status": status,
        "transport_mode": normalize_transport_mode(source.get("transport_mode")),
        "departure_place": str(source.get("departure_place", "")).strip(),
        "arrival_place": str(source.get("arrival_place", "")).strip(),
        "departure_timezone": str(source.get("departure_timezone", "")).strip() or None,
        "arrival_timezone": str(source.get("arrival_timezone", "")).strip() or None,
        "arrival_time": parse_time_value(source.get("arrival_time")),
        "arrival_date": parse_date_value(source.get("arrival_date")),
        "service_number": str(source.get("service_number", "")).strip(),
        "duration_seconds": duration_seconds,
        "departure_lat": float(source["departure_lat"]) if source.get("departure_lat") not in (None, "") else None,
        "departure_lng": float(source["departure_lng"]) if source.get("departure_lng") not in (None, "") else None,
        "arrival_lat": float(source["arrival_lat"]) if source.get("arrival_lat") not in (None, "") else None,
        "arrival_lng": float(source["arrival_lng"]) if source.get("arrival_lng") not in (None, "") else None,
        "place_provider": normalize_provider(source.get("place_provider")),
        "provider_place_id": str(source.get("provider_place_id", "")).strip(),
        "coord_system": coord_system,
        "departure_provider": normalize_provider(source.get("departure_place_provider") or source.get("departure_provider")),
        "departure_provider_place_id": str(source.get("departure_provider_place_id", "")).strip(),
        "arrival_provider": normalize_provider(source.get("arrival_place_provider") or source.get("arrival_provider")),
        "arrival_provider_place_id": str(source.get("arrival_provider_place_id", "")).strip(),
    }
    return fields, image_urls


def lodging_payload(payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    if not str(source.get("name", "")).strip():
        raise ValueError("Missing lodging name")
    if source.get("lat") in (None, "") or source.get("lng") in (None, ""):
        raise ValueError("Missing lodging coordinates")
    image_source = (
        payload
        if existing is not None and any(key in payload for key in ("image_url", "image_urls"))
        else source
    )
    image_urls = image_urls_from_source(image_source)
    lat = float(source["lat"])
    lng = float(source["lng"])
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError("Invalid lodging coordinates")
    coord_system = str(source.get("coord_system", "wgs84")).strip().lower() or "wgs84"
    if coord_system not in {"wgs84", "gcj02", "bd09"}:
        coord_system = "wgs84"
    fields = {
        "name": str(source.get("name", "")).strip(),
        "address": str(source.get("address", "")).strip(),
        "city": str(source.get("city", "")).strip(),
        "lat": lat,
        "lng": lng,
        "timezone": str(source.get("timezone", "")).strip() or None,
        "notes": str(source.get("notes", "")).strip(),
        "place_provider": normalize_provider(source.get("place_provider")),
        "provider_place_id": str(source.get("provider_place_id", "")).strip(),
        "coord_system": coord_system,
    }
    return fields, image_urls


def validate_iso_date(value):
    try:
        datetime.date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise ValueError("Invalid stay date")
    return str(value)


def stay_payload(db, slug, payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    lodging_id = str(source.get("lodging_id", "")).strip()
    if not lodging_id:
        raise ValueError("Missing lodging")
    trip = trip_row(db, slug)
    if not trip:
        raise ValueError("Trip not found")
    if not db.execute(
        "SELECT 1 FROM lodgings WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
        (lodging_id, trip["id"]),
    ).fetchone():
        raise ValueError("Lodging not found")
    check_in_date = parse_date_value(source.get("check_in_date"))
    check_out_date = parse_date_value(source.get("check_out_date"))
    check_in_time = parse_time_value(source.get("check_in_time"))
    check_out_time = parse_time_value(source.get("check_out_time"))
    if not check_in_date or not check_out_date:
        raise ValueError("Invalid stay date")
    if not check_in_time or not check_out_time:
        raise ValueError("Invalid stay time")
    if check_out_date < check_in_date or (
        check_out_date == check_in_date and check_out_time <= check_in_time
    ):
        raise ValueError("Check-out must be after check-in")
    status = str(source.get("status", "planned")).strip() or "planned"
    if status not in {"planned", "checked_in", "checked_out", "cancelled"}:
        status = "planned"
    guests = int(source.get("guests") or 0)
    fields = {
        "lodging_id": lodging_id,
        "check_in_date": check_in_date,
        "check_in_time": check_in_time,
        "check_out_date": check_out_date,
        "check_out_time": check_out_time,
        "timezone": str(source.get("timezone", "")).strip() or None,
        "guests": guests if guests > 0 else None,
        "room_type": str(source.get("room_type", "")).strip(),
        "booking_site": str(source.get("booking_site", "")).strip(),
        "reservation_no": str(source.get("reservation_no", "")).strip(),
        "status": status,
        "notes": str(source.get("notes", "")).strip(),
    }
    return fields


def stay_datetime(date, time_value):
    if isinstance(time_value, str):
        time_value = parse_time_value(time_value)
    return datetime.datetime.combine(date, time_value)


def find_overlapping_stay(db, slug, item, exclude_stay_id=None):
    if item["status"] == "cancelled":
        return None
    trip_id = trip_id_for_slug(db, slug)
    if not trip_id:
        return None
    start_at = stay_datetime(item["check_in_date"], item["check_in_time"])
    end_at = stay_datetime(item["check_out_date"], item["check_out_time"])
    rows = db.execute(
        """SELECT id, check_in_date, check_in_time, check_out_date, check_out_time
        FROM stays
        WHERE trip_id = ? AND lodging_id = ? AND status != 'cancelled'
        AND deleted_at IS NULL AND id != ?""",
        (trip_id, item["lodging_id"], exclude_stay_id or ""),
    ).fetchall()
    for row in rows:
        existing_start = stay_datetime(row["check_in_date"], row["check_in_time"])
        existing_end = stay_datetime(row["check_out_date"], row["check_out_time"])
        if start_at < existing_end and end_at > existing_start:
            return row
    return None


def edge_payload(payload, existing):
    source = {**dict(existing), **payload}
    transport_type = str(source.get("transportType") or source.get("transport_type") or "car").strip()
    route_preference = str(source.get("routePreference") or source.get("route_preference") or "recommended").strip()
    display_status = str(source.get("displayStatus") or source.get("display_status") or "visible").strip()
    if transport_type not in EDGE_TRANSPORT_TYPES:
        raise ValueError("Unsupported route transport type")
    if route_preference not in EDGE_ROUTE_PREFERENCES:
        raise ValueError("Unsupported route preference")
    if display_status not in EDGE_DISPLAY_STATUSES:
        raise ValueError("Unsupported route display status")
    return {
        "transport_type": transport_type,
        "route_preference": route_preference,
        "is_manual": bool(source.get("isManual", source.get("is_manual", True))),
        "is_locked": bool(source.get("isLocked", source.get("is_locked", True))),
        "display_status": display_status,
    }


CHECKLIST_CATEGORIES = {"documents", "bookings", "personal", "shared", "other"}
CHECKLIST_MEMBER_COLORS = (
    "#4f46e5",
    "#0891b2",
    "#059669",
    "#ea580c",
    "#db2777",
    "#7c3aed",
    "#0284c7",
    "#65a30d",
)


def ensure_default_checklist_members(db, slug):
    trip = trip_row(db, slug)
    if not trip:
        return
    if db.execute(
        "SELECT 1 FROM trip_members WHERE trip_id = ? LIMIT 1", (trip["id"],)
    ).fetchone():
        return
    count = min(max(int(trip["travelers"] or 1), 1), 12)
    db.executemany(
        """INSERT INTO trip_members
        (id, trip_id, name, avatar_color, role, state, sort_order)
        VALUES (:id, :trip_id, :name, :avatar_color, 'editor', 'active', :sort_order)""",
        [
            {
                "id": f"member-{uuid.uuid4().hex[:12]}",
                "trip_id": trip["id"],
                "name": f"\u6210\u5458{index + 1}",
                "avatar_color": CHECKLIST_MEMBER_COLORS[index % len(CHECKLIST_MEMBER_COLORS)],
                "sort_order": index,
            }
            for index in range(count)
        ],
    )


def checklist_member_payload(payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    name = str(source.get("name", "")).strip()
    if not name:
        raise ValueError("\u8bf7\u586b\u5199\u6210\u5458\u59d3\u540d")
    if len(name) > 40:
        raise ValueError("\u6210\u5458\u59d3\u540d\u4e0d\u80fd\u8d85\u8fc7 40 \u4e2a\u5b57\u7b26")
    avatar_url = str(source.get("avatar_url", "")).strip()
    if avatar_url and not (
        local_upload_filename(avatar_url)
        or avatar_url.startswith("https://")
        or avatar_url.startswith("http://")
    ):
        raise ValueError("\u5934\u50cf\u5730\u5740\u65e0\u6548")
    color = str(source.get("avatar_color") or "#4f46e5").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        color = "#4f46e5"
    role = str(source.get("role") or "editor").strip()
    if role not in {"owner", "editor", "viewer"}:
        role = "editor"
    return {
        "name": name,
        "avatar_url": avatar_url,
        "avatar_color": color,
        "role": role,
        "sort_order": int(source.get("sort_order") or 0),
    }


def checklist_item_payload(db, slug, payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    title = str(source.get("title", "")).strip()
    if not title:
        raise ValueError("\u8bf7\u586b\u5199\u786e\u8ba4\u4e8b\u9879")
    if len(title) > 120:
        raise ValueError("\u4e8b\u9879\u6807\u9898\u4e0d\u80fd\u8d85\u8fc7 120 \u4e2a\u5b57\u7b26")
    category = str(source.get("category") or "other").strip()
    if category not in CHECKLIST_CATEGORIES:
        raise ValueError("\u786e\u8ba4\u4e8b\u9879\u5206\u7c7b\u65e0\u6548")
    due_date = str(source.get("due_date") or "").strip()
    if due_date:
        datetime.date.fromisoformat(due_date)
    link_url = str(source.get("link_url", "")).strip()
    if link_url and not re.match(r"^https?://", link_url, re.IGNORECASE):
        raise ValueError("\u76f8\u5173\u94fe\u63a5\u9700\u8981\u4ee5 http:// \u6216 https:// \u5f00\u5934")
    member_ids = source.get("member_ids", [])
    if not isinstance(member_ids, list):
        raise ValueError("\u6240\u9700\u786e\u8ba4\u6210\u5458\u683c\u5f0f\u65e0\u6548")
    member_ids = list(dict.fromkeys(str(value).strip() for value in member_ids if str(value).strip()))
    if not member_ids:
        raise ValueError("\u8bf7\u81f3\u5c11\u9009\u62e9\u4e00\u540d\u9700\u8981\u786e\u8ba4\u7684\u6210\u5458")
    trip_id = trip_id_for_slug(db, slug)
    rows = db.execute(
        "SELECT id FROM trip_members WHERE trip_id = ?", (trip_id,)
    ).fetchall() if trip_id else []
    valid_ids = {row["id"] for row in rows}
    if any(member_id not in valid_ids for member_id in member_ids):
        raise ValueError("\u6240\u9009\u6210\u5458\u4e0d\u5c5e\u4e8e\u5f53\u524d\u65c5\u884c")
    created_by = str(source.get("created_by_member_id") or "").strip()
    if created_by not in valid_ids:
        created_by = None
    return {
        "title": title,
        "category": category,
        "notes": str(source.get("notes", "")).strip(),
        "link_url": link_url,
        "due_date": due_date or None,
        "sort_order": int(source.get("sort_order") or 0),
        "created_by_member_id": created_by,
        "member_ids": member_ids,
    }


def serialize_checklist(db, slug):
    trip_id = trip_id_for_slug(db, slug)
    if not trip_id:
        return {"members": [], "items": []}
    members = [
        dict(row)
        for row in db.execute(
            """SELECT id, name, avatar_url, avatar_color, role, state, sort_order
            FROM trip_members WHERE trip_id = ? ORDER BY sort_order, created_at, id""",
            (trip_id,),
        )
    ]
    assignments = {}
    for row in db.execute(
        """SELECT ca.item_id, ca.member_id, ca.confirmed_at
        FROM checklist_assignments ca
        JOIN checklist_items ci ON ci.id = ca.item_id
        WHERE ci.trip_id = ? AND ci.deleted_at IS NULL""",
        (trip_id,),
    ):
        assignments.setdefault(row["item_id"], []).append(
            {
                "member_id": row["member_id"],
                "confirmed_at": row["confirmed_at"].isoformat() if row["confirmed_at"] else None,
            }
        )
    items = []
    for row in db.execute(
        """SELECT id, title, category, notes, link_url, due_date, sort_order, created_by_member_id
        FROM checklist_items WHERE trip_id = ? AND deleted_at IS NULL
        ORDER BY category, sort_order, created_at, id""",
        (trip_id,),
    ):
        item = dict(row)
        item["due_date"] = item["due_date"].isoformat() if item["due_date"] else ""
        item["members"] = assignments.get(item["id"], [])
        items.append(item)
    return {"members": members, "items": items}


DEFAULT_EXPENSE_CATEGORIES = (
    ("accommodation", "\u4f4f\u5bbf", 10),
    ("transport", "\u4ea4\u901a", 20),
    ("food", "\u9910\u996e", 30),
    ("ticket", "\u95e8\u7968", 40),
    ("shopping", "\u8d2d\u7269", 50),
    ("other", "\u5176\u4ed6", 60),
)
LEGACY_EXPENSE_CATEGORY_KEYS = {key for key, _name, _order in DEFAULT_EXPENSE_CATEGORIES}
OTHER_EXPENSE_BUCKET_KEY = "other"


LOGIN_ATTEMPTS = {}
LOGIN_ATTEMPTS_LOCK = threading.Lock()
LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "10"))
LOGIN_WINDOW_SECONDS = int(os.environ.get("LOGIN_WINDOW_SECONDS", "600"))


def actor_user_id():
    value = session.get("user_id")
    if value:
        return str(value)
    if os.environ.get("ALLOW_DEV_IDENTITY") == "1":
        value = request.headers.get("X-User-Id") or DEFAULT_OWNER_ID
        return str(value).strip() or DEFAULT_OWNER_ID
    return None


def active_user_row(db, user_id):
    if not user_id:
        return None
    return db.execute(
        "SELECT * FROM users WHERE id = ? AND status = 'active' AND deleted_at IS NULL",
        (user_id,),
    ).fetchone()


def current_user(db):
    user = active_user_row(db, actor_user_id())
    if not user and session.get("user_id"):
        session.clear()
    return user


def actor_role(db, trip_id):
    user_id = actor_user_id()
    if not active_user_row(db, user_id):
        return None
    row = db.execute(
        """SELECT role FROM trip_members
        WHERE trip_id = ? AND user_id = ? AND state = 'active' AND deleted_at IS NULL""",
        (trip_id, user_id),
    ).fetchone()
    return row["role"] if row else None


def actor_member(db, trip_id):
    user_id = actor_user_id()
    if not active_user_row(db, user_id):
        return None
    return db.execute(
        """SELECT * FROM trip_members
        WHERE trip_id = ? AND user_id = ? AND state = 'active' AND deleted_at IS NULL""",
        (trip_id, user_id),
    ).fetchone()


def user_api(row):
    return {
        "id": row["id"],
        "username": row.get("username") or "",
        "nickname": row.get("nickname") or "",
        "avatar_url": row.get("avatar_url") or "",
        "status": row.get("status") or "pending",
        "is_admin": bool(row.get("is_admin")),
        "last_login_at": row["last_login_at"].isoformat() if row.get("last_login_at") else None,
    }


def login_attempt_key(username):
    return f"{(username or '').lower()}|{request.remote_addr or 'unknown'}"


def login_rate_limited(key):
    now = time.time()
    with LOGIN_ATTEMPTS_LOCK:
        timestamps = [item for item in LOGIN_ATTEMPTS.get(key, []) if now - item < LOGIN_WINDOW_SECONDS]
        if timestamps:
            LOGIN_ATTEMPTS[key] = timestamps
        else:
            LOGIN_ATTEMPTS.pop(key, None)
        return len(timestamps) >= LOGIN_MAX_ATTEMPTS


def record_login_failure(key):
    now = time.time()
    with LOGIN_ATTEMPTS_LOCK:
        timestamps = [item for item in LOGIN_ATTEMPTS.get(key, []) if now - item < LOGIN_WINDOW_SECONDS]
        timestamps.append(now)
        LOGIN_ATTEMPTS[key] = timestamps


def clear_login_failures(key):
    with LOGIN_ATTEMPTS_LOCK:
        LOGIN_ATTEMPTS.pop(key, None)


def can_write_trip(db, trip_id):
    return actor_role(db, trip_id) in {"owner", "editor"}


def can_manage_members(db, trip_id):
    return actor_role(db, trip_id) == "owner"


def can_view_trip(db, slug):
    trip = trip_row(db, slug)
    if not trip:
        return False
    if actor_role(db, trip["id"]) is not None:
        return True
    return (trip.get("visibility") or "private") in {"link", "public"}


def ensure_expense_defaults(db, trip_id):
    """Create the six default categories and the hidden other-expense bucket once."""
    exists = db.execute(
        "SELECT 1 FROM expense_categories WHERE trip_id = ? LIMIT 1", (trip_id,)
    ).fetchone()
    if not exists:
        db.executemany(
            """INSERT INTO expense_categories (id, trip_id, key, name, sort_order)
            VALUES (?, ?, ?, ?, ?)""",
            [
                (f"cat-{uuid.uuid4().hex[:12]}", trip_id, key, name, order)
                for key, name, order in DEFAULT_EXPENSE_CATEGORIES
            ],
        )
    bucket = db.execute(
        """SELECT 1 FROM expense_buckets
        WHERE trip_id = ? AND key = ? AND deleted_at IS NULL""",
        (trip_id, OTHER_EXPENSE_BUCKET_KEY),
    ).fetchone()
    if not bucket:
        db.execute(
            """INSERT INTO expense_buckets (id, trip_id, key, name, is_system, hidden, sort_order)
            VALUES (?, ?, ?, ?, true, true, 10)""",
            (
                f"bucket-{uuid.uuid4().hex[:12]}",
                trip_id,
                OTHER_EXPENSE_BUCKET_KEY,
                "\u5176\u4ed6\u6d88\u8d39",
            ),
        )


def money_value(value, label="\u91d1\u989d"):
    if value in (None, ""):
        return None
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except (ArithmeticError, ValueError):
        raise ValueError(f"{label}\u683c\u5f0f\u65e0\u6548")
    if amount < 0 or amount > Decimal("999999999999.99"):
        raise ValueError(f"{label}\u5fc5\u987b\u5927\u4e8e\u7b49\u4e8e 0")
    return amount.quantize(Decimal("0.01"))


def currency_value(value, default="CNY"):
    code = str(value or default).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError("\u5e01\u79cd\u683c\u5f0f\u65e0\u6548")
    return code


def exchange_rate_for(db, base_currency, quote_currency, rate_date, provided=None):
    if base_currency == quote_currency:
        return Decimal("1")
    if provided not in (None, ""):
        try:
            rate = Decimal(str(provided))
        except (ArithmeticError, ValueError):
            raise ValueError("\u6c47\u7387\u683c\u5f0f\u65e0\u6548")
        if rate <= 0:
            raise ValueError("\u6c47\u7387\u5fc5\u987b\u5927\u4e8e 0")
        return rate.quantize(Decimal("0.000001"))
    cache_key = f"{base_currency}:{quote_currency}:{rate_date}"
    cached = db.execute(
        """SELECT rate FROM exchange_rate_cache
        WHERE cache_key = ? AND expires_at > CURRENT_TIMESTAMP""",
        (cache_key,),
    ).fetchone()
    if cached:
        return Decimal(str(cached["rate"]))
    rate = None
    source = ""
    try:
        data = json_request(
            f"https://api.frankfurter.app/{rate_date}",
            {"from": base_currency, "to": quote_currency},
        )
        rate = (data.get("rates") or {}).get(quote_currency)
        source = "frankfurter"
    except Exception:
        rate = None
    if rate is None:
        try:
            data = json_request(
                f"https://open.er-api.com/v6/latest/{base_currency}", {}
            )
            rate = (data.get("rates") or {}).get(quote_currency)
            source = "open-er-api"
        except Exception:
            rate = None
    if rate is None:
        raise ValueError("\u6c47\u7387\u83b7\u53d6\u5931\u8d25\uff0c\u8bf7\u624b\u52a8\u586b\u5199\u6c47\u7387")
    rate_value = Decimal(str(rate)).quantize(Decimal("0.000001"))
    db.execute(
        """INSERT INTO exchange_rate_cache
        (cache_key, base_currency, quote_currency, rate_date, rate, source, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP + INTERVAL '30 days')
        ON CONFLICT (cache_key) DO UPDATE SET
        rate = EXCLUDED.rate, source = EXCLUDED.source,
        fetched_at = CURRENT_TIMESTAMP, expires_at = EXCLUDED.expires_at""",
        (cache_key, base_currency, quote_currency, rate_date, rate_value, source),
    )
    return rate_value


def expense_category_api(row):
    return {
        "id": row["id"],
        "key": row.get("key") or "",
        "name": row["name"],
        "sort_order": int(row.get("sort_order") or 0),
        "is_default": bool(row.get("key")),
    }


def expense_category_rows(db, trip_id, include_deleted=False):
    sql = "SELECT * FROM expense_categories WHERE trip_id = ?"
    if not include_deleted:
        sql += " AND deleted_at IS NULL"
    sql += " ORDER BY sort_order, created_at, id"
    return db.execute(sql, (trip_id,)).fetchall()


def expense_category_by_ref(db, trip_id, ref):
    ref = str(ref or "").strip()
    if not ref:
        return None
    row = db.execute(
        """SELECT * FROM expense_categories
        WHERE trip_id = ? AND id = ? AND deleted_at IS NULL""",
        (trip_id, ref),
    ).fetchone()
    if row:
        return row
    return db.execute(
        """SELECT * FROM expense_categories
        WHERE trip_id = ? AND key = ? AND deleted_at IS NULL""",
        (trip_id, ref),
    ).fetchone()


def expense_category_payload(payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    name = str(source.get("name", "")).strip()
    if not name:
        raise ValueError("\u8bf7\u586b\u5199\u5206\u7c7b\u540d\u79f0")
    if len(name) > 30:
        raise ValueError("\u5206\u7c7b\u540d\u79f0\u4e0d\u80fd\u8d85\u8fc7 30 \u4e2a\u5b57\u7b26")
    return {"name": name, "sort_order": int(source.get("sort_order") or 0)}


def other_bucket_row(db, trip_id):
    return db.execute(
        """SELECT * FROM expense_buckets
        WHERE trip_id = ? AND key = ? AND deleted_at IS NULL""",
        (trip_id, OTHER_EXPENSE_BUCKET_KEY),
    ).fetchone()


def expense_item_labels(db, trip_id):
    labels = {}
    for row in db.execute(
        """SELECT s.id, s.check_in_date, l.name
        FROM stays s LEFT JOIN lodgings l ON l.id = s.lodging_id
        WHERE s.trip_id = ? AND s.deleted_at IS NULL""",
        (trip_id,),
    ):
        labels[("stay", row["id"])] = (
            f"{row.get('name') or '\u4f4f\u5bbf'} \u00b7 {date_text(row.get('check_in_date'))}"
        )
    for row in db.execute(
        "SELECT id, title FROM nodes WHERE trip_id = ? AND deleted_at IS NULL",
        (trip_id,),
    ):
        labels[("node", row["id"])] = row["title"] or "\u884c\u7a0b\u9879\u76ee"
    return labels


def serialize_expense(row, category_map, item_labels):
    category = category_map.get(row.get("category_id"))
    item_type = row.get("item_type") or ""
    item_id = row.get("item_id") or ""
    return {
        "id": row["id"],
        "title": row["title"],
        "category_id": row.get("category_id") or "",
        "category": category["name"] if category else "\u672a\u5206\u7c7b",
        "category_key": (category.get("key") or "") if category else "",
        "amount": str(row["amount"]),
        "currency": row.get("currency") or "CNY",
        "exchange_rate": str(row.get("exchange_rate") or "1"),
        "base_amount": str(row.get("base_amount") if row.get("base_amount") is not None else "0"),
        "base_currency": row.get("base_currency") or "CNY",
        "spent_date": date_text(row.get("spent_date")),
        "item_type": item_type,
        "item_id": item_id,
        "item_label": item_labels.get((item_type, item_id), "") if item_id else "",
        "bucket_id": row.get("bucket_id") or "",
        "notes": row.get("notes") or "",
        "status": row.get("status") or "planned",
        "attachment_id": row.get("attachment_id") or "",
    }


def list_expenses_payload(db, slug):
    trip = trip_row(db, slug)
    if not trip:
        return None
    ensure_expense_defaults(db, trip["id"])
    categories = expense_category_rows(db, trip["id"])
    category_map = {row["id"]: dict(row) for row in categories}
    item_labels = expense_item_labels(db, trip["id"])
    rows = db.execute(
        """SELECT * FROM expenses
        WHERE trip_id = ? AND deleted_at IS NULL
        ORDER BY COALESCE(spent_date, CURRENT_DATE) DESC, created_at DESC, id""",
        (trip["id"],),
    ).fetchall()
    expenses = [serialize_expense(row, category_map, item_labels) for row in rows]
    total = Decimal("0")
    item_total = Decimal("0")
    other_total = Decimal("0")
    by_category = {
        row["id"]: {"category_id": row["id"], "name": row["name"], "total": Decimal("0"), "count": 0}
        for row in categories
    }
    unclassified = {"category_id": "", "name": "\u672a\u5206\u7c7b", "total": Decimal("0"), "count": 0}
    for row in rows:
        base = Decimal(str(row.get("base_amount") or "0"))
        total += base
        if row.get("item_id"):
            item_total += base
        else:
            other_total += base
        bucket = by_category.get(row.get("category_id")) or unclassified
        bucket["total"] += base
        bucket["count"] += 1
    for bucket in [*by_category.values(), unclassified]:
        bucket["total"] = f"{bucket['total']:.2f}"
    return {
        "expenses": expenses,
        "categories": [expense_category_api(row) for row in categories],
        "summary": {
            "base_currency": "CNY",
            "total": f"{total:.2f}",
            "item_total": f"{item_total:.2f}",
            "other_total": f"{other_total:.2f}",
            "by_category": list(by_category.values()),
            "unclassified": unclassified,
        },
    }


def other_expense_fields(db, trip_id, payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    title = str(source.get("title", "")).strip()
    if not title:
        raise ValueError("\u8bf7\u586b\u5199\u8d39\u7528\u540d\u79f0")
    amount = money_value(source.get("amount"))
    if amount is None:
        raise ValueError("\u8bf7\u586b\u5199\u91d1\u989d")
    if source.get("category_id") in (None, "") and source.get("category") in (None, ""):
        category = expense_category_by_ref(db, trip_id, "other")
    else:
        category = expense_category_by_ref(
            db, trip_id, source.get("category_id") or source.get("category")
        )
    if not category:
        raise ValueError("\u8d39\u7528\u5206\u7c7b\u4e0d\u5b58\u5728")
    currency = currency_value(source.get("currency"))
    rate_date = source.get("spent_date") or source.get("date") or datetime.date.today().isoformat()
    try:
        rate_date = parse_date_value(rate_date)
    except (TypeError, ValueError):
        raise ValueError("\u8d39\u7528\u65e5\u671f\u683c\u5f0f\u65e0\u6548")
    rate = exchange_rate_for(
        db, currency, "CNY", rate_date, source.get("exchange_rate")
    )
    bucket = other_bucket_row(db, trip_id)
    if not bucket:
        raise ValueError("\u5176\u4ed6\u6d88\u8d39\u6876\u4e0d\u5b58\u5728")
    legacy_category = category["key"] if category.get("key") in LEGACY_EXPENSE_CATEGORY_KEYS else "other"
    return {
        "title": title,
        "category": legacy_category,
        "category_id": category["id"],
        "bucket_id": bucket["id"],
        "amount": amount,
        "currency": currency,
        "exchange_rate": rate,
        "base_currency": "CNY",
        "spent_date": rate_date,
        "notes": str(source.get("notes", "")).strip(),
        "status": "planned",
        "item_type": None,
        "item_id": None,
    }


def project_expense_source(payload, allow_price=False):
    """Return explicit project-expense input, or None when the payload does not mention it."""
    nested = payload.get("expense")
    if isinstance(nested, dict):
        source = dict(nested)
    else:
        keys = (
            "amount",
            "currency",
            "exchange_rate",
            "expense_category_id",
            "spent_date",
            "expense_notes",
            "expense_title",
            "expense",
        )
        if allow_price:
            keys += ("price",)
        if not any(key in payload for key in keys):
            return None
        source = {
            "amount": payload.get("amount"),
            "currency": payload.get("currency"),
            "exchange_rate": payload.get("exchange_rate"),
            "category_id": payload.get("expense_category_id"),
            "spent_date": payload.get("spent_date"),
            "notes": payload.get("expense_notes"),
            "title": payload.get("expense_title"),
        }
        if allow_price and "amount" not in source:
            source["amount"] = payload.get("price")
    if allow_price and source.get("amount") in (None, "") and "price" in payload:
        source["amount"] = payload.get("price")
    return source


def default_node_expense_category(fields):
    if fields.get("type") == "transport":
        return "transport"
    subtype = fields.get("activity_subtype") or ""
    if subtype == "meal":
        return "food"
    if subtype == "shopping":
        return "shopping"
    if subtype == "ticketed_event":
        return "ticket"
    if is_hotel_like(fields.get("title")):
        return "accommodation"
    return "other"


def sync_project_expense(
    db,
    trip_id,
    item_type,
    item_id,
    payload,
    item_title,
    default_category_key,
    item_date=None,
    allow_price=False,
):
    source = project_expense_source(payload, allow_price=allow_price)
    if source is None:
        return
    existing = db.execute(
        """SELECT * FROM expenses
        WHERE trip_id = ? AND item_type = ? AND item_id = ? AND deleted_at IS NULL""",
        (trip_id, item_type, item_id),
    ).fetchone()
    if source.get("amount") in (None, ""):
        if existing:
            db.execute(
                """UPDATE expenses SET deleted_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
                (existing["id"],),
            )
        return
    ensure_expense_defaults(db, trip_id)
    category = expense_category_by_ref(
        db,
        trip_id,
        source.get("category_id") or source.get("expense_category_id") or default_category_key,
    )
    if not category:
        raise ValueError("\u8d39\u7528\u5206\u7c7b\u4e0d\u5b58\u5728")
    amount = money_value(source.get("amount"))
    if amount is None:
        raise ValueError("\u8bf7\u586b\u5199\u91d1\u989d")
    currency = currency_value(source.get("currency"))
    rate_date = source.get("spent_date") or item_date or datetime.date.today()
    try:
        rate_date = parse_date_value(rate_date)
    except (TypeError, ValueError):
        raise ValueError("\u8d39\u7528\u65e5\u671f\u683c\u5f0f\u65e0\u6548")
    rate = exchange_rate_for(db, currency, "CNY", rate_date, source.get("exchange_rate"))
    legacy_category = category["key"] if category.get("key") in LEGACY_EXPENSE_CATEGORY_KEYS else "other"
    title = str(source.get("title") or item_title or "\u9879\u76ee\u8d39\u7528").strip()
    notes = str(source.get("notes") or source.get("expense_notes") or "").strip()
    values = {
        "trip_id": trip_id,
        "category": legacy_category,
        "category_id": category["id"],
        "title": title,
        "amount": amount,
        "currency": currency,
        "exchange_rate": rate,
        "base_currency": "CNY",
        "spent_date": rate_date,
        "status": "planned",
        "notes": notes,
        "stay_id": item_id if item_type == "stay" else None,
        "node_id": item_id if item_type == "node" else None,
        "item_type": item_type,
        "item_id": item_id,
    }
    if existing:
        db.execute(
            """UPDATE expenses SET category = :category, category_id = :category_id,
            title = :title, amount = :amount, currency = :currency,
            exchange_rate = :exchange_rate, base_currency = :base_currency,
            spent_date = :spent_date, status = :status, notes = :notes,
            stay_id = :stay_id, node_id = :node_id, updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND trip_id = :trip_id""",
            {**values, "id": existing["id"]},
        )
    else:
        member = actor_member(db, trip_id)
        db.execute(
            """INSERT INTO expenses
            (id, trip_id, category, category_id, title, amount, currency, exchange_rate,
             base_currency, spent_date, status, notes, stay_id, node_id,
             item_type, item_id, created_by_member_id)
            VALUES (:id, :trip_id, :category, :category_id, :title, :amount, :currency,
             :exchange_rate, :base_currency, :spent_date, :status, :notes, :stay_id,
             :node_id, :item_type, :item_id, :created_by_member_id)""",
            {
                **values,
                "id": f"exp-{uuid.uuid4().hex[:12]}",
                "created_by_member_id": member["id"] if member else None,
            },
        )


def delete_project_expense(db, trip_id, item_type, item_id):
    db.execute(
        """UPDATE expenses SET deleted_at = CURRENT_TIMESTAMP,
        updated_at = CURRENT_TIMESTAMP
        WHERE trip_id = ? AND item_type = ? AND item_id = ? AND deleted_at IS NULL""",
        (trip_id, item_type, item_id),
    )


@app.get("/api/trips/<slug>/expenses")
def get_expenses(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "\u65e0\u6743\u8bbf\u95ee\u8be5\u884c\u7a0b"}), 403
        result = list_expenses_payload(db, slug)
    return jsonify(result)


@app.get("/api/trips/<slug>/expense-categories")
def get_expense_categories(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "\u65e0\u6743\u8bbf\u95ee\u8be5\u884c\u7a0b"}), 403
        ensure_expense_defaults(db, trip["id"])
        rows = expense_category_rows(db, trip["id"])
    return jsonify([expense_category_api(row) for row in rows])


@app.post("/api/trips/<slug>/expense-categories")
def create_expense_category(slug):
    payload = request.get_json(force=True)
    try:
        fields = expense_category_payload(payload)
    except (TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        ensure_expense_defaults(db, trip["id"])
        next_order = db.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 10 AS value FROM expense_categories WHERE trip_id = ?",
            (trip["id"],),
        ).fetchone()["value"]
        category_id = f"cat-{uuid.uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO expense_categories (id, trip_id, key, name, sort_order)
            VALUES (?, ?, NULL, ?, ?)""",
            (category_id, trip["id"], fields["name"], next_order),
        )
        row = db.execute("SELECT * FROM expense_categories WHERE id = ?", (category_id,)).fetchone()
    return jsonify(expense_category_api(row)), 201


@app.put("/api/trips/<slug>/expense-categories/<category_id>")
def update_expense_category(slug, category_id):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        existing = expense_category_by_ref(db, trip["id"], category_id)
        if not existing:
            return jsonify({"error": "Expense category not found"}), 404
        try:
            fields = expense_category_payload(payload, existing)
        except (TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        db.execute(
            """UPDATE expense_categories SET name = ?, sort_order = ?,
            updated_at = CURRENT_TIMESTAMP WHERE id = ? AND trip_id = ?""",
            (fields["name"], fields["sort_order"], existing["id"], trip["id"]),
        )
        row = db.execute("SELECT * FROM expense_categories WHERE id = ?", (existing["id"],)).fetchone()
    return jsonify(expense_category_api(row))


@app.delete("/api/trips/<slug>/expense-categories/<category_id>")
def delete_expense_category(slug, category_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        existing = expense_category_by_ref(db, trip["id"], category_id)
        if not existing:
            return jsonify({"error": "Expense category not found"}), 404
        db.execute(
            "UPDATE expenses SET category_id = NULL, updated_at = CURRENT_TIMESTAMP WHERE trip_id = ? AND category_id = ? AND deleted_at IS NULL",
            (trip["id"], existing["id"]),
        )
        db.execute(
            """UPDATE expense_categories SET deleted_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP WHERE id = ? AND trip_id = ?""",
            (existing["id"], trip["id"]),
        )
    return "", 204


@app.post("/api/trips/<slug>/expenses")
def create_expense(slug):
    payload = request.get_json(force=True)
    if any(payload.get(key) not in (None, "") for key in ("item_type", "item_id", "stay_id", "node_id")):
        return jsonify({"error": "\u9879\u76ee\u8d39\u7528\u8bf7\u5728\u5bf9\u5e94\u7684\u4f4f\u5bbf\u3001\u4ea4\u901a\u6216\u6d3b\u52a8\u4e2d\u586b\u5199"}), 409
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        ensure_expense_defaults(db, trip["id"])
        try:
            fields = other_expense_fields(db, trip["id"], payload)
        except (TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        member = actor_member(db, trip["id"])
        expense_id = f"exp-{uuid.uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO expenses
            (id, trip_id, category, title, amount, currency, exchange_rate,
             base_currency, spent_date, status, notes, created_by_member_id,
             category_id, bucket_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                expense_id,
                trip["id"],
                fields["category"],
                fields["title"],
                fields["amount"],
                fields["currency"],
                fields["exchange_rate"],
                fields["base_currency"],
                fields["spent_date"],
                fields["status"],
                fields["notes"],
                member["id"] if member else None,
                fields["category_id"],
                fields["bucket_id"],
            ),
        )
        result = list_expenses_payload(db, slug)
    return jsonify({"expense": next(item for item in result["expenses"] if item["id"] == expense_id), **result}), 201


@app.put("/api/trips/<slug>/expenses/<expense_id>")
def update_expense(slug, expense_id):
    payload = request.get_json(force=True)
    if any(payload.get(key) not in (None, "") for key in ("item_type", "item_id", "stay_id", "node_id")):
        return jsonify({"error": "\u9879\u76ee\u8d39\u7528\u8bf7\u5728\u5bf9\u5e94\u7684\u4f4f\u5bbf\u3001\u4ea4\u901a\u6216\u6d3b\u52a8\u4e2d\u4fee\u6539"}), 409
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        existing = db.execute(
            "SELECT * FROM expenses WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (expense_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Expense not found"}), 404
        if existing.get("item_id"):
            return jsonify({"error": "\u9879\u76ee\u8d39\u7528\u8bf7\u5728\u5bf9\u5e94\u7684\u4f4f\u5bbf\u3001\u4ea4\u901a\u6216\u6d3b\u52a8\u4e2d\u4fee\u6539"}), 409
        try:
            fields = other_expense_fields(db, trip["id"], payload, existing)
        except (TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        db.execute(
            """UPDATE expenses SET category = ?, title = ?, amount = ?, currency = ?,
            exchange_rate = ?, base_currency = ?, spent_date = ?, status = ?,
            notes = ?, category_id = ?, bucket_id = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND trip_id = ?""",
            (
                fields["category"],
                fields["title"],
                fields["amount"],
                fields["currency"],
                fields["exchange_rate"],
                fields["base_currency"],
                fields["spent_date"],
                fields["status"],
                fields["notes"],
                fields["category_id"],
                fields["bucket_id"],
                expense_id,
                trip["id"],
            ),
        )
        result = list_expenses_payload(db, slug)
    return jsonify({"expense": next(item for item in result["expenses"] if item["id"] == expense_id), **result})


@app.delete("/api/trips/<slug>/expenses/<expense_id>")
def delete_expense(slug, expense_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        existing = db.execute(
            "SELECT * FROM expenses WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (expense_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Expense not found"}), 404
        if existing.get("item_id"):
            return jsonify({"error": "\u9879\u76ee\u8d39\u7528\u8bf7\u5728\u5bf9\u5e94\u7684\u4f4f\u5bbf\u3001\u4ea4\u901a\u6216\u6d3b\u52a8\u4e2d\u5220\u9664"}), 409
        db.execute(
            """UPDATE expenses SET deleted_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP WHERE id = ? AND trip_id = ?""",
            (expense_id, trip["id"]),
        )
    return "", 204


def member_api(row):
    return {
        "id": row["id"],
        "user_id": row.get("user_id") or "",
        "name": row["name"],
        "avatar_url": row.get("avatar_url") or "",
        "avatar_color": row.get("avatar_color") or "#4f46e5",
        "role": row["role"],
        "state": row["state"],
        "sort_order": int(row.get("sort_order") or 0),
    }


def member_payload(payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    name = str(source.get("name", "")).strip()
    if not name:
        raise ValueError("\u8bf7\u586b\u5199\u6210\u5458\u59d3\u540d")
    if len(name) > 40:
        raise ValueError("\u6210\u5458\u59d3\u540d\u4e0d\u80fd\u8d85\u8fc7 40 \u4e2a\u5b57\u7b26")
    role = str(source.get("role") or "editor").strip()
    if role not in {"owner", "editor", "viewer"}:
        raise ValueError("\u6210\u5458\u89d2\u8272\u65e0\u6548")
    user_id = str(source.get("user_id") or "").strip() or None
    state = str(source.get("state") or "").strip()
    if not state:
        state = "active" if user_id else "invited"
    if state not in {"invited", "active", "left"}:
        raise ValueError("\u6210\u5458\u72b6\u6001\u65e0\u6548")
    avatar_url = str(source.get("avatar_url", "")).strip()
    if avatar_url and not (
        local_upload_filename(avatar_url)
        or avatar_url.startswith("https://")
        or avatar_url.startswith("http://")
    ):
        raise ValueError("\u5934\u50cf\u5730\u5740\u65e0\u6548")
    color = str(source.get("avatar_color") or "#4f46e5").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        color = "#4f46e5"
    return {
        "name": name,
        "user_id": user_id,
        "role": role,
        "state": state,
        "avatar_url": avatar_url,
        "avatar_color": color,
        "sort_order": int(source.get("sort_order") or 0),
    }


@app.get("/api/trips/<slug>/members")
def get_members(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "\u65e0\u6743\u8bbf\u95ee\u8be5\u884c\u7a0b"}), 403
        rows = db.execute(
            """SELECT * FROM trip_members
            WHERE trip_id = ? AND deleted_at IS NULL
            ORDER BY sort_order, created_at, id""",
            (trip["id"],),
        ).fetchall()
    return jsonify([member_api(row) for row in rows])


@app.post("/api/trips/<slug>/members")
def create_member(slug):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "\u53ea\u6709\u884c\u7a0b\u6240\u6709\u8005\u53ef\u4ee5\u7ba1\u7406\u6210\u5458"}), 403
        try:
            fields = member_payload(payload)
        except (TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        if fields["role"] == "owner":
            owner = db.execute(
                "SELECT 1 FROM trip_members WHERE trip_id = ? AND role = 'owner' AND deleted_at IS NULL",
                (trip["id"],),
            ).fetchone()
            if owner:
                return jsonify({"error": "\u6bcf\u4e2a\u884c\u7a0b\u53ea\u6709\u4e00\u4f4d\u6240\u6709\u8005\uff0c\u8bf7\u4f7f\u7528\u8f6c\u79fb\u6240\u6709\u6743"}), 409
        if fields["user_id"]:
            if not db.execute("SELECT 1 FROM users WHERE id = ?", (fields["user_id"],)).fetchone():
                return jsonify({"error": "\u7528\u6237\u4e0d\u5b58\u5728"}), 400
            if db.execute(
                """SELECT 1 FROM trip_members
                WHERE trip_id = ? AND user_id = ? AND deleted_at IS NULL""",
                (trip["id"], fields["user_id"]),
            ).fetchone():
                return jsonify({"error": "\u8be5\u7528\u6237\u5df2\u5728\u884c\u7a0b\u4e2d"}), 409
        next_order = db.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS value FROM trip_members WHERE trip_id = ?",
            (trip["id"],),
        ).fetchone()["value"]
        member_id = f"tm-{uuid.uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO trip_members
            (id, trip_id, user_id, name, avatar_url, avatar_color, role, state, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                member_id,
                trip["id"],
                fields["user_id"],
                fields["name"],
                fields["avatar_url"],
                fields["avatar_color"],
                fields["role"],
                fields["state"],
                next_order,
            ),
        )
        row = db.execute("SELECT * FROM trip_members WHERE id = ?", (member_id,)).fetchone()
    return jsonify(member_api(row)), 201


@app.put("/api/trips/<slug>/members/<member_id>")
def update_member(slug, member_id):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "\u53ea\u6709\u884c\u7a0b\u6240\u6709\u8005\u53ef\u4ee5\u7ba1\u7406\u6210\u5458"}), 403
        existing = db.execute(
            """SELECT * FROM trip_members
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (member_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Member not found"}), 404
        target = {**dict(existing), **payload}
        try:
            fields = member_payload(payload, existing)
        except (TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        if existing["role"] == "owner" and fields["role"] != "owner":
            return jsonify({"error": "\u8bf7\u5148\u8f6c\u79fb\u6240\u6709\u6743\uff0c\u518d\u4fee\u6539\u5f53\u524d\u6240\u6709\u8005\u89d2\u8272"}), 409
        if fields["role"] == "owner" and existing["role"] != "owner":
            if db.execute(
                """SELECT 1 FROM trip_members
                WHERE trip_id = ? AND role = 'owner' AND deleted_at IS NULL""",
                (trip["id"],),
            ).fetchone():
                return jsonify({"error": "\u6bcf\u4e2a\u884c\u7a0b\u53ea\u6709\u4e00\u4f4d\u6240\u6709\u8005\uff0c\u8bf7\u4f7f\u7528\u8f6c\u79fb\u6240\u6709\u6743"}), 409
        if fields["user_id"]:
            if not db.execute("SELECT 1 FROM users WHERE id = ?", (fields["user_id"],)).fetchone():
                return jsonify({"error": "\u7528\u6237\u4e0d\u5b58\u5728"}), 400
            duplicate = db.execute(
                """SELECT 1 FROM trip_members
                WHERE trip_id = ? AND user_id = ? AND id <> ? AND deleted_at IS NULL""",
                (trip["id"], fields["user_id"], member_id),
            ).fetchone()
            if duplicate:
                return jsonify({"error": "\u8be5\u7528\u6237\u5df2\u5728\u884c\u7a0b\u4e2d"}), 409
        db.execute(
            """UPDATE trip_members SET user_id = ?, name = ?, avatar_url = ?,
            avatar_color = ?, role = ?, state = ?, sort_order = ?,
            updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND trip_id = ?""",
            (
                fields["user_id"],
                fields["name"],
                fields["avatar_url"],
                fields["avatar_color"],
                fields["role"],
                fields["state"],
                fields["sort_order"],
                member_id,
                trip["id"],
            ),
        )
        row = db.execute("SELECT * FROM trip_members WHERE id = ?", (member_id,)).fetchone()
    return jsonify(member_api(row))


@app.delete("/api/trips/<slug>/members/<member_id>")
def delete_member(slug, member_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "\u53ea\u6709\u884c\u7a0b\u6240\u6709\u8005\u53ef\u4ee5\u7ba1\u7406\u6210\u5458"}), 403
        existing = db.execute(
            """SELECT * FROM trip_members
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (member_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Member not found"}), 404
        if existing["role"] == "owner":
            return jsonify({"error": "\u8bf7\u5148\u8f6c\u79fb\u6240\u6709\u6743\uff0c\u518d\u79fb\u9664\u6240\u6709\u8005"}), 409
        db.execute("DELETE FROM checklist_assignments WHERE member_id = ?", (member_id,))
        db.execute(
            """UPDATE trip_members SET deleted_at = CURRENT_TIMESTAMP, state = 'left',
            updated_at = CURRENT_TIMESTAMP WHERE id = ? AND trip_id = ?""",
            (member_id, trip["id"]),
        )
    return "", 204


@app.post("/api/trips/<slug>/members/<member_id>/transfer-owner")
def transfer_owner(slug, member_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "\u53ea\u6709\u884c\u7a0b\u6240\u6709\u8005\u53ef\u4ee5\u8f6c\u79fb\u6240\u6709\u6743"}), 403
        target = db.execute(
            """SELECT * FROM trip_members
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (member_id, trip["id"]),
        ).fetchone()
        if not target:
            return jsonify({"error": "Member not found"}), 404
        if target["role"] == "owner":
            return jsonify({"error": "\u8be5\u6210\u5458\u5df2\u662f\u6240\u6709\u8005"}), 409
        current_owner = db.execute(
            """SELECT * FROM trip_members
            WHERE trip_id = ? AND role = 'owner' AND deleted_at IS NULL""",
            (trip["id"],),
        ).fetchone()
        if current_owner:
            db.execute(
                """UPDATE trip_members SET role = 'editor', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?""",
                (current_owner["id"],),
            )
        db.execute(
            """UPDATE trip_members SET role = 'owner', state = 'active',
            updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
            (target["id"],),
        )
        db.execute(
            """UPDATE trips SET owner_id = COALESCE(?, owner_id), updated_at = CURRENT_TIMESTAMP
            WHERE id = ?""",
            (target.get("user_id"), trip["id"]),
        )
        rows = db.execute(
            """SELECT * FROM trip_members
            WHERE trip_id = ? AND deleted_at IS NULL
            ORDER BY sort_order, created_at, id""",
            (trip["id"],),
        ).fetchall()
    return jsonify([member_api(row) for row in rows])


@app.get("/api/trips/<slug>/checklist")
def get_checklist(slug):
    with connection() as db:
        if not trip_row(db, slug):
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "\u65e0\u6743\u8bbf\u95ee\u8be5\u884c\u7a0b"}), 403
        ensure_default_checklist_members(db, slug)
        result = serialize_checklist(db, slug)
    return jsonify(result)


@app.post("/api/trips/<slug>/checklist/members")
def create_checklist_member(slug):
    payload = request.get_json(force=True)
    try:
        item = checklist_member_payload(payload)
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400
    member_id = f"member-{uuid.uuid4().hex[:12]}"
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        next_order = db.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS value FROM trip_members WHERE trip_id = ?",
            (trip["id"],),
        ).fetchone()["value"]
        item["sort_order"] = next_order
        db.execute(
            """INSERT INTO trip_members
            (id, trip_id, name, avatar_url, avatar_color, role, state, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, 'active', ?)""",
            (member_id, trip["id"], item["name"], item["avatar_url"], item["avatar_color"], item["role"], item["sort_order"]),
        )
    return jsonify({"id": member_id, **item}), 201


@app.put("/api/trips/<slug>/checklist/members/<member_id>")
def update_checklist_member(slug, member_id):
    payload = request.get_json(force=True)
    removed_avatar = ""
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Member not found"}), 404
        existing = db.execute(
            "SELECT * FROM trip_members WHERE id = ? AND trip_id = ?",
            (member_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Member not found"}), 404
        try:
            item = checklist_member_payload(payload, existing)
        except (ValueError, TypeError) as error:
            return jsonify({"error": str(error)}), 400
        if existing["avatar_url"] != item["avatar_url"]:
            removed_avatar = existing["avatar_url"]
        db.execute(
            """UPDATE trip_members SET name=?, avatar_url=?, avatar_color=?, role=?, sort_order=?
            WHERE id=? AND trip_id=?""",
            (item["name"], item["avatar_url"], item["avatar_color"], item["role"], item["sort_order"], member_id, trip["id"]),
        )
    if removed_avatar:
        delete_unreferenced_uploads([removed_avatar])
    return jsonify({"id": member_id, **item})


@app.delete("/api/trips/<slug>/checklist/members/<member_id>")
def delete_checklist_member(slug, member_id):
    removed_avatar = ""
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Member not found"}), 404
        existing = db.execute(
            "SELECT avatar_url FROM trip_members WHERE id = ? AND trip_id = ?",
            (member_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Member not found"}), 404
        removed_avatar = existing["avatar_url"]
        db.execute(
            "DELETE FROM checklist_assignments WHERE member_id = ?",
            (member_id,),
        )
        db.execute(
            "DELETE FROM trip_members WHERE id = ? AND trip_id = ?",
            (member_id, trip["id"]),
        )
    if removed_avatar:
        delete_unreferenced_uploads([removed_avatar])
    return "", 204


@app.post("/api/trips/<slug>/checklist/items")
def create_checklist_item(slug):
    payload = request.get_json(force=True)
    item_id = f"check-{uuid.uuid4().hex[:12]}"
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        try:
            item = checklist_item_payload(db, slug, payload)
        except (ValueError, TypeError) as error:
            return jsonify({"error": str(error)}), 400
        next_order = db.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS value FROM checklist_items WHERE trip_id = ? AND deleted_at IS NULL",
            (trip["id"],),
        ).fetchone()["value"]
        member_ids = item.pop("member_ids")
        item["sort_order"] = next_order
        db.execute(
            """INSERT INTO checklist_items
            (id, trip_id, title, category, notes, link_url, due_date, sort_order, created_by_member_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (item_id, trip["id"], item["title"], item["category"], item["notes"], item["link_url"], item["due_date"], item["sort_order"], item["created_by_member_id"]),
        )
        db.executemany(
            """INSERT INTO checklist_assignments (item_id, member_id)
            VALUES (:item_id, :member_id) ON CONFLICT DO NOTHING""",
            [{"item_id": item_id, "member_id": value} for value in member_ids],
        )
        result = serialize_checklist(db, slug)
    return jsonify(result), 201


@app.put("/api/trips/<slug>/checklist/items/<item_id>")
def update_checklist_item(slug, item_id):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Checklist item not found"}), 404
        existing = db.execute(
            "SELECT * FROM checklist_items WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (item_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Checklist item not found"}), 404
        try:
            item = checklist_item_payload(db, slug, payload, existing)
        except (ValueError, TypeError) as error:
            return jsonify({"error": str(error)}), 400
        previous = {
            row["member_id"]: row["confirmed_at"]
            for row in db.execute(
                "SELECT member_id, confirmed_at FROM checklist_assignments WHERE item_id = ?",
                (item_id,),
            )
        }
        member_ids = item.pop("member_ids")
        db.execute(
            """UPDATE checklist_items SET title=?, category=?, notes=?, link_url=?,
            due_date=?, sort_order=?, created_by_member_id=?, updated_at=CURRENT_TIMESTAMP
            WHERE id=? AND trip_id=?""",
            (item["title"], item["category"], item["notes"], item["link_url"], item["due_date"], item["sort_order"], item["created_by_member_id"], item_id, trip["id"]),
        )
        db.execute("DELETE FROM checklist_assignments WHERE item_id = ?", (item_id,))
        db.executemany(
            """INSERT INTO checklist_assignments (item_id, member_id, confirmed_at)
            VALUES (:item_id, :member_id, :confirmed_at) ON CONFLICT DO NOTHING""",
            [
                {"item_id": item_id, "member_id": value, "confirmed_at": previous.get(value)}
                for value in member_ids
            ],
        )
        result = serialize_checklist(db, slug)
    return jsonify(result)


@app.delete("/api/trips/<slug>/checklist/items/<item_id>")
def delete_checklist_item(slug, item_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Checklist item not found"}), 404
        if not db.execute(
            "SELECT 1 FROM checklist_items WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (item_id, trip["id"]),
        ).fetchone():
            return jsonify({"error": "Checklist item not found"}), 404
        db.execute(
            "UPDATE checklist_items SET deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND trip_id = ?",
            (item_id, trip["id"]),
        )
    return "", 204


@app.put("/api/trips/<slug>/checklist/items/<item_id>/members/<member_id>")
def confirm_checklist_member(slug, item_id, member_id):
    payload = request.get_json(force=True)
    confirmed = bool(payload.get("confirmed"))
    with connection() as db:
        trip_id = trip_id_for_slug(db, slug)
        row = db.execute(
            """SELECT 1 FROM checklist_assignments ca
            JOIN checklist_items ci ON ci.id = ca.item_id
            WHERE ca.item_id = ? AND ca.member_id = ? AND ci.trip_id = ? AND ci.deleted_at IS NULL""",
            (item_id, member_id, trip_id),
        ).fetchone()
        if not row:
            return jsonify({"error": "Checklist assignment not found"}), 404
        db.execute(
            """UPDATE checklist_assignments
            SET confirmed_at = CASE WHEN ? = 1 THEN CURRENT_TIMESTAMP ELSE NULL END
            WHERE item_id = ? AND member_id = ?""",
            (1 if confirmed else 0, item_id, member_id),
        )
        updated = db.execute(
            """SELECT member_id, confirmed_at FROM checklist_assignments
            WHERE item_id = ? AND member_id = ?""",
            (item_id, member_id),
        ).fetchone()
    return jsonify(
        {
            "member_id": updated["member_id"],
            "confirmed_at": updated["confirmed_at"].isoformat() if updated["confirmed_at"] else None,
        }
    )


@app.post("/api/trips/<slug>/nodes")
def create_node(slug):
    payload = request.get_json(force=True)
    try:
        item, image_urls = node_payload(payload)
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400
    node_id = payload.get("id") or f"node-{os.urandom(6).hex()}"
    try:
        with connection() as db:
            trip = trip_row(db, slug)
            if not trip:
                return jsonify({"error": "Trip not found"}), 404
            if not can_write_trip(db, trip["id"]):
                return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
            db.execute(
                """INSERT INTO nodes
                (id, trip_id, title, description, type, activity_subtype, start_date, start_time, end_date, end_time,
                timezone, city, address, lat, lng, place_provider, provider_place_id, coord_system, status,
                transport_mode, service_number, departure_place, departure_lat, departure_lng,
                departure_provider, departure_provider_place_id, departure_timezone,
                arrival_date, arrival_time, arrival_place, arrival_lat, arrival_lng,
                arrival_provider, arrival_provider_place_id, arrival_timezone, duration_seconds)
                VALUES (:id, :trip_id, :title, :description, :type, :activity_subtype, :start_date, :start_time, :end_date, :end_time,
                :timezone, :city, :address, :lat, :lng, :place_provider, :provider_place_id, :coord_system, :status,
                :transport_mode, :service_number, :departure_place, :departure_lat, :departure_lng,
                :departure_provider, :departure_provider_place_id, :departure_timezone,
                :arrival_date, :arrival_time, :arrival_place, :arrival_lat, :arrival_lng,
                :arrival_provider, :arrival_provider_place_id, :arrival_timezone, :duration_seconds)""",
                {"id": node_id, "trip_id": trip["id"], **item},
            )
            sync_owner_attachments(db, trip["id"], "node", node_id, image_urls)
            sync_project_expense(
                db,
                trip["id"],
                "node",
                node_id,
                payload,
                item["title"],
                default_node_expense_category(item),
                item_date=item.get("start_date"),
            )
            created = node_api_by_id(db, node_id)
    except (TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(created), 201


@app.put("/api/trips/<slug>/nodes/<node_id>")
def update_node(slug, node_id):
    payload = request.get_json(force=True)
    removed_image_urls = []
    try:
        with connection() as db:
            trip = trip_row(db, slug)
            if not trip:
                return jsonify({"error": "Node not found"}), 404
            if not can_write_trip(db, trip["id"]):
                return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
            existing = db.execute(
                "SELECT * FROM nodes WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
                (node_id, trip["id"]),
            ).fetchone()
            if not existing:
                return jsonify({"error": "Node not found"}), 404
            existing_images = image_urls_from_owner(
                db, "node", node_id, existing.get("cover_attachment_id")
            )
            existing_view = {
                **dict(existing),
                "image_url": existing_images[0] if existing_images else "",
                "image_urls": existing_images,
            }
            try:
                item, image_urls = node_payload(payload, existing_view)
            except (ValueError, TypeError) as error:
                return jsonify({"error": str(error)}), 400
            removed_image_urls = list(set(existing_images) - set(image_urls))
            db.execute(
                """UPDATE nodes SET
                title=:title, description=:description, type=:type, activity_subtype=:activity_subtype,
                start_date=:start_date, start_time=:start_time, end_date=:end_date, end_time=:end_time,
                timezone=:timezone, city=:city, address=:address, lat=:lat, lng=:lng, status=:status,
                transport_mode=:transport_mode, departure_place=:departure_place, arrival_place=:arrival_place,
                departure_timezone=:departure_timezone, arrival_timezone=:arrival_timezone,
                arrival_time=:arrival_time, arrival_date=:arrival_date, service_number=:service_number,
                duration_seconds=:duration_seconds, departure_lat=:departure_lat, departure_lng=:departure_lng,
                arrival_lat=:arrival_lat, arrival_lng=:arrival_lng, place_provider=:place_provider,
                provider_place_id=:provider_place_id, coord_system=:coord_system,
                departure_provider=:departure_provider, departure_provider_place_id=:departure_provider_place_id,
                arrival_provider=:arrival_provider, arrival_provider_place_id=:arrival_provider_place_id,
                updated_at=now()
                WHERE id=:id AND trip_id=:trip_id""",
                {"id": node_id, "trip_id": trip["id"], **item},
            )
            sync_owner_attachments(db, trip["id"], "node", node_id, image_urls)
            invalidate_node_routes(db, trip["id"], node_id)
            sync_project_expense(
                db,
                trip["id"],
                "node",
                node_id,
                payload,
                item["title"],
                default_node_expense_category(item),
                item_date=item.get("start_date"),
            )
            updated = node_api_by_id(db, node_id)
    except (TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400
    if removed_image_urls:
        delete_unreferenced_uploads(removed_image_urls)
    return jsonify(updated)


@app.delete("/api/trips/<slug>/nodes/<node_id>")
def delete_node(slug, node_id):
    removed_image_urls = []
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Node not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        existing = db.execute(
            "SELECT id, cover_attachment_id FROM nodes WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (node_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Node not found"}), 404
        removed_image_urls = image_urls_from_owner(
            db, "node", node_id, existing.get("cover_attachment_id")
        )
        invalidate_node_routes(db, trip["id"], node_id)
        db.execute(
            """UPDATE edges SET deleted_at = now(), updated_at = now()
            WHERE trip_id = ? AND deleted_at IS NULL AND (source_node_id = ? OR target_node_id = ?)""",
            (trip["id"], node_id, node_id),
        )
        db.execute(
            "UPDATE nodes SET deleted_at = now(), updated_at = now() WHERE id = ? AND trip_id = ?",
            (node_id, trip["id"]),
        )
        delete_project_expense(db, trip["id"], "node", node_id)
        sync_owner_attachments(db, trip["id"], "node", node_id, [])
    if removed_image_urls:
        delete_unreferenced_uploads(removed_image_urls)
    return "", 204


@app.post("/api/trips/<slug>/lodgings")
def create_lodging(slug):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        try:
            item, image_urls = lodging_payload(payload)
        except (ValueError, TypeError) as error:
            return jsonify({"error": str(error)}), 400
        lodging_id = payload.get("id") or f"lodging-{os.urandom(6).hex()}"
        db.execute(
            """INSERT INTO lodgings
            (id, trip_id, name, address, city, lat, lng, timezone, notes,
            place_provider, provider_place_id, coord_system)
            VALUES (:id, :trip_id, :name, :address, :city, :lat, :lng, :timezone, :notes,
            :place_provider, :provider_place_id, :coord_system)""",
            {"id": lodging_id, "trip_id": trip["id"], **item},
        )
        sync_owner_attachments(db, trip["id"], "lodging", lodging_id, image_urls)
        refresh_route_segments(db, slug)
        result = serialize_trip(db, slug)
    return jsonify(result), 201


@app.put("/api/trips/<slug>/lodgings/<lodging_id>")
def update_lodging(slug, lodging_id):
    payload = request.get_json(force=True)
    removed_image_urls = []
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Lodging not found"}), 404
        existing = db.execute(
            "SELECT * FROM lodgings WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (lodging_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Lodging not found"}), 404
        existing_images = image_urls_from_owner(
            db, "lodging", lodging_id, existing.get("cover_attachment_id")
        )
        existing_view = {
            **dict(existing),
            "image_url": existing_images[0] if existing_images else "",
            "image_urls": existing_images,
        }
        try:
            item, image_urls = lodging_payload(payload, existing_view)
        except (ValueError, TypeError) as error:
            return jsonify({"error": str(error)}), 400
        removed_image_urls = list(set(existing_images) - set(image_urls))
        db.execute(
            """UPDATE lodgings SET name=:name, address=:address, city=:city, lat=:lat, lng=:lng,
            timezone=:timezone, notes=:notes, place_provider=:place_provider,
            provider_place_id=:provider_place_id, coord_system=:coord_system, updated_at=now()
            WHERE id=:id AND trip_id=:trip_id""",
            {"id": lodging_id, "trip_id": trip["id"], **item},
        )
        sync_owner_attachments(db, trip["id"], "lodging", lodging_id, image_urls)
        refresh_route_segments(db, slug)
        result = serialize_trip(db, slug)
    if removed_image_urls:
        delete_unreferenced_uploads(removed_image_urls)
    return jsonify(result)


@app.delete("/api/trips/<slug>/lodgings/<lodging_id>")
def delete_lodging(slug, lodging_id):
    removed_image_urls = []
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Lodging not found"}), 404
        existing = db.execute(
            "SELECT id, cover_attachment_id FROM lodgings WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (lodging_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Lodging not found"}), 404
        removed_image_urls = image_urls_from_owner(
            db, "lodging", lodging_id, existing.get("cover_attachment_id")
        )
        db.execute(
            "UPDATE stays SET deleted_at = now(), updated_at = now() WHERE lodging_id = ? AND trip_id = ? AND deleted_at IS NULL",
            (lodging_id, trip["id"]),
        )
        db.execute(
            "UPDATE lodgings SET deleted_at = now(), updated_at = now() WHERE id = ? AND trip_id = ?",
            (lodging_id, trip["id"]),
        )
        sync_owner_attachments(db, trip["id"], "lodging", lodging_id, [])
        refresh_route_segments(db, slug)
        result = serialize_trip(db, slug)
    if removed_image_urls:
        delete_unreferenced_uploads(removed_image_urls)
    return jsonify(result)


@app.post("/api/trips/<slug>/stays")
def create_stay(slug):
    payload = request.get_json(force=True)
    try:
        with connection() as db:
            trip = trip_row(db, slug)
            if not trip:
                return jsonify({"error": "Trip not found"}), 404
            if not can_write_trip(db, trip["id"]):
                return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
            try:
                item = stay_payload(db, slug, payload)
            except (ValueError, TypeError) as error:
                return jsonify({"error": str(error)}), 400
            stay_id = payload.get("id") or f"stay-{os.urandom(6).hex()}"
            if find_overlapping_stay(db, slug, item, stay_id):
                return jsonify({"error": "该住宿在所选时间已有入住区间，请编辑已有区间或调整日期"}), 409
            lodging = db.execute(
                "SELECT name FROM lodgings WHERE id = ? AND trip_id = ?",
                (item["lodging_id"], trip["id"]),
            ).fetchone()
            db.execute(
                """INSERT INTO stays
                (id, trip_id, lodging_id, check_in_date, check_in_time,
                check_out_date, check_out_time, timezone, guests, room_type, booking_site,
                reservation_no, status, notes)
                VALUES (:id, :trip_id, :lodging_id, :check_in_date, :check_in_time,
                :check_out_date, :check_out_time, :timezone, :guests, :room_type, :booking_site,
                :reservation_no, :status, :notes)""",
                {"id": stay_id, "trip_id": trip["id"], **item},
            )
            sync_project_expense(
                db,
                trip["id"],
                "stay",
                stay_id,
                payload,
                lodging["name"] if lodging else "住宿",
                "accommodation",
                item_date=item["check_in_date"],
                allow_price=True,
            )
            refresh_route_segments(db, slug)
            result = serialize_trip(db, slug)
    except (TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(result), 201


@app.put("/api/trips/<slug>/stays/<stay_id>")
def update_stay(slug, stay_id):
    payload = request.get_json(force=True)
    try:
        with connection() as db:
            trip = trip_row(db, slug)
            if not trip:
                return jsonify({"error": "Stay not found"}), 404
            if not can_write_trip(db, trip["id"]):
                return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
            existing = db.execute(
                "SELECT * FROM stays WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
                (stay_id, trip["id"]),
            ).fetchone()
            if not existing:
                return jsonify({"error": "Stay not found"}), 404
            try:
                item = stay_payload(db, slug, payload, existing)
            except (ValueError, TypeError) as error:
                return jsonify({"error": str(error)}), 400
            if find_overlapping_stay(db, slug, item, stay_id):
                return jsonify({"error": "该住宿在所选时间已有入住区间，请编辑已有区间或调整日期"}), 409
            lodging = db.execute(
                "SELECT name FROM lodgings WHERE id = ? AND trip_id = ?",
                (item["lodging_id"], trip["id"]),
            ).fetchone()
            db.execute(
                """UPDATE stays SET lodging_id=:lodging_id, check_in_date=:check_in_date,
                check_in_time=:check_in_time, check_out_date=:check_out_date,
                check_out_time=:check_out_time, timezone=:timezone, guests=:guests,
                room_type=:room_type, booking_site=:booking_site, reservation_no=:reservation_no,
                status=:status, notes=:notes, updated_at=now()
                WHERE id=:id AND trip_id=:trip_id""",
                {"id": stay_id, "trip_id": trip["id"], **item},
            )
            sync_project_expense(
                db,
                trip["id"],
                "stay",
                stay_id,
                payload,
                lodging["name"] if lodging else "住宿",
                "accommodation",
                item_date=item["check_in_date"],
                allow_price=True,
            )
            refresh_route_segments(db, slug)
            result = serialize_trip(db, slug)
    except (TypeError, ValueError) as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(result)


@app.delete("/api/trips/<slug>/stays/<stay_id>")
def delete_stay(slug, stay_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Stay not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "\u65e0\u6743\u4fee\u6539\u8be5\u884c\u7a0b"}), 403
        if not db.execute(
            "SELECT 1 FROM stays WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (stay_id, trip["id"]),
        ).fetchone():
            return jsonify({"error": "Stay not found"}), 404
        db.execute(
            "UPDATE stays SET deleted_at = now(), updated_at = now() WHERE id = ? AND trip_id = ?",
            (stay_id, trip["id"]),
        )
        delete_project_expense(db, trip["id"], "stay", stay_id)
        refresh_route_segments(db, slug)
        result = serialize_trip(db, slug)
    return jsonify(result)


@app.put("/api/trips/<slug>/edges/<edge_id>")
def update_edge(slug, edge_id):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Route segment not found"}), 404
        existing = db.execute(
            "SELECT * FROM edges WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (edge_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Route segment not found"}), 404
        try:
            item = edge_payload(payload, existing)
        except (ValueError, TypeError) as error:
            return jsonify({"error": str(error)}), 400
        db.execute(
            """UPDATE edges SET transport_type = ?, route_preference = ?, is_manual = ?,
            is_locked = ?, display_status = ?, updated_at = now()
            WHERE id = ? AND trip_id = ?""",
            (
                item["transport_type"],
                item["route_preference"],
                item["is_manual"],
                item["is_locked"],
                item["display_status"],
                edge_id,
                trip["id"],
            ),
        )
        refresh_edge_route(db, slug, edge_id)
        result = serialize_trip(db, slug)
    return jsonify(result)


@app.post("/api/trips/<slug>/auto-connect")
def auto_connect(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        nodes = list(db.execute(
            """SELECT id, title, type, day, start_date AS date, start_time AS time,
            end_date, end_time,
            lat, lng, transport_mode, departure_lat, departure_lng, arrival_lat, arrival_lng,
            arrival_time, arrival_date
            FROM nodes_with_day
            WHERE trip_id = ? AND deleted_at IS NULL
            AND status != 'unscheduled' AND day > 0 AND start_time IS NOT NULL
            ORDER BY day, start_time, title""",
            (trip["id"],),
        ))
        nodes.sort(key=lambda node: (event_entry_absolute(node), event_exit_absolute(node), node["title"]))
        existing_edges = {
            row["id"]: dict(row)
            for row in db.execute(
                """SELECT id, transport_type, route_preference, is_manual, is_locked, display_status
                FROM edges WHERE trip_id = ?""",
                (trip["id"],),
            )
        }
        generated = []
        for index, current in enumerate(nodes[:-1]):
            following = nodes[index + 1]
            source_anchor = event_exit_anchor(current)
            target_anchor = event_entry_anchor(following)
            if event_exit_day(current) != event_entry_day(following):
                continue
            source_point = node_anchor_point(current, source_anchor)
            target_point = node_anchor_point(following, target_anchor)
            distance_meters = haversine_meters(source_point[0], source_point[1], target_point[0], target_point[1])
            if distance_meters < 80:
                continue
            edge_id = f"auto-{current['id']}-{following['id']}"
            existing = existing_edges.get(edge_id)
            transport_type = default_connection_transport_type(source_point, target_point)
            km = distance_meters / 1000
            duration = f"{max(5, round(km * (15 if transport_type == 'walk' else 1.3)))} min"
            if existing and existing["is_locked"]:
                transport_type = existing["transport_type"]
            generated.append(
                {
                    "id": edge_id,
                    "trip_id": trip["id"],
                    "source_node_id": current["id"],
                    "target_node_id": following["id"],
                    "source_anchor": source_anchor,
                    "target_anchor": target_anchor,
                    "link_kind": "connection",
                    "transport_type": transport_type,
                    "route_preference": existing["route_preference"] if existing and existing["is_locked"] else "recommended",
                    "is_manual": existing["is_manual"] if existing and existing["is_locked"] else False,
                    "is_locked": existing["is_locked"] if existing and existing["is_locked"] else False,
                    "display_status": existing["display_status"] if existing and existing["is_locked"] else "visible",
                    "sort_order": index,
                }
            )
        generated_ids = [edge["id"] for edge in generated]
        if generated_ids:
            placeholders = ",".join("?" for _ in generated_ids)
            db.execute(
                f"UPDATE edges SET deleted_at = now(), updated_at = now() WHERE trip_id = ? AND deleted_at IS NULL AND id NOT IN ({placeholders})",
                (trip["id"], *generated_ids),
            )
        else:
            db.execute(
                "UPDATE edges SET deleted_at = now(), updated_at = now() WHERE trip_id = ? AND deleted_at IS NULL",
                (trip["id"],),
            )
        db.executemany(
            """INSERT INTO edges
            (id, trip_id, source_node_id, target_node_id, source_anchor, target_anchor, link_kind,
            transport_type, route_preference, is_manual, is_locked, display_status, sort_order)
            VALUES (:id, :trip_id, :source_node_id, :target_node_id, :source_anchor, :target_anchor,
            :link_kind, :transport_type, :route_preference, :is_manual, :is_locked, :display_status, :sort_order)
            ON CONFLICT(id) DO UPDATE SET
            trip_id=excluded.trip_id,
            source_node_id=excluded.source_node_id,
            target_node_id=excluded.target_node_id,
            source_anchor=excluded.source_anchor,
            target_anchor=excluded.target_anchor,
            link_kind=excluded.link_kind,
            transport_type=excluded.transport_type,
            route_preference=excluded.route_preference,
            is_manual=excluded.is_manual,
            is_locked=excluded.is_locked,
            display_status=excluded.display_status,
            sort_order=excluded.sort_order,
            deleted_at=NULL,
            updated_at=now()""",
            generated,
        )
        refresh_route_segments(db, slug)
        result = serialize_trip(db, slug)
    return jsonify(result)


@app.post("/api/trips/<slug>/reset")
def reset(slug):
    if slug != TRIP["slug"]:
        return jsonify({"error": "Trip not found"}), 404
    with connection() as db:
        reset_trip(db)
        trip = serialize_trip(db, slug)
    return jsonify(trip)


@app.post("/api/auth/login")
def auth_login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    if not username or not password:
        return jsonify({"error": "请输入用户名和密码"}), 400
    key = login_attempt_key(username)
    if login_rate_limited(key):
        return jsonify({"error": "登录尝试过于频繁，请稍后再试"}), 429
    with connection() as db:
        row = db.execute(
            "SELECT * FROM users WHERE lower(username) = lower(?) AND deleted_at IS NULL LIMIT 1",
            (username,),
        ).fetchone()
        valid = False
        if row and row.get("password_hash"):
            try:
                valid = check_password_hash(row["password_hash"], password)
            except ValueError:
                valid = False
        if not valid or row.get("status") != "active":
            record_login_failure(key)
            return jsonify({"error": "用户名或密码错误"}), 401
        db.execute(
            "UPDATE users SET last_login_at = now(), updated_at = now() WHERE id = ?",
            (row["id"],),
        )
        row = db.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
        session.clear()
        session.permanent = True
        session["user_id"] = row["id"]
        session["username"] = row.get("username") or ""
        clear_login_failures(key)
        return jsonify({"user": user_api(row)})


@app.get("/api/auth/me")
def auth_me():
    with connection() as db:
        user = current_user(db)
        if not user:
            return jsonify({"error": "请先登录"}), 401
        return jsonify({"user": user_api(user)})


@app.post("/api/auth/logout")
def auth_logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/admin/users")
def admin_list_users():
    with connection() as db:
        user = current_user(db)
        if not user:
            return jsonify({"error": "请先登录"}), 401
        if not user.get("is_admin"):
            return jsonify({"error": "无权管理账号"}), 403
        rows = db.execute(
            "SELECT * FROM users WHERE deleted_at IS NULL ORDER BY created_at"
        ).fetchall()
        return jsonify({"users": [user_api(row) for row in rows]})


@app.post("/api/admin/users")
def admin_create_user():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    nickname = str(payload.get("nickname", "")).strip() or username
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        return jsonify({"error": "用户名需为 3-32 位字母、数字、下划线、点或短横线"}), 400
    if len(password) < 8:
        return jsonify({"error": "密码至少 8 位"}), 400
    with connection() as db:
        user = current_user(db)
        if not user:
            return jsonify({"error": "请先登录"}), 401
        if not user.get("is_admin"):
            return jsonify({"error": "无权管理账号"}), 403
        exists = db.execute(
            "SELECT id FROM users WHERE lower(username) = lower(?) AND deleted_at IS NULL",
            (username,),
        ).fetchone()
        if exists:
            return jsonify({"error": "用户名已存在"}), 409
        user_id = f"user-{uuid.uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO users (id, username, password_hash, nickname, status, is_admin)
            VALUES (?, ?, ?, ?, 'active', ?)""",
            (user_id, username, generate_password_hash(password), nickname, bool(payload.get("is_admin"))),
        )
        created = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return jsonify({"user": user_api(created)}), 201


@app.patch("/api/admin/users/<user_id>")
def admin_update_user(user_id):
    payload = request.get_json(silent=True) or {}
    with connection() as db:
        admin = current_user(db)
        if not admin:
            return jsonify({"error": "请先登录"}), 401
        if not admin.get("is_admin"):
            return jsonify({"error": "无权管理账号"}), 403
        target = db.execute(
            "SELECT * FROM users WHERE id = ? AND deleted_at IS NULL", (user_id,)
        ).fetchone()
        if not target:
            return jsonify({"error": "账号不存在"}), 404
        updates = []
        params = []
        if "nickname" in payload:
            updates.append("nickname = ?")
            params.append(str(payload.get("nickname") or "").strip())
        if "status" in payload:
            status = str(payload.get("status") or "").strip()
            if status not in {"pending", "active", "disabled"}:
                return jsonify({"error": "账号状态无效"}), 400
            if user_id == admin["id"] and status == "disabled":
                return jsonify({"error": "不能停用当前登录账号"}), 400
            updates.append("status = ?")
            params.append(status)
        if "is_admin" in payload:
            if user_id == admin["id"] and not bool(payload.get("is_admin")):
                return jsonify({"error": "不能取消当前登录账号的管理员权限"}), 400
            updates.append("is_admin = ?")
            params.append(bool(payload.get("is_admin")))
        if "password" in payload:
            password = str(payload.get("password") or "")
            if len(password) < 8:
                return jsonify({"error": "密码至少 8 位"}), 400
            updates.append("password_hash = ?")
            params.append(generate_password_hash(password))
        if updates:
            params.extend([user_id])
            db.execute(
                f"UPDATE users SET {', '.join(updates)}, updated_at = now() WHERE id = ?",
                params,
            )
        target = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return jsonify({"user": user_api(target)})


@app.get("/api/users")
def list_active_users():
    query = str(request.args.get("q", "")).strip()
    with connection() as db:
        user = current_user(db)
        if not user:
            return jsonify({"error": "请先登录"}), 401
        rows = db.execute(
            """SELECT * FROM users
            WHERE status = 'active' AND deleted_at IS NULL
              AND (nickname ILIKE ? OR username ILIKE ? OR id = ?)
            ORDER BY nickname, created_at LIMIT 50""",
            (f"%{query}%", f"%{query}%", query),
        ).fetchall()
        return jsonify({"users": [user_api(row) for row in rows]})


@app.get("/")
@app.get("/<path:path>")
def serve_spa(path=""):
    target = DIST_DIR / path
    if path and target.exists() and target.is_file():
        return send_from_directory(DIST_DIR, path)
    if (DIST_DIR / "index.html").exists():
        return send_from_directory(DIST_DIR, "index.html")
    return jsonify({"message": "Frontend has not been built yet. Run npm run build."}), 404


init_database()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), debug=os.environ.get("FLASK_DEBUG") == "1")
