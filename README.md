# VoyagePlanner

面向同行者共享查看和维护的旅行行程应用。当前正在从 React/Vite Web 迁移到 uni-app（Vue 3，H5/小程序/App）；旧 React Web 仍保留，后端使用 Flask，数据持久化已经统一迁移到 PostgreSQL。

## 文档

- [功能模块设计](docs/功能模块设计.md)
- [前端设计](docs/前端设计.md)
- [项目进度](docs/PROGRESS.md)
- [地图 API Key](docs/API_KEYS.md)

## 功能

- 地图与时间轴联动，按天查看行程
- 景点、交通和住宿信息维护，支持图片上传与删除
- PostgreSQL 多应用共享持久化
- 打印和导出完整行程明细

## 地图配置

国内行程默认使用腾讯地图（GCJ-02，与微信小程序 `<map>` 同源），境外行程使用 Google Maps（WGS84）。高德地图保留为回退选项，可通过 `DEFAULT_DOMESTIC_MAP_PROVIDER=amap` 切回。地点坐标以 WGS84 为统一存储格式，腾讯/高德渲染或调用时转换为 GCJ-02。公开的浏览器 Key 由 `GET /api/map-providers` 下发，后端 Web Service Key 仅保存在运行环境中。

腾讯地图需要两个 Key：

- `TENCENT_MAP_SERVICE_KEY`：WebService API Key，供服务端地点搜索、逆地理编码、路线规划使用，不暴露给浏览器。
- `TENCENT_MAP_JS_KEY`：JavaScript API GL Key，供 H5/App 端渲染地图使用，可公开。

两者都在[腾讯位置服务控制台](https://lbs.qq.com/dev/console/application/mine)的「我的应用」中创建。当前版本仍保留 `AMAP_WEB_SERVICE_KEY` 与高德前端配置，便于回退。
## 运行配置

复制 `.env.example` 为 `.env`，然后设置地图密钥、PostgreSQL 用户与密码。真实 `.env` 和数据库密码不要提交到 Git。地图 Key 的汇总见 [docs/API_KEYS.md](docs/API_KEYS.md)；该文件按项目所有者要求提交，仓库为 public，请自行限制配额和来源。

账号密码登录（A5）还需要：

```dotenv
SECRET_KEY=<随机长字符串>
SESSION_COOKIE_SECURE=1
BOOTSTRAP_USERNAME=liyunkai
BOOTSTRAP_PASSWORD=<至少 8 位>
```

`BOOTSTRAP_*` 仅在首次启动、默认 owner 还没有用户名时用来初始化管理员；初始化完成后可以从 `.env` 删除。`SESSION_COOKIE_SECURE=1` 要求站点走 HTTPS；本地纯 HTTP 调试时设为 `0`。

```bash
cp .env.example .env
```

Compose 会启动两个容器：

- `voyageplanner`：Web 与 API，对外端口默认保持 `25565`
- `voyageplanner-postgres`：PostgreSQL，只在 Docker 网络 `voyageplanner-shared` 中提供服务，不暴露公网端口

关键配置：

```dotenv
APP_PORT=25565
POSTGRES_DB=voyageplanner
POSTGRES_USER=voyageplanner
POSTGRES_PASSWORD=change-me
POSTGRES_DATA_DIR=
POSTGRES_BACKUP_DIR=
VOYAGEPLANNER_DATA_DIR=
```

本地不填写两个数据目录时，Compose 使用 Docker named volume。NAS 部署应填写宿主机绝对路径，例如：

```dotenv
POSTGRES_DATA_DIR=/volume/path/voyageplanner/postgres
VOYAGEPLANNER_DATA_DIR=/volume/path/voyageplanner/app-data
```

## Docker 启动

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:25565/api/health
```

健康接口成功时返回 PostgreSQL 状态：

```json
{"status":"ok","database":"postgresql"}
```

不要执行 `docker compose down -v`，也不要删除 NAS 上配置的 PostgreSQL 和应用数据目录。

## SQLite 数据迁移

`scripts/migrate_sqlite_to_postgres.py` 用于一次性迁移旧 SQLite 数据。它会先执行 SQLite 完整性检查，然后清空目标 PostgreSQL 业务表、导入全部数据，并逐表核对记录数。

```bash
DATABASE_URL='postgresql://user:password@postgres:5432/voyageplanner' \
python scripts/migrate_sqlite_to_postgres.py \
  --sqlite /migration/voyageplanner.db \
  --replace
```

`--replace` 是强制确认参数。迁移完成前应保留原 SQLite 文件和上传图片归档，以便回滚。

## PostgreSQL Schema v3

后端启动时读取 `schema-v3.sql`，并以 `schema_migrations.version = 3` 作为是否已应用的判断。v3 把住宿、停留、清单负责人、附件和费用拆成独立表，旧接口字段仍由后端兼容输出。

从 v2 数据库升级时，先在 app 容器内运行一次性迁移脚本（脚本默认读取 `/data/migration/migrate_v2_to_v3.py` 和 `/data/migration/schema-v3.sql`）：

```bash
docker compose exec voyageplanner python /data/migration/migrate_v2_to_v3.py
```

脚本会创建并校验 `voyageplanner_v3`，不会修改旧库。确认校验通过后，再切换数据库名：

```sql
ALTER DATABASE voyageplanner RENAME TO voyageplanner_v2_backup;
ALTER DATABASE voyageplanner_v3 RENAME TO voyageplanner;
```

切换前先停止 app 容器，切换后再启动；回滚时反向改名，并使用 `voyageplanner-v2-*` 镜像标签。迁移脚本是 v2 → v3 的一次性工具，切换完成后不要再次对 v3 库运行。

## 多应用共享数据库

其他 Docker Compose 项目可以加入现有网络：

```yaml
networks:
  voyageplanner-shared:
    external: true
```

后台任务通过容器名 `voyageplanner-postgres:5432` 连接，并使用单独的最小权限数据库账号。浏览器端不应直接连接 PostgreSQL。

## 本地开发

先启动 PostgreSQL，再运行后端与 Vite：

```bash
docker compose up -d postgres
python -m backend.app
npm run dev
```

后端默认监听 `http://127.0.0.1:8080`，Vite 默认监听 `http://localhost:3000` 并代理 `/api`。
## 本地检查

```bash
python -m unittest discover -s tests -v
python -m py_compile backend/app.py backend/database.py scripts/migrate_sqlite_to_postgres.py
npm run build
```

## 数据备份

- PostgreSQL：运行 `sh scripts/backup_postgres.sh`，备份写入 `POSTGRES_BACKUP_DIR`
- 图片：备份 `VOYAGEPLANNER_DATA_DIR/uploads`
- GitHub 只保存代码，不再保存运行中的数据库文件和上传图片
