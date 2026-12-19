# 地图 API Key

> 本文件包含真实密钥。仓库 `CrazyChild18/myPage` 当前是 **public**，提交后任何能访问仓库的人都能看到。
> 建议立即在 Google Cloud / 高德开放平台控制台设置 HTTP Referer、IP 白名单和每日配额；如不希望公开，改为 private 仓库或轮换密钥。

生成时间：2026-12-19。值来自当时部署环境的 `.env`。

| 用途 | 环境变量 | 说明 |
|---|---|---|
| Google Maps（服务端） | `GOOGLE_MAPS_API_KEY` | 后端 Web Service API（地点搜索、逆地理编码、路线规划等）。不要下发到浏览器。 |
| Google Maps（浏览器） | `VITE_GOOGLE_MAPS_BROWSER_KEY` | 前端 Google Maps JavaScript API 渲染地图。 |
| 高德地图（服务端） | `AMAP_WEB_SERVICE_KEY` | 后端 Web Service API（地点搜索、逆地理编码、路线规划等）。不要下发到浏览器。 |
| 高德地图（浏览器） | `VITE_AMAP_JS_API_KEY` | 前端高德 JS API 渲染地图。 |
| 高德地图（安全密钥） | `VITE_AMAP_SECURITY_CODE` | 高德 JS API 2.0 配套安全密钥。 |

## 值

### Google Maps（服务端）（`GOOGLE_MAPS_API_KEY`）

```
AIzaSyBPF_RFTen0TlkgrYvsbA7CzC0WGaKTtlw
```

### Google Maps（浏览器）（`VITE_GOOGLE_MAPS_BROWSER_KEY`）

```
AIzaSyDbElWlSwj6wX08sSMbHGJs7rVYr4XSgsU
```

### 高德地图（服务端）（`AMAP_WEB_SERVICE_KEY`）

```
666ce11fdb4d3ea650b53f02308d39bd
```

### 高德地图（浏览器）（`VITE_AMAP_JS_API_KEY`）

```
31d5a2af15c3c9fc07ebb521b84206e5
```

### 高德地图（安全密钥）（`VITE_AMAP_SECURITY_CODE`）

```
60768975bd810ba2860c39f458f90e41
```

## 使用方式

- 后端：把对应服务端 Key 写入部署环境的 `.env`，不要提交真实 `.env`。
- 前端：`.env.example` 里的 `VITE_*` 变量只是模板；真实值放本地 `.env` 或 CI 构建变量。
- 当前后端同时保留高德作为回退：`DEFAULT_DOMESTIC_MAP_PROVIDER=amap`；默认是 `tencent`。
