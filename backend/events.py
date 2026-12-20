"""An itinerary has one editable source of truth. Instants are UTC in Postgres,
local date/time + IANA zone on the wire. All calls run in the caller's transaction.
"""

import json
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DETAILS = {
    "activity": ("activity_subtype", "booking_no"),
    "transport": ("mode", "carrier", "service_number", "seat", "booking_no"),
    "lodging": ("guests", "room_type", "booking_site", "booking_no"),
}
TICKET_FIELDS = ("carriage", "travel_class", "baggage", "check_in_gate")
STOP_FIELDS = (
    "name",
    "address",
    "city",
    "provider",
    "provider_place_id",
    "code",
    "terminal",
    "platform",
)


def zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ValueError("时区无效，请使用 Asia/Shanghai 等地区名称") from None


def instant(day, clock, tz):
    try:
        local = datetime.fromisoformat(f"{day}T{clock}")
    except ValueError:
        raise ValueError("请检查日期和时间") from None
    if local.tzinfo:
        raise ValueError("请填当地时间")
    result = local.replace(tzinfo=zone(tz)).astimezone(timezone.utc)
    if result.astimezone(zone(tz)).replace(tzinfo=None) != local:
        raise ValueError("当地夏令时切换，所选时间不存在")
    return result


def mark_overlaps(rows):
    """One real overlap per affected item, based on instants, regardless of display order."""
    candidates = [
        r
        for r in rows
        if r["type"] != "lodging"
        and r["status"] not in ("cancelled", "unscheduled")
        and r["starts_at"]
        and r["ends_at"]
        and r["starts_at"] < r["ends_at"]
    ]
    groups = {}
    for event in sorted(candidates, key=lambda r: r["starts_at"]):
        key = event.get("parent_item_id")
        longest = groups.get(key)
        if longest and longest["ends_at"] > event["starts_at"]:
            longest.setdefault("overlaps_with", event["id"])
            event["overlaps_with"] = longest["id"]
        if not longest or longest["ends_at"] < event["ends_at"]:
            groups[key] = event


def validate_groups(db, tid):
    """Validate the final batch. Strictly shorter intervals also rule out all cycles."""
    bad = db.execute(
        """SELECT c.title FROM itinerary_items c
        LEFT JOIN itinerary_items p ON p.trip_id=c.trip_id AND p.id=c.parent_item_id
        LEFT JOIN activity_details a ON a.item_id=p.id
        WHERE c.trip_id=? AND c.deleted_at IS NULL AND c.parent_item_id IS NOT NULL
          AND (p.id IS NULL OR p.deleted_at IS NOT NULL OR p.type!='activity'
            OR a.activity_subtype='meal' OR c.type='lodging'
            OR p.starts_at IS NULL OR p.ends_at IS NULL
            OR c.starts_at IS NULL OR c.ends_at IS NULL
            OR c.starts_at < p.starts_at OR c.ends_at > p.ends_at
            OR c.starts_at >= p.ends_at OR c.ends_at < c.starts_at
            OR (c.starts_at=p.starts_at AND c.ends_at=p.ends_at))
        LIMIT 1""",
        (tid,),
    ).fetchone()
    if bad:
        raise ValueError(f"请让「{bad['title']}」完整落在所属活动期间且用时更短，或解除归属")


def route_pairs(item):
    """Keep storage indexes even when a legacy flight has non-transfer stops."""
    stops = item["stops"]
    flight = item["details"].get("mode") == "flight"
    indices = [
        i
        for i, stop in enumerate(stops)
        if not flight or i in (0, len(stops) - 1) or stop["role"] == "transfer"
    ]
    return list(zip(indices, indices[1:]))


