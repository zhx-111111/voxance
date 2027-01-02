# 装进微软商店（MSIX）

目标：把 voxance 打成 `.msix` 提交到 Microsoft Store，用户从商店装、从开始菜单启动、
能开机待命，同时不破坏本机原有的「源码直接跑」那条路。

## 一、为什么是「PyInstaller + MSIX + FullTrust」这条路

商店不收 Python 源码，也不收「先装 Python 再 pip」这种安装方式。等价链条是：

```
voxance 的 Python 代码
   └─ PyInstaller（onedir）→ voxance.exe + 一堆 dll
        └─ 装进 MSIX 包（EntryPoint = Windows.FullTrustApplication）
             └─ Partner Center 上传
```

三个关键取舍：

| 取舍 | 为什么 |
| --- | --- |
| **onedir 而不是 onefile** | onefile 每次启动都要把几百 MB 解到临时目录。这是常驻的唤醒词监听进程，启动必须秒开；MSIX 里对临时目录的写入也更容易被拦 |
| **FullTrust，不是 UWP 沙箱** | 全局热键、模拟点击、读屏幕、SAPI 朗读都必须在包外权限下做。UWP 沙箱里做不了这些 |
| **模型不进包** | 识别 230MB、声纹 27MB。塞进包会让安装包几百 MB，审核和下载都变难。程序本身懒加载，模型缺失也能启动，只是喊不应——所以给了 `--prepare` 显式下载 |

**包里只读**这件事最容易踩：`data/` 下的标记、多步操作、声纹模板、模型缓存全都写不进去
（Windows 会把写入静默重定向到 VirtualStore，找都找不着）。所以路径判定集中在
`voxance/paths.py` 一个地方：

| 运行方式 | data 落在 |
| --- | --- |
| 源码运行 | 仓库里的 `data/` |
| 普通 exe | exe 旁边的 `data/` |
| **MSIX 里运行** | **`%LOCALAPPDATA%\voxance\data`** |

`VOXANCE_DATA_DIR` 永远最优先，排障时可以指到别处。

## 二、前置条件

- Windows 10 2004（19041）或更高，x64
- Python 3.10+，已 `pip install -r requirements.txt pyinstaller`
- **Windows SDK**：安装时勾上 MSIX 打包组件，拿到 `makeappx.exe` 和 `signtool.exe`
  （路径一般是 `C:\Program Files (x86)\Windows Kits\10\bin\<版本>\x64\`；脚本会自动找最新一版）
- **Partner Center 账号**：跟 Edge 扩展上架用的是同一个账号，不用另注册

## 三、第一步：先在本机跑通（不碰商店）

```powershell
# 打包 + 自签 + 直接装上（脚本第一步会先出图标）
.\packaging\build-msix.ps1 -SelfSign -Install
```

图标不是仓库里的二进制：`packaging\make_assets.py` 用纯 Pillow 画出 23 张（44/150/310/310×150/620×300/50 及各
scale-200、targetsize 变体，外加 7 尺寸 `.ico`），配色和线条在脚本顶部几个常量里，改完重跑即可。
想换成自己的品牌图，把 PNG 放到 `assets\store\icon-1024.png`（透明底、正方形），脚本会优先用它——
这个路径在 `.gitignore` 里，不会误提交。

侧载第一次会失败，报 `0x800B0109`：自签证书还没被信任。用**管理员** PowerShell 跑一次：

```powershell
Import-Certificate -FilePath .\build\msix\dev-cert.cer -CertStoreLocation Cert:\LocalMachine\Root
```

装好之后，按顺序验四件事：

```powershell
# 1. 目录对不对（第一条排障命令）
& "$env:LOCALAPPDATA\Microsoft\WindowsApps\voxance.exe" --paths

# 2. 把模型下下来（约 230MB，只做一次）
voxance.exe --prepare

# 3. 打开客户端窗口：看本机应用路径、把某条路径设成别名、设声纹
voxance.exe --client

