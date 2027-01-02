# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：产出 onedir 目录，交给 build-msix.ps1 装进 MSIX。

为什么用 onedir 而不是 onefile：onefile 每次启动都要把几百 MB 解到临时目录，
而这是个常驻的唤醒词监听进程，启动必须秒开；MSIX 里临时目录的写入也更容易被拦。

用法（Windows）：
    pyinstaller packaging/voxance.spec --noconfirm --clean ^
        --distpath build/dist --workpath build/work

需要控制台看日志时先设 VOXANCE_CONSOLE=1，产物就是带控制台的 exe。
"""
import os
from pathlib import Path

# SPECPATH 是 spec 所在目录（packaging/），不是仓库根。
# 早前在这里多取了一层 parent，entry.py 会被找成 <repo>/entry.py，冻结直接失败。
ROOT = Path(SPECPATH).resolve()                 # packaging/
PROJECT = ROOT.parent                           # 仓库根

# 只读资源整体带进包：无秘密的 assets/cloud.json 示例、唤醒词、配置模板。
datas = [(str(PROJECT / "assets"), "assets")]

# 这些包靠动态 import 或平台分支才被用到，静态分析抓不到，必须手写
hiddenimports = [
    "sherpa_onnx",
    "sherpa_onnx.lib",
    "faster_whisper",
    "ctranslate2",
    "tokenizers",
    "sounddevice",
    "pyautogui",
    "pygetwindow",
    "mss",
    "pyperclip",
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pyttsx3.drivers",
    "pyttsx3.drivers.sapi5",
    "uiautomation",
    "win32com.client",
    "pythoncom",
    "pywintypes",
    # HUD 与网格是 tkinter 画的，冻结后必须显式声明，否则商店版没有提示条
    "tkinter",
    "tkinter.ttk",
    "voxance.ui_kit",
    "voxance.client.core",
    "voxance.client.tabs.setup",
    "voxance.client.tabs.apps",
    "voxance.client.tabs.aliases",
    "voxance.client.tabs.tts",
    "voxance.client.tabs.commands",
    "voxance.client.tabs.voice",
    "voxance.client.tabs.health",
    "cryptography.hazmat.primitives.serialization",
    "cryptography.hazmat.primitives.asymmetric.rsa",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageTk",
]

# 明确排除：测试、绘图、notebook 系，能省几十 MB 且都会让启动更慢
excludes = [
    "tests",
    "pytest",
    "matplotlib",
    "pandas",
    "IPython",
    "notebook",
    "jupyter",
    "setuptools",
    "pip",
]

a = Analysis(
    [str(ROOT / "entry.py")],
    pathex=[str(PROJECT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

_icon = ROOT / "msix" / "Assets" / "voxance.ico"

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="voxance",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # 商店版不能弹黑框：一个常驻的语音助手每次启动闪一下控制台是不能接受的。
    # 需要看日志就设 VOXANCE_CONSOLE=1 重新打包。
    console=bool(os.environ.get("VOXANCE_CONSOLE", "").strip() not in ("", "0")),
    disable_windowed_traceback=False,
    icon=str(_icon) if _icon.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="voxance",
)
