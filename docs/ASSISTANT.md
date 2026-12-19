# 旅行助手和 DSH 接入

## 已验证的本地链路

`./scripts/preview.sh --check` 在本机启动一次性 PostgreSQL、旅行 API、独立 HTTP bridge 和模拟的 OpenAI 兼容网关。真实 DSH 可执行文件以专用 profile 运行，通过 stdio MCP 请求旅行 API。冒烟会登录、读取上下文、提出一趟两天旅行、应用、验证两项安排、撤销、复核原有六趟旅行，再把已有活动推迟半小时，确认并撤销。

普通预览的对话会留在 `.runtime/preview`。首页提供杭州两日游、大连天气、冰岛黄金圈检索示例，行程内提供第一天安排、首项活动顺延、护照清单、傍晚散步和 55 元消费示例。模型回复由 `scripts/preview_model.py` 模拟，天气和百科示例使用真实网络。任意自然语言规划能力仍要用真实模型验证。

## 服务端连接方式

采用 [DSH headless](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md) 的独立进程和 [MCP stdio](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)。旅行服务器只需能调用桥接进程。桥接进程要能请求模型网关及旅行 API 的工具回调。不要挂载个人默认 DSH 目录。此次没有登录服务器，也没有更改服务器现有 DSH。

### 1. 在桥接主机准备运行环境

使用专用非特权账号、独立工作目录和独立密钥配置。已验证 `@deepseek-ai/dsh@0.3.0-rc.4`，使用 Node 24.22.3 以上的 24.x 或 26.13.1 起。若服务器已有其他版本，先核对 CLI、profile、工具清单和 JSON 事件格式。下面命令在代码根目录执行。

```sh
umask 077
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci --prefix bridge --registry=https://registry.npmjs.org --no-fund --no-audit
export DSH_BIN="$PWD/bridge/node_modules/.bin/dsh"
export DSH_HOME="$HOME/.voyage-dsh"
export DSH_WORKDIR="$HOME/.voyage-work"
mkdir -p "$DSH_HOME/profiles/travel-assistant" "$DSH_WORKDIR"
cp bridge/profile/package.json bridge/profile/cordis.patch.yml "$DSH_HOME/profiles/travel-assistant/"
"$DSH_BIN" --version
```

使用现有兼容 DSH 时可将 `DSH_BIN` 指向经验证的绝对可执行路径。`local_ready` 检查必要环境、执行权限、两个 profile 文件的字节一致性，以及专用目录根部没有全局 cordis.patch.yml。升级后要同步 profile。不要将工作目录指向项目、个人主目录或可读取其他应用数据的共享目录。

### 2. 按进程分配配置

| 变量 | 哪个进程使用 | 要求 |
| --- | --- | --- |
| `DSH_BRIDGE_URL` | 旅行 API | 内网根地址，例如 `http://bridge:8787`，由实际网络决定。留空时尝试本机独立进程模式 |
| `DSH_BRIDGE_TOKEN` | API 和桥 | 两端相同的高强度随机凭据，只通过秘密配置注入，不要使用模型 key |
| `DSH_TIMEOUT` | API 和桥 | 建议两端同为 110 秒。前端非 H5 请求上限 135 秒，代理和进程超时留余量 |
| `DSH_CONCURRENCY` | 桥 | 每进程默认最多 2 个执行槽，等候最多 4 秒。小规模可用单 worker 多线程 |
| `DSH_BIN`、`DSH_HOME`、`DSH_WORKDIR` | 桥 | 上一步准备的绝对路径，启动服务时也要设置，PATH 中需有对应 Node |
| `VP_TOOL_ENDPOINT` | 桥 | 完整内网回调 URL，例如 `http://voyageplanner:8080/api/assistant/tool`。只允许桥到旅行后端 |
| `TRAVEL_MODEL_URL` | 桥 | OpenAI 兼容基础地址，通常以 `/v1` 结尾。网关需支持工具调用与流式返回 |
| `TRAVEL_MODEL`、`TRAVEL_MODEL_KEY` | 桥 | 模型 ID 和网关凭据。旅行 API、浏览器、小程序无需这些变量 |
| `BRAVE_SEARCH_API_KEY` | 旅行 API | 可选，未配置时资料查询使用中文维基百科。天气使用 Open-Meteo |

