# HTTP 接口速查

实际路由以 `backend/*.py` 的蓝图为准。类型见 [trips.ts](../frontend/src/api/trips.ts)、[auth.ts](../frontend/src/api/auth.ts)。下面用 `T` 代表 `/api/trips/{slug}`，`slug` 需要按路径段编码，包括中文。

## 认证、配置和错误

- `GET /api/health` 检查 API 和数据库。`GET /api/auth/session` 返回 `{user}`，过期或未登录为 null。除登录和受保护工具回调等例外，其余业务接口需要登录。
- `POST /api/auth/login` 接受 `username`、`password`。H5 使用同源 HttpOnly Cookie，写操作校验 Origin，缺少 Origin 时要求头 `X-Voyage-Client: web`。小程序与 App 登录体增加 `client: "native"`，保存返回的 token，后续带 `Authorization: Bearer <token>`。`POST /api/auth/logout` 撤销当前设备。
- `GET /api/auth/me` 读取个人资料。`PUT /api/auth/me` 更新 `nickname`，改密同时传 `current_password` 和 `password`。`GET /api/users?q=` 搜索已有账号，管理员通过 `GET/POST /api/admin/users`、`PUT /api/admin/users/{id}` 管理账号。
- `GET /api/map-providers` 返回 `defaults`、`providers`、`public_keys`。`GET /api/geocode/search?provider=…&q=…&city=…` 与 `GET /api/geocode/reverse?provider=…&lat=…&lng=…` 使用 WGS84。`GET /api/exchange-rate?currency=USD&date=2030-06-04` 返回 CNY 参考汇率字符串。
- 业务失败通常返回 `{error}`。400 字段或确认无效，401 重登，403 身份有效但无此写权限，404 记录不存在或无查看权限，409 冲突，413 文件过大，429 限流，503 外部能力暂不可用。不要把内部异常或带 key 的 URL 展示在界面。

## 行程和同步

| 方法和路径 | 行为 |
| --- | --- |
| `GET /api/trips` | 当前用户可见的行程数组，含成员、角色、计数、首个点 `anchor=[lng,lat]`、金额与版本 |
| `POST /api/trips` | 私有新行程，至少传 title、start_date、end_date。推荐指定 trip_region、timezone、origin、travelers |
| `GET T/bundle` 或 `GET T` | 摘要加 itinerary_items、checklist、expenses、attachments，支持 If-None-Match 命中返回 304，`?since=版本` 命中返回 `{revision,notModified:true}` |
| `POST T/copy` | 可传 title、start_date、travelers，返回新行程。只读成员同样可以复制 |
| `PUT T` 或 `PATCH T` | 更新设置。日期调整会校验所有事件，地图变更清除旧路线 |
| `DELETE T` | 所有者软删除 |
| `PUT T/itinerary` | 1–500 条同事务变更。成功返回 `{ids,revision}`，ids 对应命令顺序 |
| `GET T/leg?from=安排ID&to=安排ID&mode=car` | 查询出发安排最后一站至目标安排第一站的接驳。仅行程成员可读，查看者可用。缺省驾车 |
| `POST T/routes` | 手动刷新交通，返回 updated、approximate、retained、missing 段数 |

**活动归属**复用 schema v6 起的 `itinerary_items.parent_item_id`。整包每项返回直接上级的 ID 或 null。更新时省略保留，传 null 解除。可在创建命令顶层附带本批唯一的 `client_id`（前缀 `local-`，总长 7–96 字符）。同批的其他命令可在 `fields.parent_item_id` 引用该临时编号，也可直接写已有活动 ID。服务器先分配真实 ID，允许先提交子项，响应 `ids` 保持命令顺序。重试沿用原请求体和 `op_id`。

```json
{
  "expected_revision": 123,
  "changes": [
    {"op":"create","client_id":"local-park","fields":{"title":"海洋公园","type":"activity","date":"2027-02-04","time":"10:00","end_time":"15:00"}},
    {"op":"create","fields":{"title":"园内午餐","type":"activity","date":"2027-02-04","time":"11:30","end_time":"12:30","details":{"activity_subtype":"meal"},"parent_item_id":"local-park"}}
  ]
}
```

替换为实际版本和行程日期。同一事务结束前，`events.validate_groups` 按 UTC 时间点检查同一行程内未删除的非餐饮活动、完整包含和时长严格递减。后者排除自引用和环。待排、住宿、越界或等长归属返回 400 并回滚。删除上级时同批解除、改挂或删除其直接子项。客户端默认保留它们并解除归属。复制整趟时重映射 ID。助手可读取归属，提案暂不开放改挂，应用和撤销也会校验最终关系。

**交通票务**使用 `type=transport`。按旅程顺序提交完整的 `stops`，第一项和末项的角色由服务端决定。直飞只传两个机场。仅 `details.mode=flight` 的中间项允许 `role=transfer`，每个转机机场必须填写 `name`。例如 `[{"name":"机场甲"},{"name":"机场乙","role":"transfer"},{"name":"机场丙"}]`。删除转机时重新提交剩余站点。不传 `stops` 时保留原站点。

