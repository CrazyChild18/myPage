"""Trip list, creation, copying, snapshots and atomic itinerary edits."""

import datetime
import uuid

from flask import (
    Blueprint,
    g,
    jsonify,
    request,
)

from backend import events
from backend.access import (
    LIST_REVISION_SQL,
    active_user_row,
    actor_role,
    actor_user_id,
    can_view_trip,
    date_text,
    parse_date_value,
    trip_revision,
    trip_row,
)
from backend.checklist import CHECKLIST_MEMBER_COLORS, serialize_checklist
from backend.expenses import (
    default_node_expense_category,
    delete_project_expense,
    ensure_expense_defaults,
    list_expenses_payload,
    sync_project_expense,
)
from backend.files import public_image_url, trip_files
from backend.maps import maps
from backend.members import member_api
from backend.settings import DEFAULT_DOMESTIC_MAP_PROVIDER, DEFAULT_OWNER_NAME
from backend.transactions import connection

bp = Blueprint("trips", __name__)


@bp.post("/api/trips")
def create_trip():
    trip = insert_trip(g.db, request.get_json())
    result = summary(g.db, trip)
    return jsonify(result), 201


def insert_trip(db, payload):
    """Called only after authentication, by the editor or confirmed assistant action."""
    title = str(payload.get("title") or "").strip()
    start_date = str(payload.get("start_date", "")).strip()
    end_date = str(payload.get("end_date", "")).strip()
    if not title or len(title) > 120 or not start_date or not end_date:
        raise ValueError("请填写旅行名称（最多 120 个字）、开始日期和结束日期")
    try:
        start_value = parse_date_value(start_date)
        end_value = parse_date_value(end_date)
    except ValueError:
        raise ValueError("日期格式无效") from None
    if end_value < start_value:
        raise ValueError("结束日期不能早于开始日期")
    slug_base = "".join(char.lower() if char.isalnum() else "-" for char in title).strip("-") or "trip"
    slug = f"{slug_base[:45]}-{uuid.uuid4().hex[:10]}"
    trip_region = str(payload.get("trip_region", "overseas")).strip()
    if trip_region not in ("domestic", "overseas"):
        trip_region = "overseas"
    map_provider = DEFAULT_DOMESTIC_MAP_PROVIDER if trip_region == "domestic" else "google"
    coord_system = "gcj02" if map_provider != "google" else "wgs84"
    timezone_name = payload.get("timezone") or ("Asia/Shanghai" if trip_region == "domestic" else "UTC")
    events.zone(timezone_name)
    try:
        travelers = int(payload.get("travelers", 1))
    except (TypeError, ValueError):
        raise ValueError("旅行人数无效") from None
    if not 1 <= travelers <= 100 or (end_value - start_value).days > 730:
        raise ValueError("请检查旅行人数和日期")
    trip_id = slug
    actor_id = actor_user_id()
    actor = g.user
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
    return trip_row(db, slug)


@bp.post("/api/trips/<slug>/copy")
def copy_trip(slug):
    payload = request.get_json(silent=True) or {}
    with connection() as db:
        source = trip_row(db, slug)
        if not source or not can_view_trip(db, slug):
            return jsonify({"error": "Trip not found"}), 404
        actor_id = actor_user_id()
        actor = active_user_row(db, actor_id)
        if not actor:
            return jsonify({"error": "用户不存在，请先登录"}), 401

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
                    return jsonify({"error": "源行程没有日期，请同时提供开始和结束日期"}), 400
                new_start = parse_date_value(start_text)
                new_end = parse_date_value(end_text)
        except ValueError:
            return jsonify({"error": "日期格式无效"}), 400
        if not new_start or not new_end or new_end < new_start:
            return jsonify({"error": "结束日期不能早于开始日期"}), 400

        date_shift = (new_start - source_start).days if source_start else 0
        title = str(payload.get("title", "")).strip() or f"{source.get('title') or '旅行'} 副本"
        try:
            travelers = max(1, int(payload.get("travelers", source.get("travelers") or 1) or 1))
        except (TypeError, ValueError):
            return jsonify({"error": "出行人数无效"}), 400

        slug_base = (
            "".join(char.lower() if char.isalnum() else "-" for char in title).strip("-") or "trip"
        )
        if len(title) > 120 or travelers > 100 or (new_end - new_start).days > 730:
            raise ValueError("请检查旅行名称、人数和日期")
        new_slug = f"{slug_base[:45]}-{uuid.uuid4().hex[:10]}"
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
        ensure_expense_defaults(db, new_trip_id)
        target = trip_row(db, new_slug)
        events.copy_items(db, source, target, date_shift)
        events.validate_groups(db, target["id"])
        copied = summary(db, target)
    return jsonify(copied), 201


