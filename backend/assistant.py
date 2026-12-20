"""Chat cannot execute edits. Only a separately authenticated confirmation can."""

import json
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit
from uuid import uuid4

from flask import (
    Blueprint,
    Response,
    current_app,
    g,
    jsonify,
    request,
)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from psycopg.types.json import Jsonb

from backend import events, proposals
from backend.access import active_user_row, actor_role, current_user, trip_revision
from backend.checklist import serialize_checklist
from backend.database import connection
from backend.expenses import list_expenses_payload
from backend.maps import maps
from backend.network import json_request
from backend.settings import DEFAULT_DOMESTIC_MAP_PROVIDER
from backend.transactions import finish_transaction
from backend.trips import change_event, insert_trip
from bridge import run as bridge

bp = Blueprint("assistant", __name__)


def pack(data):
    return json.loads(json.dumps(data, default=str, ensure_ascii=False))


def current_tid():
    return g.trip["id"] if "trip" in g else None


def context(db, trip, role):
    if not trip:
        return {
            "today": datetime.now(events.zone("Asia/Shanghai")).date().isoformat(),
            "timezone": "Asia/Shanghai",
            "scope": "new_trip",
        }
    expenses = list_expenses_payload(db, trip["slug"])
    items = events.read(db, trip["id"], check_times=True)
    costs = {e["item_id"]: e for e in expenses["expenses"] if e.get("item_id")}
    for item in items:
        if item["id"] in costs:
            item["expense"] = {
                k: v for k, v in costs[item["id"]].items() if k in proposals.FIELDS["expense"]
            }
        for k in ("routes", "revision", "journey_id", "elapsed_minutes"):
            item.pop(k, None)
        for k in ("booking_no", "seat", *events.TICKET_FIELDS):
            item["details"].pop(k, None)
    return dict(
        title=trip["title"],
        today=datetime.now(events.zone(trip["timezone"])).date().isoformat(),
        role=role,
        start_date=trip["start_date"].isoformat() if trip["start_date"] else "",
        end_date=trip["end_date"].isoformat() if trip["end_date"] else "",
        timezone=trip["timezone"],
        items=items,
        total=expenses["summary"]["total"],
        expenses=expenses["expenses"],
        categories=expenses["categories"],
        checklist=serialize_checklist(db, trip["slug"])["items"],
        attachments=db.execute(
            """SELECT kind,original_name,page_count FROM attachments
            WHERE trip_id=? AND deleted_at IS NULL AND purpose='attachment'""",
            (trip["id"],),
        ).fetchall(),
    )


def dispatch(db, trip, role, name, args):
    if name == "get_trip_context":
        return context(db, trip, role)
    if name == "propose_trip" and not trip:
        return proposals.normalize(args["changes"], {})
    if name.startswith("propose_"):
        return proposals.normalize([{**args, "entity": name[8:]}], context(db, trip, role))
    q = str(args.get("query") or "").strip()[:120]
    if name == "search_places" and q:
        return maps.lookup(trip["map_provider"] if trip else DEFAULT_DOMESTIC_MAP_PROVIDER, q)
    if name == "search_web" and q:
        if os.getenv("BRAVE_SEARCH_API_KEY"):
            r = json_request(
                "https://api.search.brave.com/res/v1/web/search",
                dict(q=q, count=5),
                {
                    "X-Subscription-Token": os.environ["BRAVE_SEARCH_API_KEY"],
                    "Accept": "application/json",
                },
            )
            return [
                {k: row.get(k) for k in ("title", "description", "url")}
                for row in r["web"]["results"][:5]
            ]
        data = json_request(
            "https://zh.wikipedia.org/w/api.php",
            dict(action="query", list="search", srsearch=q, srlimit=5, format="json"),
        )
        return [
            dict(
                title=r["title"],
                description=re.sub("<[^>]+>", "", r["snippet"]),
                url=f"https://zh.wikipedia.org/?curid={r['pageid']}",
            )
            for r in data["query"]["search"]
        ]
    if name == "weather":
        return json_request(
            "https://api.open-meteo.com/v1/forecast",
            dict(
                latitude=float(args["lat"]),
                longitude=float(args["lng"]),
                timezone="auto",
                forecast_days=7,
                daily="temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
            ),
        )
    raise ValueError("无效工具")


