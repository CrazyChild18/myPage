"""Insert illustrative trips via the API on a disposable local development DB."""

import os
from datetime import date, timedelta
from pathlib import Path

if __name__ != "__main__" or os.getenv("SEED_DEMO") != "1":
    raise SystemExit("Run explicitly with SEED_DEMO=1 on a disposable local database.")
from urllib.parse import urlsplit

if urlsplit(os.environ["DATABASE_URL"]).hostname not in ("localhost", "127.0.0.1", None):
    raise SystemExit("Local database required")
from backend.app import app

c = app.test_client()
c.environ_base["HTTP_X_VOYAGE_CLIENT"] = "web"


def call(path, data=None, method=None):
    response = c.open(
        "/api/trips" + path, method=method or ("POST" if data is not None else "GET"), json=data
    )
    if response.status_code >= 400:
        raise RuntimeError(response.status_code, response.json)
    return response.get_json(silent=True)


assert (
    c.post(
        "/api/auth/login",
        json=dict(username=os.environ["BOOTSTRAP_USERNAME"], password=os.environ["BOOTSTRAP_PASSWORD"]),
    ).status_code
    == 200
)
origin = call("")
if [x["slug"] for x in origin] != ["iceland-2026"]:
    raise SystemExit("Expected a fresh, single-demo-trip database.")


def write(trip, route, fields, method="POST"):
    prefix = "/" + trip["slug"]
    fresh = call(prefix + "/bundle")
    return call(prefix + route, dict(expected_revision=fresh["revision"], **fields), method)


def day(offset):
    return str(date.today() + timedelta(days=offset))


island = call("/iceland-2026/copy", dict(start_date=day(18), title="冰岛环岛自驾之旅"))
write(
    island,
    "",
    dict(
        car="四驱越野车 · 雷克雅未克市区取还",
        summary="沿着一号公路，从黑沙滩出发，经过冰河湖与南岸瀑布。",
    ),
    "PATCH",
)
trip = call("/" + island["slug"] + "/bundle")
changes = []
for index, item in enumerate(t for t in trip["itinerary_items"] if t["type"] == "lodging"):
    changes.append(
        dict(op="update", id=item["id"], fields=dict(expense=dict(amount=[3680, 2640, 1790][index])))
    )
write(island, "/itinerary", dict(changes=changes), "PUT")
for i, (label, amount, key) in enumerate(
    [
        ("机场大巴", 485, "transport"),
        ("当地超市补给", 267.8, "shopping"),
        ("温泉门票", 696, "ticket"),
        ("渔港晚餐", 516.5, "food"),
        ("自驾加油", 480, "transport"),
    ]
):
    write(
        island,
        "/expenses",
        dict(
            title=label,
            amount=amount,
            category_id=next(x["id"] for x in trip["expenses"]["categories"] if x["key"] == key),
            spent_date=day(18 + i),
        ),
    )
for label, cat in [
    ("检查护照有效期", "documents"),
    ("下载租车凭证", "bookings"),
    ("防水冲锋衣与手套", "personal"),
    ("车载充电器", "shared"),
]:
    write(
        island,
        "/checklist/items",
        dict(title=label, category=cat, member_ids=[trip["members"][0]["id"]]),
    )