# 4. 不想开窗口时，声纹也能纯命令行注册
voxance.exe --enroll-speaker
```

- 日志在 `%LOCALAPPDATA%\voxance\logs\voxance.log`（商店版没有控制台，**所有输出都在这**）
- 开机待命默认是**关**的（商店不允许装完就静默自启），要开：

  ```powershell
  Get-StartApps | Select-String voxance     # 确认已注册
  ```

  或者去「设置 → 应用 → 启动」里把「希沃语音待命」打开。

## 四、第二步：出提交包

先到 Partner Center 建一个应用、**保留名称**，然后在「产品标识」页抄三个值：

| Partner Center 字段 | 对应参数 | 说明 |
| --- | --- | --- |
| Package/Identity/Name | `-IdentityName` | 形如 `12345ABCDE.voxance` |
| Package/Identity/Publisher | `-Publisher` | `CN=` 开头的一长串，**照抄，别手打** |
| Publisher display name | `-PublisherDisplayName` | 发行方显示名 |

这三个值手打最容易出错，而报错只说「标识不匹配」，看不出错在哪。所以可以先只抄一次：

```powershell
# 1. 复制模板，把三个值填进去（这个文件在 .gitignore 里，不会误提交）
Copy-Item packaging\identity.example.json packaging\identity.json
# 2. 之后每次出包都不用再传身份参数，脚本自动读它
.\packaging\build-msix.ps1 -Version 1.0.0.0
```

或者不用文件、直接传参：

```powershell
.\packaging\build-msix.ps1 -Version 1.0.0.0 `
    -IdentityName 12345ABCDE.voxance `
    -Publisher "CN=0A1B2C3D-1111-2222-3333-444455556666" `
    -PublisherDisplayName "zhx"
```

脚本开头会打印「身份来源」：写的是 `identity.json` 就说明读到了，写「参数」则是用命令行传的。

产物：`build\msix\voxance_1.0.0.0_x64.msix`。**提交商店不用自己签名**，Partner Center 会重签。

版本号：四段，每次提交必须比上次大，否则被拒。

## 五、第三步：商店表单填什么

完整的成品文案（短/长描述、关键词、IARC 问卷、给审核员的说明）在 `docs/store-submission.md`，
这里只列要填哪些项：

