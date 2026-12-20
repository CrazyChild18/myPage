# 地图配置与排查

旧提交中出现过真实凭据，已经从当前文件移除。**仓库历史仍然可见，请在 Google Cloud 和高德控制台轮换旧凭据并检查用量、来源及配额。** 本轮未改写远端历史或执行账户操作。密钥仅放在受保护的环境中。浏览器 SDK 的值可被已登录浏览器看到，需设置来源限制。服务端使用独立的受限凭据，参考 [Google Maps 官方建议](https://developers.google.com/maps/api-security-best-practices)。

## 变量分工

| 服务 | 只在服务端 | 登录后按需下发给 H5 |
| --- | --- | --- |
| 腾讯 | `TENCENT_MAP_SERVICE_KEY`、`TENCENT_MAP_SERVICE_SK`（签名校验） | `TENCENT_MAP_JS_KEY` |
| Google | `GOOGLE_MAPS_API_KEY` | `GOOGLE_MAPS_BROWSER_KEY`，兼容旧变量 `VITE_GOOGLE_MAPS_BROWSER_KEY` |
| 高德，仅本地联调 | `AMAP_WEB_SERVICE_KEY` | `VITE_AMAP_JS_API_KEY`、`VITE_AMAP_SECURITY_CODE` |

密钥通过服务端运行时配置加载。避免把它们写到 `frontend/.env`、源码和编译产物。`GET /api/map-providers` 返回可选服务、默认值、是否配置搜索与必要的浏览器字段。`can_search` 仅代表已配置服务端变量，真实可用性需实际查询确认。

## 腾讯 WebService 签名与部署

1. 在[我的应用](https://lbs.qq.com/dev/console/application/mine)准备两个独立的 Key。网页 Key 只用于 JavaScript API GL。服务端 Key 开启 WebServiceAPI 和「签名校验」，配套的 SK 仅存放在服务器。若 SK 曾出现在截图或日志中，请先重新生成。
2. 在[配额管理](https://lbs.qq.com/dev/console/quota/account)的「Key 额度」核对服务端 Key 的地点搜索、逆地址解析、驾车、步行、公交五项。每项都需要非零日调用量和每秒并发量。账户已分配比例无法说明某个 Key 可用。坐标转换在本地完成。
3. 在部署目录现有的受保护 `.env` 中更新以下三项，保留其他配置。不要把真实值写进样例文件、提交记录、聊天或命令行参数。

```dotenv
# 网页 Key
TENCENT_MAP_JS_KEY=
# 同一个 WebService Key 及其当前 SK
TENCENT_MAP_SERVICE_KEY=
TENCENT_MAP_SERVICE_SK=
```

4. 按[部署手册](DEPLOYMENT.md)合并 NAS 上的 Compose 覆盖配置，用 `docker compose config -q` 检查，首次升级重建镜像并重新创建应用容器。只重启旧容器不会读取新的环境变量。可用以下命令检查是否传入三项，不输出密钥。

```sh
docker compose exec -T voyageplanner python -c 'from backend import settings as s; print({k: bool(getattr(s, k)) for k in ("TENCENT_MAP_JS_KEY", "TENCENT_MAP_SERVICE_KEY", "TENCENT_MAP_SERVICE_SK")})'
```

5. 后端按[腾讯 GET 签名规则](https://lbs.qq.com/faq/serverFaq/webServiceKey/)对实际路径和编码前的参数签名，只将计算结果放入 `sig`。留空 SK 时兼容原来的 IP 授权方式。启用签名后，认证失败不会自动改用无签名请求重试。若底图正常但搜索失败或接驳仅有估算，检查服务端 Key 和当前 SK 是否配对、接口配额和网络。不要公开带查询参数的请求地址。

## 本机复现

创建 Git 忽略的 `.runtime/maps.env`，仅当前用户可读。示例为国内高德和海外 Google。空项按需填写，未配置时可看本地示意图。

```dotenv
ENABLE_AMAP=1
DEFAULT_DOMESTIC_MAP_PROVIDER=amap
AMAP_WEB_SERVICE_KEY=
VITE_AMAP_JS_API_KEY=
VITE_AMAP_SECURITY_CODE=
GOOGLE_MAPS_API_KEY=
GOOGLE_MAPS_BROWSER_KEY=
GOOGLE_MAPS_JS_ENABLED=1
```

```sh
chmod 600 .runtime/maps.env
./scripts/preview.sh --maps
```

- 网络需要代理时，可在该文件内设置 `HTTPS_PROXY`、`HTTP_PROXY`。预览进程排除 localhost、127.0.0.1、高德和腾讯服务地址。浏览器 SDK 还要看浏览器的网络环境。预览不继承终端中其他数据库和模型配置。
- 高德联调按 [JS API 2.0](https://lbs.amap.com/api/javascript-api-v2/summary) 运行。H5 在 uni-view 内创建真实 HTMLDivElement 供 SDK 初始化。本地验证过搜索、步行路线及地图点位联动。
- Google 本次直连和本机代理的 Places、Routes 均返回 403，JS SDK 报 `BillingNotEnabledMapError`。请核对[官方错误说明](https://developers.google.com/maps/documentation/javascript/error-messages#billing-not-enabled-map-error)、计费账户、API 启用状态和凭据限制。本机将 `GOOGLE_MAPS_JS_ENABLED=0` 以免反复弹出错误。处理后改回 1 并重启预览，分别试底图、搜索、逆地址和路线。
- 不要将带查询参数的访问日志、浏览器网络面板、密钥文件或未经检查的截图提交到 Git。

## 切换及验收腾讯地图

1. 本地联调在 `.runtime/maps.env` 设 `ENABLE_AMAP=0`、`DEFAULT_DOMESTIC_MAP_PROVIDER=tencent`，填入上面的腾讯变量，重启 `./scripts/preview.sh --maps`。仓库 Compose 默认国内使用腾讯，不注入高德变量。升级时保留仍在使用的高德配置。
2. 先用测试行程核对底图和中文地点搜索。选择同一城市的两处公共地标，保存后核对步行、驾车和公交的路线、用时与点位。用新查询避免误把已有缓存当成签名成功。检查逆地址解析、WGS84 与 GCJ-02 转换、分钟转秒。微信另查标注、气泡、覆盖层及合法域名。
3. 真实服务通过验证后，既有高德行程由所有者在设置里选腾讯。切换会清除旧路线，保留已有地点标识和坐标。再从「更多」重新计算路线，核对每天的到达余量。

## 降级语义

数据库点位一律为 WGS84。Google 使用 WGS84，国内 SDK 在边界转换 GCJ-02。`event_routes.geometry` 是 `[纬度,经度]` 数组，首页地球锚点是 `[经度,纬度]`。搜索与逆地址有 PostgreSQL 缓存。手动重算优先补缺失和估算段。单次写入最多发起 8 段在线查询，经过约 8 秒后不发起新查询，已在执行的请求仍有自己的超时。失败时尽量保留未变更的有效路线，其余标为估算。

H5 缺失 SDK 或加载失败时使用本地海岸线或点位示意，可缩放、拖动和选择地点。小程序国内腾讯使用原生 map，其他组合使用示意布局。App 当前提供点位示意。所有示意图仅供规划，不能代替导航。
