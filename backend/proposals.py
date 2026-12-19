"""Narrow command vocabulary shared by MCP and the confirmation endpoint."""

from datetime import date
from uuid import uuid4

from backend import events
from backend.access import actor_member
from backend.checklist import checklist_item_payload
from backend.expenses import delete_project_expense, other_expense_fields
from backend.maps import maps
from backend.trips import change_event

TABLES = {
    "expense": "expenses",
    "checklist_item": "checklist_items",
    "itinerary_item": "itinerary_items",
}
FIELDS = {
    "trip": set("title start_date end_date origin travelers trip_region timezone summary".split()),
    "expense": set("title amount currency exchange_rate category_id spent_date notes".split()),
    "checklist_item": set("title category notes due_date member_ids".split()),
    "itinerary_item": set(
        "title type description date time end_date end_time timezone end_timezone stops details expense status".split()
    ),
}


def normalize(changes, context):
    if not changes:
        return []
    if context.get("role") == "viewer":
        return []
    if not isinstance(changes, list) or len(changes) > 12:
        raise ValueError("一次最多可提议 12 项修改")
    general = not context.get("role")
    sources = {
        "expense": context.get("expenses", []),
        "checklist_item": context.get("checklist", []),
        "itinerary_item": context.get("items", []),
    }
    seen = set()
    result = []
    for c in changes:
        if not isinstance(c, dict):
            raise ValueError("变更格式错误")
        key, op, fields = c.get("entity"), c.get("op"), c.get("fields", {})
        if general:
            expected = "itinerary_item" if result else "trip"
            if key != expected or op != "create" or "expense" in fields:
                raise ValueError("首页仅可提议新建一趟旅行及其安排")
        elif key not in TABLES:
            raise ValueError("此变更不可用")
        if (
            op not in ("create", "update", "delete")
            or not isinstance(fields, dict)
            or fields.keys() - FIELDS[key]
        ):
            raise ValueError("提案含不支持的字段")
        if key == "trip":
            if fields.get("trip_region") not in ("domestic", "overseas") or not fields.get("timezone"):
                raise ValueError("请明确旅行区域和时区")
            events.zone(fields["timezone"])
            start, end = (date.fromisoformat(str(fields.get(k))) for k in ("start_date", "end_date"))
            if not 0 <= (end - start).days <= 730:
                raise ValueError("旅行日期无效")
        if op == "create" and not str(fields.get("title") or "").strip():
            raise ValueError("请指定标题")
        if op == "delete":
            fields = {}
        if op == "update" and not fields:
            raise ValueError("未提供变更字段")
        old = None
        if op != "create":
            old = next((obj for obj in sources[key] if obj["id"] == c.get("id")), None)
            if not old or (key == "expense" and old.get("item_id")):
                raise ValueError("无法直接修改该项目")
            ref = key, old["id"]
            if ref in seen:
                raise ValueError("请合并对同一记录的修改")
            seen.add(ref)
        if "stops" in fields:
            stops = fields["stops"]
            valid = set(events.STOP_FIELDS) | {"lat", "lng", "role", "seq"}
            if (
                not isinstance(stops, list)
                or not 1 <= len(stops) <= 32
                or any(not isinstance(s, dict) or s.keys() - valid for s in stops)
            ):
                raise ValueError("地点字段无效")
        if "details" in fields:
            details = fields["details"]
            kind = (old or fields).get("type", "activity")
            if not isinstance(details, dict) or details.keys() - set(events.DETAILS.get(kind, ())):
                raise ValueError("安排详情字段无效")
        if "expense" in fields:
            if (
                not isinstance(fields["expense"], dict)
                or not fields["expense"].get("amount")
                or fields["expense"].keys() - FIELDS["expense"]
            ):
                raise ValueError("项目费用字段无效")
        result.append(
            dict(
                entity=key,
                op=op,
                id=old["id"] if old else None,
                fields=fields,
                title=(old or fields)["title"],
                before={k: old.get(k) for k in fields} if old else {},
            )
        )
    return result


