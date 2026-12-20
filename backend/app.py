"""WSGI entry point, shared authorization, transaction policy and SPA routes."""

import datetime
import hashlib
import json
import os
import secrets
from ipaddress import ip_address, ip_network
from pathlib import Path

import psycopg
from flask import (
    Flask,
    g,
    jsonify,
    request,
    send_from_directory,
    session,
)
from flask.sessions import SecureCookieSessionInterface
from flask_compress import Compress
from itsdangerous import BadSignature
from werkzeug.exceptions import RequestEntityTooLarge

from backend import (
    assistant,
    auth,
    checklist,
    events,
    expenses,
    files,
    maps,
    members,
    trips,
)
from backend.access import actor_role, token_signer, trip_revision, trip_row
from backend.auth import bootstrap_admin_from_env
from backend.coordinates import gcj02_to_wgs84
from backend.database import connection as new_connection
from backend.database import migrate_database
from backend.expenses import ensure_expense_defaults
from backend.settings import DIST_DIR, MAX_ATTACHMENT_BYTES
from backend.transactions import connection, finish_transaction


def is_lan_http():
    """Allow only the explicitly configured direct LAN endpoint."""
    origin = os.environ.get("LAN_HTTP_ORIGIN", "").rstrip("/")
    subnet = os.environ.get("LAN_HTTP_SUBNET", "")
    if not origin or not subnet or request.scheme != "http" or request.host_url != origin + "/":
        return False
    try:
        address = ip_address(request.remote_addr or "")
        return address.is_private and address in ip_network(subnet)
    except ValueError:
        return False


class SiteSessions(SecureCookieSessionInterface):
    def get_cookie_name(self, app):
        name = super().get_cookie_name(app)
        return name + "_lan" if is_lan_http() else name

    def get_cookie_secure(self, app):
        return False if is_lan_http() else super().get_cookie_secure(app)


app = Flask(__name__, static_folder=None)
app.session_interface = SiteSessions()
app.config["MAX_CONTENT_LENGTH"] = MAX_ATTACHMENT_BYTES + 65536
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_NAME"] = "voyageplanner_session"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = datetime.timedelta(
    days=int(os.environ.get("SESSION_DAYS", "30"))
)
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


@app.errorhandler(RequestEntityTooLarge)
def image_too_large(_error):
    return jsonify({"error": "附件不能超过 20 MB"}), 413


def view_name():
    return (request.endpoint or "").rsplit(".", 1)[-1]


def init_database():
    migrate_database(retries=30, retry_delay=2)
    with connection() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (8520260713,))
        bootstrap_admin_from_env(db)
        count = db.execute("SELECT COUNT(*) AS count FROM trips").fetchone()["count"]
        if count == 0 and os.environ.get("SEED_DEMO") == "1":
            from backend.legacy import reset_trip
            from backend.seed_data import TRIP

            reset_trip(db)
            events.import_legacy(db, trip_row(db, TRIP["slug"]), gcj02_to_wgs84)
            # This sample is imported after the v9 migration on a fresh database.
            db.execute("""UPDATE attachments SET purpose='photo'
                WHERE owner_type='itinerary_item' AND kind='image'""")
        for row in db.execute("SELECT id FROM trips WHERE deleted_at IS NULL").fetchall():
            ensure_expense_defaults(db, row["id"])


@app.get("/api/health")
def health():
    with connection() as db:
        db.execute("SELECT 1").fetchone()
    return jsonify({"status": "ok", "database": "postgresql"})