write(origin[0], "", dict(status="archived"), "PATCH")
for title, begin, duration, city, zone, people, spots in [
    (
        "大连 · 沿海慢游",
        45,
        4,
        "大连",
        "Asia/Shanghai",
        2,
        [
            ("星海广场", 38.881, 121.585),
            ("大连贝壳博物馆", 38.875, 121.585),
            ("莲花山观景台", 38.88, 121.61),
            ("渔人码头", 38.87, 121.69),
        ],
    ),
    (
        "京都的秋日散步",
        -32,
        5,
        "京都",
        "Asia/Tokyo",
        3,
        [("清水寺", 34.9949, 135.785), ("二年坂", 34.998, 135.780), ("八坂神社", 35.003, 135.778)],
    ),
    (
        "阿尔卑斯山湖小径",
        -115,
        7,
        "因特拉肯",
        "Europe/Zurich",
        2,
        [("图恩湖", 46.682, 7.71), ("布里恩茨湖", 46.73, 7.98)],
    ),
    (
        "森林里的周末",
        -150,
        2,
        "杭州",
        "Asia/Shanghai",
        4,
        [("九溪烟树", 30.19, 120.11), ("龙井村", 30.21, 120.11)],
    ),
]:
    t = call(
        "",
        dict(
            title=title,
            start_date=day(begin),
            end_date=day(begin + duration - 1),
            origin="北京",
            trip_region="domestic" if zone == "Asia/Shanghai" else "overseas",
            timezone=zone,
            travelers=people,
        ),
    )
    changes = [
        dict(
            op="create",
            fields=dict(
                title=name,
                type="activity",
                date=day(begin),
                time=f"{9 + 2 * i:02}:00",
                end_time=f"{10 + 2 * i:02}:30",
                stops=[dict(name=name, lat=lat, lng=lng, city=city)],
            ),
        )
        for i, (name, lat, lng) in enumerate(spots)
    ]
    if city == "大连":
        # A long visit with two independent activities inside, followed by another destination.
        for name, start, end, lat, lng, nested, kind in [
            ("老虎滩海洋公园", "10:00", "15:00", 38.875, 121.675, False, "sightseeing"),
            ("海景午餐", "11:30", "12:30", 38.872, 121.679, True, "meal"),
            ("极地馆", "13:00", "14:30", 38.874, 121.681, True, "sightseeing"),
            ("渔人码头", "15:30", "17:00", 38.87, 121.69, False, "sightseeing"),
        ]:
            changes.append(
                dict(
                    op="create",
                    client_id="local-park" if start == "10:00" else None,
                    fields=dict(
                        title=name,
                        type="activity",
                        date=day(begin + 1),
                        time=start,
                        end_time=end,
                        parent_item_id="local-park" if nested else None,
                        details=dict(activity_subtype=kind),
                        stops=[dict(name=name, lat=lat, lng=lng, city=city)],
                    ),
                )
            )
        # Illustrative tickets only. Keep the first two days stable for existing demos.
        for offset, title_text, start_time, finish_time, ticket, stations in [
            (
                2,
                "大连飞北京",
                "09:10",
                "10:35",
                dict(
                    mode="flight",
                    service_number="CA 12XX",
                    carrier="示例航空",
                    seat="18A",
                    travel_class="经济舱",
                    baggage="托运 20 kg",
                ),
                [("周水子机场", 38.965, 121.54), ("北京首都机场", 40.08, 116.6)],
            ),
            (
                3,
                "北京朝阳到大连北",
                "08:20",
                "13:04",
                dict(
                    mode="high_speed_rail",
                    service_number="G3623",
                    travel_class="二等座",
                    carriage="06",
                    seat="12A",
                    check_in_gate="3B",
                ),
                [
                    ("北京朝阳站", 39.94, 116.5),
                    ("承德南站", 40.91, 117.96),
                    ("辽宁朝阳站", 41.55, 120.4),
                    ("锦州北站", 41.18, 121.14),
                    ("盘锦站", 41.18, 122.05),
                    ("营口东站", 40.63, 122.42),
                    ("大连北站", 39.02, 121.61),
                ],
            ),
        ]:
            stations_data = [dict(name=name, lat=lat, lng=lng) for name, lat, lng in stations]
            if offset == 2:
                stations_data[0].update(platform="08", terminal="国内")
                stations_data[1].update(terminal="T3")
            changes.append(
                dict(
                    op="create",
                    fields=dict(
                        type="transport",
                        title=title_text,
                        description="示例票务和站点，仅供界面体验。",
                        date=day(begin + offset),
                        time=start_time,
                        end_time=finish_time,
                        details=ticket,
                        stops=stations_data,
                    ),
                )
            )
            for n, (name, lat, lng) in enumerate(
                (
                    [("景山公园", 39.925, 116.39), ("什刹海", 39.94, 116.38)]
                    if offset == 2
                    else [spots[0], spots[2], spots[3]]
                )
            ):
                changes.append(
                    dict(
                        op="create",
                        fields=dict(
                            type="activity",
                            title=name,
                            date=day(begin + offset),
                            time=f"{14 + n * 2}:30",
                            end_time=f"{15 + n * 2}:30",
                            stops=[dict(name=name, lat=lat, lng=lng)],
                        ),
                    )
                )
    saved = write(t, "/itinerary", dict(changes=changes), "PUT")
    if city in ("大连", "京都"):
        index, filename, caption = (
            (0, "sea.jpg", "海岸风光 · 示例图")
            if city == "大连"
            else (1, "kyoto.jpg", "京都街景 · 示例图")
        )
        with (Path(__file__).resolve().parents[1] / "frontend/src/static" / filename).open(
            "rb"
        ) as image:
            response = c.post(
                "/api/trips/" + t["slug"] + "/attachments",
                data=dict(
                    file=(image, filename),
                    owner_type="itinerary_item",
                    owner_id=saved["ids"][index],
                    expected_revision=str(saved["revision"]),
                    purpose="photo",
                    caption=caption,
                ),
            )
            assert response.status_code == 201, response.json
print("Loaded", len(call("")), "private preview trips.")
