"""Identity, membership and trip revision helpers."""

import datetime

from flask import (
    current_app,
    g,
    session,
)
from itsdangerous import URLSafeTimedSerializer


def date_text(value):
    if value is None or value == "":
        return ""
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()[:10]
    return str(value)[:10]


def parse_date_value(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, datetime.datetime):
        return value.date()
    return datetime.date.fromisoformat(str(value)[:10])


def trip_row(db, slug):
    return db.execute(
        "SELECT * FROM trips WHERE slug = ? AND deleted_at IS NULL",
        (slug,),
    ).fetchone()


def trip_id_for_slug(db, slug):
    row = trip_row(db, slug)
    return row["id"] if row else None


SYNC_REVISION_TABLES = (
    "trips",
    "trip_members",
    "itinerary_items",
    "placements",
    "checklist_items",
    "expenses",
    "reminders",
    "attachments",
    "expense_categories",
    "expense_buckets",
)


# Compute the complete revision in one round trip. Table names below are constants.
_REVISION_PARTS = [
    f"SELECT max(revision) FROM {table} WHERE {'id' if table == 'trips' else 'trip_id'} = :trip"
    for table in SYNC_REVISION_TABLES
] + [
    f"SELECT max(d.revision) FROM {detail} d JOIN {parent} i ON i.id=d.{fk} WHERE i.trip_id=:trip"
    for detail, parent, fk in (
        ("checklist_assignments", "checklist_items", "item_id"),
        ("expense_shares", "expenses", "expense_id"),
        *(
            (table, "itinerary_items", "item_id")
            for table in ("event_stops", "activity_details", "lodging_details", "transport_details")
        ),
    )
]
_REVISION_EXPR = "GREATEST(0,(" + "),(".join(_REVISION_PARTS) + "))"
_REVISION_SQL = "SELECT " + _REVISION_EXPR + " AS value"
LIST_REVISION_SQL = _REVISION_EXPR.replace(":trip", "root.id")


def trip_revision(db, trip_id):
    return db.execute(_REVISION_SQL, {"trip": trip_id}).fetchone()["value"]


def actor_user_id():
    return getattr(g, "actor", None)


def can_view_trip(db, slug):
    trip = trip_row(db, slug)
    return bool(trip and actor_role(db, trip["id"]))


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
    if db.execute(
        "SELECT 1 FROM trips WHERE id=? AND owner_id=? AND deleted_at IS NULL", (trip_id, user_id)
    ).fetchone():
        return "owner"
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


def can_write_trip(db, trip_id):
    return actor_role(db, trip_id) in {"owner", "editor"}


def can_manage_members(db, trip_id):
    return actor_role(db, trip_id) == "owner"


def token_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="voyage-native-v1")
