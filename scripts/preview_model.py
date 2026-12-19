"""Local-only OpenAI-compatible fixture for the DSH profile and the demo site.
No model credentials required. External queries are limited to the named public examples.
"""

import json
import os
import re
from datetime import date, datetime, timedelta

from flask import Flask, Response, request

app = Flask(__name__)


@app.post("/v1/chat/completions")
def complete():
    body = request.get_json()
    tool_names = [t["function"]["name"] for t in body.get("tools", [])]
    print("Model tools:", ",".join(tool_names), flush=True)
    last = body["messages"][-1]

    def text_blocks(msg):
        content = msg.get("content", "")
        if isinstance(content, list):
            return " ".join(b.get("text", "") for b in content)
        return str(content)

    prompt = next(
        (
            text_blocks(m)
            for m in reversed(body["messages"])
            if m["role"] == "user" and "本次问题：" in text_blocks(m)
        ),
        "",
    )
    call = None
    if last["role"] == "user" and "get_trip_context" in str(tool_names):
        name = next(n for n in tool_names if "get_trip_context" in n)
        call = dict(
            index=0, id="call_context", type="function", function=dict(name=name, arguments="{}")
        )
    text = "我可以帮你查看安排和预算，也能把要带的物品加入清单。先打开一趟旅行试试吧。"
    changes = []
    if last["role"] == "tool":
        try:
            ctx = json.loads(last["content"])
            q = prompt.split("本次问题：")[-1].split("\n")[0].strip()

            def invoke(tool, arguments):
                name = next(n for n in tool_names if tool in n)
                return dict(
                    index=0,
                    id="call_" + tool,
                    type="function",
                    function=dict(name=name, arguments=json.dumps(arguments, ensure_ascii=False)),
                )

            if isinstance(ctx, list) and ctx and "entity" in ctx[0]:
                changes = ctx
                text = "方案已整理好。请核对日期和内容，确认后才会写入。"
            elif isinstance(ctx, list) and ctx and "url" in ctx[0]:
                text = "百科检索结果，出发前请另行确认开放时间。\n" + "\n\n".join(
                    x["title"] + " · " + x["description"][:100] + "…" for x in ctx[:3]
                )
            elif "daily" in ctx:
                d = ctx["daily"]
                text = "大连近期天气 · Open-Meteo（当地日期）\n" + "\n".join(
                    f"{v}　{d['temperature_2m_min'][i]}–{d['temperature_2m_max'][i]} °C　降水概率 {d['precipitation_probability_max'][i]}%"
                    for i, v in enumerate(d["time"])
                    if i < 3
                )
            elif ctx == []:
                text = "本次检索没有结果。请换个关键词试试。"
            elif q == "搜索冰岛黄金圈":
                call = invoke("search_web", dict(query="冰岛黄金圈"))
            elif q == "查大连近期天气":
                call = invoke("weather", dict(lat=38.9, lng=121.6))
            elif ctx.get("scope") == "new_trip" and q == "新建下周末的杭州两日游":
                now = date.today()
                sat = now + timedelta(days=12 - now.weekday())
                sun = sat + timedelta(days=1)
                route = [
                    dict(
                        entity="trip",
                        op="create",
                        fields=dict(
                            title="杭州 · 湖畔周末",
                            start_date=str(sat),
                            end_date=str(sun),
                            travelers=2,
                            trip_region="domestic",
                            timezone="Asia/Shanghai",
                        ),
                    )
                ]
                for day, title, lat, lng in [
                    (sat, "西湖苏堤散步", 30.241, 120.133),
                    (sun, "龙井村访茶", 30.216, 120.105),
                ]:
                    route.append(
                        dict(
                            entity="itinerary_item",
                            op="create",
                            fields=dict(
                                type="activity",
                                date=str(day),
                                time="09:00",
                                end_time="11:00",
                                title=title,
                                stops=[dict(name=title, city="杭州", lat=lat, lng=lng)],
                            ),
                        )
                    )
                call = invoke("propose_trip", dict(changes=route))
            elif ctx.get("title"):
                text = f"《{ctx['title']}》共有 {len(ctx['items'])} 项安排，合计 ¥{ctx['total']}。"
                if "天气" in q or "搜索" in q:
                    text += "本地演示未调用实时天气或网页，请在接入模型后查询。"
                elif ctx["role"] != "viewer" and q == "把第一项活动推迟半小时":
                    first = next(
                        (
                            i
                            for i in ctx["items"]
                            if i["type"] == "activity" and i["status"] == "planned" and i["date"]
                        ),
                        None,
                    )
                    if first and first["date"] == first["end_date"] and first["end_time"] < "23:30":

                        def shifted(clock):
                            return (datetime.strptime(clock, "%H:%M") + timedelta(minutes=30)).strftime(
                                "%H:%M"
                            )

                        changes = [
                            dict(
                                entity="itinerary_item",
                                op="update",
                                id=first["id"],
                                fields={
                                    "time": shifted(first["time"]),
                                    "end_time": shifted(first["end_time"]),
                                },
                            )
                        ]
                    else:
                        text = "本演示需要一项已排期且顺延后不过午夜的活动。"
                elif ctx["role"] != "viewer" and "清单" in q:
                    label = re.sub(
                        r"^(请|帮我|把|将|在|加入|添加|到|清单|中|里|新增|一项|一个|：| )+|((加|放)入|添加到|放到)?(出行|旅行)?清单[。！! ]*$",
                        "",
                        q,
                    ).strip("「」“” ，。")
                    changes = [
                        dict(
                            entity="checklist_item",
                            op="create",
                            fields=dict(title=label or "护照", category="documents"),
                        )
                    ]
                    text = "已准备一项清单变更，确认后才会写入。"
                elif ctx["role"] != "viewer" and ("记一笔" in q or "消费" in q) and re.search(r"\d+", q):
                    amount = re.search(r"\d+(?:\.\d+)?", q).group()
                    changes = [
                        dict(
                            entity="expense",
                            op="create",
                            fields=dict(
                                title="旅途消费",
                                amount=amount,
                                spent_date=ctx["start_date"],
                                currency="CNY",
                            ),
                        )
                    ]
                    text = "请核对这笔其他消费。"
                elif ctx["role"] != "viewer" and "散步" in q:
                    changes = [
                        dict(
                            entity="itinerary_item",
                            op="create",
                            fields=dict(
                                title="傍晚散步",
                                type="activity",
                                date=ctx["start_date"],
                                time="18:00",
                                end_time="19:00",
                            ),
                        )
                    ]
                    text = "第一天傍晚留出一小时散步，可以在出发前再确定路线。"
                else:
                    text += (
                        "第一天安排了 "
                        + (
                            "、".join(x["title"] for x in ctx["items"] if x["date"] == ctx["start_date"])
                            or "自由活动"
                        )
                        + "。建议在交通和入住之间留出休息时间。"
                    )
                if changes:
                    c = changes[0]
                    call = invoke(
                        "propose_" + c["entity"], {k: v for k, v in c.items() if k != "entity"}
                    )
        except (ValueError, KeyError, TypeError, AttributeError, StopIteration):
            text = "本地演示未能完成查询，请稍后再试。"
            changes = []
    content = json.dumps({"answer": text, "changes": changes}, ensure_ascii=False)

    def stream():
        for delta, finish in [
            ({"role": "assistant"}, None),
            ({"tool_calls": [call]} if call else {"content": content}, None),
            ({}, "tool_calls" if call else "stop"),
        ]:
            yield (
                "data: "
                + json.dumps(
                    dict(
                        id="chatcmpl-local",
                        object="chat.completion.chunk",
                        model="travel-test",
                        choices=[dict(index=0, delta=delta, finish_reason=finish)],
                    )
                )
                + "\n\n"
            )
        yield "data: [DONE]\n\n"

    return Response(stream(), mimetype="text/event-stream")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PREVIEW_MODEL_PORT", "18929")))
