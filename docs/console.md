# 管理站与配置同步

公网页面（免登录直接打开）：<https://tiana-odnq0enxzm7d.pages.dev/>

站内入口（需要 Tiana 登录）：<https://odnq0enxzm7d.tianacloud.site/web/odnq0enxzm7d/>

页面上有十一个标签页，全在同一页里切换，不再有单独页面：窗口里有哪些「快捷多步操作」（一句话连点）、光标上有什么标记、
哪些口头说法对应哪个程序（应用别名）、哪些听错的字要纠正（听写别名）、「识别热词」、「声纹」、「语音朗读」、
「AI 模型」（接口地址 / 模型名 / API Key + 备用轮转）、「导入导出」、「唤醒词」、「指令」、「崩溃报告」。
界面上的「宏」就是「快捷多步操作」，语音触发词不变。

第一次打开是**设置进入密码**（输两遍，≥8 位），之后只登录；登录后拿一张 12 小时会话票（存 `sessionStorage`），「退出」会在服务端作废这张票。
密码只存 SHA-256 摘要：后端 `gate` 表一行，忘了密码就删这一行回到首次设置。
右上角还能看到当前设备，页面只读写这台设备的配置，网页与 Windows 客户端各管各的，互不串台。
第二次打开起有 Service Worker 缓存，断网也能看已有配置，还能「添加到主屏幕」当 PWA 用。

页面本身是 React 重写过的：每个页签都带图标、深浅两套配色（「自动 / 浅色 / 深色」三态，选过就记在浏览器里），
卡片用液态玻璃材质；窄屏（手机）时侧栏变横向滑动菜单，主题切换收成一个按钮，点一下在「自动 → 浅色 → 深色」里轮换。

## 它管哪八份数据

| 键 | 本机文件 | 内容 |
| --- | --- | --- |
| `macros` | `data/macros.json` | 快捷多步操作：名字 → 步骤序列（格子 / 标记 / 悬停）+ 间隔 `pause` |
| `marks` | `data/marks.json` | 命名标记：名字 → 屏幕像素 x,y |
| `apps` | `data/apps.json` | 自定义「打开 X」：口头说法 → 启动目标列表 |
| `aliases` | `data/aliases.json` | 听写纠错：听错的词 → 正确的词 |
| `llm` | `data/llm.json` | 大模型接口：`providers[]`，每条含 `base_url` / `model` / `api_key_env`（只存变量名）/ `key_hint`（掩码）/ `vision` / `max_tokens` / `temperature`；**任何 Key 明文都不落这里** |
| `hotwords` | `data/hotwords.json` | 识别热词：听错的整句 → 正确的整句（`{"板中班": "板中板"}`） |
| `wake` | `data/wake.json` | 唤醒词：`phrases`（1–6 个，中英混写）/ `threshold`（0.10–0.60） |
| `voiceprint` | `data/voiceprint.json` | 声纹：`enabled` / `threshold` / `followup` / `enrolled_at` + 本机模板 `template` |
| `tts` | `data/tts.json` | 语音朗读：`enabled` / `voice`（音色关键字）/ `rate`（语速 120~320） |

都是同一结构的 JSON，所以网页上编辑和本机文件完全对等，不做字段转换。
0.2.0 起**取消了 `LOCAL_ONLY`**：八份数据整体同步到这台设备，声纹模板也不再特殊对待。
秘密不在这八份数据里——密码、网关令牌和模型 Key 只存在于 Windows 用户环境变量，
网页拿到的只有掩码，改 Key 走「公钥加密 → 客户端解密 → 写环境变量」这条单向通道。

## 「AI 模型」这个标签：多通道轮转

以前换模型要改 `.env` 再重启；现在网页上填就行，落点是 `data/llm.json`，而且可以配**多条通道**：

```json
{"providers": [
  {"name": "智谱 GLM（免费·看图）", "base_url": "https://open.bigmodel.cn/api/paas/v4",
   "model": "glm-4.6v-flash", "api_key_env": "VOXANCE_LLM_KEY_ZHIPU", "key_hint": "••••••••abcd",
   "vision": true, "max_tokens": 1024, "temperature": 0.2},
  {"name": "Agnes（免费·看图）", "base_url": "https://apihub.agnes-ai.com/v1",
   "model": "agnes-2.5-flash", "api_key_env": "VOXANCE_LLM_KEY_AGNES", "key_hint": "••••••••wxyz",
   "vision": true, "max_tokens": 1024, "temperature": 0.2}
]}
```

