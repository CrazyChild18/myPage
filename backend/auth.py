"""Login, per-device sessions and account administration."""

import os
import re
import secrets
import threading
import time
import uuid

from flask import (
    Blueprint,
    current_app,
    g,
    jsonify,
    request,
    session,
)
from werkzeug.security import check_password_hash, generate_password_hash

from backend.access import current_user, token_signer
from backend.settings import DEFAULT_OWNER_ID, DEFAULT_OWNER_NAME
from backend.transactions import connection

bp = Blueprint("auth", __name__)


def bootstrap_admin_from_env(db):
    """Initialize an empty database, or name the existing single v3 administrator once."""
    username = os.getenv("BOOTSTRAP_USERNAME", "").strip()
    password = os.getenv("BOOTSTRAP_PASSWORD", "")
    if not username and not password:
        return
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username) or not 8 <= len(password) <= 256:
        raise RuntimeError("Check BOOTSTRAP_USERNAME and BOOTSTRAP_PASSWORD (length 8–256).")
    users = db.execute(
        "SELECT id, username, password_hash, is_admin, status FROM users WHERE deleted_at IS NULL"
    ).fetchall()
    if any(row["username"] or row["password_hash"] for row in users):
        return
    if not users:
        db.execute(
            """INSERT INTO users (id,nickname,status,is_admin,username,password_hash)
            VALUES (?,?,'active',true,?,?)""",
            (DEFAULT_OWNER_ID, DEFAULT_OWNER_NAME, username, generate_password_hash(password)),
        )
        return
    admins = [row for row in users if row["is_admin"] and row["status"] == "active"]
    if len(admins) != 1:
        raise RuntimeError(
            "Legacy bootstrap requires exactly one active administrator without credentials."
        )
    db.execute(
        """UPDATE users SET username=?,password_hash=?,updated_at=now() WHERE id=?""",
        (username, generate_password_hash(password), admins[0]["id"]),
    )


LOGIN_ATTEMPTS = {}
LOGIN_ATTEMPTS_LOCK = threading.Lock()
LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "10"))
LOGIN_WINDOW_SECONDS = int(os.environ.get("LOGIN_WINDOW_SECONDS", "600"))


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


@bp.post("/api/auth/login")
def auth_login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    if not username or not password or len(username) > 32 or len(password) > 256:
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
        session["version"] = row["auth_version"]
        sid = secrets.token_urlsafe(24)
        db.execute("DELETE FROM auth_sessions WHERE expires_at <= now()")
        db.execute(
            "INSERT INTO auth_sessions(id,user_id,expires_at) VALUES(?,?,now()+?)",
            (sid, row["id"], current_app.permanent_session_lifetime),
        )
        session["sid"] = sid
        clear_login_failures(key)
        if payload.get("client") == "native":
            session.clear()
            return jsonify(
                user=user_api(row), token=token_signer().dumps([row["id"], row["auth_version"], sid])
            )
        return jsonify({"user": user_api(row)})


@bp.get("/api/auth/session")
def auth_session():
    return jsonify(user=user_api(g.user) if g.get("user") else None)


@bp.get("/api/auth/me")
def auth_me():
    with connection() as db:
        user = current_user(db)
        if not user:
            return jsonify({"error": "请先登录"}), 401
        return jsonify({"user": user_api(user)})


@bp.post("/api/auth/logout")
def auth_logout():
    g.db.execute("DELETE FROM auth_sessions WHERE id=? AND user_id=?", (g.sid, g.actor))
    session.clear()
    return jsonify({"ok": True})


@bp.get("/api/admin/users")
def admin_list_users():
    with connection() as db:
        user = current_user(db)
        if not user:
            return jsonify({"error": "请先登录"}), 401
        if not user.get("is_admin"):
            return jsonify({"error": "无权管理账号"}), 403
        rows = db.execute("SELECT * FROM users WHERE deleted_at IS NULL ORDER BY created_at").fetchall()
        return jsonify({"users": [user_api(row) for row in rows]})


@bp.post("/api/admin/users")
def admin_create_user():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    nickname = str(payload.get("nickname", "")).strip() or username
    if "is_admin" in payload and not isinstance(payload["is_admin"], bool):
        raise ValueError("管理员标记无效")
    if len(nickname) > 40:
        raise ValueError("昵称不能超过 40 个字")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        return jsonify({"error": "用户名需为 3-32 位字母、数字、下划线、点或短横线"}), 400
    if not 8 <= len(password) <= 256:
        return jsonify({"error": "密码需为 8 到 256 位"}), 400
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
            (
                user_id,
                username,
                generate_password_hash(password),
                nickname,
                bool(payload.get("is_admin")),
            ),
        )
        created = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return jsonify({"user": user_api(created)}), 201


@bp.put("/api/admin/users/<user_id>")
@bp.patch("/api/admin/users/<user_id>")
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
            if len(str(payload.get("nickname") or "").strip()) > 40:
                raise ValueError("昵称不能超过 40 个字")
            updates.append("nickname = ?")
            params.append(str(payload.get("nickname") or "").strip())
        if "status" in payload:
            status = str(payload.get("status") or "").strip()
            if status not in {"pending", "active", "disabled"}:
                return jsonify({"error": "账号状态无效"}), 400
            if user_id == admin["id"] and status != "active":
                return jsonify({"error": "不能停用当前登录账号"}), 400
            updates.append("status = ?")
            params.append(status)
        if "is_admin" in payload:
            if not isinstance(payload["is_admin"], bool):
                raise ValueError("管理员标记无效")
            if user_id == admin["id"] and not bool(payload.get("is_admin")):
                return jsonify({"error": "不能取消当前登录账号的管理员权限"}), 400
            updates.append("is_admin = ?")
            params.append(bool(payload.get("is_admin")))
        if "password" in payload:
            password = str(payload.get("password") or "")
            if not 8 <= len(password) <= 256:
                return jsonify({"error": "密码需为 8 到 256 位"}), 400
            updates.append("password_hash = ?")
            params.append(generate_password_hash(password))
        if "password" in payload or "status" in payload:
            updates.append("auth_version=auth_version+1")
        if updates:
            params.extend([user_id])
            db.execute(
                f"UPDATE users SET {', '.join(updates)}, updated_at = now() WHERE id = ?",
                params,
            )
        target = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return jsonify({"user": user_api(target)})


@bp.get("/api/users")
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
        return jsonify(users=[{k: r[k] for k in ("id", "nickname", "username")} for r in rows])


@bp.put("/api/auth/me")
@bp.patch("/api/auth/me")
def update_me():
    data = request.get_json()
    user = current_user(g.db)
    name = str(data.get("nickname", user["nickname"])).strip()
    if not 1 <= len(name) <= 40:
        raise ValueError("昵称长度需为 1 到 40 个字")
    if data.get("password"):
        if (
            not isinstance(data["password"], str)
            or not 8 <= len(data["password"]) <= 256
            or not isinstance(data.get("current_password"), str)
            or not check_password_hash(user["password_hash"], data["current_password"])
        ):
            raise ValueError("请检查原密码，新密码需为 8 到 256 位")
        g.db.execute(
            "UPDATE users SET password_hash=?,auth_version=auth_version+1 WHERE id=?",
            (generate_password_hash(data["password"]), g.actor),
        )
        session.clear()
    g.db.execute("UPDATE users SET nickname=? WHERE id=?", (name, g.actor))
    return jsonify(user=user_api(current_user(g.db)))