- 旧的普通中间站保留在原数组中，航班不将它们识别为转机。航段的 `from_stop`、`to_stop` 为原数组下标，可以不连续。没有坐标的转机机场仍可保存，涉及它的两段路线均留空。历史铁路中间站只用于路线形状。
- `details` 可传 `travel_class`、`carriage`、`check_in_gate`、`baggage`，每项为不超过 80 字的文本，空串清除。与座位、预订号一样，这些字段不随行程复制，也不传入助手上下文。起降或发到时刻完整时，顶层只读 `elapsed_minutes` 按实际时间差计算，跨时区无需前端换算。
- 车票字段沿用 schema v9 的存储方式。服务端在 `itinerary_items.metadata.ticket` 存储补充字段，在 `metadata.flight_transfers` 保存转机下标。每次替换站点都会同步更新转机信息，客户端只操作 `stops[].role`。

**相邻安排交通**随出发安排保存。通过 `PUT T/itinerary` 的 `changes[].fields.onward_mode` 写入 `car`、`walk` 或 `transit`。未传沿用旧值，历史数据默认 `car`。修改时间导致顺序改变时，出发偏好随原安排保留，重新计算到新下一站的路线。交通事件内部各站之间的 `details.mode` 单独维护。

`GET T/leg` 使用库内坐标与本行程服务商，不接受客户端提供的地图密钥或任意坐标。成功返回 `{available:true,provider,geometry,duration_s,distance_m}`。geometry 为 WGS84 的 `[纬度,经度]` 序列。相同服务商、方式、坐标、城市的成功结果在服务端缓存 30 分钟。查询不改变行程版本。未配置、无路线或上游暂不可用返回 `{available:false}`。同一安排、方式无效、坐标缺失返回 400，安排不属于本行程或不可见返回 404。

**写入版本**适用于修改现有行程及子资源的操作。JSON、multipart 带 `expected_revision`，或用 `X-Trip-Revision` 请求头。复制、对话与拒绝提案不修改源行程，无需该字段。409 返回最新版本时先取整包再对比，避免把最新版本号直接填入旧命令。除明确返回版本的操作，写成功后刷新整包。

例子中以 2030 年 6 月开头的行程为例。操作编号由客户端生成，以下示意版本须替换为实际值。

```json
{
  "expected_revision": 128,
  "op_id": "device-local-example-1",
  "changes": [
    {
      "op": "create",
      "fields": {
        "title": "湖边散步",
        "type": "activity",
        "date": "2030-06-04",
        "time": "09:00",
        "end_time": "10:00",
        "timezone": "Asia/Shanghai",
        "stops": [{ "name": "西湖", "city": "杭州" }],
        "details": { "activity_subtype": "sightseeing" },
        "expense": { "amount": "20.00", "currency": "CNY" }
      }
    }
  ]
}
```

`update` 和 `delete` 的命令与 `op` 同级传已有事件 `id`，删除省略 fields。更新可仅传改动字段，传入 stops 时需提供完整有序列表。项目金额留空可清除，不传 expense 保留。交通 type 为 transport，至少两个 stops，details.mode 可选 walk、car、flight 等。住宿 type 为 lodging，需保证退房时间晚于入住。结束日期用 end_date、结束时区用 end_timezone，待排用 status=unscheduled。

## 子资源

| 路径 | 操作 |
| --- | --- |
| `T/members` | GET、POST，传已有 user_id、name、role。`/{member_id}` 用 PUT、DELETE。`/{member_id}/transfer-owner` 用 POST |
| `T/checklist` | GET 整份清单。`/items` POST title、category、member_ids、notes、due_date。`/items/{id}` PUT、DELETE，`/items/{id}/members/{member_id}` PUT confirmed 布尔值 |
| `T/expenses` | GET 账本和汇总，POST 其他消费，`/{id}` PUT、DELETE。项目金额走 itinerary。传 title、amount、currency、spent_date，可传 category_id、exchange_rate、notes |
| `T/expense-categories` | GET、POST，`/{id}` PUT、DELETE |
| `T/attachments` | GET 默认资料附件，`?purpose=photo` 查展示图，`?purpose=reference` 查参考图，可叠加 owner_type 和 owner_id。POST multipart 传 file、owner_type、owner_id、purpose、expected_revision。只有 itinerary_item 的图片可用 photo，省略 purpose 时这类图片默认 photo，其余默认 attachment |
| `T/attachments/{id}` | PUT 传 purpose 和 expected_revision，行程或安排下的图片可改为 reference 或 attachment。改为 photo 必须关联当前行程的有效安排。费用收据只能用作附件。DELETE 删除文件，同样需要版本 |
| `/uploads/{path}` | 按行程权限读取。加 `?download=1` 下载。有原件的新图片优先返回原件 |
| `T/assistant`、`/api/assistant` | 会话、生成、提案确认和撤销见 [DSH 接口](ASSISTANT.md) |

从 v9 开始，`bundle.itinerary_items[].photos` 为该安排的有序展示图数组，无图片返回空数组。旧节点封面优先。顶层 `attachments` 只含资料附件。v10 的 `reference_images` 收纳参考图片和已移除安排的展示图。恢复安排后，原展示图自动归位。三处复用文件元数据，包括 id、url、caption、purpose、is_receipt 等。上传展示图需先保存安排获取 ID。从附件页上传的票据截图应显式传 `purpose=attachment`。切换用途保留原文件和 ID，写成功后重新取整包。

实际可执行请求样例在 [工作流测试](../tests/test_workflows.py) 和 [本地预览冒烟](../scripts/preview.py) 中。
