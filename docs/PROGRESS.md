# 项目进度（2026-12-19）

## 当前状态

- 仓库：`CrazyChild18/myPage`，分支 `main`。
- 已推送基线：`90a3aed`（A1–A5 后端：费用、成员权限、附件、复制/整包同步、账号密码登录）。
- 本次提交：腾讯地图后端适配 + uni-app 前端脚手架 + 设计文档/API key 文档。
- 生产容器：仍在运行旧版 React Web + Flask，已应用数据库 `schema-v3`；**A1–A5、腾讯地图和 uni-app 前端尚未部署**。
- 数据库备份：`/home/liyunkai/apps/voyageplanner/backups/voyageplanner-pre-a1-20261219-2231.dump`（A1 前备份）。

## 后端模块

| 模块 | 状态 | 说明 |
|---|---|---|
| A1 费用 | 已实现、测试通过 | 自定义分类、其他消费桶、项目费用同步；`/api/trips/{slug}/expenses`、分类、汇总接口 |
| A2 成员/角色/权限 | 已实现、测试通过 | 已有账号加入行程；viewer/editor/owner；写操作全局权限校验 |
| A3 附件 | 已实现、测试通过 | 行程/节点/住宿/费用四类附件；图片 webp 变体；PDF/文件元数据；完整行程 PDF 走前端打印 |
| A4 复制行程 + 整包同步 | 已实现、测试通过 | `POST /api/trips/{slug}/copy`、`GET /api/trips/{slug}/bundle`（ETag/304/since） |
| A5 账号密码登录 | 已实现、测试通过 | `/api/auth/login|me|logout`、管理员建账号/禁用、登录限流；生产未部署 |
| 腾讯地图 | 已实现、模拟测试通过 | `/api/map-providers`；`tencent` 的 search/reverse/route；`DEFAULT_DOMESTIC_MAP_PROVIDER=tencent`；未配真实 Key 时路线降级为直线 |
| A6 智能问答 | 进行中 | 已确认复用当前 TeleAI 模型 key；待做：接口契约、旅游 MCP 工具、DSH bridge、assistant 接口 |

后端测试脚本：`.test_a1.py`、`.test_a2.py`、`.test_a3.py`、`.test_a4.py`、`.test_a5.py`、`.test_tencent.py`（均被 `.gitignore` 忽略，不提交）。

## 前端（uni-app）

- 路径：`frontend/`，Vue 3 + Vite + uni-app，目标平台 H5 / 微信小程序 / App。
- 已完成：登录页、首页、我的、新建行程、行程工作区、地点搜索页、附件页；Pinia 登录态、请求封装、API 类型。
- 占位页：费用、清单、PDF 导出（目前为 `ComingSoon`）。
- 验证：`npm run build:h5` 通过；`npm run type-check` 通过。
- 开发注意：H5 与 API 同域时 `VITE_API_BASE` 留空；本地开发通过 `VITE_API_TARGET` 代理 `/api` 与 `/uploads`。
- 生产 H5 需要 Nginx 把 `/api`、`/uploads` 转发到后端，并做 SPA 回退。

## 设计文档

- `docs/功能模块设计.md`：功能优先级、后端契约、数据模型、A1–A6 设计、验收标准。
- `docs/前端设计.md`：前端架构、页面、状态、地图适配、桌面 H5/小程序/App 布局。
- `docs/API_KEYS.md`：Google Maps / 高德地图 key（按用户要求提交；**仓库为 public，注意泄露风险**）。

## 待办

1. A6：与 DSH 确认 assistant 接口契约；实现旅游 MCP 工具；DSH bridge。
2. 前端补齐费用、清单、PDF 导出、成员管理页面。
3. 地图真实 Key 配置与腾讯地图测试；修正容器代理配置。
4. A1–A5 + 腾讯地图 + uni-app 前端部署到 `travel.crazychild.cn`。
5. 构建多架构镜像、清理临时容器。
