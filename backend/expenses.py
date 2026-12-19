"""Project charges, incidental spending, reference rates and totals."""

import datetime
import re
import uuid
from decimal import Decimal

from flask import (
    Blueprint,
    g,
    jsonify,
    request,
)

from backend.access import (
    actor_member,
    can_view_trip,
    can_write_trip,
    date_text,
    parse_date_value,
    trip_row,
)
from backend.network import json_request
from backend.transactions import connection

bp = Blueprint("expenses", __name__)

DEFAULT_EXPENSE_CATEGORIES = (
    ("accommodation", "住宿", 10),
    ("transport", "交通", 20),
    ("food", "餐饮", 30),
    ("ticket", "门票", 40),
    ("shopping", "购物", 50),
    ("other", "其他", 60),
)
LEGACY_EXPENSE_CATEGORY_KEYS = {key for key, _name, _order in DEFAULT_EXPENSE_CATEGORIES}
OTHER_EXPENSE_BUCKET_KEY = "other"


def expense_item_labels(db, trip_id):
    return {
        ("itinerary_item", r["id"]): r["title"]
        for r in db.execute(
            "SELECT id,title FROM itinerary_items WHERE trip_id=? AND deleted_at IS NULL", (trip_id,)
        )
    }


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
                "其他消费",
            ),
        )


def money_value(value, label="金额"):
    if value in (None, ""):
        return None
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except (ArithmeticError, ValueError):
        raise ValueError(f"{label}格式无效")
    if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999.99"):
        raise ValueError(f"{label}必须大于等于 0")
    return amount.quantize(Decimal("0.01"))


def currency_value(value, default="CNY"):
    code = str(value or default).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError("币种格式无效")
    return code


def exchange_rate_for(db, base_currency, quote_currency, rate_date, provided=None):
    if base_currency == quote_currency:
        return Decimal("1")
    if provided not in (None, ""):
        try:
            rate = Decimal(str(provided))
        except (ArithmeticError, ValueError):
            raise ValueError("汇率格式无效")
        if not rate.is_finite() or rate < Decimal("0.000001") or rate >= 100000000:
            raise ValueError("汇率必须大于 0")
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
            data = json_request(f"https://open.er-api.com/v6/latest/{base_currency}", {})
            rate = (data.get("rates") or {}).get(quote_currency)
            source = "open-er-api"
        except Exception:
            rate = None
    if rate is None:
        raise ValueError("汇率获取失败，请手动填写汇率")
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
        raise ValueError("请填写分类名称")
    if len(name) > 30:
        raise ValueError("分类名称不能超过 30 个字符")
    return {"name": name, "sort_order": int(source.get("sort_order") or 0)}


def other_bucket_row(db, trip_id):
    return db.execute(
        """SELECT * FROM expense_buckets
        WHERE trip_id = ? AND key = ? AND deleted_at IS NULL""",
        (trip_id, OTHER_EXPENSE_BUCKET_KEY),
    ).fetchone()


def serialize_expense(row, category_map, item_labels):
    category = category_map.get(row.get("category_id"))
    item_type = row.get("item_type") or ""
    item_id = row.get("item_id") or ""
    return {
        "id": row["id"],
        "title": row["title"],
        "category_id": row.get("category_id") or "",
        "category": category["name"] if category else "未分类",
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
    unclassified = {"category_id": "", "name": "未分类", "total": Decimal("0"), "count": 0}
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
        raise ValueError("请填写费用名称")
    amount = money_value(source.get("amount"))
    if amount is None:
        raise ValueError("请填写金额")
    if source.get("category_id") in (None, "") and source.get("category") in (None, ""):
        category = expense_category_by_ref(db, trip_id, "other")
    else:
        category = expense_category_by_ref(
            db, trip_id, source.get("category_id") or source.get("category")
        )
    if not category:
        raise ValueError("费用分类不存在")
    currency = currency_value(source.get("currency"))
    rate_date = source.get("spent_date") or source.get("date") or datetime.date.today().isoformat()
    try:
        rate_date = parse_date_value(rate_date)
    except (TypeError, ValueError):
        raise ValueError("费用日期格式无效")
    rate = exchange_rate_for(db, currency, "CNY", rate_date, source.get("exchange_rate"))
    bucket = other_bucket_row(db, trip_id)
    if not bucket:
        raise ValueError("其他消费桶不存在")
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


def is_hotel_like(title):
    text = str(title or "")
    return any(
        token in text
        for token in (
            "酒店",
            "旅馆",
            "民宿",
            "木屋",
            "住宿",
            "Hotel",
            "Hostel",
            "Apart",
            "Cabin",
            "Lodge",
        )
    )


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
        raise ValueError("费用分类不存在")
    amount = money_value(source.get("amount"))
    if amount is None:
        raise ValueError("请填写金额")
    currency = currency_value(source.get("currency"))
    rate_date = source.get("spent_date") or item_date or datetime.date.today()
    try:
        rate_date = parse_date_value(rate_date)
    except (TypeError, ValueError):
        raise ValueError("费用日期格式无效")
    rate = exchange_rate_for(db, currency, "CNY", rate_date, source.get("exchange_rate"))
    legacy_category = category["key"] if category.get("key") in LEGACY_EXPENSE_CATEGORY_KEYS else "other"
    title = str(source.get("title") or item_title or "项目费用").strip()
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


@bp.get("/api/trips/<slug>/expenses")
def get_expenses(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "无权访问该行程"}), 403
        result = list_expenses_payload(db, slug)
    return jsonify(result)