@bp.get("/api/trips/<slug>")
@bp.get("/api/trips/<slug>/bundle")
def get_trip_bundle(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "无权访问该行程"}), 403
        revision = trip_revision(db, trip["id"])
        etag = f'"{trip["id"].encode().hex()}-{actor_role(db, trip["id"])}-{revision}"'
        if request.headers.get("If-None-Match") == etag:
            return "", 304, {"ETag": etag}
        try:
            since = int(request.args.get("since", "0"))
        except (TypeError, ValueError):
            return jsonify({"error": "since 无效"}), 400
        since = max(0, since)
        if since == revision:
            response = jsonify({"revision": revision, "notModified": True})
            response.headers["ETag"] = etag
            return response

        result = summary(db, trip)
        result["itinerary_items"] = events.read(db, trip["id"], check_times=True)
        result["checklist"] = serialize_checklist(db, slug)
        result["expenses"] = list_expenses_payload(db, slug)
        result["attachments"] = []
        result["reference_images"] = []
        photos = {i["id"]: i.setdefault("photos", []) for i in result["itinerary_items"]}
        for file in trip_files(db, trip["id"]):
            if file["purpose"] == "photo":
                photos[file["owner_id"]].append(file)
            elif file["purpose"] == "reference":
                result["reference_images"].append(file)
            else:
                result["attachments"].append(file)
        result["revision"] = revision
    response = jsonify(result)
    response.headers["ETag"] = etag
    return response


def render_summary(trip, members):
    """Calendar status follows the destination timezone, not the server clock."""
    first, last = trip["start_date"], trip["end_date"]
    today = datetime.datetime.now(events.zone(trip["timezone"])).date()
    status = "planning"
    if trip["status"] == "archived":
        status = "archived"
    elif last and last < today:
        status = "completed"
    elif first and last and first <= today <= last:
        status = "ongoing"
    elif first and 0 < (first - today).days <= 30:
        status = "upcoming"
    role = (
        "owner"
        if trip["owner_id"] == g.actor
        else next(
            (m["role"] for m in members if m["user_id"] == g.actor and m["state"] == "active"), None
        )
    )
    cover = public_image_url(trip.pop("cover"))
    revision = trip.pop("bundle_revision")
    return dict(
        trip,
        start_date=date_text(first),
        end_date=date_text(last),
        status=status,
        role=role,
        day_count=(last - first).days + 1 if first and last else 0,
        days_left=(first - today).days if first else None,
        members=members,
        cover_image_url=cover,
        revision=revision,
    )


