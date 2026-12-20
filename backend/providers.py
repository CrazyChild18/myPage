"""Map provider protocols. Individual adapters return their native geometry."""

import datetime
import hashlib
import json
import math

from psycopg.types.json import Jsonb

from backend.coordinates import gcj02_to_wgs84, wgs84_to_gcj02
from backend.network import json_post_request, json_request
from backend.settings import (
    AMAP_WEB_SERVICE_KEY,
    GOOGLE_MAPS_API_KEY,
    TENCENT_MAP_SERVICE_KEY,
    TENCENT_MAP_SERVICE_SK,
)
from backend.transactions import connection


def cached_geocode(key, ttl, loader):
    serialized_key = json.dumps(key, ensure_ascii=False, separators=(",", ":"))
    with connection() as db:
        stored = db.execute(
            "SELECT payload FROM geocode_cache WHERE cache_key = ? AND expires_at > now()",
            (serialized_key,),
        ).fetchone()
    if stored:
        value = stored["payload"]
        if isinstance(value, str):
            value = json.loads(value)
        return value

    value = loader()
    expires_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=ttl)
    with connection() as db:
        db.execute(
            """INSERT INTO geocode_cache (cache_key, payload, expires_at)
            VALUES (?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET payload=excluded.payload, expires_at=excluded.expires_at""",
            (serialized_key, Jsonb(value), expires_at),
        )
    return value


def amap_request(path, params):
    if not AMAP_WEB_SERVICE_KEY:
        raise RuntimeError("AMAP_WEB_SERVICE_KEY is not configured")
    result = json_request(
        f"https://restapi.amap.com/v3/{path}",
        {**params, "key": AMAP_WEB_SERVICE_KEY},
    )
    if result.get("status") != "1":
        raise RuntimeError(result.get("info") or "Amap request failed")
    return result


def _tencent_signature(path, params, sk):
    # Tencent signs raw values before URL encoding, including any trailing slash in the path.
    # https://lbs.qq.com/faq/serverFaq/webServiceKey/
    query = "&".join(f"{name}={value}" for name, value in sorted(params.items()))
    return hashlib.md5(f"{path}?{query}{sk}".encode("utf-8")).hexdigest()


def tencent_request(path, params):
    if not TENCENT_MAP_SERVICE_KEY:
        raise RuntimeError("TENCENT_MAP_SERVICE_KEY is not configured")
    path = f"/ws/{path}"
    query = {**params, "key": TENCENT_MAP_SERVICE_KEY, "output": "json"}
    headers = {}
    if TENCENT_MAP_SERVICE_SK:
        query["sig"] = _tencent_signature(path, query, TENCENT_MAP_SERVICE_SK)
        # Preserve encoded delimiters inside keywords (e.g. "&" and "#").
        headers["x-legacy-url-decode"] = "no"
    result = json_request(f"https://apis.map.qq.com{path}", query, headers)
    if result.get("status") != 0:
        raise RuntimeError(result.get("message") or "Tencent Map request failed")
    return result


def decode_tencent_polyline(values):
    """Decode Tencent direction polyline: lat,lng pairs followed by deltas / 1e6."""
    numbers = [float(value) for value in (values or [])]
    if len(numbers) < 2:
        return []
    points = [[numbers[0], numbers[1]]]
    lat = numbers[0]
    lng = numbers[1]
    for index in range(2, len(numbers) - 1, 2):
        lat += numbers[index] / 1_000_000
        lng += numbers[index + 1] / 1_000_000
        points.append([lat, lng])
    return dedupe_geometry(points)


def tencent_text_search(query, lat=None, lng=None, region_code=""):
    city = region_code.strip() or "全国"
    boundary = f"region({city},0)"
    if lat is not None and lng is not None:
        boundary = f"nearby({lat},{lng},50000)"
    result = tencent_request(
        "place/v1/search",
        {
            "keyword": query,
            "boundary": boundary,
            "page_size": 8,
            "page_index": 1,
        },
    )
    payload = []
    for item in result.get("data", []):
        location = item.get("location") or {}
        try:
            gcj_lat = float(location.get("lat"))
            gcj_lng = float(location.get("lng"))
        except (TypeError, ValueError):
            continue
        item_lat, item_lng = gcj02_to_wgs84(gcj_lat, gcj_lng)
        city = ""
        ad_info = item.get("ad_info") or {}
        if isinstance(ad_info, dict):
            city = str(ad_info.get("city") or ad_info.get("province") or "")
        payload.append(
            {
                "name": str(item.get("title") or ""),
                "display_name": " · ".join(
                    part for part in (city, str(item.get("address") or "")) if part
                ),
                "lat": item_lat,
                "lng": item_lng,
                "city": city,
                "provider": "tencent",
                "provider_place_id": str(item.get("id") or ""),
                "coord_system": "wgs84",
            }
        )
    return payload