| 表单项 | 这里该填什么 |
| --- | --- |
| 类别 | 生产力 / 实用工具 |
| 短描述 | 一句话：喊「希沃希沃」就能点按钮、开应用、按坐标操作桌面 |
| 长描述 | 分点写：唤醒词免训练、识别在本机、网格点选、快捷多步操作、声纹、可选云同步 |
| 截图 | 至少 1 张，1366×768 或 1920×1080，PNG；`assets\store\screenshots\` 下已有 3 张 1920×1080 |
| 隐私政策 | 必须有公网 URL：<https://tiana-odnq0enxzm7d.pages.dev/privacy.html>（已上线，同一份也是本仓库 `docs/privacy.html`，日后开了 Pages 可换成 zhx-111111.github.io 那个） |
| 支持联系方式 | 邮箱或仓库 Issues 页 |
| 年龄分级 | IARC 问卷；这类工具通常落 3+ |
| 系统要求 | Windows 10 版本 2004（19041）及以上、x64 |
| 价格 | 免费 |
| **产品声明** | 勾「访问麦克风」并说明：常驻监听仅用于唤醒词与语音指令；识别在本机完成 |

## 六、审核风险清单（针对这个应用的具体项）

按"最可能被卡"排序，每条都给了应对：

1. **首次启动没反应** —— 模型没下，喊不应。审核员点开就以为坏了。
   应对：描述里第一段写「首次运行先开设置窗口（`voxance.exe --client`），在「开始使用」页点
   『下载识别模型』」——这条是给审核员最省事的路，点一次按钮就走完，不用碰命令行；
   命令行等价物 `voxance.exe --prepare`（清单里已声明 `appExecutionAlias`，cmd 里直接能敲）；
   `_banner()` 会在日志里提示模型缺失；模型下载失败是降级而不是崩溃（已核过 `ensure_*` 返回 None 的路径）。
2. **麦克风常驻** —— 会触发隐私问询。应对：隐私政策写清「音频不出本机、不落盘、不上传」，
   只有转成文字后才发给用户自己配置的模型接口。
3. **读屏幕 + 模拟点击** —— 容易被当成自动化黑产。应对：描述里明确是「辅助使用者操作自己的电脑」，
   所有点击/输入都由使用者的语音指令触发，没有后台静默采集。
4. **开机自启** —— 清单里 `startupTask Enabled="false"`，由用户在系统设置里自己打开；
   审核若仍追问，用 `-NoStartupTask` 出个不带自启的包。
5. **自更新** —— 商店禁止应用自己下载 exe 替换自身。voxance 没有自更新，满足。
6. **FullTrust 申请理由** —— 全局热键、模拟点击、SAPI 都依赖它，写进声明里。
7. **包体积 / 审核环境网络** —— 模型不进包已经规避了大头；审核机上没模型也能启动。
8. **「看不出是个应用」** —— 从开始菜单点开是待命进程，没有窗口，容易被判「点了没反应」。
   应对：描述里写「设置界面：`voxance.exe --client`」，并在「Notes for certification」里
   给审核员这条命令；窗口首个页签「开始使用」就把三件事摆出来（模型状态、待命开关、麦克风状态），
   比日志更能说明它在干活。
9. **首次开窗自动建桌面图标** —— 商店政策不禁止，但要能解释：只在第一次开设置窗口时建
   `希沃语音 客户端.lnk`，指向应用自己的 exe，不写注册表、不驻留；用户删掉后不会自动重建
   （marker 记在 `%LOCALAPPDATA%\voxance\desktop-shortcut.done`），也能用 `VOXANCE_NO_SHORTCUT=1` 关掉。
10. **待命要用户在系统里自己开** —— 清单 `startupTask Enabled="false"`，商店规则不允许替用户开。
   应对：客户端「开始使用」第 2 行有按钮，直接 `ms-settings:startupapps` 跳到系统设置的开机启动页，
   旁边给出「要在列表里找到『希沃语音』并打开」的原话，用户不用自己在一堆设置项里找。
11. **麦克风权限** —— Windows 隐私设置挡住时，录音会直接失败（错误码 -9999 / access denied）。
   应对：客户端「开始使用」第 3 行先 `mic_status()` 真开 0.16 秒流探一次，判 `blocked` 就写
   「被 Windows 隐私设置挡住」并给按钮跳 `ms-settings:privacy-microphone`；
   「Notes for certification」里写一句：审核机若禁用麦克风，请在设置里为本应用打开。

## 七、常见错误

| 症状 | 原因 |
| --- | --- |
| `0x800B0109` | 自签证书没进「受信任的根证书颁发机构」，见第三节 |
| Partner Center：标识不匹配 | `-IdentityName` / `-Publisher` 和保留名称页上的值不一致 |
| MakeAppx：`The specified image file is invalid` | 某张图的尺寸不对。跑 `python packaging/make_assets.py` 重新生成；`tests/test_msix.py` 会提前卡住这类错误 |
| 装上了但一启动就退出 | 看 `%LOCALAPPDATA%\voxance\logs\voxance.log`；多半是冻结时漏了 hiddenimport |
| 数据写不进去 / 声纹注册报 PermissionError | 路径判定退回了包目录；`--paths` 看 `data_dir` 是不是还在安装目录下 |
| 喊不应、日志里没识别 | 模型没下：`voxance --prepare --check` |

## 八、升级流程

```powershell
# 1. 改 voxance/__init__.py 的 __version__
# 2. 重跑（Version 不传就读 __version__；身份默认读 packaging\identity.json）
.\packaging\build-msix.ps1
# 3. 上传新的 .msix，Store 侧版本必须递增
```

## 九、这一轮没验证的部分（如实列出）

- **本仓库的沙箱是 Linux**，跑不了 PyInstaller，也跑不了 `makeappx`。所以：
  真正出 exe、出 msix、装机和侧载这几步必须在你的 Windows 上跑一遍才算通。
- `hiddenimports` 是照代码里的动态 import 写的，**真机第一次冻结极可能还缺一两项**
  （典型是 `pyttsx3` 的 SAPI 驱动、`uiautomation` 的 comtypes 缓存）。崩了就看日志里的
  `ModuleNotFoundError`，把模块名加到 `packaging/voxance.spec` 的 hiddenimports 再打一次。
- 商店表单的字段名以 Partner Center 实际页面为准（它会改版），本文件写的是含义不是按钮位置。