@app.get("/voyage-sw.js")
def retire_service_worker():
    response = send_from_directory(
        Path(__file__).parent, "retire-sw.js", mimetype="application/javascript"
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
@app.get("/<path:path>")
def serve_spa(path=""):
    target = DIST_DIR / path
    if path and target.exists() and target.is_file():
        return send_from_directory(DIST_DIR, path)
    if path.startswith(("assets/", "static/")) or "." in Path(path).name:
        return "", 404
    if (DIST_DIR / "index.html").exists():
        return send_from_directory(DIST_DIR, "index.html")
    return jsonify(
        {"message": "Frontend has not been built yet. Run npm --prefix frontend run build:h5."}
    ), 404


@app.teardown_request
def rollback_unfinished(_exc):
    finish_transaction(False)


@app.after_request
def finish_request(response):
    finish_transaction(response.status_code < 400)
    if request.path.startswith(("/uploads/", "/api/")):
        response.headers.setdefault(
            "Cache-Control",
            "private, no-cache" if view_name() == "get_trip_bundle" else "private, no-store",
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(ValueError)
def invalid_value(exc):
    return jsonify(error=str(exc)), 400


@app.errorhandler(psycopg.IntegrityError)
def conflicting_write(_exc):
    return jsonify(error="数据冲突，请刷新后检查必填项和关联记录"), 409


@app.errorhandler(psycopg.DataError)
def invalid_write(_exc):
    return jsonify(error="数据格式或范围无效"), 400


def missing_session():
    if view_name() == "auth_session":
        return jsonify(user=None)
    return jsonify(error="请重新登录"), 401


@app.before_request
def authorized_request():
    if not request.path.startswith(("/api/", "/uploads/")) or view_name() in {
        "health",
        "assistant_tool",
    }:
        return
    if view_name() == "serve_spa" or not view_name():
        return jsonify(error="接口不存在"), 404
    writing = request.method not in ("GET", "HEAD", "OPTIONS")
    auth = request.headers.get("Authorization", "")
    bearer = auth[7:] if auth.startswith("Bearer ") else ""
    if writing and request.is_json and not isinstance(request.get_json(silent=True), dict):
        return jsonify(error="请求内容必须是 JSON 对象"), 400
    if writing and (not bearer or view_name() == "auth_login"):
        origin = request.headers.get("Origin")
        expected = os.environ.get("PUBLIC_ORIGIN") or request.host_url
        if is_lan_http():
            expected = request.host_url
        if (origin and origin.rstrip("/") != expected.rstrip("/")) or (
            not origin and request.headers.get("X-Voyage-Client") != "web"
        ):
            return jsonify(error="请从本站提交请求"), 403
    if view_name() == "auth_login":
        return
    uid, version, sid = session.get("user_id"), session.get("version"), session.get("sid")
    if bearer:
        try:
            uid, version, sid = token_signer().loads(
                bearer, max_age=app.permanent_session_lifetime.total_seconds()
            )
        except (BadSignature, ValueError, TypeError):
            return missing_session()
    if not uid or not sid:
        return missing_session()
    db = g.db = new_connection().__enter__()
    if not writing or view_name() == "copy_trip":
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    actor = db.execute(
        """SELECT u.* FROM users u JOIN auth_sessions s ON s.user_id=u.id
       WHERE s.id=? AND s.expires_at>now() AND u.id=? AND u.auth_version=? AND u.deleted_at IS NULL
         AND u.status='active'""",
        (sid, uid, version),
    ).fetchone()
    if not actor:
        if not bearer:
            session.clear()
        return missing_session()
    g.actor, g.sid, g.user = uid, sid, actor
    slug = (request.view_args or {}).get("slug")
    if not slug:
        return
    readonly = not writing or view_name() in {"copy_trip", "chat", "reject"}
    trip = db.execute(
        "SELECT * FROM trips WHERE slug=? AND deleted_at IS NULL" + ("" if readonly else " FOR UPDATE"),
        (slug,),
    ).fetchone()
    role = actor_role(db, trip["id"]) if trip else None
    if not role:
        return jsonify(error="行程不存在或无权访问"), 404
    g.trip, g.role = trip, role
    if readonly:
        return
    if role == "viewer":
        return jsonify(error="仅可查看该行程"), 403
    data = (request.get_json(silent=True) or {}) if request.is_json else request.form
    if not hasattr(data, "get"):
        return jsonify(error="请求格式无效"), 400
    if view_name() == "save_itinerary" and data.get("op_id"):
        if not isinstance(data["op_id"], str) or len(data["op_id"]) > 96:
            return jsonify(error="操作编号无效"), 400
        g.request_digest = hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        done = db.execute(
            "SELECT revision,request_digest,result_ids FROM itinerary_saves WHERE trip_id=? AND user_id=? AND op_id=?",
            (trip["id"], uid, data["op_id"]),
        ).fetchone()
        if done:
            if done["request_digest"] != g.request_digest:
                return jsonify(error="该操作编号已使用，请确认最新行程", revision=done["revision"]), 409
            return jsonify(revision=done["revision"], ids=done["result_ids"])
    revision = trip_revision(db, trip["id"])
    expected_revision = data.get("expected_revision", request.headers.get("X-Trip-Revision"))
    if str(expected_revision) != str(revision):
        return jsonify(error="其他设备已更新，请重新加载后再试", revision=revision), 409
    g.revision = revision


for group in (auth, members, trips, files, expenses, checklist, maps, assistant):
    app.register_blueprint(group.bp)

init_database()

if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "8080")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