def lookup_sources(name, result):
    if name == "weather" and result.get("daily"):
        return [{"title": "Open-Meteo · 七日天气", "url": "https://open-meteo.com/"}]
    if name != "search_web":
        return []
    sources = []
    for entry in result[:5]:
        url = entry.get("url")
        if not isinstance(url, str) or len(url) > 1500 or any(c.isspace() or c == "\\" for c in url):
            continue
        try:
            parts = urlsplit(url)
            if (
                parts.scheme != "https"
                or not parts.hostname
                or parts.username is not None
                or parts.password is not None
            ):
                continue
        except ValueError:
            continue
        sources.append(
            dict(title=re.sub("<[^>]+>", "", str(entry.get("title") or parts.hostname))[:90], url=url)
        )
    return sources


def tool_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="voyage-tool-v1")


@bp.get("/api/assistant/health")
def assistant_health():
    return jsonify(ready=bridge.ready(), demo=os.getenv("ASSISTANT_DEMO") == "1")


@bp.post("/api/assistant/tool")
def assistant_tool():
    try:
        uid, version, tid, thread, sid, turn = tool_signer().loads(
            request.headers.get("Authorization", "").removeprefix("Tool "), max_age=200
        )
    except (BadSignature, ValueError):
        return "", 403
    g.actor = uid
    with connection() as db:
        actor = active_user_row(db, uid)
        if (
            not actor
            or actor["auth_version"] != version
            or not db.execute(
                """SELECT id FROM assistant_threads WHERE id=? AND user_id=? AND trip_id IS NOT DISTINCT FROM ?
            AND EXISTS (SELECT 1 FROM auth_sessions WHERE id=? AND user_id=? AND expires_at>now())
            AND (SELECT id FROM assistant_messages WHERE thread_id=? ORDER BY created_at DESC LIMIT 1)=?""",
                (thread, uid, tid, sid, uid, thread, turn),
            ).fetchone()
        ):
            return "", 403
        row = db.execute("SELECT * FROM trips WHERE id=? AND deleted_at IS NULL", (tid,)).fetchone()
        role = actor_role(db, tid) if row else None
        if tid and not role:
            return "", 403
        body = request.get_json()
        try:
            result = dispatch(db, row, role, body["name"], body.get("args", {}))
            sources = lookup_sources(body["name"], result)
            if sources:
                # Collect on the current question. The response atomically takes the list when ready.
                saved = db.execute(
                    "SELECT sources FROM assistant_messages WHERE id=? FOR UPDATE", (turn,)
                ).fetchone()["sources"]
                unique = {entry["url"]: entry for entry in saved + sources}
                db.execute(
                    "UPDATE assistant_messages SET sources=? WHERE id=?",
                    (Jsonb(list(unique.values())[:6]), turn),
                )
            return jsonify(result)
        except Exception:
            return jsonify(error="工具查询失败"), 400


@bp.get("/api/assistant/threads")
@bp.get("/api/trips/<slug>/assistant/threads")
def threads(slug=None):
    return jsonify(
        g.db.execute(
            """SELECT id,title,updated_at FROM assistant_threads
        WHERE user_id=? AND trip_id IS NOT DISTINCT FROM ? ORDER BY updated_at DESC LIMIT 25""",
            (g.actor, current_tid()),
        ).fetchall()
    )


@bp.get("/api/assistant/threads/<thread>")
@bp.get("/api/trips/<slug>/assistant/threads/<thread>")
def history(thread, slug=None):
    return jsonify(
        g.db.execute(
            """SELECT m.id,m.role,m.content,m.proposal,m.state,m.base_revision,m.sources,
        dest.slug AS created_slug, audit.after_revision
        FROM assistant_messages m JOIN assistant_threads t ON m.thread_id=t.id
        LEFT JOIN assistant_audit audit ON audit.message_id=m.id
        LEFT JOIN trips dest ON t.trip_id IS NULL AND dest.id=audit.trip_id AND dest.owner_id=t.user_id AND dest.deleted_at IS NULL
        WHERE t.user_id=? AND t.trip_id IS NOT DISTINCT FROM ? AND t.id=? ORDER BY m.created_at""",
            (g.actor, current_tid(), thread),
        ).fetchall()
    )