独立服务示例适合同一主机、同一网络命名空间。通过受保护的服务环境配置注入上表变量后再运行。

```sh
.venv/bin/gunicorn --workers 1 --threads 4 --timeout 150 --bind 127.0.0.1:8787 bridge.run:app
```

若 API 在容器中，容器内 127.0.0.1 指向该容器。使用可达的私网接口、受限网络或反向代理连接两端，跨主机使用可信加密通道。上述容器名示例只在对应 DNS 已配置时有效。默认 Compose 仅包含应用和数据库。模型服务与桥的托管、密钥轮换及限额由部署环境管理。HTTP 桥调用和工具回调显式绕过外部代理。

### 3. 验收实际模型

- 先看登录后 `GET /api/assistant/health` 的 `ready` 与 `demo`。ready 表示桥可用且配置齐备，尚需实际请求确认网关、余额、模型和工具可用。
- 用临时旅行问「第一天哪些安排时间重叠」「查目的地天气」「搜索一个景点」。核对工具状态、实际来源、业务时区和错误反馈。工具清单只应包括旅行工具及 DSH 自带 MCP 资源枚举。
- 请助手加一项清单。点击前刷新确认未写入，应用后看清单并撤销。两项修改及删除要再次确认。另一设备先改行程后应返回 409。只读账号无写入入口。
- 停止测试桥进程后，手动编辑、保存和查看附件仍应工作。用真实网关验证超时、并发和上下文大小，再决定会话保留期限和调用预算。

## API 和工具边界

`A` 为 `/api/assistant` 或 `/api/trips/{slug}/assistant`。两种会话按用户和行程范围隔离，首页只接收新建旅行，行程内不允许改其他旅行。

| API | 行为 |
| --- | --- |
| `GET A/threads`、`GET A/threads/{thread}` | 最近 25 个会话及指定会话历史，含提案状态、执行版本及查询资料 |
| `POST A/chat` | 传 `{message,thread_id?}`。单次 1–2000 字，每用户每分钟最多 10 条。H5 使用 POST + fetch 读取 SSE，小程序与 App 加 `?format=json` 获取完整事件数组 |
| `POST A/proposals/{id}/apply` | 行程内带提案基线 expected_revision。删除或多项变更需 confirm=true。新建返回 created_slug |
| `POST A/proposals/{id}/reject` | 放弃待处理提案 |
| `POST A/proposals/{id}/undo` | 带应用后的版本。撤销首页建旅另需 confirm=true。后续行程有更新时拒绝 |
| `POST /api/assistant/tool` | 内部工具回调，凭证绑定用户、当前设备、行程、会话和本轮消息，有效期 200 秒。回调再核对账号和当前成员关系 |

[Flask 流式响应](https://flask.palletsprojects.com/en/stable/patterns/streaming/)先发 tool 进度，收到模型的完整结构化结果后发 text、可选 proposal 与 done。失败发 error。当前不逐 token 展示回答。反代关闭对话路径的缓冲，保持足够的读取超时。

`get_trip_context` 读取当前旅行，过滤路线几何、预订号和座位号。费用、清单、备注和附件文件名仍可能包含个人资料，真实接入前核对外部模型的数据处理范围。`search_places`、`weather`、`search_web` 访问指定服务。资料链接只采集工具返回的 HTTPS 地址并去重，不采信模型自填来源。检索结果并不保证营业时间等实时信息准确。

`propose_trip`、`propose_itinerary_item`、`propose_expense`、`propose_checklist_item` 返回提案。`backend/proposals.py` 约束字段、实体和操作，一次最多 12 项。确认接口重新校验版本与权限才执行，执行和审计同事务。不可让网页内容直接执行操作。桥未注册文件、Shell、数据库或通用浏览工具。

外部资料由 [MediaWiki 搜索接口](https://www.mediawiki.org/wiki/API:Search)、可选 [Brave Search](https://brave.com/search/api/) 和 [Open-Meteo](https://open-meteo.com/en/docs) 提供。启用前复核服务条款与用量。