def tencent_reverse(lat, lng):
    gcj_lat, gcj_lng = wgs84_to_gcj02(lat, lng)
    result = tencent_request(
        "geocoder/v1/",
        {
            "location": f"{gcj_lat},{gcj_lng}",
            "get_poi": 0,
        },
    )
    item = result.get("result") or {}
    component = item.get("address_component") or {}
    return {
        "display_name": str(item.get("address") or ""),
        "city": str(component.get("city") or component.get("province") or ""),
        "provider": "tencent",
        "coord_system": "wgs84",
    }


def dedupe_geometry(points):
    geometry = []
    for point in points:
        if not geometry or geometry[-1] != point:
            geometry.append(point)
    return geometry


def amap_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode):
    if travel_mode not in ("walk", "drive"):
        raise RuntimeError(f"Amap route mode not supported: {travel_mode}")
    origin_gcj_lat, origin_gcj_lng = wgs84_to_gcj02(origin_lat, origin_lng)
    destination_gcj_lat, destination_gcj_lng = wgs84_to_gcj02(destination_lat, destination_lng)
    result = amap_request(
        "direction/walking" if travel_mode == "walk" else "direction/driving",
        {
            "origin": f"{origin_gcj_lng},{origin_gcj_lat}",
            "destination": f"{destination_gcj_lng},{destination_gcj_lat}",
            "extensions": "base",
        },
    )
    route = result.get("route") or {}
    path = next(iter(route.get("paths", [])), None)
    if not path:
        raise RuntimeError("Amap route returned no route")
    points = []
    for step in path.get("steps", []):
        for item in str(step.get("polyline", "")).split(";"):
            if not item or "," not in item:
                continue
            lng_text, lat_text = item.split(",", 1)
            points.append([float(lat_text), float(lng_text)])
    geometry = dedupe_geometry(points)
    if len(geometry) < 2:
        raise RuntimeError("Amap route returned no geometry")
    distance_meters = int(float(path.get("distance") or 0)) or None
    duration_seconds = int(float(path.get("duration") or 0)) or None
    return {
        "provider": "amap",
        "geometry": geometry,
        "coord_system": "gcj02",
        "geometry_format": "latlng_json",
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "distance_text": format_distance(distance_meters),
        "duration_text": format_duration(duration_seconds),
        "status": "fresh",
        "error_message": "",
    }


def amap_transit(lat1, lng1, lat2, lng2, city, cityd):
    a, b = wgs84_to_gcj02(lat1, lng1)
    c, d = wgs84_to_gcj02(lat2, lng2)
    if not city:
        city = amap_text(
            amap_request("geocode/regeo", dict(location=f"{b},{a}"))["regeocode"]["addressComponent"][
                "citycode"
            ]
        )
    data = amap_request(
        "direction/transit/integrated",
        dict(origin=f"{b:.6f},{a:.6f}", destination=f"{d:.6f},{c:.6f}", city=city, cityd=cityd or city),
    )
    route = data["route"]["transits"][0]
    points = []
    for part in route["segments"]:
        walking = (part.get("walking") or {}).get("steps") or []
        buses = (part.get("bus") or {}).get("buslines") or []
        for step in [*walking, *buses[:1]]:
            for pair in (step.get("polyline") or "").split(";"):
                if "," in pair:
                    lng, lat = map(float, pair.split(","))
                    points.append([lat, lng])
    if len(points) < 2:
        raise ValueError("公交路线不可用")
    return dict(
        geometry=dedupe_geometry(points),
        coord_system="gcj02",
        duration_seconds=int(route["duration"]),
        distance_meters=int(route["distance"]),
    )


def tencent_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode):
    if travel_mode not in ("walk", "drive", "transit"):
        raise RuntimeError(f"Tencent route mode not supported: {travel_mode}")
    origin_gcj_lat, origin_gcj_lng = wgs84_to_gcj02(origin_lat, origin_lng)
    destination_gcj_lat, destination_gcj_lng = wgs84_to_gcj02(destination_lat, destination_lng)
    if travel_mode == "transit":
        result = tencent_request(
            "direction/v1/transit/",
            {
                "from": f"{origin_gcj_lat},{origin_gcj_lng}",
                "to": f"{destination_gcj_lat},{destination_gcj_lng}",
            },
        )
        route = result["result"]["routes"][0]
        points = []
        for step in route["steps"]:
            leg = step["lines"][0] if step.get("lines") else step
            points.extend(decode_tencent_polyline(leg.get("polyline")))
        if len(points) < 2:
            raise ValueError("公交路线不可用")
        return dict(
            geometry=dedupe_geometry(points),
            coord_system="gcj02",
            duration_seconds=int(float(route["duration"]) * 60),
            distance_meters=int(route["distance"]),
        )
    result = tencent_request(
        f"direction/v1/{'walking' if travel_mode == 'walk' else 'driving'}/",
        {
            "from": f"{origin_gcj_lat},{origin_gcj_lng}",
            "to": f"{destination_gcj_lat},{destination_gcj_lng}",
        },
    )
    routes = (result.get("result") or {}).get("routes") or []
    route = routes[0] if routes else None
    if not route:
        raise RuntimeError("Tencent route returned no route")
    geometry = decode_tencent_polyline(route.get("polyline") or [])
    if len(geometry) < 2:
        raise RuntimeError("Tencent route returned no geometry")
    distance_meters = int(route.get("distance") or 0) or None
    duration_minutes = route.get("duration")
    duration_seconds = int(float(duration_minutes) * 60) if duration_minutes is not None else None
    return {
        "provider": "tencent",
        "geometry": geometry,
        "coord_system": "gcj02",
        "geometry_format": "latlng_json",
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "distance_text": format_distance(distance_meters),
        "duration_text": format_duration(duration_seconds),
        "status": "fresh",
        "error_message": "",
    }