def one(db, key, tid, iid):
    row = db.execute(
        f"SELECT * FROM {TABLES[key]} WHERE trip_id=? AND id=? AND deleted_at IS NULL", (tid, iid)
    ).fetchone()
    if not row or (key == "expense" and row["item_id"]):
        raise ValueError("无法直接修改该项目")
    return row


def mutate(db, trip, c):
    tid = trip["id"]
    key, op, iid, fields = c["entity"], c["op"], c["id"], c["fields"]
    previous = one(db, key, tid, iid) if op != "create" else None
    undo = {"entity": key, "previous": previous}
    if key == "itinerary_item":
        if previous:
            undo["previous"] = events.read(db, tid, iid)[0]
            undo["expense"] = db.execute(
                "SELECT * FROM expenses WHERE trip_id=? AND item_id=? AND deleted_at IS NULL", (tid, iid)
            ).fetchone()
        undo["id"] = change_event(db, trip, c)
        return undo
    if not previous:
        iid = "ai-" + uuid4().hex
    undo["id"] = iid
    if key == "checklist_item":
        undo["members"] = db.execute(
            "SELECT member_id,confirmed_at FROM checklist_assignments WHERE item_id=?", (iid,)
        ).fetchall()
    if op == "delete":
        db.execute(f"UPDATE {TABLES[key]} SET deleted_at=now() WHERE trip_id=? AND id=?", (tid, iid))
        return undo
    if key == "expense":
        values = other_expense_fields(db, tid, fields, previous)
    else:
        if "member_ids" not in fields:
            fields = {
                **fields,
                "member_ids": [r["member_id"] for r in undo["members"]] or [actor_member(db, tid)["id"]],
            }
        values = checklist_item_payload(db, trip["slug"], fields, previous)
        members = values.pop("member_ids")
    if previous:
        update(db, key, tid, iid, values)
    else:
        values.update(id=iid, trip_id=tid, created_by_member_id=actor_member(db, tid)["id"])
        db.execute(
            f"INSERT INTO {TABLES[key]} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
            tuple(values.values()),
        )
    if key == "checklist_item":
        db.execute(
            "DELETE FROM checklist_assignments WHERE item_id=? AND NOT (member_id=ANY(?))",
            (iid, members),
        )
        db.executemany(
            "INSERT INTO checklist_assignments(item_id,member_id) VALUES (?,?) ON CONFLICT DO NOTHING",
            [(iid, m) for m in members],
        )
    return undo


def update(db, key, tid, iid, values):
    # All column names come from validators or a database snapshot, never model input.
    cols = [
        k
        for k in values
        if k not in {"id", "trip_id", "revision", "updated_at", "created_at", "base_amount"}
    ]
    db.execute(
        f"UPDATE {TABLES[key]} SET " + ",".join(k + "=?" for k in cols) + " WHERE id=? AND trip_id=?",
        (*(values[k] for k in cols), iid, tid),
    )


def restore(db, trip, undo):
    tid = trip["id"]
    key, iid, old = undo["entity"], undo["id"], undo.get("previous")
    if key == "itinerary_item":
        db.execute("DELETE FROM event_routes WHERE item_id=?", (iid,))
        delete_project_expense(db, tid, key, iid)
        if old:
            events.save(db, trip, old, new_id=iid, restore=True, legacy=True)
            if old["type"] == "transport":
                maps.refresh(db, trip, old)
            if undo.get("expense"):
                update(db, "expense", tid, undo["expense"]["id"], undo["expense"])
            return
    if not old:
        db.execute(f"UPDATE {TABLES[key]} SET deleted_at=now() WHERE id=? AND trip_id=?", (iid, tid))
        return
    update(db, key, tid, iid, old)
    if key == "checklist_item":
        db.execute("DELETE FROM checklist_assignments WHERE item_id=?", (iid,))
        db.executemany(
            "INSERT INTO checklist_assignments(item_id,member_id,confirmed_at) VALUES (?,?,?)",
            [(iid, r["member_id"], r["confirmed_at"]) for r in undo["members"]],
        )