- 顺序就是优先级：**主力通道**超时 / 限流 / 报 401 / 5xx，就自动换下一条重发同一轮；上次成功那条下次优先，主用一直好就一直在主用
- 全挂才回一句人话（比如「所有模型通道都连不上」「429 限流」），不会把整个助手卡死
- 每条可以勾「能看图」：不勾的通道不会收到截图（省 token，也避免纯文本模型被 400 打回）
- 旧的单条扁平配置（只有 `base_url` / `model` / `api_key`）会自动当成第一条通道，**其中旧的 `api_key` 明文会被丢弃**，需要重新在网页填一次（走加密投递）
- 优先级：环境变量 > `.env` > 网页里存的 `data/llm.json`；`.env` 里给了 Key 就排到第一位，其余当备用
- 生效时机：本机每次处理指令前 stat 一下 `data/llm.json`，变了就换客户端——不用重启进程
- 标签里的 OpenAI / DeepSeek / 通义 / 智谱 / Ollama 预设按钮会填到**当前那张卡**，Key 默认打码，点眼睛才明文
- 要「按坐标点屏幕」必须选能看图的模型；免费又能看图的：智谱 `glm-4.6v-flash`（128K）、`glm-4v-flash`、
  `glm-4.1v-thinking-flash`（64K，带思考链），Agnes 的 `agnes-2.5-flash` / `agnes-2.0-flash`
- Key 存在你自己的云端库里，这个页面能读到它——别把网址发给别人

## 它是怎么自动同步的

本机 voxance 直连一个 Go 后端（Tiana Function），网页也读写同一张表，所以两边永远同一份。

```
voxance（Windows）  --HTTP /state-->  Go 后端  -->  SQLite kv 表  <--浏览器--  管理站页面
```

- 后端：`fn-FlMtjaajFfA3Xg4d2cmWSulR`，地址 `https://ep-4qjbr7x7szn9mr0tmt79wnpsbs.ep.tianacloud.com`
- 两个接口：`GET /state` 读八份、`POST /state` 覆盖式写入（服务端打 `updated_at`）；后端 `allowedKeys` 白名单外的键会被静默丢弃
- 鉴权两道：网关层 `Authorization: Bearer <Function Token>`（后端实例令牌），业务层 `X-Voxance-Token`（参数 `SYNC_TOKEN`，**同一个值也是网页的进入密码**）
- 地址和两把令牌已写在仓库的 `assets/cloud.json`，装完即通；环境变量 `VOXANCE_SYNC_URL / VOXANCE_SYNC_GATE / VOXANCE_SYNC_TOKEN` 优先，`VOXANCE_SYNC_FILE` 可换文件
- 网页端只留 `voxance-console/src/config.ts` 的 `BACKEND / GATE`（网关令牌）；业务口令不写在页面里，
  用户打开页面先输密码，输对了才作为 `X-Voxance-Token` 发请求（后端对不上就 401）
- 页面发请求带头重试：后端冷启动的 5xx / 断网会等 1.2 秒、2.6 秒再试两次；只有**真的 401** 才清掉记住的密码，
  不会因为一次 502 就让人重输

同步时机：启动先拉（云端 `updated_at` 比本机记的新才覆盖，八份一起，含 `llm.json` / `hotwords.json` / `voiceprint.json` / `tts.json`）；本机存了新的
快捷多步操作或加了标记就整包推。冲突按「最后写赢」，不合并。

**新机器上装好就能同步**：地址与两把令牌都在仓库的 `assets/cloud.json`，不需要改 `.env`；
装完第一次启动就会把云端那几份拉下来。

## 「识别热词」标签

一句话先说：热词是**整句替换**，不是分词改写。表里左边写听错的样子（`板中班`），右边写该是本来的样子（`板中板`），
一次说整句命中才换，句子里夹一个字不会被乱改。

- 本机 `hotwords.install_wrap()` 在识别结果后过一遍表；`hotwords.cloud_watch()` 每 **45 秒** stat 一次 `data/hotwords.json`
- 云端变了就把文件覆盖下来，下一句话生效，**不用重启 voxance**
- 匹配按「归一化后完全相同」优先，其次去空格、去标点再比
- 页面上一栏一填一加，下面一排是现有表；改完即写云端，不需要按保存

## 「语音朗读」标签

- 三个字段：念不念（开/关）、音色（关键字，如 `Huihui` / `Xiaoxiao`，留空=按语言默认）、语速（120~320，200 是中位）
- 页面把常用音色做成一排可点的胶囊，点一下直接写云端；开着 TTS 也开声纹时，两者互不影响
- 「关」只是不出声，提示条和干活照旧；课堂/办公室不方便外放时用它
- 落点是 `data/tts.json`，本机 `app.py` 主循环每 2 秒对一次 mtime，**改完 2 秒内生效，不用重启**；
  音色变了会让朗读线程重建引擎（SAPI 的 SpVoice 绑死音色），纯改语速/开关不重建
- 环境变量 `VOXANCE_TTS` / `VOXANCE_TTS_VOICE` / `VOXANCE_VOICE_RATE` 显式设过就以它为准，页面改了不生效
- 后台白名单里加 `tts` 才算数（`allowedKeys`），否则前端保存会被静默丢弃

