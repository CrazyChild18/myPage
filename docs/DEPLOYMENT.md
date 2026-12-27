# 部署、迁移和回滚手册

**此文档供后续获准发布时使用。本轮没有执行线上命令。** 项目方提供的起点为旧 React 页面和 v3 数据库。执行前重新核对服务器、镜像、数据库版本、挂载目录和反代。当前仓库启动新 API 时会自动迁移，不能让它先连接唯一的旧库试运行。

## 一、先在隔离环境排练

在独立主机或隔离环境使用项目方可信备份。Compose 文件包含固定容器名与共享网络名，仅改项目名不足以隔离。保持现有服务继续运行，避免复用它的卷、端口、网络或密钥。只允许恢复可信归档，参考 PostgreSQL 的 [pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html) 和 [pg_restore](https://www.postgresql.org/docs/current/app-pgrestore.html)。

### 准备

- 核对 [.env.example](../.env.example)。新目录没有环境文件时再复制样例，文件权限设为 600。`SECRET_KEY` 使用强随机值，多个 worker 保持一致。`POSTGRES_PASSWORD` 与已初始化数据目录中的账户口令必须匹配。仅更新 Compose 环境不会修改已有数据库口令。
- Compose 向 API 注入 PGHOST、PGDATABASE、PGUSER、PGPASSWORD 等独立参数。宿主机 Python 可显式指定 `DATABASE_URL`。不要让环境变量意外指向其他库。
- 核对 `POSTGRES_DATA_DIR` 与 `VOYAGEPLANNER_DATA_DIR`。示例默认是命名卷。Postgres 18 在此挂载 `/var/lib/postgresql`，应用挂载 `/data`，附件位于 `/data/uploads`。迁移版本和数据库引擎升级分开排练。
- `APP_BIND` 默认 127.0.0.1，`APP_PORT` 默认 25565，容器内 API 监听 8080。若反代在独立容器或主机上，为它配置可达的受限内网地址。`PUBLIC_ORIGIN` 填用户访问的 HTTPS 源，包括非标准端口，不包含路径。正式环境 `SESSION_COOKIE_SECURE=1`。仅在隔离的本机 HTTP 试验中可暂时用 0。
- 空库或 v3 无登录凭据时设置 `BOOTSTRAP_USERNAME` 和 `BOOTSTRAP_PASSWORD`。空库创建管理员，旧库仅在没有任何已有登录凭据且恰有一个有效管理员时给该账号初始化登录信息。账号已存在时不会重置密码。验证登录后从运行环境移除两项并重新创建应用容器。禁用演示数据。
- 密钥和网络按[地图配置](API_KEYS.md)与 [DSH 接入](ASSISTANT.md)处理。助手可保持关闭。容器访问外网时核对代理是否可达，内网服务放在 NO_PROXY。不要输出完整的 `docker compose config`，它可能包含真实值。

### 在隔离环境恢复副本

以下命令假定当前目录有隔离用 `.env`，PostgreSQL 使用新的空数据卷。`DUMP` 指向受信任的自定义格式数据库备份。上传目录需从同一时间点的快照另行恢复到隔离的应用卷。通过容器内环境变量读取数据库身份，不在命令行中拼接密码。

```sh
set -eu
umask 077
mkdir -p .runtime
docker compose config -q
docker compose build voyageplanner
docker compose up -d --wait postgres
docker compose exec -T postgres sh -c \
  'pg_restore --exit-on-error --single-transaction --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < "$DUMP"

docker compose run --rm --no-deps -T voyageplanner \
  python -m scripts.audit_migration > .runtime/before.json
docker compose run --rm --no-deps -T voyageplanner \
  python -c 'from backend.database import migrate_database; migrate_database()'
docker compose run --rm --no-deps -T -v "$PWD/.runtime/before.json:/tmp/before.json:ro" \
  voyageplanner python -m scripts.audit_migration --compare /tmp/before.json
```

`audit_migration` 以只读事务检查聚合数据，输出版本、活动行程、节点、入住、成员、附件、清单、费用条数和折合总金额。检查所有者、时区、重复挂账、遗留 BD09 坐标，迁移后再核对事件与摆放、费用和附件关联。出现问题或与前快照不符会以非零退出。**该脚本用途是切换窗口前后、尚无人编辑时对账**。开始使用新版本后，旧节点和新事件数量可能正常分离。

问题处理次序如下。

1. 重复费用会与 v4 的单项目唯一索引冲突。在副本上核对是否属于其他消费或独立项目，取得业务确认后再处理，不要丢弃记录。
2. 检查缺失或停用的所有者、无效 IANA 时区、不支持的坐标和无法找到事件的费用。记录原始备份，修正方案先在副本复验。
3. 校验总账之外，还应抽查跨夜交通、同一酒店多次入住、未排日期事项、历史图片、原始文件、中文文件名和 PDF 下载。数据库元数据一致无法证明文件可读。
4. 验证新版本启动和登录，使用两个账号从桌面与手机核对[验收清单](../design-qa.md)。在副本完成回滚演练。Docker 镜像构建和生产副本恢复仍需现场执行。

## 二、获准切换时

1. 记录旧镜像 digest、配置、路由、卷及属主、当前 Git 提交和 `schema_migrations`。保留旧镜像和独立恢复空间。确认 Git 推送不会被外部流水线自动部署。
2. 进入维护窗口，停止所有写入来源，保留数据库服务。备份 PostgreSQL、应用上传卷以及配置。仓库的 `scripts/backup_postgres.sh` 仅备份数据库，使用当前可信环境和 Compose，成功前校验归档目录。备份放在受控目录，另保留卷快照及校验和。不要把 dump 或备份清单提交进仓库。
3. 用最终备份恢复到新卷，复用上节核对和迁移步骤。旧卷保持原状。`schema_migrations` 应记录 3 到 10。v10 扩展了图片用途约束，保留已有文件、路径和用途。核对旧安排封面、多图顺序、费用收据与 PDF 的用途。旧版没有用途标记，非收据的节点图片默认作为展示图，票据截图可手动移回附件。版本间迁移失败时事务回滚，若失败发生在迁移提交后的初始化则单独排查账号配置。
4. 核对目标后启动新应用，先只对验收人员放行。

```sh
docker compose up -d --no-deps --wait voyageplanner
docker compose ps
curl --fail --silent --show-error http://127.0.0.1:25565/api/health
```

5. 反代转发 /、/assets/、/static/、/api/、/uploads/ 和 /voyage-sw.js，保留 Host。不要把 uploads 映射为绕过授权的公共静态目录。上传限制需容纳 20 MB 文件及表单头，建议代理上限 22 MB。助手路径禁用代理缓冲，读取超时建议 180 秒。防止缓存账号数据、对话和文件。
6. 旧 React 客户端通过原路径获取退役脚本，仅清除旧 voyage-app、voyage-api 和 voyage-map 缓存并[注销旧 Service Worker](https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerRegistration/unregister)。检查旧浏览器在线刷新和新用户首次进入，保留用户本机草稿。不要删掉该兼容路径。
7. 检查匿名请求、管理员登录、非成员不可见、编辑和冲突、费用、旧文件、打印、地图及助手降级。通过后切换流量，观察 401、409、5xx、延迟、磁盘和外部配额。避免在日志记录请求体、令牌或含凭据的 URL。

## 三、回滚

- 若验收失败，保持维护状态，停止新版本写入。保存故障日志和新卷快照，核对是否已产生真实新数据。
- 未开放写入时，恢复旧镜像、旧配置、原数据库卷和同时间点的上传目录，确认旧服务健康后再切回入口。原卷不可用时，在空库用对应版本工具恢复已验证的备份。
- 已接受新写入时，先核对增量并制定保留方案，直接回到旧快照将遗失切换后数据。旧版无法读取新事件写入。禁止用手改 schema_migrations、单独降前端或清空卷替代恢复。
- 最后记录恢复时间、原版本、验收结果和差异。备份应同时包含数据与文件。定期在独立环境试恢复，核对模型会话目录单独的保留策略。

更多环境语义见 [Compose 变量替换](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/) 与 [Compose 网络](https://docs.docker.com/reference/compose-file/networks/)。