def read(db, tid, item_id=None, *, check_times=False):
    sql = """
    SELECT i.id,i.title,i.description,i.type,i.status,i.starts_at,i.ends_at,i.timezone,i.end_timezone,
           COALESCE(i.metadata->>'onward_mode','car') AS onward_mode,
           i.metadata->'ticket' AS ticket, i.metadata->'flight_transfers' AS flight_transfers,
           i.journey_id,i.parent_item_id,i.revision,p.day_index,p.span_end_day_index,p.sort_order,
           COALESCE(to_jsonb(a),to_jsonb(t),to_jsonb(l)) - ARRAY['item_id','revision','updated_at'] AS details,
           (SELECT jsonb_agg(to_jsonb(s) - ARRAY['item_id','revision','updated_at'] ORDER BY seq)
             FROM event_stops s WHERE s.item_id=i.id) AS stops,
           (SELECT jsonb_agg(to_jsonb(r) - ARRAY['expires_at'] ORDER BY from_stop)
             FROM event_routes r WHERE r.item_id=i.id AND expires_at>now()) AS routes
    FROM itinerary_items i JOIN placements p ON p.item_id=i.id
    LEFT JOIN activity_details a ON a.item_id=i.id
    LEFT JOIN transport_details t ON t.item_id=i.id
    LEFT JOIN lodging_details l ON l.item_id=i.id
    WHERE i.trip_id=? AND i.deleted_at IS NULL"""
    args = [tid]
    if item_id:
        sql += " AND i.id=?"
        args.append(item_id)
    rows = db.execute(sql + " ORDER BY p.day_index,p.sort_order,i.starts_at,i.id", args).fetchall()
    if check_times:
        mark_overlaps(rows)
    for r in rows:
        ticket = r.pop("ticket")
        transfers = r.pop("flight_transfers") or []
        if r["type"] == "transport" and r["details"].get("mode") == "flight":
            for seq, stop in enumerate(r["stops"] or []):
                if stop["role"] == "stop" and seq in transfers:
                    stop["role"] = "transfer"
            if r["routes"]:
                # Cached routes created before explicit transfers may include layovers.
                pairs = set(route_pairs(r))
                r["routes"] = [leg for leg in r["routes"] if (leg["from_stop"], leg["to_stop"]) in pairs]
        if r["type"] == "transport":
            if ticket:
                r["details"].update({k: ticket[k] for k in TICKET_FIELDS if k in ticket})
            if r["starts_at"] and r["ends_at"]:
                r["elapsed_minutes"] = int((r["ends_at"] - r["starts_at"]).total_seconds() // 60)
        for key, prefix in (("starts_at", ""), ("ends_at", "end_")):
            ts = r.pop(key)
            local = ts.astimezone(zone(r[prefix + "timezone"])) if ts else None
            r[prefix + "date"] = local.date().isoformat() if local else ""
            r[prefix + "time"] = local.strftime("%H:%M") if local else ""
        r["routes"] = r["routes"] or []
        r["stops"] = r["stops"] or []
    return rows


def stop_fields(raw, kind, idx, count):
    if not isinstance(raw, dict):
        raise ValueError("地点格式无效")
    s = {k: str(raw.get(k) or "").strip() for k in STOP_FIELDS}
    s["role"] = "stop"
    if kind == "transport":
        s["role"] = "origin" if idx == 0 else "destination" if idx == count - 1 else "stop"
    elif raw.get("role") == "meeting_point":
        s["role"] = "meeting_point"
    for k, limit in (("lat", 90), ("lng", 180)):
        v = raw.get(k)
        try:
            s[k] = None if v in ("", None) else float(v)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("请输入有效的经纬度") from None
        if s[k] is not None and not -limit <= s[k] <= limit:
            raise ValueError("地点坐标超出范围")
    if (s["lat"] is None) != (s["lng"] is None):
        raise ValueError("经纬度需要同时填写")
    return s


def save(db, trip, raw, previous=None, *, new_id=None, legacy=False, restore=False):
    if not isinstance(raw, dict):
        raise ValueError("行程项目格式无效")
    data = {**(previous or {}), **raw}
    tid, kind = trip["id"], data.get("type", "activity")
    title = str(data.get("title") or "").strip()
    if (
        not title
        or not isinstance(kind, str)
        or kind not in DETAILS
        or (not legacy and len(title) > 200)
    ):
        raise ValueError("请填写项目名称并选择类型")
    if previous and previous["type"] != kind:
        raise ValueError("已有项目不能直接更改类型")
    status = data.get("status", "planned")
    if not isinstance(status, str) or status not in {
        "planned",
        "ongoing",
        "completed",
        "cancelled",
        "unscheduled",
        "checked_in",
        "checked_out",
    }:
        raise ValueError("项目状态无效")
    tz = data.get("timezone") or trip["timezone"]
    end_tz = data.get("end_timezone") or tz
    zone(tz)
    zone(end_tz)
    start = end = day = last = None
    if status != "unscheduled":
        first_date = data.get("date")
        last_date = data.get("end_date") or first_date
        start = instant(first_date, data.get("time") or "09:00", tz)
        end = instant(last_date, data.get("end_time") or data.get("time") or "09:00", end_tz)
        first_date, last_date = date.fromisoformat(first_date), date.fromisoformat(last_date)
        if not legacy:
            if end < start or (kind == "lodging" and start == end):
                raise ValueError("结束时间需晚于开始时间，请检查时区")
            if first_date < trip["start_date"] or max(first_date, last_date) > trip["end_date"]:
                raise ValueError("安排超出行程日期，请先调整旅行日期")
        if trip["start_date"]:
            day = (first_date - trip["start_date"]).days + 1
            last = max(day, (last_date - trip["start_date"]).days + 1)
    stops = data.get("stops") or [{}]
    if not isinstance(stops, list) or len(stops) > 32 or (kind == "transport" and len(stops) < 2):
        raise ValueError("交通需填写出发与到达地点")
    transfers = [i for i, s in enumerate(stops) if isinstance(s, dict) and s.get("role") == "transfer"]
    stops = [stop_fields(s, kind, i, len(stops)) for i, s in enumerate(stops)]
    extra = raw.get("details", {})
    if not isinstance(extra, dict) or any(
        not isinstance(v, (str, int, float, type(None))) for v in extra.values()
    ):
        raise ValueError("安排详情格式无效")
    details = {**(previous or {}).get("details", {}), **(raw.get("details") or {})}
    if kind == "lodging":
        try:
            details["guests"] = (
                int(details["guests"]) if details.get("guests") not in ("", None) else None
            )
        except (ValueError, OverflowError):
            raise ValueError("入住人数无效") from None
        if details["guests"] is not None and details["guests"] < 1:
            raise ValueError("入住人数无效")
    if kind == "transport":
        details["mode"] = details.get("mode") or "other"
    if transfers:
        if kind != "transport" or details["mode"] != "flight":
            if "stops" in raw:
                raise ValueError("仅航班可设置转机机场")
            transfers = []
        elif any(i == 0 or i == len(stops) - 1 or not stops[i]["name"] for i in transfers):
            raise ValueError("请在起降机场之间填写转机机场名称")
    iid = previous["id"] if previous else new_id or "evt-" + uuid4().hex
    if data.get("parent_item_id") is not None and not isinstance(data["parent_item_id"], str):
        raise ValueError("归属安排编号无效")
    fields = (
        title,
        str(data.get("description") or ""),
        status,
        start,
        end,
        tz,
        end_tz,
        data.get("journey_id") or None,
        data.get("parent_item_id") or None,
    )
    if previous or restore:
        db.execute(
            """UPDATE itinerary_items SET title=?, description=?, status=?, starts_at=?, ends_at=?,
            timezone=?,end_timezone=?,journey_id=?,parent_item_id=?,deleted_at=NULL WHERE id=? AND trip_id=?""",
            (*fields, iid, tid),
        )
        db.execute("DELETE FROM event_stops WHERE item_id=?", (iid,))
        db.execute(f"DELETE FROM {kind}_details WHERE item_id=?", (iid,))
    else:
        db.execute(
            """INSERT INTO itinerary_items
          (id,trip_id,type,title,description,status,starts_at,ends_at,timezone,end_timezone,journey_id,parent_item_id)
          VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (iid, tid, kind, *fields),
        )
    # Preserve the event_stops role constraint and keep transfer intent separate
    # from ordinary legacy waypoints. Recompute indices for every stop replacement.
    if transfers or any(s.get("role") == "transfer" for s in (previous or {}).get("stops", [])):
        db.execute(
            """UPDATE itinerary_items SET metadata=jsonb_set(metadata,'{flight_transfers}',?::jsonb)
            WHERE trip_id=? AND id=?""",
            (json.dumps(transfers), tid, iid),
        )
    if kind == "transport" and any(key in extra for key in TICKET_FIELDS):
        ticket = {}
        for key in TICKET_FIELDS:
            value = details.get(key)
            if value is None:
                continue
            if not isinstance(value, str) or len(value) > 80:
                raise ValueError("票务信息需为 80 字以内的文本")
            if value.strip():
                ticket[key] = value.strip()
        db.execute(
            """UPDATE itinerary_items SET metadata=jsonb_set(metadata,'{ticket}',?::jsonb)
            WHERE trip_id=? AND id=? AND (metadata->'ticket') IS DISTINCT FROM ?::jsonb""",
            (json.dumps(ticket), tid, iid, json.dumps(ticket)),
        )
    if "onward_mode" in raw and (previous or {}).get("onward_mode", "car") != raw["onward_mode"]:
        if raw["onward_mode"] not in ("car", "walk", "transit"):
            raise ValueError("请选择驾车、步行或公共交通")
        db.execute(
            """UPDATE itinerary_items SET metadata=jsonb_set(metadata,'{onward_mode}',to_jsonb(?::text))
            WHERE trip_id=? AND id=?""",
            (raw["onward_mode"], tid, iid),
        )
    if (
        previous
        and "sort_order" not in raw
        and any(key in raw and raw[key] != previous.get(key) for key in ("time", "date", "status"))
    ):
        data["sort_order"] = None
    if data.get("sort_order") is not None and not isinstance(data["sort_order"], int):
        raise ValueError("排序编号格式无效")
    order = data.get("sort_order")
    if order is None:
        local = start.astimezone(zone(tz)) if start else None
        order = local.hour * 60 + local.minute if local else 9999
    db.execute(
        """INSERT INTO placements(item_id,trip_id,day_index,span_end_day_index,sort_order)
        VALUES (?,?,?,?,?) ON CONFLICT(item_id) DO UPDATE SET day_index=excluded.day_index,
        span_end_day_index=excluded.span_end_day_index,sort_order=excluded.sort_order""",
        (iid, tid, day, last, order),
    )
    cols = DETAILS[kind]
    db.execute(
        f"INSERT INTO {kind}_details (item_id,{','.join(cols)}) VALUES (?,{','.join('?' for _ in cols)})",
        (iid, *(details.get(k) or None for k in cols)),
    )
    db.executemany(
        """INSERT INTO event_stops
        (item_id,seq,role,name,address,city,lat,lng,provider,provider_place_id,code,terminal,platform)
        VALUES (:id,:seq,:role,:name,:address,:city,:lat,:lng,:provider,:provider_place_id,:code,:terminal,:platform)""",
        [dict(s, id=iid, seq=i) for i, s in enumerate(stops)],
    )
    return iid


def copy_items(db, source, target, shift):
    rows = read(db, source["id"])
    mapping = {r["id"]: "evt-" + uuid4().hex for r in rows}
    journeys = {}
    for r in rows:
        for k in ("date", "end_date"):
            if r[k]:
                r[k] = (date.fromisoformat(r[k]) + timedelta(days=shift)).isoformat()
        r["parent_item_id"] = mapping.get(r["parent_item_id"])
        if r["journey_id"]:
            r["journey_id"] = journeys.setdefault(r["journey_id"], uuid4().hex)
        if r["status"] != "unscheduled":
            r["status"] = "planned"
        for k in ("booking_no", "seat", *TICKET_FIELDS):
            r["details"].pop(k, None)
        save(db, target, r, new_id=mapping[r["id"]], legacy=True)


def import_legacy(db, trip, to_wgs):
    """Run once in v6, also used by the opt-in development seed."""
    tid = trip["id"]

    def point(row, prefix=""):
        lat, lng = row.get(prefix + "lat"), row.get(prefix + "lng")
        if lat is not None and lng is not None and row.get("coord_system") == "gcj02":
            lat, lng = to_wgs(lat, lng)
        return dict(
            lat=lat,
            lng=lng,
            city=row.get("city"),
            address=row.get("address") if not prefix else "",
            name=row.get(prefix + "place") if prefix else row.get("name") or row.get("title"),
            provider=row.get(prefix + "provider" if prefix else "place_provider"),
            provider_place_id=row.get(prefix + "provider_place_id"),
        )

    def link(kind, row, data):
        iid = kind + "-" + row["id"]
        save(db, trip, data, new_id=iid, legacy=True)
        db.execute(
            """UPDATE expenses SET item_id=?, item_type='itinerary_item'
            WHERE trip_id=? AND item_type=? AND item_id=?""",
            (iid, tid, kind, row["id"]),
        )
        db.execute(
            """UPDATE attachments SET owner_type='itinerary_item',owner_id=?
            WHERE trip_id=? AND owner_type=? AND owner_id=?""",
            (iid, tid, kind, row["id"]),
        )
        if row.get("cover_attachment_id"):
            db.execute(
                "UPDATE itinerary_items SET cover_attachment_id=? WHERE id=?",
                (row["cover_attachment_id"], iid),
            )
        return iid

    for r in db.execute("SELECT * FROM nodes WHERE trip_id=? AND deleted_at IS NULL", (tid,)).fetchall():
        stops = [point(r)]
        if r["type"] == "transport":
            stops = [point(r, "departure_"), point(r, "arrival_")]
            if stops[0]["lat"] is None:
                stops[0].update({k: point(r)[k] for k in ("lat", "lng")})
        link(
            "node",
            r,
            dict(
                type=r["type"],
                title=r["title"],
                description=r["description"],
                status=r["status"] if r["start_date"] else "unscheduled",
                date=str(r["start_date"]),
                time=r["start_time"],
                end_date=str(r["arrival_date"] or r["end_date"] or r["start_date"]),
                end_time=r["arrival_time"] or r["end_time"],
                timezone=r["departure_timezone"] or r["timezone"],
                end_timezone=r["arrival_timezone"] or r["timezone"],
                stops=stops,
                details=dict(
                    mode=r["transport_mode"],
                    service_number=r["service_number"],
                    activity_subtype=r["activity_subtype"],
                ),
            ),
        )
    for r in db.execute(
        """SELECT s.*,l.name,l.address,l.city,l.lat,l.lng,l.coord_system,l.place_provider,
        l.provider_place_id,l.cover_attachment_id,l.notes AS lodging_notes,l.timezone AS lodging_tz
        FROM stays s JOIN lodgings l ON s.lodging_id=l.id AND l.trip_id=s.trip_id
        WHERE s.trip_id=? AND s.deleted_at IS NULL ORDER BY s.check_in_date,s.id""",
        (tid,),
    ).fetchall():
        iid = link(
            "stay",
            r,
            dict(
                type="lodging",
                title=r["name"],
                status=r["status"],
                description="\n".join(dict.fromkeys(filter(None, [r["lodging_notes"], r["notes"]]))),
                timezone=r["timezone"] or r["lodging_tz"],
                date=str(r["check_in_date"]),
                time=r["check_in_time"],
                end_date=str(r["check_out_date"]),
                end_time=r["check_out_time"],
                stops=[point(r)],
                details=dict(
                    guests=r["guests"],
                    room_type=r["room_type"],
                    booking_site=r["booking_site"],
                    booking_no=r["reservation_no"],
                ),
            ),
        )
        db.execute(
            """UPDATE attachments SET owner_type='itinerary_item',owner_id=?
            WHERE trip_id=? AND owner_type='lodging' AND owner_id=?""",
            (iid, tid, r["lodging_id"]),
        )
    db.execute(
        """UPDATE attachments SET owner_type='trip',owner_id=trip_id
        WHERE trip_id=? AND owner_type IN ('node','stay','lodging','checklist_item')""",
        (tid,),
    )
