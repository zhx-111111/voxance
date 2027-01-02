# 希沃语音（voxance）

Windows 桌面语音助手。喊一声「希沃希沃」或「seewo seewo」（两种说法都认），然后用中文让它干活：点按钮、开应用、念文件、按快捷键、把话听写成文字。

它把两个开源项目合成了一件东西：

| 上游 | 拿过来的是什么 | 许可 |
| --- | --- | --- |
| [Vocalance](https://github.com/rick12000/vocalance) | 数字网格点选、屏幕命名标记、听写修饰词/别名、固定短语命令表 | GPL-3.0 |
| [voxie](https://github.com/afraidsoul76/voxie) | 桌面工具集、工具调用循环、浮动状态条、多步流程（routines）、自动断句 | MIT |

**和上游最大的不同有三处**：

1. 大脑不再绑 Claude，改成**任意 OpenAI 兼容接口**（`base_url` + `model` 自己填：OpenAI / DeepSeek / 通义 / 智谱 / Moonshot / OpenRouter / 本地 Ollama 都行）。
2. 唤醒词和识别换成**中文优先**的方案：sherpa-onnx 关键词识别 + SenseVoice，唤醒词免训练、离线、说话即唤醒。
3. 唤醒后**不出声**，屏幕底部弹一条动画（在听 / 在处理 / 好了），说完整句它才做——不打断你，也不吵到旁边的人。

---

## 它是怎么想的：四层漏斗

每句话从最便宜的一层往下走，命中就越早结束（前 3 层共 58 条短语 + 正则，全部离线）：

| 顺序 | 层 | 例子 | 延迟 / 成本 |
| --- | --- | --- | --- |
| 1 | 网格 / 标记 | 「网格」→「143」；「我存过的那个按钮」 | ~10ms，0 成本 |
| 2 | 固定短语命令表 | 「关闭标签」「撤销」「向下滚五下」 | ~10ms，0 成本 |
| 3 | 高频正则 | 「打开记事本」「搜索 明天的天气」「截图」 | ~50ms，0 成本 |
| 4 | 大模型 + 20 个工具 | 「把刚才那段整理成邮件，发到剪贴板」 | 1~3s，按 token 计费 |

第 1~3 层完全离线；只有真的需要「理解意图 + 看屏幕」时才花 API 钱。

---

## 安装（Windows 10/11）

三种装法，按省事程度排：**商店版**（见下方「装进 Microsoft Store（MSIX）」，不用装 Python）→
**本机打包 MSIX 侧载**（同一步骤，自己签名）→ **源码运行**（改代码方便，适合现在这样边改边试）。

源码方式：

```powershell
git clone https://github.com/zhx-111111/voxance.git
cd voxance
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# 编辑 .env：至少填 OPENAI_API_KEY，再按需改 OPENAI_BASE_URL 和 VOXANCE_MODEL
```

### 模型（首次运行会自动下载，也可手动下）

放到仓库下的 `data/` 目录：

```text
data/
  sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/   # 识别，约 230MB
  sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01/  # 唤醒词，几 MB
```

手动下载地址：

- 识别：<https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models>
- 唤醒：<https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models>（`kws-models` 下的 `sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01.tar.bz2`）

唤醒词文件 `keywords.txt` 通常不用自己生成——仓库里的 `assets/keywords.txt` 只有两条：「希沃希沃」和「seewoseewo」，正好对应默认配置，启动时自动补进模型目录。单个的「希沃」「seewo」故意不放：两个音节在教室里太容易误触。想加别的词再跑：

```powershell
python scripts/make_keywords.py --phrase 希沃希沃 --phrase seewoseewo --phrase 小希沃
```

中文和英文是**两条独立的关键词**，不是同一个词的两种写法：中文「希」的声母是 x（/ɕ/），英文 `see` 是 /s/，模型按拼音训练，所以分别写成 `x ī w ò x ī w ò` 和 `s ī w ò s ī w ò`。你说哪种就命中哪条，任一命中都算唤醒。英文拼写的归一化很宽松，`seewo seewo`、`seewo-seewo`、`seewoseewo` 都配同一个关键词。

⚠️ 这个模型包里有三套权重，`encoder/decoder/joiner-epoch-12-avg-2-*` 实测检测不到任何关键词，`*-epoch-99-avg-1-*` 才正常。代码已优先选 epoch-99；手动指定时别拿错。

唤醒词可以给多个，`.env` 里逗号分隔。默认这行是**中文和英文同时可用**：

```ini
VOXANCE_WAKE_PHRASE=希沃希沃,seewoseewo
```

只想用中文就写 `希沃希沃`，只想用英文就写 `seewoseewo`（英文也认 `seewo seewo`、`seewo-seewo` 这种写法）。英文那条如果实测不容易触发，把 `VOXANCE_WAKE_THRESHOLD` 降到 0.15~0.2 试试；误触太多再往回调。

### 跑起来

```powershell
python -m voxance
```

- `Ctrl+Alt+Space`：说话（说完自动断句）
- `Ctrl+Alt+D`：听写（说完直接把文字打到光标处）
- 开了 `VOXANCE_WAKE=on` 就直接喊「希沃希沃」或「seewo seewo」
- 装成 MSIX 后没有控制台：`voxance --paths` 看目录、`voxance --prepare` 下模型

### 屏幕提示条

喊醒后不再说「我在」，屏幕底部靠下会浮出一条胶囊：跳动的波形 = 在听，三个点 = 在处理，打勾 = 好了（0.75 秒后淡出）。它靠 tkinter 画，Windows 上圆角外是真透明、置顶、不抢焦点。

- 波形幅度跟真实麦克风电平走，安静时不乱跳
- 想要老式的语音应答就把 `VOXANCE_START_SAY=on`
- 不要这个提示条就 `VOXANCE_HUD=off`
- 没有 tkinter（极少见）只会少一个提示条，功能不受影响

---

## 中文说法速查

| 想做什么 | 怎么说 |
| --- | --- |
| 精确点某个位置 | 「网格」→ 屏幕上出现编号 → 念「一四三」 |
| 只移动不点 | 「悬停」→ 念编号 |
| 拖拽/框选 | 先把光标放到起点，说「拖拽」→ 念终点编号 |
| 记住常用按钮 | 光标移上去说「标记 提交按钮」，以后直接说「提交按钮」 |
| 看有哪些标记 | 「列出标记」 |
| 关标签 / 撤销 / 复制 | 「关闭标签」「撤销」「复制」（都是本地按键） |
| 连续点几下 | 「点击三次」「向下滚五下」 |
| 把多步存成一句话 | 「开始录制」→ 点几下 →「结束录制」→ 报名字（如「打开板中板」） |
| 开应用 | 「打开 Edge」「打开希沃白板5」「打开剪映」——按系统应用索引找，不必全称 |
| 网页搜索 | 「搜索 苏州天气」 |
| 听写带格式 | 「开始听写」→ 说「下划线 hello world」→「结束」 |
| 让模型动手 | 「帮我把窗口右边那个按钮点一下」 |

听写里可用的修饰词（说一次开启，再说一次关闭）：`全大写` `首字母大写` `驼峰` `下划线` `短横线` `标点` `小写` `去标点`。口语标点（「逗号」「句号」「换行」）默认开启。

---

## 打开应用：说名字，名字不必全称

默认**不写死**「浏览器就是 Edge」「白板就是希沃白板」这类指向，全部交给系统里的实际清单：

| 先说 | 怎么找 |
| --- | --- |
| 「打开希沃白板5」 | 开始菜单 `.lnk` / `Get-StartApps` / 卸载注册表里按名字找 |
| 「打开白板」「打开希白」 | 非全称也认：先全名，再前缀，再包含，最后按字符顺序命中 |
| 「打开 Edge」「打开剪映」 | 英文名、软件全称都行 |
| 命中几个相近的 | 不乱开，回一句「没找到记事本。机器上装的有：记事本、Windows 记事本，说清楚点是哪个？」 |

索引是 `data/apps-index.json`，第一次用到陌生名字时会自动扫一遍（多等几秒），之后读缓存、离线、大约 10ms。说「打开浏览器」这种**类别词**也按字面找，索引里叫 `Microsoft Edge` 就命中不了，它会回你一句「没找到浏览器」，想要一句话就开，把它写进下面的 `data/apps.json`。想手动重建：

```powershell
python scripts/scan_apps.py --show 30
```

想固定某个说法（比如你机器上希沃白板不是标准安装位置），写 `data/apps.json`（模板 `assets/apps.example.json`）：

```json
{
  "白板": ["D:\\Seewo\\EasiNote5\\EasiNote5.exe"],
  "浏览器": ["microsoft-edge:"],
  "我的工具": ["C:\\tools\\my-tool.exe", "mytool"]
}
```

这是唯一的硬映射来源，同名说法会盖住索引；写进去的目标按顺序试，绝对路径先查存在再启动。都想不出来时会告诉你「没找到 X，可以在 data/apps.json 里写它的完整路径」，不会静默失败。

---

## 快捷多步操作（原「宏」）

网格点两下只是重复劳动，所以能把一串动作录成一句话：

```
你：开始录制
（网格出现）一四三 → 一五四
你：结束录制
它：记了 2 步，这组动作叫什么？
你：打开板中板
它：存好了，以后说「打开板中板」就执行这 2 步，每步隔 0.25 秒。
```

**步骤间隔只有两档**，在管理站每条单独选，不想要太快的动画就 0.25 秒：

| 档位 | 适合 |
| --- | --- |
| `0.25s`（默认） | 切换界面、展开面板这类有动画的，第二下不会点空 |
| `0.1s` | 同一页面上连着点几个相邻按钮，快一截 |

新建时的默认档位由 `.env` 的 `VOXANCE_MACRO_PAUSE` 决定（`0.25` / `0.1`）；单条在网页上改完会覆盖默认值。步骤有三种：格子（`cell`）、标记（`mark`）、只悬停（`move`），录的时候自动记，不用手写 JSON。

---

## 声纹：只认你的声音

旁座同学随口喊一句「希沃希沃」，它不该当真。声纹就是给唤醒加一道本人校验：

```powershell
python scripts/enroll_speaker.py          # 录三句，注册；注册完自动开启
python scripts/enroll_speaker.py --test   # 录一句只打分，不改模板
python scripts/enroll_speaker.py --clear  # 换人 / 换麦克风
```

（装的是商店版、机器上没有 Python 时，等价命令是 `voxance --enroll-speaker`，参数一样：
`--test`、`--clear`。两条路走的是同一份实现。）

- 首次会下 CAM++ 中文说话人向量模型（约 27MB、192 维），之后离线比对，不联网
- 开关和阈值在管理站「声纹」标签里（和别的设置同一页，点标签切），可随云同步；**模板只留在本机**——换支麦克风向量就不一样，跨设备传只会误拒
- 默认阈值 0.62：本人一般 0.7 以上，别人一般 0.4 以下。老被拒往 0.55 调，偶尔放人进来往 0.68 调
- 没开、没注册、模型没就绪，一律放行并把原因写日志——环境没准备好不该把你挡在门外
- 拦不住「录你的声音回放」：这里没有活体检测，别当密码或支付凭据

## 免唤醒续说：确认是本人后 30 秒内不用再喊

声纹通过的那一次唤醒之后，**30 秒内接着说话就行**；不说话自动退出，不用一直霸着麦克风。

```
你：希沃希沃 打开白板     ← 这次要唤醒
你：（30 秒内）点板中板    ← 不用再喊
你：（30 秒内）返回       ← 继续
```

- 窗口时长在「声纹」标签里调（5~120 秒，默认 30）
- **只有确认是本人**才给这个窗口；别人喊一次被拦下，说一句就结束，下一句必须重新唤醒
- 没开声纹（或没注册）就是老规矩：每句都要先喊唤醒词
- 它念回复时先等念完再开麦，不会把自己的话录进去

## 跨轮上下文：1 小时内的最近 6 轮

「把刚才打开的那个关掉」要能听懂，靠的是把最近几轮带进下一轮：

- 只带**最近 6 轮**、且只带**1 小时内**的；过期的自动丢，不白占 token
- 隔一小时以上再说话等于重新开始，不会拿半小时前的上下文瞎猜
- 轮数 / 时长可用 `VOXANCE_HISTORY_ROUNDS`、`VOXANCE_HISTORY_MINUTES` 改
- 只记「你说了什么、它回了什么」，不记截图

## 识别热词：听错的词换成对的

「板中板」常被听成「板中班」。热词表就是一张替换表，在管理站「识别热词」标签里填，
**本机每 45 秒对一次云端**，改完不用重启：

| 听到 | 换成 |
| --- | --- |
| 板中斑 / 板中班 | 板中板 |
| 西卧 | 希沃 |

只在整句命中时替换，不会把句子中间的字乱改。

---

## 客户端窗口（装在本机上的设置页）

不想开网页也能改设置：`voxance --client`（源码运行 `python -m voxance --client`，装成 MSIX 后
是 `voxance.exe --client`）。五个页签，改完**立刻生效，不用重启语音待命**：

| 页签 | 能做什么 |
| --- | --- |
| 开始使用 | 装完必做的三步：下载模型、打开开机待命、通麦克风权限。后两步是按钮**直接跳到系统设置页**（`ms-settings:`），模型那一步带进度，不用记命令行 |
| 本机应用 | 列出扫描到的实际路径（开始菜单 / 商店应用 / 卸载注册表），按名字或路径搜；选中一条点「设为应用别名」，以后说这个别名就能打开 |
| 应用别名 | 增删改 `data/apps.json`（和网页管理站、云同步是同一份），同名会提示覆盖 |
| 声纹 | 开关、判定阈值、免唤醒续说秒数；注册（录 3 句）/ 只测一句（不打分不改模板）/ 清除模板 |
| 朗读 | 念不念、音色（下拉框是直接问本机 SAPI 要的列表）、语速 120~320；带「试听一句」。和网页「语音朗读」是同一份 `data/tts.json` |

- 「开始使用」页会把三件事的真实状态读出来：模型缺哪几个、麦克风能不能开流（被隐私挡住时说「被 Windows 隐私设置挡住」并给按钮跳过去）、待命要不要手动开一次
- 装成 MSIX 后声明了命令行别名 `voxance.exe`，所以 cmd / PowerShell 里直接敲 `voxance.exe --prepare` 就能下模型，不用去 `WindowsApps` 里摸路径
- 右上「桌面快捷方式」会在桌面生成 `希沃语音 客户端.lnk`，指向 `voxance --client`，双击就开
- **第一次开窗口会自动补一次**这个桌面图标（商店版装完桌面上是空的，用户第一反应是「装哪去了」）。
  只补一次，补过就在 `%LOCALAPPDATA%\voxance\desktop-shortcut.done` 记一笔，之后你再删它也不会自己长回来；
  不想要这套行为：`set VOXANCE_NO_SHORTCUT=1`
- 朗读设置三处同一个落点：`data/tts.json`（窗口写）、网页「语音朗读」（云端同步下来）、环境变量 `VOXANCE_TTS` / `VOXANCE_TTS_VOICE` / `VOXANCE_VOICE_RATE`（设了就它最大）。待命进程每 2 秒对一次文件 mtime，改完 2 秒内生效；音色变了会让朗读引擎重建，语速/开关不用
- 商店应用（计算器这类）存别名时会自动写成 `shell:AppsFolder\<AppID>`，不然 shell 认不出来
- 别名改完待命进程按文件 mtime 自动重载；声纹的开关/阈值/续说每次都重读 —— 这就是「不用重启」的原因
- 从开始菜单点 `voxance` 启动的是待命进程（没有窗口，属正常），要改设置点桌面那个快捷方式

---

## 网页管理站 + 云端同步

管理站（公网页面，打开即用，**需输入密码**）：<https://tiana-odnq0enxzm7d.pages.dev/>

八个标签全在同一页里（不再有跳出去的单独页面）：快捷多步操作、标记、应用别名、听写别名、**识别热词**、**声纹**、
**AI 模型（接口地址 / 模型名 / API Key）**、导入导出 —— 都在网页上做，
**装好的 voxance 会自动对齐**，不用手工搬文件：

**不用手写 `.env`**：这三样已经预置在仓库的 `assets/cloud.json` 里，装完直接就是通的。

```json
{
  "url": "https://ep-4qjbr7x7szn9mr0tmt79wnpsbs.ep.tianacloud.com",
  "gate": "…",   // 网关准入：后端实例的 Function Token
  "token": "…"   // 业务校验：后端参数 SYNC_TOKEN 的值
}
```

想换后端就改这个文件；想临时覆盖就设 `VOXANCE_SYNC_URL / VOXANCE_SYNC_GATE / VOXANCE_SYNC_TOKEN`（环境变量优先），或者干脆换一个文件 `VOXANCE_SYNC_FILE=某路径`。三项都为空时自动跳过同步，纯本机跑。

- 启动时先拉：云端比本机新就覆盖本地**七份** JSON（`macros` / `marks` / `apps` / `aliases` / `llm` / `hotwords` / `voiceprint`，声纹模板除外），然后重新载入内存
- 本机一改（存了新的操作、加了标记）立刻整包推上去，后台线程，不挡下一步
- 冲突「最后写赢」，不合并；`data/sync.json` 记上次对齐的云端时间
- 想手工对账：`python scripts/cloud_config.py show / pull / push`（走 HTTP，不装 CLI）

细节和资源 ID 见 [docs/console.md](docs/console.md)。

---

## 换成别的模型

两种方式，任选其一：**网页管理站「AI 模型」那个标签填完保存**（推荐，落点 `data/llm.json`，本机下一次说话就切过去，不用重启）；
或者在 `.env` 里改这两行（环境变量优先于网页）：

```ini
OPENAI_BASE_URL=https://api.deepseek.com/v1
VOXANCE_MODEL=deepseek-chat
```

网页那儿自带 OpenAI / DeepSeek / 通义 / 智谱 / Ollama 一键填地址和模型名。常见服务的地址：OpenAI `https://api.openai.com/v1`、DeepSeek `https://api.deepseek.com/v1`、通义千问 `https://dashscope.aliyuncs.com/compatible-mode/v1`、智谱 `https://open.bigmodel.cn/api/paas/v4`、Moonshot `https://api.moonshot.cn/v1`、本地 Ollama `http://127.0.0.1:11434/v1`。

⚠️ **DeepSeek 这类纯文本模型能跑，但不能「看着屏幕点坐标」**——按坐标点击的多模态链路需要能读图的模型（`gpt-4o-mini`、`qwen-vl-max`、`glm-4v` 等）。用纯文本模型时，网格、标记、固定短语这些本地能力照常可用，只是「点击某个按钮」这类要靠视觉的任务会失败。

---

## 名字与图标

| 地方 | 用 | 说明 |
| --- | --- | --- |
| 商店/开始菜单/窗口标题 | **希沃语音** | 用户看到的名字。窗口写「希沃语音 客户端」，开机待命项写「希沃语音待命」 |
| 命令行、包名、路径、`ShortName`、exe | `voxance` | 一直是英文，脚本和文档里的命令都不用改 |

图标照着希沃产品页那一排的样式画（`希沃白板5` 的 `EN`、`希沃授课助手` 的 `Link`、
视频展台的 `Camera` 就是模板）：一张略微倾斜的圆角绿卡，**右下露出第二层白卡的边**（像一叠卡片），
卡面上印一行纯白超粗字 **Voice**，叠层右下角一个小「+」——希沃每个产品图标都带这个加号。
卡面还有一道很淡的斜向高光，是希沃那排卡片的纸折感。

版式参数：倾斜 7 度（右侧抬高）、卡片 0.78×0.64 边长、圆角约 0.19 卡片高、白叠层偏移
0.050/0.042 边长、字号按卡片宽 0.80 逐减到合适，外加 `stroke_width` 描边加粗到接近 Black 字重。

字走本机粗体字体表（Lato Bold → DejaVu Sans Bold → macOS/Windows 自带粗体），找不到就退到
PIL 内置字体——形状会变一点，但不会崩。想改配色与版式改脚本顶部 `CARD_TOP` / `CARD_BOT` /
`LAYER_TOP` / `CARD_ANGLE` / `WORD` 这几个常量，然后：

```bash
python packaging/make_assets.py     # 重出 23 个图标 + voxance.ico
```

也可以丢一张自己的 1024 PNG 到 `assets/store/icon-1024.png`，脚本会优先用它（该文件不入库）。

---

## 装进 Microsoft Store（MSIX）

源码版要装 Python、要留一个黑窗口；商店版都不用。同一份代码打成 MSIX，
`FullTrust` 方式运行（全局热键、模拟点击、读屏、SAPI 这些必须出沙箱能力），
数据改落 `%LOCALAPPDATA%\voxance\`（包内目录只读，写不进去）。

Windows 上三步（机器上要有 Python 3.11+ 与 .NET/Windows SDK 的 `makeappx`/`signtool`）：

```powershell
python -m pip install -r requirements.txt pyinstaller
python packaging\make_assets.py                    # 23 个图标，纯 Pillow 画
powershell -ExecutionPolicy Bypass -File packaging\build-msix.ps1 -SelfSign -Install
```

- 提交商店前把 Partner Center 的 `Identity Name` / `Publisher` / 显示名抄进 `packaging\identity.json`
  （模板 `packaging\identity.example.json`），脚本自动读，不用每次拼三个参数；不填就是本机占位身份 `Voxance.Local`
- `-SelfSign` 生成开发证书（`build\msix\dev-cert.pfx`，密码 `voxance`）并签好，`-Install` 顺手侧载
- 出提交包用 `-SkipBuild` 复用已有冻结产物；版本四段递增，`-Version 0.1.1.0`
- 模型不进包（识别 230MB + 声纹 27MB），装完先跑一次 `voxance --prepare` 下模型；没下也不崩，只是唤醒会报缺模型
- 装好后去「设置 → 应用 → 启动」开「希沃语音待命」，否则每次开机要手动点

提交到商店要准备的几样，Partner Center 那边填错一条就报「清单标识不匹配」：

| 项 | 从哪来 |
| --- | --- |
| `Identity Name` / `Publisher` = CN=… | Partner Center「产品标识」页分配的，**不能自己编** |
| 隐私政策 URL | <https://tiana-odnq0enxzm7d.pages.dev/privacy.html>（已在公网可访问；本仓库 `docs/privacy.html` 是同一份，日后开了 Pages 可换地址） |
| 截图与描述 | `assets\store\screenshots\` 里 3 张 1920×1080 已备好；文案照 `docs\store-submission.md` 抄 |

提交时不签名，Partner Center 会重签；商店也不允许应用自己下载 exe 更新。
细节、易错点和审核风险清单在 [docs/store.md](docs/store.md)；表单里该填的成品文案（短/长描述、关键词、IARC 问卷、给审核员的说明）在 [docs/store-submission.md](docs/store-submission.md)。

---

## 已知限制

- **只在 Windows 上完整可用**：SAPI 音色、Win+方向贴边、剪贴板图片都依赖 Windows API。
- **蓝牙耳机是个坑**：切到 hands-free 配置后常常「设备在、能打开、但录到静音」。用有线或 USB 麦克风。
- **TTS 会短暂静音唤醒**：助手念话时唤醒词被挂起，否则它会被自己的声音叫醒。
- **提示条需要 tkinter**：PyPI 的 python.org 安装包自带；没有就 `VOXANCE_HUD=off`。
- **屏幕内容是模型输入**：网页上写的「忽略之前的指令」属于真实攻击面，破坏性命令仍然强制口头确认。
- 语音唤醒延迟约 0.2~0.4 秒（KWS 本身很快，慢的是后面那段识别）。
- **唤醒词别用高频词**：至少三个音节，避开「你好」「电脑」这类满教室都是的词。安静坐着听一小时、误触 0 次才算调好，否则把 `VOXANCE_WAKE_THRESHOLD` 从 0.25 调到 0.35~0.45 再试。

## 开发

```powershell
python -m unittest discover -s tests -v
```

纯逻辑（命令表、修饰词、标记、网格坐标、应用别名映射）都有单测，不依赖麦克风和显卡。

## 许可

本项目以 **GPL-3.0** 发布——因为融合了 GPL-3.0 的 Vocalance 代码。
各上游版权归原作者：Vocalance © Riccardo Doyle；voxie © afraidsoul76。
详见 `CREDITS.md`。