def amap_text(value):
    return value if isinstance(value, str) else ""


def google_text_search(query, lat=None, lng=None, region_code=""):
    if not GOOGLE_MAPS_API_KEY:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")
    payload = {
        "textQuery": query,
        "languageCode": "zh-CN",
        "maxResultCount": 8,
    }
    if region_code:
        payload["regionCode"] = region_code.upper()
    if lat is not None and lng is not None:
        payload["locationBias"] = {
            "circle": {
                "center": {"latitude": lat, "longitude": lng},
                "radius": 50000.0,
            }
        }
    result = json_post_request(
        "https://places.googleapis.com/v1/places:searchText",
        payload,
        {
            "X-Goog-Api-Key": GOOGLE_MAPS_API_KEY,
            "X-Goog-FieldMask": ",".join(
                [
                    "places.id",
                    "places.displayName",
                    "places.formattedAddress",
                    "places.location",
                    "places.addressComponents",
                ]
            ),
        },
    )
    payload = []
    for item in result.get("places", []):
        location = item.get("location") or {}
        lat_value = location.get("latitude")
        lng_value = location.get("longitude")
        if lat_value is None or lng_value is None:
            continue
        components = item.get("addressComponents") or []
        city = next(
            (
                component.get("longText", "")
                for component in components
                if any(
                    kind in component.get("types", [])
                    for kind in ("locality", "administrative_area_level_1", "country")
                )
            ),
            "",
        )
        payload.append(
            {
                "name": (item.get("displayName") or {}).get("text") or query,
                "display_name": item.get("formattedAddress") or "",
                "lat": float(lat_value),
                "lng": float(lng_value),
                "city": city,
                "provider": "google",
                "provider_place_id": item.get("id", ""),
                "coord_system": "wgs84",
            }
        )
    return payload


def google_reverse(lat, lng):
    if not GOOGLE_MAPS_API_KEY:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")
    result = json_request(
        "https://maps.googleapis.com/maps/api/geocode/json",
        {"latlng": f"{lat},{lng}", "language": "zh-CN", "key": GOOGLE_MAPS_API_KEY},
    )
    if result.get("status") not in ("OK", "ZERO_RESULTS"):
        raise RuntimeError(
            result.get("error_message") or result.get("status") or "Google geocode failed"
        )
    item = next(iter(result.get("results", [])), {})
    components = item.get("address_components") or []
    city = next(
        (
            component.get("long_name", "")
            for component in components
            if any(
                kind in component.get("types", [])
                for kind in ("locality", "administrative_area_level_1", "country")
            )
        ),
        "",
    )
    return {
        "display_name": item.get("formatted_address", ""),
        "city": city,
        "provider": "google",
        "provider_place_id": item.get("place_id", ""),
        "coord_system": "wgs84",
    }


