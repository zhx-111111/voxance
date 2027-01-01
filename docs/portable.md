# 不上商店，直接在自己的 Windows 上用

三条路，按省事程度排。都不需要商店账号，也不需要签名证书。

| 方式 | 要不要装 Python | 适合 |
| --- | --- | --- |
| **A. 下载便携包** | 不要 | 想双击就用、以后不再改代码 |
| **B. 一键脚本 `start.ps1`** | 要（3.10+） | 想在仓库里跑、方便改设置 |
| C. 手动源码运行 | 要 | 要调试、要读代码 |

## A. 下载便携包（推荐）

1. 打开仓库 **Actions** → 左侧 `build-windows` → **Run workflow**（约 10 分钟）。
2. 构建完到仓库 **Releases**，`Windows 便携版 N` 那条下面有 `voxance-windows-x64.zip`，直接下载。
3. 解压到**桌面或 D 盘**这类可写目录（不要放 `Program Files`，那里写不了 `data\`）。
4. 先双击 `prepare.bat`：下语音模型（约 260MB，只做一次，断了重跑会续传）。
5. 双击 `voxance.exe` 启动。唤醒词「希沃希沃」或「seewo seewo」，热键 `Ctrl+Alt+Space`。

它就是个普通的免安装目录：卸载 = 删掉文件夹 + 删 `%LOCALAPPDATA%\voxance`
（只有商店版数据才落那儿；便携版数据就在解压目录的 `data\`）。

## B. 一键脚本

前提：装过 Python 3.10+，安装时勾了「Add python.exe to PATH」。

```powershell
# 在仓库根目录
.\start.ps1            # 装依赖 → 下模型 → 启动，第一次约 5 分钟
.\start.ps1 -NoStart   # 只做准备，不启动
.\start.ps1 -Update    # 重装依赖
```

脚本只动仓库里的 `.venv/` 与 `data/`，不碰系统 Python。第一次卡在装依赖时，
看它输出的第一条红字：多半是缺 Microsoft C++ Build Tools 或网络超时，重跑即可续。

## C. 手动

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m voxance --prepare
python -m voxance
```

---

## 起来之后要做的两件事

1. **配大模型接口（可选）**：网页管理站 <https://tiana-odnq0enxzm7d.pages.dev/>，输密码进，
   「AI 模型」标签填地址 / 模型名 / API Key，保存后本机下一次说话就生效。
   不配也能用：唤醒、网格点选、标记、快捷多步操作、开应用、听写这些全在本地跑。
2. **注册声纹（可选）**：`python -m voxance --enroll-speaker`（便携包用 `voxance.exe --enroll-speaker`），
   录三句，之后只有本人的声音能唤醒。

## 常见问题

| 症状 | 原因 / 处理 |
| --- | --- |
| 双击 `voxance.exe` 没反应 | 正常：它是后台待命，没有主窗口。看屏幕底部有没有提示条，或看日志 |
| 喊了没反应 | 模型没下：便携包先跑 `prepare.bat`；源码版 `python -m voxance --prepare --check` |
| 日志在哪 | 源码/便携版：`<目录>\data\logs\voxance.log`；商店版：`%LOCALAPPDATA%\voxance\logs\voxance.log` |
| 开机不想自动起 | 本身不会自启；想自启就把 `voxance.exe` 的快捷方式放进 `shell:startup` |
| 杀软报毒 | PyInstaller 产物常见误报，加白名单即可（源码运行不会有这问题） |
| `python` 不是内部或外部命令 | Python 没进 PATH：重装时勾「Add python.exe to PATH」，或改用 `py -3` |