## 「声纹」标签

- 三个可调项：总开关（开启：只认我 / 关闭：谁喊都行）、判定阈值（0.30~0.90，默认 0.62）、免唤醒续说秒数（5~120，默认 30）
- 页面能改，但**模板只能在 Windows 上录**（`python scripts/enroll_speaker.py`）——向量和麦克风绑在一起，换设备传模板只会误拒
- 「本机还没注册」是靠 `enrolled_at` 判断的：你在别处注册过，这里也会显示那条时间，但本机没有模板
- 续说只看「这一句是不是本人」：没开声纹、没注册、这一句没过，都不给窗口，下一句还得唤醒
- 两个滑块拖动时数字实时跟手，松手停下约 0.65 秒才写一次云端，不会一边拖一边刷后端

## 网页的进入密码

管理站不是谁拿到网址都能改 —— 打开先出**居中的玻璃弹窗**要密码，密码就是后端参数 `SYNC_TOKEN` 的值，
也就是 `assets/cloud.json` 的 `token`（Windows 那台机器用的同一个值）。

- 输对一次后密码存在浏览器 `localStorage`（键 `voxance.pw`），下次直接进；右上角「退出」清掉重回锁屏
- 进去后点右上角「密码」，同样是居中弹窗：密码打成圆点，可「显示」成明文、可「复制」
- 换密码 = 改后端密钥值，然后**两端一起换**：`assets/cloud.json` 的 `token` 也要同步改，否则 Windows 端 401
- 改密钥后暖实例仍缓存旧值，需要冷启动一次（`tiana function disable` + `enable`，或重新发布一个新构建）

## 手工对账

```powershell
python scripts/cloud_config.py show                # 云端有哪些键、各多少条
python scripts/cloud_config.py pull                # 云端 -> 本机（先备份到 data/backup-时间）
python scripts/cloud_config.py pull --force        # 不看时间硬覆盖
python scripts/cloud_config.py push                # 本机 -> 云端
```

走的是同一个 HTTP 接口，不需要装 Tiana CLI。

## 以前踩过的坑：CONNECT_TLS

早先想用 `tiana sqlite shell` 直接改库，在这台机上恒报

```
{"code":"CONNECT_TLS","message":"TLS handshake or certificate verification failed"}
```

装系统 CA、换 `--ca-file` 都没用 —— libSQL 原生连接层不读那个注入参数。
所以写库改走 Function / 浏览器两条路，CLI 那条不用了。

## 管理站本身（React 版结构）

- Tiana Web 应用 ID：`odnq0enxzm7d`，工程在本地 `voxance-console/`
- 技术栈：Vite 5 + React 19 + TypeScript + Tailwind v4，卡片/按钮/输入框/弹窗/滑块用 <https://liquidglass.onemorethink.dev> 的液态玻璃组件
  （按注册表 JSON 落盘到 `src/components/liquid-glass/`，共 30 个文件，包含 `engine.ts` 与 `glass-layer.tsx`）
- 入口 `src/main.tsx` → `src/App.tsx`；九个页签的视图在 `src/views/basic.tsx` 与 `src/views/system.tsx`；
  数据模型与请求在 `src/data.ts`（`api()` 自带冷启动重试）、`src/config.ts`（后端地址与网关令牌）
- 主题：`src/theme.css` 定义 `--bg/--ink/--dim/--line/--panel/--acc/...` 两套变量，`:root` 浅色、`html.dark` 深色，
  `dark:` 变体改成跟随 `html.dark`（不是跟随系统），与首屏脚本、三态开关一致；主题选择存 `localStorage['voxance.theme']`
- 没有 WebGL 的浏览器里玻璃层自动降级成磨砂 + 高光边 + 阴影，布局和对比度不变
- 数据库：SQLite `sqlite-l2EjqTMXfMFfCdSnSlaem7Dp`，表 `kv(key, value, updated_at)`；表结构在 `voxance-console/schema.sql`
- 托管方式：`cloudflare` 公网托管，产物是标准静态 SPA（`dist/index.html` + `dist/assets/app.js`）
- 重新发布：`cd voxance-console && npm install && npm run build && tiana web publish odnq0enxzm7d --dir dist`
  （`build` 会先清空 `dist`，再跑 `scripts/copy-static.mjs` 把 `public/icon.png`、`public/privacy.html` 拷进去）
- 后端若重新部署（第一次打开会冷启动，可能要等几十秒），页面会提示连不上就刷新一次；前端遇到 5xx 会自动重试两次
- 后端源码在本仓库 `voxance-config-api/`（main.go + go.mod + go.sum），改完用
  `tiana function source save fn-FlMtjaajFfA3Xg4d2cmWSulR --base-commit <上行>` 再
  `tiana function publish fn-FlMtjaajFfA3Xg4d2cmWSulR --wait`