@bp.post("/api/assistant/chat")
@bp.post("/api/trips/<slug>/assistant/chat")
def chat(slug=None):
    body = request.get_json()
    message = str(body.get("message") or "").strip()
    if not isinstance(body.get("message"), str) or not 1 <= len(message) <= 2000:
        return jsonify(error="每次可发送 1 至 2000 个字"), 400
    if not bridge.ready():
        return jsonify(error="旅行助手暂不可用，仍可手动编辑"), 503
    uid, tid, db = g.actor, current_tid(), g.db
    actor = current_user(db)
    db.execute("SELECT id FROM users WHERE id=? FOR UPDATE", (uid,))
    count = db.execute(
        """SELECT count(*) AS n FROM assistant_messages m JOIN assistant_threads t ON m.thread_id=t.id
        WHERE t.user_id=? AND m.role='user' AND m.created_at>now()-interval '1 minute'""",
        (uid,),
    ).fetchone()["n"]
    if count >= 10:
        return jsonify(error="请求较多，请稍后再试"), 429
    thread = body.get("thread_id")
    sid = None
    if thread:
        row = db.execute(
            """SELECT * FROM assistant_threads WHERE id=? AND user_id=? AND trip_id IS NOT DISTINCT FROM ? FOR UPDATE""",
            (thread, uid, tid),
        ).fetchone()
        if not row:
            return jsonify(error="会话不存在"), 404
        sid = row["dsh_session_id"]
        last = db.execute(
            "SELECT role,created_at FROM assistant_messages WHERE thread_id=? ORDER BY created_at DESC LIMIT 1",
            (thread,),
        ).fetchone()
        if (
            last
            and last["role"] == "user"
            and (datetime.now(timezone.utc) - last["created_at"]).total_seconds() < 200
        ):
            return jsonify(error="正在处理上一条消息"), 409
    else:
        thread = uuid4().hex
        db.execute(
            "INSERT INTO assistant_threads(id,trip_id,user_id,title) VALUES(?,?,?,?)",
            (thread, tid, uid, message[:40]),
        )
    turn = uuid4().hex
    db.execute(
        "INSERT INTO assistant_messages(id,thread_id,role,content) VALUES(?,?,'user',?)",
        (turn, thread, message),
    )
    token = tool_signer().dumps([uid, actor["auth_version"], tid, thread, g.sid, turn])
    revision = trip_revision(db, tid) if tid else None
    ctx = context(db, g.get("trip"), g.get("role"))
    finish_transaction(True)

    def generate():
        answer = "旅行助手暂不可用，请稍后再试。"
        changes = []
        next_sid = sid
        mid = uuid4().hex
        failed = True
        try:
            yield "tool", {"name": "connecting", "thread_id": thread}
            for evt in bridge.run(dict(message=message, session_id=sid, token=token)):
                if evt["type"] == "tool":
                    yield "tool", {"name": evt["name"]}
                if evt["type"] != "final":
                    continue
                text = evt["text"].strip()
                try:
                    content = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", text))
                except ValueError:
                    content = {"answer": text}
                if not isinstance(content, dict):
                    content = {"answer": text}
                changes = proposals.normalize(content.get("changes", []), ctx)
                answer = str(content.get("answer") or "请核对以下变更。")[:12000]
                next_sid = evt.get("session_id")
                failed = False
        except Exception as exc:
            logging.getLogger(__name__).warning("Assistant failed (%s)", type(exc).__name__)
        finally:
            with connection() as db:
                db.execute(
                    "UPDATE assistant_threads SET updated_at=now(), dsh_session_id=? WHERE id=?",
                    (next_sid, thread),
                )
                references = db.execute(
                    "SELECT sources FROM assistant_messages WHERE id=? FOR UPDATE", (turn,)
                ).fetchone()["sources"]
                if references:
                    db.execute("UPDATE assistant_messages SET sources='[]' WHERE id=?", (turn,))
                db.execute(
                    """INSERT INTO assistant_messages(id,thread_id,role,content,proposal,state,base_revision,sources)
                    VALUES (?,?,'assistant',?,?,?,?,?)""",
                    (
                        mid,
                        thread,
                        answer,
                        Jsonb(pack(changes)) if changes else None,
                        "pending" if changes else None,
                        revision,
                        Jsonb(references),
                    ),
                )
        yield "error" if failed else "text", {"text": answer, "sources": references}
        if changes:
            yield "proposal", {"id": mid, "changes": changes, "base_revision": revision}
        yield "done", {"thread_id": thread}

    if request.args.get("format") == "json":
        return jsonify([dict(event=e, data=d) for e, d in generate()])

    def sse():
        for event, data in generate():
            yield (
                "event: "
                + event
                + "\ndata: "
                + json.dumps(data, ensure_ascii=False, default=str)
                + "\n\n"
            )

    return Response(
        sse(),
        mimetype="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


def load_proposal(pid):
    return g.db.execute(
        """SELECT m.* FROM assistant_messages m JOIN assistant_threads t ON m.thread_id=t.id
      WHERE t.user_id=? AND t.trip_id IS NOT DISTINCT FROM ? AND m.id=? AND m.state='pending' FOR UPDATE OF m""",
        (g.actor, current_tid(), pid),
    ).fetchone()


@bp.post("/api/assistant/proposals/<pid>/reject")
@bp.post("/api/trips/<slug>/assistant/proposals/<pid>/reject")
def reject(pid, slug=None):
    if not load_proposal(pid):
        return jsonify(error="提案不可用"), 404
    g.db.execute("UPDATE assistant_messages SET state='rejected' WHERE id=?", (pid,))
    return jsonify(ok=True)


@bp.post("/api/assistant/proposals/<pid>/apply")
@bp.post("/api/trips/<slug>/assistant/proposals/<pid>/apply")
def apply(pid, slug=None):
    row = load_proposal(pid)
    if not row:
        return jsonify(error="提案不可用"), 404
    if slug and row["base_revision"] != g.revision:
        return jsonify(error="行程已有更新，请重新生成建议", revision=g.revision), 409
    changes = row["proposal"]
    if (len(changes) > 1 or changes[0]["op"] == "delete") and request.get_json().get(
        "confirm"
    ) is not True:
        return jsonify(error="请再次确认删除或批量修改"), 400
    if slug:
        trip = g.trip
        undo = [proposals.mutate(g.db, trip, c) for c in changes]
    else:
        # A global chat is always scoped to a new private trip. It cannot target an existing ID.
        changes = proposals.normalize(changes, {})
        trip = insert_trip(g.db, changes[0]["fields"])
        for c in changes[1:]:
            change_event(g.db, trip, c)
        undo = [{"entity": "trip", "id": trip["id"]}]
    events.validate_groups(g.db, trip["id"])
    rev = trip_revision(g.db, trip["id"])
    g.db.execute("UPDATE assistant_messages SET state='applied' WHERE id=?", (pid,))
    g.db.execute(
        "INSERT INTO assistant_audit(message_id,user_id,trip_id,after_revision,undo_data) VALUES(?,?,?,?,?)",
        (pid, g.actor, trip["id"], rev, Jsonb(pack(undo))),
    )
    return jsonify(revision=rev, created_slug=trip["slug"] if not slug else None)


@bp.post("/api/assistant/proposals/<pid>/undo")
def undo_created(pid):
    created = g.db.execute(
        """SELECT a.trip_id,a.after_revision FROM assistant_audit a
        JOIN assistant_messages m ON m.id=a.message_id JOIN assistant_threads t ON t.id=m.thread_id
        WHERE t.trip_id IS NULL AND a.message_id=? AND a.user_id=? AND a.undone_at IS NULL FOR UPDATE OF a""",
        (pid, g.actor),
    ).fetchone()
    if not created:
        return jsonify(error="无法撤销此旅行"), 409
    tid = created["trip_id"]
    own = g.db.execute(
        "SELECT id FROM trips WHERE id=? AND owner_id=? AND deleted_at IS NULL FOR UPDATE",
        (tid, g.actor),
    ).fetchone()
    if (
        not own
        or created["after_revision"] != request.get_json().get("expected_revision")
        or created["after_revision"] != trip_revision(g.db, tid)
    ):
        return jsonify(error="行程已有更新，无法撤销"), 409
    if request.get_json().get("confirm") is not True:
        return jsonify(error="请再次确认撤销新建旅行"), 400
    g.db.execute("UPDATE trips SET deleted_at=now() WHERE id=?", (tid,))
    g.db.execute("UPDATE assistant_messages SET state='undone' WHERE id=?", (pid,))
    g.db.execute("UPDATE assistant_audit SET undone_at=now() WHERE message_id=?", (pid,))
    return jsonify(ok=True)


@bp.post("/api/trips/<slug>/assistant/proposals/<pid>/undo")
def undo(slug, pid):
    row = g.db.execute(
        """SELECT * FROM assistant_audit WHERE message_id=? AND user_id=? AND trip_id=?
        AND undone_at IS NULL FOR UPDATE""",
        (pid, g.actor, current_tid()),
    ).fetchone()
    if not row or row["after_revision"] != g.revision or row["undo_data"][0].get("entity") == "trip":
        return jsonify(error="有后续修改，无法撤销该操作"), 409
    for cmd in reversed(row["undo_data"]):
        proposals.restore(g.db, g.trip, cmd)
    events.validate_groups(g.db, current_tid())
    g.db.execute("UPDATE assistant_messages SET state='undone' WHERE id=?", (pid,))
    g.db.execute("UPDATE assistant_audit SET undone_at=now() WHERE message_id=?", (pid,))
    return jsonify(revision=trip_revision(g.db, current_tid()))
