# 管理站与配置同步

公网页面（免登录直接打开）：<https://tiana-odnq0enxzm7d.pages.dev/>

站内入口（需要 Tiana 登录）：<https://odnq0enxzm7d.tianacloud.site/web/odnq0enxzm7d/>

看三件事：窗口里有哪些「快捷多步操作」（一句话连点）、光标上有什么标记、哪些口头说法对应哪个程序。
界面上的「宏」就是「快捷多步操作」，语音触发词不变。

## 它管哪四份数据

| 键 | 本机文件 | 内容 |
| --- | --- | --- |
| `macros` | `data/macros.json` | 快捷多步操作：名字 → 步骤序列（格子 / 标记 / 悬停）+ 间隔 `pause` |
| `marks` | `data/marks.json` | 命名标记：名字 → 屏幕像素 x,y |
| `apps` | `data/apps.json` | 自定义「打开 X」：口头说法 → 启动目标列表 |
| `aliases` | `data/aliases.json` | 听写纠错：听错的词 → 正确的词 |

四份都是同一结构的 JSON，所以网页上编辑和本机文件是完全对等的，不做字段转换。

## 它是怎么自动同步的

本机 voxance 直连一个 Go 后端（Tiana Function），网页也读写同一张表，所以两边永远同一份。

```
voxance（Windows）  --HTTP /state-->  Go 后端  -->  SQLite kv 表  <--浏览器-- 管理站页面
```

- 后端：`fn-FlMtjaajFfA3Xg4d2cmWSulR`，地址 `https://ep-4qjbr7x7szn9mr0tmt79wnpsbs.ep.tianacloud.com`
- 两个接口：`GET /state` 读四份、`POST /state` 覆盖式写入（服务端打 `updated_at`）
- 鉴权两道：网关层 `Authorization: Bearer <Function Token>`（后端实例令牌），业务层 `X-Voxance-Token`（参数 `SYNC_TOKEN`）
- 地址和两把令牌已写在仓库的 `assets/cloud.json`，装完即通；环境变量 `VOXANCE_SYNC_URL / VOXANCE_SYNC_GATE / VOXANCE_SYNC_TOKEN` 优先，`VOXANCE_SYNC_FILE` 可换文件
- 网页端同样写在 `voxance-console/src/config.js`（`BACKEND / GATE / SYNC`），页面直连同一个后端

同步时机：启动先拉（云端 `updated_at` 比本机记的新才覆盖）；本机存了新的快捷多步操作
或加了标记就整包推。冲突按「最后写赢」，不合并。

## 手工对账

```powershell
python scripts/cloud_config.py show                # 云端有哪些键、各多少条
python scripts/cloud_config.py pull                # 云端 -> 本机（先备份到 data/backup-时间）
python scripts/cloud_config.py pull --force        # 不看时间硬覆盖
python scripts/cloud_config.py push                # 本机 -> 云端
```

走的是同一个 HTTP 接口，不需要装 Tiana CLI。

## 以前踩过的坑：CONNECT_TLS

早先想用 `tiana sqlite shell` 直接改库，在这台机器上恒报

```
{"code":"CONNECT_TLS","message":"TLS handshake or certificate verification failed"}
```

装系统 CA、换 `--ca-file` 都没用 —— libSQL 原生连接层不读那个注入参数。
所以写库改走 Function / 浏览器两条路，CLI 那条不用了。

## 管理站本身

- Tiana Web 应用 ID：`odnq0enxzm7d`，工程在本地 `voxance-console/`（标准 Vite SPA，已去掉 `window.tiana` 运行时，直接 `fetch` 后端；令牌写在 `src/config.js`）
- 数据库：SQLite `sqlite-l2EjqTMXfMFfCdSnSlaem7Dp`，表 `kv(key, value, updated_at)`
- 表结构在 `voxance-console/schema.sql`；网页首次打开也会 `CREATE TABLE IF NOT EXISTS`，换库不用手工初始化
- 托管方式：`cloudflare` 公网托管（`tiana web hosting set odnq0enxzm7d --mode cloudflare`），入口由 `tiana web cf install-entry odnq0enxzm7d --tiana-login=false --clear-proxy-routes` 安装；产物是标准静态 SPA（`dist/index.html` + `dist/assets/app.js`）
- 重新发布：`cd voxance-console && npm install && npm run build && tiana web publish odnq0enxzm7d --dir dist`
- 后端若重新部署（第一次打开会冷启动，可能要等几十秒），页面会提示连不上就刷新一次
- 后端源码在本仓库 `voxance-config-api/`（main.go + go.mod + go.sum），改完用
  `tiana function source save fn-FlMtjaajFfA3Xg4d2cmWSulR --base-commit <上行>` 再
  `tiana function publish fn-FlMtjaajFfA3Xg4d2cmWSulR --wait`
