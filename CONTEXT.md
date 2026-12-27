# 代码地图与数据流

## 运行形态

面向小规模协作。一个 Flask 应用同时提供前端静态文件和 API，一个 PostgreSQL 实例持久化业务记录，一个受保护的文件目录存原件及预览。助手作为可选进程独立连接。没有额外的队列、缓存服务器或专用地图库。

```mermaid
flowchart LR
  UI[uni-app H5 / 小程序 / App] -->|同源 Cookie 或 Bearer| API[Flask]
  API --> PG[(PostgreSQL)]
  API --> Files[私有附件目录]
  API --> Maps[地图 / 汇率 / 天气 / 检索]
  API -->|受信任内网 HTTP| Bridge[DSH bridge]
  Bridge --> DSH[travel-assistant]
  DSH --> Model[模型网关]
  DSH -->|stdio| MCP[旅游 MCP]
  MCP -->|有时限的单轮凭证| API
```

后端采用 [Flask 蓝图](https://flask.palletsprojects.com/en/stable/blueprints/) 分模块。`app.py` 统一处理入口、鉴权、错误响应和事务。`settings.py` 读取配置，`database.py` 负责 psycopg 适配和迁移。`transactions.py` 让业务模块复用请求连接，成功才提交，错误和异常均回滚，文件按提交结果清理。

## 一次编辑怎样保存

1. `pages-trip/workspace.vue` 通过 `stores/trip.ts` 加载 `bundle`。页面可见且没有编辑时，每 25 秒携带 `since` 查询。相同版本返回轻量响应。
2. `stores/itinerary.ts` 进入编辑复制快照，保留一份草稿。地点重选时即时更新点位。拖动和输入期间不请求行车路线。`stores/cache.ts` 在设备保存草稿，H5 用 IndexedDB，小程序和 App 用 uni 存储。
3. 保存提交增删改命令、`expected_revision` 和 `op_id`。`backend/app.py` 校验设备会话、成员身份与角色。行程写入使用 `SELECT ... FOR UPDATE` 串行化。读取整包使用[可重复读](https://www.postgresql.org/docs/current/transaction-iso.html)保证一次读取内的版本一致。
4. `trips.change_event` 委托 `events.save` 更新内容、位置与详情。费用、路线等关联数据在同一事务维护。重复提交相同操作编号和相同内容返回上次的编号映射。不同请求复用编号或版本落后返回 409。
5. `stores/draft.ts` 比较原快照、设备草稿和最新服务端记录。不同项目可以在确认后合并，仍需保存。同一项目双改、删除与编辑冲突时列出名称，保留草稿等用户处理。没有背景自动覆盖。
6. `access.py` 从相关表最大 revision 合成行程版本。新增修改表要同时检查列表 SQL 与整包 SQL。硬删除最后一个关联行时需要同步更新父记录。路线本身为派生缓存，手动重算时显式更新行程版本。

## 数据词汇

| 名称 | 含义 |
| --- | --- |
| `users`、`auth_sessions` | 账号和每次登录设备。用户状态、会话记录及 `auth_version` 共同决定身份是否有效 |
| `trips`、`trip_members` | 行程和可访问成员。`travelers` 是出行人数，成员列表是共享与清单分工关系，两者可以不同 |
| `itinerary_items` | 一次活动、一段交通或一次连续入住。跨日依然只有一个主记录 |
| `event_stops` | 事件内按序号排列的地点。交通有起点、终点和可选经停，坐标可空 |
| `placements` | 第几天、结束日和显示顺序。日期来自事件时间，待排允许为空 |
| `activity_details`、`transport_details`、`lodging_details` | 类型细节。`itinerary_items.parent_item_id` 指向所属活动，时间校验见 `events.validate_groups`。`journey_id` 继续预留多段交通 |
| `event_routes` | 相邻站点的路线缓存，29 天后读时失效。估算标记 `approximate` |
| `expenses`、`expense_categories`、`expense_buckets` | 唯一费用账本、每趟旅行分类、隐藏的其他消费桶。总价只聚合有效行的 `base_amount` |
| `attachments` | 归属行程、事件或费用。数据库保存元数据和存储键，文件从鉴权后的 `/uploads/` 读取 |
| `assistant_threads`、`assistant_messages`、`assistant_audit` | 私有会话、消息及提案、执行和撤销快照。另有 DSH 自己的会话目录，部署要保护两处 |
| `itinerary_saves` | 用户与行程范围内的操作编号、请求摘要和结果，解决重试重复创建 |

## 迁移演进

- v3 为历史基线，v4 引入账号字段和费用分类、费用桶、关联项目，v5 添加小写用户名唯一索引。
- v6 引入事件、行程摆放、旅行助手和写入记录。`events.import_legacy` 与 SQL 在同一事务运行。源表 `nodes`、`stays`、`lodgings` 等保留。`edges` 与路线缓存不回填。旧行程、成员和文件仍使用原标识。一个酒店多次入住时，酒店级附件归到首个匹配入住，入住附件按原入住转移。剩余旧归属移到行程层。
- v7 添加设备会话和写入重试摘要，v8 保存真实工具返回的参考链接并补索引。所有待执行版本在 advisory lock 下顺序执行。数据库初始化迁移与启动后的账号初始化分属两个事务。
- v9 为 `attachments` 增加 `purpose` 区分安排展示图和资料附件。两者复用上传、鉴权、下载及清理流程。整包一次读取文件并按归属分组。编辑草稿不携带 `photos`，文件操作单独校验行程版本。
- v10 增加 `reference`，保留尚未对应到安排的介绍图片。迁移只扩展约束，保留原有文件用途。被移除安排的展示图在读取时归入参考图片，恢复安排后按原归属展示。
- 回滚时旧版没有新事件写入记录，不能只换 UI 或降版本号。按[部署手册](docs/DEPLOYMENT.md)恢复一致快照。

旧代码和旧设计可通过 Git 历史查看。当前 UI 在 `frontend/`。`backend/legacy.py` 只供显式启用的本地样例初始化，线上保持 `SEED_DEMO` 关闭。
