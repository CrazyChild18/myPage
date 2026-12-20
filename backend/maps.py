"""Map endpoints and WGS84 route conversion."""

import os
import threading
import time

from flask import (
    Blueprint,
    g,
    has_request_context,
    jsonify,
    request,
)
from psycopg.types.json import Jsonb

from backend import events, providers
from backend.coordinates import gcj02_to_wgs84, wgs84_to_gcj02
from backend.settings import (
    AMAP_WEB_SERVICE_KEY,
    DEFAULT_DOMESTIC_MAP_PROVIDER,
    ENABLE_AMAP,
    GOOGLE_MAPS_API_KEY,
    GOOGLE_MAPS_BROWSER_KEY,
    TENCENT_MAP_JS_KEY,
    TENCENT_MAP_SERVICE_KEY,
)

bp = Blueprint("maps", __name__)


class Maps:
    def __init__(self):
        self.lock = threading.Lock()
        self.last = 0
        self.enabled = {"google", "tencent"} | ({"amap"} if ENABLE_AMAP else set())
        bp.add_url_rule("/api/map-providers", "providers", self.providers)
        bp.add_url_rule("/api/geocode/search", "place_search", self.search)
        bp.add_url_rule("/api/geocode/reverse", "place_reverse", self.reverse)
        bp.add_url_rule("/api/trips/<slug>/leg", "leg", self.leg)
        bp.add_url_rule("/api/trips/<slug>/routes", "routes", self.routes, methods=["POST"])

    def providers(self):
        rows = g.db.execute(
            """SELECT id,label,coord_system,region,sort_order FROM map_providers
            WHERE (is_enabled AND id IN ('google','tencent')) OR (id='amap' AND ?) ORDER BY sort_order""",
            (ENABLE_AMAP,),
        ).fetchall()
        keys = dict(
            google=GOOGLE_MAPS_BROWSER_KEY if os.getenv("GOOGLE_MAPS_JS_ENABLED", "1") == "1" else "",
            tencent=TENCENT_MAP_JS_KEY,
        )
        if ENABLE_AMAP:
            keys.update(
                amap=os.getenv("VITE_AMAP_JS_API_KEY", ""),
                amap_security=os.getenv("VITE_AMAP_SECURITY_CODE", ""),
            )
        for row in rows:
            row["can_search"] = bool(
                {
                    "tencent": TENCENT_MAP_SERVICE_KEY,
                    "google": GOOGLE_MAPS_API_KEY,
                    "amap": AMAP_WEB_SERVICE_KEY,
                }[row["id"]]
            )
        return jsonify(
            defaults=dict(domestic=DEFAULT_DOMESTIC_MAP_PROVIDER, overseas="google"),
            providers=rows,
            public_keys=keys,
        )

    def throttle(self):
        with self.lock:
            time.sleep(max(0, self.last + 0.24 - time.monotonic()))
            self.last = time.monotonic()

    def lookup(self, provider, q, city=""):
        def load():
            self.throttle()
            if provider == "google":
                return providers.google_text_search(q)
            if provider == "tencent":
                return providers.tencent_text_search(q, region_code=city)
            rows = providers.amap_request(
                "place/text", dict(keywords=q, city=city, offset=8, page=1, extensions="base")
            )
            results = []
            for row in rows.get("pois", []):
                if not row.get("location"):
                    continue
                lng, lat = map(float, row["location"].split(","))
                lat, lng = gcj02_to_wgs84(lat, lng)
                results.append(
                    dict(
                        name=row["name"],
                        display_name=providers.amap_text(row.get("address")),
                        city=providers.amap_text(row.get("cityname")),
                        lat=lat,
                        lng=lng,
                        provider="amap",
                        provider_place_id=row["id"],
                        coord_system="wgs84",
                    )
                )
            return results

        if (
            provider not in self.enabled
            or not q
            or len(q) > 120
            or len(city) > 60
            or any(c in city for c in "(),")
        ):
            raise ValueError("请选择地图并输入地点")
        try:
            return providers.cached_geocode(("place-v6", provider, q, city), 86400, load)
        except Exception:
            raise ValueError("地点搜索暂不可用，可先填写名称和地址") from None

    def search(self):
        return jsonify(
            self.lookup(
                request.args.get("provider"),
                request.args.get("q", "").strip(),
                request.args.get("city", "").strip(),
            )
        )

    def reverse(self):
        p = request.args.get("provider")
        lat, lng = float(request.args.get("lat", "")), float(request.args.get("lng", ""))
        if p not in self.enabled or not -90 <= lat <= 90 or not -180 <= lng <= 180:
            raise ValueError("地图或坐标无效")

        def load():
            if p == "google":
                return providers.google_reverse(lat, lng)
            self.throttle()
            if p == "tencent":
                return providers.tencent_reverse(lat, lng)
            a, b = wgs84_to_gcj02(lat, lng)
            r = providers.amap_request("geocode/regeo", dict(location=f"{b},{a}"))["regeocode"]
            return dict(
                display_name=r["formatted_address"],
                city=r.get("addressComponent", {}).get("city", ""),
                provider=p,
                coord_system="wgs84",
            )

        try:
            return jsonify(providers.cached_geocode(("reverse-v6", p, lat, lng), 604800, load))
        except Exception:
            return jsonify(error="未能解析地址"), 503

    def leg(self, slug):
        """Read-only transfer between the last and first stops of two saved items."""
        mode = request.args.get("mode", "car")
        if mode not in ("car", "walk", "transit"):
            raise ValueError("无效的交通方式")
        ids = (request.args.get("from"), request.args.get("to"))
        if not all(ids) or ids[0] == ids[1]:
            raise ValueError("请选择不同的起止安排")
        rows = g.db.execute(
            """SELECT DISTINCT ON (i.id) i.id,s.lat,s.lng,s.city FROM itinerary_items i
            JOIN event_stops s ON s.item_id=i.id
            WHERE i.trip_id=? AND i.id IN (?,?) AND i.deleted_at IS NULL
            ORDER BY i.id, CASE WHEN i.id=? THEN -s.seq ELSE s.seq END""",
            (g.trip["id"], *ids, ids[0]),
        ).fetchall()
        if len(rows) != 2:
            return jsonify(error="找不到对应安排"), 404
        stops = {r["id"]: r for r in rows}
        coords = tuple(stops[i][k] for i in ids for k in ("lat", "lng"))
        cities = tuple(stops[i]["city"] or "" for i in ids)
        provider = g.trip["map_provider"]
        if None in coords or (0, 0) in (coords[:2], coords[2:]):
            return jsonify(error="请补充地点坐标"), 400
        if not {
            "amap": AMAP_WEB_SERVICE_KEY,
            "tencent": TENCENT_MAP_SERVICE_KEY,
            "google": GOOGLE_MAPS_API_KEY,
        }.get(provider):
            return jsonify(available=False)

        def load():
            result = self.route(provider, coords, mode, cities=cities)
            if not result.get("duration_seconds"):
                raise ValueError("缺少行程时长")
            return dict(
                available=True,
                geometry=result["geometry"],
                duration_s=result["duration_seconds"],
                distance_m=result.get("distance_meters"),
                provider=provider,
            )

        try:
            key = ("leg-v1", provider, mode, coords, cities)
            return jsonify(providers.cached_geocode(key, 1800, load))
        except (RuntimeError, ValueError, OSError, KeyError, TypeError, IndexError):
            return jsonify(available=False)

    def route(self, provider, coords, mode, *, cities=("", "")):
        if mode not in ("walk", "car", "taxi", "drive", "transit"):
            raise ValueError("该交通方式使用示意路线")
        if provider not in self.enabled:
            raise ValueError("当前地图未启用")
        # Only a small number of remote calls may hold the same trip's write lock.
        if has_request_context():
            deadline = g.setdefault("route_deadline", time.monotonic() + 8)
            if g.get("route_count", 0) >= 8 or time.monotonic() >= deadline:
                raise TimeoutError("本次路线请求已达上限")
            g.route_count = g.get("route_count", 0) + 1
        self.throttle()
        handler = {
            "google": providers.google_route,
            "amap": providers.amap_route,
            "tencent": providers.tencent_route,
        }[provider]
        if mode == "transit" and provider == "amap":
            result = providers.amap_transit(*coords, *cities)
        else:
            result = handler(*coords, mode if mode in ("walk", "transit") else "drive")
        if result["coord_system"] == "gcj02":
            result["geometry"] = [gcj02_to_wgs84(*point) for point in result["geometry"]]
            result["coord_system"] = "wgs84"
        return result

    def refresh(self, db, trip, row, *, keep_existing=False):
        # A manual refresh can keep a known route when the network is down.
        # Never reuse it for an edited stop or mode.
        if not keep_existing:
            db.execute("DELETE FROM event_routes WHERE item_id=?", (row["id"],))
        mode = row["details"]["mode"] or "other"
        provider = trip["map_provider"]
        saved = {
            r["from_stop"]
            for r in row["routes"]
            if keep_existing and r["provider"] == provider and not r["approximate"]
        }
        segments = events.route_pairs(row)
        counts = dict(updated=0, retained=0, approximate=0, missing=0)
        for i, j in sorted(segments, key=lambda pair: pair[0] in saved):
            a, b = row["stops"][i], row["stops"][j]
            coords = (a["lat"], a["lng"], b["lat"], b["lng"])
            if None in coords:
                counts["missing"] += 1
                continue
            try:
                route = self.route(provider, coords, mode)
                approx = False
            except Exception:
                if i in saved:
                    counts["retained"] += 1
                    continue
                route = providers.fallback_route(*coords, mode)
                approx = True
            counts["approximate" if approx else "updated"] += 1
            db.execute(
                """INSERT INTO event_routes
                       (item_id,from_stop,to_stop,mode,provider,geometry,distance_m,duration_s,approximate,expires_at)
                       VALUES (?,?,?,?,?,?,?,?,?,now()+interval '29 days')
                       ON CONFLICT (item_id,from_stop,to_stop) DO UPDATE SET
                         mode=excluded.mode,provider=excluded.provider,geometry=excluded.geometry,
                         distance_m=excluded.distance_m,duration_s=excluded.duration_s,
                         approximate=excluded.approximate,expires_at=excluded.expires_at""",
                (
                    row["id"],
                    i,
                    j,
                    mode,
                    provider,
                    Jsonb(route["geometry"]),
                    route["distance_meters"],
                    route["duration_seconds"],
                    approx,
                ),
            )
        return counts

    def routes(self, slug):
        totals = dict(updated=0, retained=0, approximate=0, missing=0)
        # Prioritize unplanned or estimated segments when a trip has many legs.
        rows = [r for r in events.read(g.db, g.trip["id"]) if r["type"] == "transport"]
        for row in sorted(
            rows,
            key=lambda r: sum(not part["approximate"] for part in r["routes"])
            == len(events.route_pairs(r)),
        ):
            for key, value in self.refresh(g.db, g.trip, row, keep_existing=True).items():
                totals[key] += value
        if totals["updated"] or totals["approximate"]:
            g.db.execute("UPDATE trips SET updated_at=now() WHERE id=?", (g.trip["id"],))
        return jsonify(ok=True, **totals)


maps = Maps()