@bp.get("/api/trips/<slug>/expense-categories")
def get_expense_categories(slug):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_view_trip(db, slug):
            return jsonify({"error": "无权访问该行程"}), 403
        ensure_expense_defaults(db, trip["id"])
        rows = expense_category_rows(db, trip["id"])
    return jsonify([expense_category_api(row) for row in rows])


@bp.post("/api/trips/<slug>/expense-categories")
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
            return jsonify({"error": "无权修改该行程"}), 403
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


@bp.put("/api/trips/<slug>/expense-categories/<category_id>")
def update_expense_category(slug, category_id):
    payload = request.get_json(force=True)
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "无权修改该行程"}), 403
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


@bp.delete("/api/trips/<slug>/expense-categories/<category_id>")
def delete_expense_category(slug, category_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "无权修改该行程"}), 403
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


@bp.post("/api/trips/<slug>/expenses")
def create_expense(slug):
    payload = request.get_json(force=True)
    if any(payload.get(key) not in (None, "") for key in ("item_type", "item_id", "stay_id", "node_id")):
        return jsonify({"error": "项目费用请在对应的住宿、交通或活动中填写"}), 409
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "无权修改该行程"}), 403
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
    return jsonify(
        {"expense": next(item for item in result["expenses"] if item["id"] == expense_id), **result}
    ), 201


@bp.put("/api/trips/<slug>/expenses/<expense_id>")
def update_expense(slug, expense_id):
    payload = request.get_json(force=True)
    if any(payload.get(key) not in (None, "") for key in ("item_type", "item_id", "stay_id", "node_id")):
        return jsonify({"error": "项目费用请在对应的住宿、交通或活动中修改"}), 409
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "无权修改该行程"}), 403
        existing = db.execute(
            "SELECT * FROM expenses WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (expense_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Expense not found"}), 404
        if existing.get("item_id"):
            return jsonify({"error": "项目费用请在对应的住宿、交通或活动中修改"}), 409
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
    return jsonify(
        {"expense": next(item for item in result["expenses"] if item["id"] == expense_id), **result}
    )


@bp.delete("/api/trips/<slug>/expenses/<expense_id>")
def delete_expense(slug, expense_id):
    with connection() as db:
        trip = trip_row(db, slug)
        if not trip:
            return jsonify({"error": "Trip not found"}), 404
        if not can_write_trip(db, trip["id"]):
            return jsonify({"error": "无权修改该行程"}), 403
        existing = db.execute(
            "SELECT * FROM expenses WHERE id = ? AND trip_id = ? AND deleted_at IS NULL",
            (expense_id, trip["id"]),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Expense not found"}), 404
        if existing.get("item_id"):
            return jsonify({"error": "项目费用请在对应的住宿、交通或活动中删除"}), 409
        db.execute(
            """UPDATE expenses SET deleted_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP WHERE id = ? AND trip_id = ?""",
            (expense_id, trip["id"]),
        )
    return "", 204


@bp.get("/api/exchange-rate")
def exchange_rate():
    currency = currency_value(request.args.get("currency"))
    day = parse_date_value(request.args.get("date")) or datetime.date.today()
    return jsonify(rate=str(exchange_rate_for(g.db, currency, "CNY", day)))
