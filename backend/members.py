"""Trip membership and ownership transfer."""

import re
import uuid

from flask import (
    Blueprint,
    jsonify,
    request,
)

from backend.access import can_manage_members, can_view_trip, trip_row
from backend.files import local_upload_filename
from backend.transactions import connection

bp = Blueprint("members", __name__)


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
        raise ValueError("请填写成员姓名")
    if len(name) > 40:
        raise ValueError("成员姓名不能超过 40 个字符")
    role = str(source.get("role") or "editor").strip()
    if role not in {"owner", "editor", "viewer"}:
        raise ValueError("成员角色无效")
    user_id = str(source.get("user_id") or "").strip() or None
    state = str(source.get("state") or "").strip()
    if not state:
        state = "active" if user_id else "invited"
    if state not in {"invited", "active", "left"}:
        raise ValueError("成员状态无效")
    avatar_url = str(source.get("avatar_url", "")).strip()
    if avatar_url and not (
        local_upload_filename(avatar_url)
        or avatar_url.startswith("https://")
        or avatar_url.startswith("http://")
    ):
        raise ValueError("头像地址无效")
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


@bp.get("/api/trips/<slug>/members")
def get_members(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "无权访问该行程"}), 403
        rows = db.execute(
            """SELECT * FROM trip_members
            WHERE trip_id = ? AND deleted_at IS NULL
            ORDER BY sort_order, created_at, id""",
            (trip["id"],),
        ).fetchall()
    return jsonify([member_api(row) for row in rows])


@bp.post("/api/trips/<slug>/members")
def create_member(slug):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "只有行程所有者可以管理成员"}), 403
        try:
            fields = member_payload(payload)
        except (TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        if fields["role"] == "owner":
            return jsonify(error="请使用转移所有权更换所有者"), 409
        if not fields["user_id"]:
            return jsonify(error="请选择已有账号"), 400
        if fields["user_id"]:
            if not db.execute(
                "SELECT 1 FROM users WHERE id = ? AND status='active' AND deleted_at IS NULL",
                (fields["user_id"],),
            ).fetchone():
                return jsonify({"error": "用户不存在"}), 400
            if db.execute(
                """SELECT 1 FROM trip_members
                WHERE trip_id = ? AND user_id = ? AND deleted_at IS NULL""",
                (trip["id"], fields["user_id"]),
            ).fetchone():
                return jsonify({"error": "该用户已在行程中"}), 409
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


@bp.put("/api/trips/<slug>/members/<member_id>")
def update_member(slug, member_id):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "只有行程所有者可以管理成员"}), 403
        existing = db.execute(
            """SELECT * FROM trip_members
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (member_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Member not found"}), 404
        try:
            fields = member_payload(payload, existing)
        except (TypeError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        if existing["role"] == "owner" and (
            fields["user_id"] != trip["owner_id"] or fields["state"] != "active"
        ):
            return jsonify(error="请使用转移所有权功能更换所有者"), 409
        if existing["role"] == "owner" and fields["role"] != "owner":
            return jsonify({"error": "请先转移所有权，再修改当前所有者角色"}), 409
        if fields["role"] == "owner" and existing["role"] != "owner":
            return jsonify(error="请使用转移所有权更换所有者"), 409
        if existing["user_id"] and fields["user_id"] != existing["user_id"]:
            return jsonify(error="账号已绑定，请移除后重新邀请"), 409
        if fields["user_id"]:
            if not db.execute(
                "SELECT 1 FROM users WHERE id = ? AND status='active' AND deleted_at IS NULL",
                (fields["user_id"],),
            ).fetchone():
                return jsonify({"error": "用户不存在"}), 400
            duplicate = db.execute(
                """SELECT 1 FROM trip_members
                WHERE trip_id = ? AND user_id = ? AND id <> ? AND deleted_at IS NULL""",
                (trip["id"], fields["user_id"], member_id),
            ).fetchone()
            if duplicate:
                return jsonify({"error": "该用户已在行程中"}), 409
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


@bp.delete("/api/trips/<slug>/members/<member_id>")
def delete_member(slug, member_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "只有行程所有者可以管理成员"}), 403
        existing = db.execute(
            """SELECT * FROM trip_members
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (member_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Member not found"}), 404
        if existing["role"] == "owner":
            return jsonify({"error": "请先转移所有权，再移除所有者"}), 409
        db.execute("DELETE FROM checklist_assignments WHERE member_id = ?", (member_id,))
        db.execute(
            """UPDATE trip_members SET deleted_at = CURRENT_TIMESTAMP, state = 'left',
            updated_at = CURRENT_TIMESTAMP WHERE id = ? AND trip_id = ?""",
            (member_id, trip["id"]),
        )
    return "", 204


@bp.post("/api/trips/<slug>/members/<member_id>/transfer-owner")
def transfer_owner(slug, member_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_manage_members(db, trip["id"]):
            return jsonify({"error": "只有行程所有者可以转移所有权"}), 403
        target = db.execute(
            """SELECT * FROM trip_members
            WHERE id = ? AND trip_id = ? AND deleted_at IS NULL""",
            (member_id, trip["id"]),
        ).fetchone()
        if not target:
            return jsonify({"error": "Member not found"}), 404
        if target["role"] == "owner":
            return jsonify({"error": "该成员已是所有者"}), 409
        if (
            target["state"] != "active"
            or not target["user_id"]
            or not db.execute(
                "SELECT 1 FROM users WHERE id=? AND status='active' AND deleted_at IS NULL FOR SHARE",
                (target["user_id"],),
            ).fetchone()
        ):
            return jsonify(error="请先绑定并启用该成员账号"), 409
        current_owner = db.execute(
            """SELECT * FROM trip_members
            WHERE trip_id = ? AND role = 'owner' AND deleted_at IS NULL""",
            (trip["id"],),
        ).fetchone()
        if not current_owner or current_owner["user_id"] != trip["owner_id"]:
            return jsonify(error="所有者记录不一致，请管理员核对"), 409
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
            """UPDATE trips SET owner_id = ?, updated_at = CURRENT_TIMESTAMP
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
