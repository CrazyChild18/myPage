"""Per-member assignments and confirmations."""

import datetime
import re
import uuid

from flask import (
    Blueprint,
    jsonify,
    request,
)

from backend.access import can_view_trip, trip_id_for_slug, trip_row
from backend.transactions import connection

bp = Blueprint("checklist", __name__)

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


def checklist_item_payload(db, slug, payload, existing=None):
    source = {**(dict(existing) if existing else {}), **payload}
    title = str(source.get("title", "")).strip()
    if not title:
        raise ValueError("请填写确认事项")
    if len(title) > 120:
        raise ValueError("事项标题不能超过 120 个字符")
    category = str(source.get("category") or "other").strip()
    if category not in CHECKLIST_CATEGORIES:
        raise ValueError("确认事项分类无效")
    due_date = str(source.get("due_date") or "").strip()
    if due_date:
        datetime.date.fromisoformat(due_date)
    link_url = str(source.get("link_url", "")).strip()
    if link_url and not re.match(r"^https?://", link_url, re.IGNORECASE):
        raise ValueError("相关链接需要以 http:// 或 https:// 开头")
    member_ids = source.get("member_ids", [])
    if not isinstance(member_ids, list):
        raise ValueError("所需确认成员格式无效")
    member_ids = list(dict.fromkeys(str(value).strip() for value in member_ids if str(value).strip()))
    if not member_ids:
        raise ValueError("请至少选择一名需要确认的成员")
    trip_id = trip_id_for_slug(db, slug)
    rows = (
        db.execute(
            "SELECT id FROM trip_members WHERE trip_id = ? AND deleted_at IS NULL", (trip_id,)
        ).fetchall()
        if trip_id
        else []
    )
    valid_ids = {row["id"] for row in rows}
    if any(member_id not in valid_ids for member_id in member_ids):
        raise ValueError("所选成员不属于当前旅行")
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
            FROM trip_members WHERE trip_id = ? AND deleted_at IS NULL ORDER BY sort_order, created_at, id""",
            (trip_id,),
        )
    ]
    assignments = {}
    for row in db.execute(
        """SELECT ca.item_id, ca.member_id, ca.confirmed_at
        FROM checklist_assignments ca
        JOIN checklist_items ci ON ci.id = ca.item_id
        JOIN trip_members m ON m.id=ca.member_id AND m.deleted_at IS NULL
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
        """SELECT id, revision, title, category, notes, link_url, due_date, sort_order, created_by_member_id
        FROM checklist_items WHERE trip_id = ? AND deleted_at IS NULL
        ORDER BY category, sort_order, created_at, id""",
        (trip_id,),
    ):
        item = dict(row)
        item["due_date"] = item["due_date"].isoformat() if item["due_date"] else ""
        item["members"] = assignments.get(item["id"], [])
        items.append(item)
    return {"members": members, "items": items}


@bp.get("/api/trips/<slug>/checklist")
def get_checklist(slug):
    with connection() as db:
        if not trip_row(db, slug):
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "无权访问该行程"}), 403
        result = serialize_checklist(db, slug)
    return jsonify(result)


@bp.post("/api/trips/<slug>/checklist/items")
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
            (
                item_id,
                trip["id"],
                item["title"],
                item["category"],
                item["notes"],
                item["link_url"],
                item["due_date"],
                item["sort_order"],
                item["created_by_member_id"],
            ),
        )
        db.executemany(
            """INSERT INTO checklist_assignments (item_id, member_id)
            VALUES (:item_id, :member_id) ON CONFLICT DO NOTHING""",
            [{"item_id": item_id, "member_id": value} for value in member_ids],
        )
        result = serialize_checklist(db, slug)
    return jsonify(result), 201


@bp.put("/api/trips/<slug>/checklist/items/<item_id>")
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
            (
                item["title"],
                item["category"],
                item["notes"],
                item["link_url"],
                item["due_date"],
                item["sort_order"],
                item["created_by_member_id"],
                item_id,
                trip["id"],
            ),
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


@bp.delete("/api/trips/<slug>/checklist/items/<item_id>")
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


@bp.put("/api/trips/<slug>/checklist/items/<item_id>/members/<member_id>")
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