def summaries(db, tid=None):
    """Batch all visible trips and participants in two queries regardless of list size."""
    rows = db.execute(
        f"""SELECT root.*,{LIST_REVISION_SQL} AS bundle_revision,
        (SELECT count(*) FROM itinerary_items WHERE trip_id=root.id AND deleted_at IS NULL) AS node_count,
        (SELECT coalesce(sum(base_amount),0) FROM expenses WHERE trip_id=root.id AND deleted_at IS NULL) AS total,
        (SELECT a.storage_key FROM attachments a WHERE a.trip_id=root.id AND a.deleted_at IS NULL
         AND a.kind='image' AND a.purpose<>'attachment'
         AND (a.id=root.cover_attachment_id OR (a.purpose='photo' AND EXISTS
              (SELECT 1 FROM itinerary_items i WHERE i.id=a.owner_id AND i.trip_id=root.id AND i.deleted_at IS NULL)))
         AND NOT EXISTS (SELECT 1 FROM expenses e WHERE e.attachment_id=a.id AND e.deleted_at IS NULL)
         ORDER BY (a.id=root.cover_attachment_id) IS TRUE DESC,a.sort_order,a.created_at,a.id LIMIT 1) AS cover,
        ARRAY(SELECT DISTINCT s.city FROM event_stops s JOIN itinerary_items i ON i.id=s.item_id
               WHERE i.trip_id=root.id AND i.deleted_at IS NULL AND s.city<>'' ORDER BY s.city LIMIT 6) AS cities,
        (SELECT ARRAY[s.lng, s.lat] FROM event_stops s JOIN itinerary_items i ON i.id=s.item_id
            JOIN placements p ON i.id=p.item_id WHERE i.trip_id=root.id AND i.deleted_at IS NULL
            AND s.lat IS NOT NULL AND s.lng IS NOT NULL AND (s.lat<>0 OR s.lng<>0)
            ORDER BY p.day_index,p.sort_order,i.starts_at,i.id,s.seq LIMIT 1) AS anchor
        FROM trips root WHERE root.deleted_at IS NULL
        AND (:filter_id::text IS NULL OR root.id=:filter_id)
        AND (root.owner_id=:actor OR EXISTS(SELECT 1 FROM trip_members m WHERE m.trip_id=root.id
             AND m.user_id=:actor AND m.deleted_at IS NULL AND m.state='active'))
        ORDER BY root.start_date DESC,root.id""",
        dict(filter_id=tid, actor=g.actor),
    ).fetchall()
    if not rows:
        return []
    grouped = {r["id"]: [] for r in rows}
    for m in db.execute(
        """SELECT * FROM trip_members WHERE trip_id=ANY(?) AND deleted_at IS NULL
                     ORDER BY trip_id,sort_order,created_at,id""",
        (list(grouped),),
    ):
        grouped[m["trip_id"]].append(member_api(m))
    return [render_summary(row, grouped[row["id"]]) for row in rows]


def summary(db, trip):
    return summaries(db, trip["id"])[0]


@bp.get("/api/trips")
def list_trips():
    return jsonify(summaries(g.db))


@bp.delete("/api/trips/<slug>")
def remove_trip(slug):
    if g.role != "owner":
        return jsonify(error="仅所有者可以删除行程"), 403
    g.db.execute("UPDATE trips SET deleted_at=now() WHERE id=?", (g.trip["id"],))
    return "", 204


@bp.put("/api/trips/<slug>")
@bp.patch("/api/trips/<slug>")
def configure_trip(slug):
    data, trip, db = request.get_json(), g.trip, g.db
    if g.role != "owner" and {
        "map_provider",
        "visibility",
        "status",
        "cover_attachment_id",
    }.intersection(data):
        return jsonify(error="仅所有者可以修改此设置"), 403
    item = {**trip, **data}
    if (
        not isinstance(item["title"], str)
        or len(item["title"].strip()) > 120
        or not isinstance(item["map_provider"], str)
        or not isinstance(item["status"], str)
    ):
        raise ValueError("请检查旅行名称、地图和状态")
    first, last = parse_date_value(item["start_date"]), parse_date_value(item["end_date"])
    events.zone(item["timezone"])
    if (
        not first
        or not last
        or not first <= last <= first + datetime.timedelta(days=730)
        or not item["title"].strip()
    ):
        raise ValueError("请检查名称和日期")
    if (
        item["map_provider"] not in maps.enabled
        and item["map_provider"] != trip["map_provider"]
        or item["status"] not in {"archived", "planning", "completed", "upcoming", "ongoing"}
    ):
        raise ValueError("地图或状态无效")
    tid = trip["id"]
    cover = item.get("cover_attachment_id") or None
    if (
        "cover_attachment_id" in data
        and cover
        and not db.execute(
            """SELECT 1 FROM attachments a WHERE a.trip_id=? AND a.id=? AND a.kind='image'
            AND a.deleted_at IS NULL AND a.purpose<>'attachment' AND NOT EXISTS
              (SELECT 1 FROM expenses e WHERE e.attachment_id=a.id AND e.deleted_at IS NULL)""",
            (tid, cover),
        ).fetchone()
    ):
        raise ValueError("请从当前行程的展示图或参考图片中选择封面")
    db.execute(
        """UPDATE trips SET title=?,origin=?,start_date=?,end_date=?,timezone=?,map_provider=?,status=?,
        coord_system=?,summary=?,car=?,cover_attachment_id=? WHERE id=?""",
        (
            item["title"].strip(),
            item["origin"],
            first,
            last,
            item["timezone"],
            item["map_provider"],
            item["status"],
            "gcj02" if item["map_provider"] != "google" else "wgs84",
            item["summary"],
            item["car"],
            cover,
            tid,
        ),
    )
    updated = trip_row(db, slug)
    if (first, last) != (trip["start_date"], trip["end_date"]):
        shift = first - (trip["start_date"] or first)
        for row in events.read(db, tid):
            changed = {
                k: (datetime.date.fromisoformat(row[k]) + shift).isoformat()
                for k in ("date", "end_date")
                if row[k]
            }
            events.save(db, updated, changed, row)
        events.validate_groups(db, tid)
        db.execute(
            "UPDATE expenses SET spent_date=spent_date+? WHERE trip_id=? AND deleted_at IS NULL AND item_id IS NOT NULL",
            (shift.days, tid),
        )
    if trip["map_provider"] != updated["map_provider"]:
        db.execute(
            "DELETE FROM event_routes WHERE item_id IN (SELECT id FROM itinerary_items WHERE trip_id=?)",
            (tid,),
        )
    return jsonify(summary(db, updated))