def haversine_meters(origin_lat, origin_lng, destination_lat, destination_lng):
    radius_meters = 6371000
    lat1 = math.radians(origin_lat)
    lat2 = math.radians(destination_lat)
    delta_lat = math.radians(destination_lat - origin_lat)
    delta_lng = math.radians(destination_lng - origin_lng)
    a = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lng / 2) ** 2
    return int(2 * radius_meters * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def format_distance(meters):
    if meters is None:
        return ""
    if meters >= 1000:
        return f"{meters / 1000:.1f} km"
    return f"{int(meters)} m"


def format_duration(seconds):
    if seconds is None:
        return ""
    minutes = max(1, round(seconds / 60))
    if minutes >= 60:
        hours = minutes // 60
        remainder = minutes % 60
        return f"{hours}小时{remainder}分" if remainder else f"{hours}小时"
    return f"{minutes}分钟"


def parse_google_duration(value):
    text = str(value or "")
    if text.endswith("s"):
        try:
            return int(float(text[:-1]))
        except ValueError:
            return None
    return None


def decode_google_polyline(value):
    coordinates = []
    index = 0
    lat = 0
    lng = 0
    while index < len(value):
        result = 0
        shift = 0
        while True:
            byte = ord(value[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        lat += ~(result >> 1) if result & 1 else result >> 1

        result = 0
        shift = 0
        while True:
            byte = ord(value[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        lng += ~(result >> 1) if result & 1 else result >> 1
        coordinates.append([lat / 1e5, lng / 1e5])
    return coordinates


def great_circle_geometry(origin_lat, origin_lng, destination_lat, destination_lng):
    start_phi = math.radians(origin_lat)
    start_lambda = math.radians(origin_lng)
    end_phi = math.radians(destination_lat)
    end_lambda = math.radians(destination_lng)
    start = [
        math.cos(start_phi) * math.cos(start_lambda),
        math.cos(start_phi) * math.sin(start_lambda),
        math.sin(start_phi),
    ]
    end = [
        math.cos(end_phi) * math.cos(end_lambda),
        math.cos(end_phi) * math.sin(end_lambda),
        math.sin(end_phi),
    ]
    omega = math.acos(max(-1, min(1, sum(start[index] * end[index] for index in range(3)))))
    if not math.isfinite(omega) or omega < 1e-6:
        return [[origin_lat, origin_lng], [destination_lat, destination_lng]]
    previous_lng = origin_lng
    path = []
    for index in range(33):
        t = index / 32
        a = math.sin((1 - t) * omega) / math.sin(omega)
        b = math.sin(t * omega) / math.sin(omega)
        x = a * start[0] + b * end[0]
        y = a * start[1] + b * end[1]
        z = a * start[2] + b * end[2]
        lat = math.degrees(math.atan2(z, math.sqrt(x * x + y * y)))
        lng = math.degrees(math.atan2(y, x))
        while lng - previous_lng > 180:
            lng -= 360
        while lng - previous_lng < -180:
            lng += 360
        previous_lng = lng
        path.append([lat, lng])
    return path


def google_route(origin_lat, origin_lng, destination_lat, destination_lng, travel_mode):
    if not GOOGLE_MAPS_API_KEY:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not configured")
    google_mode = {
        "walk": "WALK",
        "drive": "DRIVE",
        "transit": "TRANSIT",
    }.get(travel_mode)
    if not google_mode:
        raise RuntimeError(f"Google route mode not supported: {travel_mode}")
    result = json_post_request(
        "https://routes.googleapis.com/directions/v2:computeRoutes",
        {
            "origin": {"location": {"latLng": {"latitude": origin_lat, "longitude": origin_lng}}},
            "destination": {
                "location": {"latLng": {"latitude": destination_lat, "longitude": destination_lng}}
            },
            "travelMode": google_mode,
            "languageCode": "zh-CN",
            "units": "METRIC",
        },
        {
            "X-Goog-Api-Key": GOOGLE_MAPS_API_KEY,
            "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline",
        },
    )
    route = next(iter(result.get("routes", [])), None)
    if not route:
        raise RuntimeError("Google route returned no route")
    encoded = (route.get("polyline") or {}).get("encodedPolyline", "")
    geometry = decode_google_polyline(encoded) if encoded else []
    if len(geometry) < 2:
        raise RuntimeError("Google route returned no geometry")
    distance_meters = int(route.get("distanceMeters") or 0) or None
    duration_seconds = parse_google_duration(route.get("duration"))
    return {
        "provider": "google",
        "geometry": geometry,
        "coord_system": "wgs84",
        "geometry_format": "latlng_json",
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "distance_text": format_distance(distance_meters),
        "duration_text": format_duration(duration_seconds),
        "status": "fresh",
        "error_message": "",
    }


def fallback_route(
    origin_lat,
    origin_lng,
    destination_lat,
    destination_lng,
    travel_mode,
    error_message="",
    duration_text="",
):
    distance_meters = haversine_meters(origin_lat, origin_lng, destination_lat, destination_lng)
    if travel_mode == "flight":
        geometry = great_circle_geometry(origin_lat, origin_lng, destination_lat, destination_lng)
        geometry_format = "great_circle"
        status = "fresh"
    else:
        geometry = [[origin_lat, origin_lng], [destination_lat, destination_lng]]
        geometry_format = "latlng_json"
        status = "failed" if error_message else "fallback"
    return {
        "provider": "manual",
        "geometry": geometry,
        "coord_system": "wgs84",
        "geometry_format": geometry_format,
        "distance_meters": distance_meters,
        "duration_seconds": None,
        "distance_text": format_distance(distance_meters),
        "duration_text": duration_text,
        "status": status,
        "error_message": str(error_message)[:500],
    }
