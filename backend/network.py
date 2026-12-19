"""Small, bounded HTTP helpers for the configured services."""

import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def read_json(req):
    with urlopen(req, timeout=8) as response:
        data = response.read(4_194_305)
    if len(data) > 4_194_304:
        raise ValueError("服务响应过大")
    return json.loads(data.decode("utf-8"))


def json_request(url, params, headers=None):
    req = Request(
        f"{url}?{urlencode(params)}",
        headers=headers or {"User-Agent": "VoyagePlanner/1.0 (https://github.com/CrazyChild18/myPage)"},
    )
    return read_json(req)


def json_post_request(url, payload, headers=None):
    req = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            **(headers or {}),
        },
        method="POST",
    )
    return read_json(req)
