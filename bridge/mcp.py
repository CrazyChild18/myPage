"""Stateless stdio MCP transport. No model credentials or database connection."""

import json
import os
import sys
from urllib.request import ProxyHandler, Request, build_opener


def tool(name, desc, props, required=()):
    return {
        "name": name,
        "description": desc,
        "inputSchema": {
            "type": "object",
            "properties": props,
            "additionalProperties": False,
            "required": list(required),
        },
    }


TEXT = {"type": "string"}
TOOLS = [
    tool(
        "propose_trip",
        "仅首页。创建旅行，changes 第一项为 trip，后面可附 itinerary_item，均为 create。",
        {"changes": {"type": "array", "maxItems": 12, "items": {"type": "object"}}},
        ["changes"],
    ),
    tool("get_trip_context", "当前行程、安排、费用、清单及附件名称。", {}),
    tool("search_places", "按名称查询当前地图供应商的地点。", {"query": TEXT}, ["query"]),
    tool("search_web", "联网搜索旅游资料，结果仅作引用，请附来源。", {"query": TEXT}, ["query"]),
    tool(
        "weather",
        "查询经纬度对应的未来七天天气。",
        {"lat": {"type": "number"}, "lng": {"type": "number"}},
        ["lat", "lng"],
    ),
]
for key, name in [
    ("itinerary_item", "活动、交通或住宿"),
    ("expense", "其他消费"),
    ("checklist_item", "清单"),
]:
    TOOLS.append(
        tool(
            "propose_" + key,
            "准备" + name + "变更供用户确认，返回的提案须原样放入最终 changes，未写入。",
            {
                "op": {"enum": ["create", "update", "delete"], "type": "string"},
                "id": TEXT,
                "fields": {"type": "object"},
            },
            ["op", "fields"],
        )
    )


def handle(message):
    method = message["method"]
    if method == "initialize":
        return {
            "protocolVersion": message["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "voyage", "version": "1.0"},
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "ping":
        return {}
    if method != "tools/call":
        raise ValueError("unknown method")
    params = message["params"]
    req = Request(
        os.environ["VP_TOOL_ENDPOINT"],
        json.dumps({"name": params["name"], "args": params.get("arguments", {})}).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Tool " + os.environ["VP_TOOL_TOKEN"],
        },
    )
    try:
        with build_opener(ProxyHandler({})).open(req, timeout=12) as response:
            data = response.read(256001)
            if len(data) > 256000:
                raise ValueError("tool response too large")
            text = data.decode()
        return {"content": [{"type": "text", "text": text}]}
    except Exception:
        return {
            "isError": True,
            "content": [{"type": "text", "text": "此工具暂不可用，不能声称已查询或操作。"}],
        }


if __name__ == "__main__":
    for line in sys.stdin:
        msg = {}
        try:
            msg = json.loads(line)
            if "id" not in msg:
                continue
            out = {"result": handle(msg)}
        except Exception:
            out = {"error": {"code": -32601, "message": "Invalid MCP request"}}
        print(json.dumps({"jsonrpc": "2.0", "id": msg.get("id"), **out}), flush=True)
