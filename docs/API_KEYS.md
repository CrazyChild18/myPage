# 地图配置与排查

旧提交中出现过真实凭据，已经从当前文件移除。**仓库历史仍然可见，请在 Google Cloud 和高德控制台轮换旧凭据并检查用量、来源及配额。** 本轮未改写远端历史或执行账户操作。密钥仅放在受保护的环境中。浏览器 SDK 的值可被已登录浏览器看到，需设置来源限制。服务端使用独立的受限凭据，参考 [Google Maps 官方建议](https://developers.google.com/maps/api-security-best-practices)。

## 变量分工

| 服务 | 只在服务端 | 登录后按需下发给 H5 |
| --- | --- | --- |
| 腾讯 | `TENCENT_MAP_SERVICE_KEY` | `TENCENT_MAP_JS_KEY` |
| Google | `GOOGLE_MAPS_API_KEY` | `GOOGLE_MAPS_BROWSER_KEY`，兼容旧变量 `VITE_GOOGLE_MAPS_BROWSER_KEY` |
| 高德，仅本地联调 | `AMAP_WEB_SERVICE_KEY` | `VITE_AMAP_JS_API_KEY`、`VITE_AMAP_SECURITY_CODE` |

密钥通过服务端运行时配置加载。避免把它们写到 `frontend/.env`、源码和编译产物。`GET /api/map-providers` 返回可选服务、默认值、是否配置搜索与必要的浏览器字段。`can_search` 仅代表已配置服务端变量，真实可用性需实际查询确认。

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

## 下一轮切换腾讯

1. 在[腾讯位置服务](https://lbs.qq.com/)分别准备 WebService 和 JavaScript API GL 的配置，按实际网络限制出口 IP 与网页域名。
2. 本地 `.runtime/maps.env` 设 `ENABLE_AMAP=0`、`DEFAULT_DOMESTIC_MAP_PROVIDER=tencent`，填入两个腾讯变量，重启 `./scripts/preview.sh --maps`。Compose 的国内默认值为腾讯，高德变量未注入。
3. 新建国内行程核对默认值。既有高德行程由所有者在设置里选腾讯，确认旧路线失效，再从「更多」重新计算。切换不会批量替换既有地点标识和坐标。
4. 对同一已知地标分别验证搜索、逆地址、步行和驾车。核对经纬顺序、路线起终点、高德与腾讯的 GCJ-02 转换及分钟转秒。最后在微信开发者工具与真机核对标注、气泡、覆盖层和合法域名。当前腾讯仅通过模拟协议测试。

## 降级语义

数据库点位一律为 WGS84。Google 使用 WGS84，国内 SDK 在边界转换 GCJ-02。`event_routes.geometry` 是 `[纬度,经度]` 数组，首页地球锚点是 `[经度,纬度]`。搜索与逆地址有 PostgreSQL 缓存。手动重算优先补缺失和估算段。单次写入最多发起 8 段在线查询，经过约 8 秒后不发起新查询，已在执行的请求仍有自己的超时。失败时尽量保留未变更的有效路线，其余标为估算。

H5 缺失 SDK 或加载失败时使用本地海岸线或点位示意，可缩放、拖动、选择和巡览。小程序国内腾讯使用原生 map，其他组合使用示意布局。App 当前提供点位示意。所有示意图仅供规划，不能代替导航。
