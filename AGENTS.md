# 接手 VoyagePlanner

先读 [README](README.md) 与 [当前进度](docs/PROGRESS.md)。需要排查接口或改表时看 [CONTEXT](CONTEXT.md)、[API](docs/API.md) 和 [功能模块设计](docs/功能模块设计.md)。开始新任务时用 `git status -sb`、`git log -1 --oneline` 确认用户是否已有新改动。

## 在本地建立基线

- 从仓库根目录运行 `./scripts/preview.sh --check`，看见三次构建完成、测试通过和 `Preview smoke passed.`。随后 `./scripts/preview.sh` 启动可保留本地数据的六趟示例。只做基础界面调试可加 `--no-assistant`。
- 所有预览数据在被 Git 忽略的 `.runtime/`。地图配置见 [API_KEYS](docs/API_KEYS.md)。不要把用户行程、附件、密码、日志、DSH 会话或带凭据的 URL 提交到仓库。
- `backend.app` 在导入时运行迁移。只做数据库核对用 `python -m scripts.audit_migration`，需明确指定恢复副本的数据库环境。测试库和生产库要分开。`scripts/migrate_*` 为更早版本工具，v3 之后不经过这些脚本。
- 本轮范围为本地预览和 Git 交付，未执行部署。下一轮按用户当次授权决定是否执行[部署手册](docs/DEPLOYMENT.md)。现网状态、服务器型号、端口、私钥位置和域名均需现场核对。

## 从哪个文件开始

| 改动 | 前端 | 后端和验证 |
| --- | --- | --- |
| 登录、权限、共享 | `frontend/src/stores/auth.ts`、`pages/profile`、`pages-trip/settings.vue` | `backend/app.py`、`auth.py`、`access.py`、`members.py`，测 viewer、editor、owner、非成员管理员 |
| 行程、草稿、冲突 | `stores/itinerary.ts`、`stores/draft.ts`、`components/Editor.vue`、`components/DayCalendar.vue`、`components/MobileCalendar.vue`、`stores/calendar.ts` | `backend/trips.py`、`events.py`，同时跑 `frontend/tests` 与 `tests/test_workflows.py` |
| 地图及地球 | `components/MapCanvas.vue`、`Atlas.vue`、`stores/legs.ts`、`map/` | `backend/maps.py`、`providers.py`、`coordinates.py`，先测无密钥，再独立测试真实供应商 |
| 账本、清单、文件 | `components/Expenses.vue`、`Checklist.vue`、`Attachments.vue` | 同名 Python 蓝图和 `files.py`，检查版本冲突、原文件、成员移除与金额 |
| 智能问答 | `components/Assistant.vue` | `backend/assistant.py`、`proposals.py`、`bridge/`。区分规则模拟模型与真实模型 |
| 数据迁移 | 对应 DTO 在 `api/trips.ts` | 追加 `schema-vN.sql` 并登记 `backend/database.py`，更新 `tests/test_migration.py` 和迁移核对脚本 |

表中简写的前端路径从 `frontend/src/` 起算，后端蓝图从 `backend/` 起算。根目录 React 代码已冻结。

## 容易踩坑的地方

1. `revision` 是整趟行程版本。写入先锁行程、复核成员和版本，再在同一事务修改。跨端冲突返回 409，前端保留未提交修改。新增表若参与整包，要检查版本聚合、复制、撤销、附件和软删除。
2. 事件时间以当地日期、时间和 IANA 时区传输。地图点固定存 WGS84。供应商适配层负责转换。不要把 JavaScript 的 `[lng,lat]` 误作接口路线的 `[lat,lng]`。
3. 首页助手只建新旅行，行程内助手只读本行程并提议改动。写入由确认接口执行。助手外部查询要可追溯，避免扩大 profile 的工具权限和凭据范围。
4. uni-app 条件注释决定打包边界。浏览器对象只能放在 H5 分支。模板事件如需多步操作，提取成函数，避免换行破坏小程序编译。
5. 交接时更新 [PROGRESS](docs/PROGRESS.md) 的实际验证、已知风险和下一步，并按 [验收清单](design-qa.md) 核对受影响的终端。构建、浏览器模拟、真机和线上结果分别记录。
