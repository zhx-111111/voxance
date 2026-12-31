# 管理站与配置同步

云端管理站：<https://odnq0enxzm7d.tianacloud.site/web/odnq0enxzm7d/>

看两件事：窗口里有什么宏（一句话连点）、光标上有什么标记、哪些口头说法对应哪个程序。

## 它管哪四份数据

| 键 | 本机文件 | 内容 |
| --- | --- | --- |
| `macros` | `data/macros.json` | 宏：名字 → 步骤序列（格子 / 标记 / 悬停） |
| `marks` | `data/marks.json` | 命名标记：名字 → 屏幕像素 x,y |
| `apps` | `data/apps.json` | 自定义「打开 X」：口头说法 → 启动目标列表 |
| `aliases` | `data/aliases.json` | 听写纠错：听错的词 → 正确的词 |

四份都是同一结构的 JSON，所以网页上编辑和本机文件是完全对等的，不做字段转换。

## 改完怎么落地

**方式一：网页里复制粘贴。** 「导入导出」页可以整包导出，也能粘回来；本机存进上面的文件即可，不用装任何东西。

**方式二：脚本同步。** 本机装了 Tiana CLI 并登录后：

```powershell
python scripts/cloud_config.py show      # 云端现在有什么
python scripts/cloud_config.py pull      # 云端 -> 本机（先备份成 .bak-时间）
python scripts/cloud_config.py push      # 本机 -> 云端
```

拉取后要重启 voxance，它只在启动时读这些 JSON。

## 一个已知坑：CONNECT_TLS

CLI 连 SQLite 走原生连接，证书池和系统的 openssl 不是一回事。报

```
{"code":"CONNECT_TLS","message":"TLS handshake or certificate verification failed"}
```

**不是网络不通**（同一账号下 `tiana sqlite show` 是好的）。实测：装完系统 CA、
换 `--ca-file` 后仍然失败 —— libSQL 原生连接层不一定读这个注入参数。别反复重试，
直接用网页的导入导出：那条路走浏览器运行时，绕开了原生 TLS。

## 管理站本身

- Tiana Web 应用 ID：`odnq0enxzm7d`，源码目录 `voxance-console/`
- 数据库：SQLite `sqlite-l2EjqTMXfMFfCdSnSlaem7Dp`，表 `kv(key, value, updated_at)`
- 表结构在 `voxance-console/schema.sql`；网页首次打开也会 `CREATE TABLE IF NOT EXISTS`，换库不用手工初始化
- 重新发布：`cd voxance-console && npm install && npm run build && tiana web publish odnq0enxzm7d --dir dist`