def change_event(db, trip, change, *, new_id=None):
    tid = trip["id"]
    action, iid = change["op"], change.get("id")
    previous = next(iter(events.read(db, tid, iid)), None) if iid else None
    if action not in ("create", "update", "delete") or (action != "create" and not previous):
        raise ValueError("项目不存在或操作无效")
    if action == "delete":
        db.execute("UPDATE itinerary_items SET deleted_at=now() WHERE id=? AND trip_id=?", (iid, tid))
        delete_project_expense(db, tid, "itinerary_item", iid)
        return iid
    payload = change["fields"]
    if action == "create":
        previous = None
    iid = events.save(db, trip, payload, previous, new_id=new_id)
    row = events.read(db, tid, iid)[0]
    key = (
        "accommodation"
        if row["type"] == "lodging"
        else default_node_expense_category({**row, **row["details"]})
    )
    if "expense" in payload:
        sync_project_expense(
            db,
            tid,
            "itinerary_item",
            iid,
            {"expense": payload["expense"]},
            row["title"],
            key,
            row["date"],
        )
    elif previous and previous["date"] != row["date"]:
        db.execute(
            """UPDATE expenses SET spent_date=? WHERE trip_id=? AND item_id=?
            AND spent_date=? AND deleted_at IS NULL""",
            (row["date"] or None, tid, iid, previous["date"] or None),
        )
    if row["type"] == "transport" and (
        not previous
        or previous["stops"] != row["stops"]
        or previous["details"]["mode"] != row["details"]["mode"]
        or not row["routes"]
    ):
        maps.refresh(db, trip, row)
    return iid


@bp.put("/api/trips/<slug>/itinerary")
def save_itinerary(slug):
    data = request.get_json()
    changes = data.get("changes")
    if not isinstance(changes, list) or not 1 <= len(changes) <= 500:
        raise ValueError("请提交 1 至 500 项变更")
    ids = []
    aliases = {}
    for change in changes:
        if (
            not isinstance(change, dict)
            or not change.get("op")
            or (change["op"] != "delete" and not isinstance(change.get("fields"), dict))
        ):
            raise ValueError("操作格式错误")
        alias = change.get("client_id")
        if alias is not None:
            if (
                change["op"] != "create"
                or not isinstance(alias, str)
                or not alias.startswith("local-")
                or not 6 < len(alias) <= 96
                or alias in aliases
            ):
                raise ValueError("新安排的临时编号无效或重复")
            aliases[alias] = "evt-" + uuid.uuid4().hex
    # Aliases are batch-local. The deferred FK allows the child to be submitted first.
    for change in changes:
        fields = change.get("fields")
        if isinstance(fields, dict):
            parent = fields.get("parent_item_id")
            if isinstance(parent, str) and parent.startswith("local-"):
                if parent not in aliases:
                    raise ValueError("找不到对应的新安排")
                change = {**change, "fields": {**fields, "parent_item_id": aliases[parent]}}
        ids.append(change_event(g.db, g.trip, change, new_id=aliases.get(change.get("client_id"))))
    events.validate_groups(g.db, g.trip["id"])
    revision = trip_revision(g.db, g.trip["id"])
    if data.get("op_id"):
        g.db.execute(
            """INSERT INTO itinerary_saves(trip_id,user_id,op_id,revision,request_digest,result_ids)
                     VALUES (?,?,?,?,?,?)""",
            (g.trip["id"], g.actor, data["op_id"], revision, g.request_digest, ids),
        )
    return jsonify(revision=revision, ids=ids)
