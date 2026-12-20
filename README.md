# VoyagePlanner · 旅途收藏夹

给自己和同行人用的旅行规划工具。用一张票根找到下一趟旅行，在时间轴上安排交通、住宿和活动，从地图查看每天要去的地方。费用、清单、附件和行程单跟着同一趟旅行走。

![本地示例行程首页](docs/screens/home.png)

## 本地体验

使用普通用户运行，推荐 macOS 或 Linux、Python 3.12 或 uv、npm 和 Node 24.22.3 以上的 24.x 或 Node 26.13.1 起。首次需要下载依赖。预览使用独立的本地 PostgreSQL、上传目录和 DSH 配置，可以不装 Docker。

```sh
./scripts/preview.sh
```

1. 打开 [本机预览](http://127.0.0.1:18926/)。用户名为 `voyager`，密码由本机随机生成，保存在 `.runtime/preview/password`。在私密环境查看该文件即可登录。修改密码后以新密码为准。
2. 点「旅行星球」，拖动地球或选择大连，打开行程后点地图标记看详情。试着改一项安排，选择保存或取消。没有地图凭据时仍可看带编号的本地点位示意图。手机点「第几天」选择日期，横滑时间轴，点事件展开详情。地图双指缩放，定位键恢复点位视野。新建预览库可在大连第 2 天查看海洋公园与园内午餐、极地馆的嵌套安排。第 3 天试直飞和添加转机机场，第 4 天看高铁票与抵达后的市内接驳。已有预览库不会自动补入新示例，请保留原数据。
3. 回到首页，打开「旅行助手」（手机顶栏星光图标，电脑右下角），试「新建下周末的杭州两日游」。检查日期和活动，点应用，再尝试撤销。进入行程可试「把第一项活动推迟半小时」「把护照加入清单」。本地使用真实 DSH 和 MCP 配合模拟模型，只覆盖示例意图。天气和百科示例会访问外部服务。
4. Ctrl+C 停止预览。重启沿用 `.runtime/preview` 数据。`--port 18927` 可改端口，`--no-assistant` 可跳过 DSH，`--maps` 只读取 `.runtime/maps.env` 允许的变量。预览不会使用线上数据库或根目录的应用凭据。

**请先轮换曾公开的地图凭据。** 当前配置说明已去除真实值。Git 历史仍保留早期版本。见[地图配置与排查](docs/API_KEYS.md)。

## 验证与开发

```sh
./scripts/preview.sh --check
```

该命令执行 Ruff、Vue 类型检查、微信小程序与 App 资源包构建、H5 构建、Python 测试、前端单测、临时库初始化和 HTTP 联调。使用新的私有 Unix socket 和一次性数据目录，结束后清理。全量检查需要 DSH 支持的 Node 版本。单独加 `--no-assistant` 会跳过桥接冒烟环节。

| 工作 | 入口 |
| --- | --- |
| 前端热更新 | 先启动预览，另开终端运行 `npm run dev`，Vite 在 5173 代理到本机 18926。改端口时设置 `VITE_API_TARGET` |
| H5 发布资源 | `npm run build` 生成 `frontend/dist/build/h5`，Flask 同源提供页面和接口 |
| 微信开发者工具 | 配置 `frontend/src/manifest.json` 的小程序 AppID 及 `VITE_API_BASE`，运行 `npm run build:mp-weixin`，导入 `frontend/dist/build/mp-weixin` |
| 手机 App | `npm run build:app` 后在 HBuilderX 导入 `frontend/dist/build/app`，还需真实应用配置和签名 |
| Python 服务 | `backend/app.py` 注册蓝图。导入会初始化并迁移数据库，使用独立开发库。测试请用上面的检查命令 |
| 旅行助手 | `bridge/` 独立运行专用 DSH profile，模型凭据只放在桥接进程。缺少配置时仍可手动编辑 |

主前端位于 `frontend/`，采用 Vue 3、TypeScript、Pinia 和 uni-app。根目录 `src/`、`public/` 和 `legacy:*` 命令保留旧版 React 代码供查阅。新后端使用事件模型，旧页面与新接口不配套。回滚需恢复对应镜像、数据库与上传目录。

## 文档导航

| 目的 | 文档 |
| --- | --- |
| 接手开发 | [交接入口](AGENTS.md) · [当前进度、验证矩阵和下一步](docs/PROGRESS.md) · [代码与数据流](CONTEXT.md) |
| 理解业务 | [功能模块和已确认的边界](docs/功能模块设计.md) · [API 与状态码](docs/API.md) |
| 调整体验 | [前端设计](docs/前端设计.md) · [视觉规范](docs/design-guideline.md) · [设计思路与素材](docs/design-story.md) · [体验验收](design-qa.md) |
| 配置服务 | [地图](docs/API_KEYS.md) · [助手和 DSH](docs/ASSISTANT.md) · [部署、迁移与回滚手册](docs/DEPLOYMENT.md) |

仅交付代码和预览。本次未切换线上服务。小程序和 App 完成构建检查，真机和正式发布见进度文档。
