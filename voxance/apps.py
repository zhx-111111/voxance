"""应用启动：中文口头说法 -> 真正要开的东西。

这里只做三件事，**默认不带任何「浏览器=Edge」「白板=希沃白板」这类硬编码指向**：

  1. 读用户自己写的 data/apps.json（说法 -> 目标列表），这是唯一确定的映射来源
  2. 候选里凡是绝对路径（支持 %ProgramFiles% 这类变量）就检查存在性，存在才开
  3. 剩下的是可执行名或协议（notepad、microsoft-edge:），交给 cmd start；中文裸名不交给
     shell（只会弹搜索框），直接落到系统应用索引
  4. 以上都没命中（「希沃白板5」「剪映」「几何画板」），按名字在系统应用索引里模糊找，
     非全称也认：「白板」-> 希沃白板5
  5. 全失败给一句人话，而不是静默失败

想让某个说法固定指向某个程序，就写 data/apps.json（模板 assets/apps.example.json）：

    {
      "白板": ["D:\\\\Seewo\\\\EasiNote5\\\\EasiNote5.exe"],
      "浏览器": ["microsoft-edge:"],
      "我的工具": ["C:\\\\tools\\\\x.exe"]
    }
"""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import subprocess
from pathlib import Path

from . import index as appindex

log = logging.getLogger("voxance.apps")

# 每个条目的 targets 顺序就是尝试顺序：
#   带盘符/变量的绝对路径 -> 检查存在再启动（最可靠）
#   裸名字（notepad、msedge）或协议（microsoft-edge:）-> 交给 start
APPS: dict[str, dict] = {
    "chrome": {
        "label": "Chrome",
        "aliases": ("谷歌浏览器", "chrome", "谷歌"),
        "targets": (
            r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
            r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
            r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
            "chrome",
        ),
    },
    "notepad": {
        "label": "记事本",
        "aliases": ("记事本", "notepad", "文本编辑器"),
        "targets": ("notepad",),
    },
    "calc": {
        "label": "计算器",
        "aliases": ("计算器", "calculator", "calc"),
        "targets": ("calc",),
    },
    "paint": {
        "label": "画图",
        "aliases": ("画图", "mspaint", "画板"),
        "targets": ("mspaint",),
    },
    "explorer": {
        "label": "资源管理器",
        "aliases": ("资源管理器", "文件管理器", "我的电脑", "此电脑", "explorer"),
        "targets": ("explorer",),
    },
    "settings": {
        "label": "设置",
        "aliases": ("设置", "系统设置", "settings"),
        "targets": ("ms-settings:", "control"),
    },
    "taskmgr": {
        "label": "任务管理器",
        "aliases": ("任务管理器", "taskmgr"),
        "targets": ("taskmgr",),
    },
    "terminal": {
        "label": "终端",
        "aliases": ("终端", "命令行", "cmd", "powershell", "黑窗口"),
        "targets": ("wt", "powershell", "cmd"),
    },
    "vscode": {
        "label": "VS Code",
        "aliases": ("代码编辑器", "vscode", "vs code", "code"),
        "targets": (
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            "code",
        ),
    },
    "wechat": {
        "label": "微信",
        "aliases": ("微信", "wechat", "weixin"),
        "targets": (
            r"%ProgramFiles(x86)%\Tencent\WeChat\WeChat.exe",
            r"%ProgramFiles%\Tencent\WeChat\WeChat.exe",
            r"%ProgramFiles%\Tencent\Weixin\Weixin.exe",
            "WeChat",
        ),
    },
    "qq": {
        "label": "QQ",
        "aliases": ("qq", "扣扣"),
        "targets": (
            r"%ProgramFiles%\Tencent\QQNT\QQ.exe",
            r"%ProgramFiles(x86)%\Tencent\QQ\Bin\QQ.exe",
            "QQ",
        ),
    },
    "dingtalk": {
        "label": "钉钉",
        "aliases": ("钉钉", "dingtalk", "dingding"),
        "targets": (
            r"%ProgramFiles(x86)%\DingDing\main\current\DingTalk.exe",
            r"%ProgramFiles%\DingDing\main\current_new\DingTalk.exe",
            "DingTalk",
        ),
    },
    "wps": {
        "label": "WPS",
        "aliases": ("wps", "wps文字", "wps表格", "wps演示"),
        "targets": (
            r"%ProgramFiles(x86)%\Kingsoft\WPS Office\ksolaunch.exe",
            r"%ProgramFiles%\Kingsoft\WPS Office\ksolaunch.exe",
            r"%LOCALAPPDATA%\Kingsoft\WPS Office\ksolaunch.exe",
            "wps",
        ),
    },
    "word": {
        "label": "Word",
        "aliases": ("word", "文档", "word文档"),
        "targets": ("winword",),
    },
    "excel": {
        "label": "Excel",
        "aliases": ("excel", "表格", "电子表格"),
        "targets": ("excel",),
    },
    "ppt": {
        "label": "PowerPoint",
        "aliases": ("ppt", "幻灯片", "powerpoint"),
        "targets": ("powerpnt",),
    },
    "music": {
        "label": "网易云音乐",
        "aliases": ("网易云", "网易云音乐", "音乐播放器", "cloudmusic"),
        "targets": (
            r"%ProgramFiles(x86)%\Netease\CloudMusic\cloudmusic.exe",
            r"%ProgramFiles%\Netease\CloudMusic\cloudmusic.exe",
            "cloudmusic",
        ),
    },
}

_VAR_RE = re.compile(r"%([^%]+)%")
_NORM_RE = re.compile(r"[\s\-_]+")


def norm(text: str) -> str:
    """口头说法归一化：小写、去空格/连字符/下划线。"""
    return _NORM_RE.sub("", (text or "").strip().lower())


def expand(path: str) -> str:
    """展开 %VAR%（不依赖 Windows，Linux 上也能测）。变量缺失时原样保留。"""
    s = os.path.expandvars(path) if os.name != "nt" else path

    def sub(m: re.Match[str]) -> str:
        return os.environ.get(m.group(1), m.group(0))

    return _VAR_RE.sub(sub, s)


def looks_like_path(cand: str) -> bool:
    if cand.lower().startswith("shell:") or "://" in cand:
        # shell:AppsFolder\... 和 https://... 都不是文件路径，别拿去 stat
        return False
    if "%" in cand:
        return True
    return "\\" in cand or "/" in cand or cand.lower().endswith(".exe")


def build_table(user: dict[str, list[str]] | None = None) -> dict[str, tuple[str, tuple[str, ...]]]:
    """归一化说法 -> (显示名, 候选列表)。用户表后写，覆盖同名说法。"""
    table: dict[str, tuple[str, tuple[str, ...]]] = {}
    for app in APPS.values():
        for alias in app["aliases"]:
            table[norm(alias)] = (app["label"], tuple(app["targets"]))
    for alias, targets in (user or {}).items():
        t = (targets,) if isinstance(targets, str) else tuple(targets)
        if not t:
            continue
        label = alias.strip() or Path(expand(t[0])).stem
        table[norm(alias)] = (label, t)
    return table


_USER: dict[str, list[str]] = {}
_USER_PATH: Path | None = None
_USER_MTIME: float = -1.0


def _load_fresh(path: Path) -> dict[str, list[str]]:
    """装一次，并记住文件的 mtime —— 之后靠它判断要不要重读。"""
    global _USER, _USER_PATH, _USER_MTIME
    _USER = load_user(Path(path))
    _USER_PATH = Path(path)
    try:
        _USER_MTIME = _USER_PATH.stat().st_mtime
    except OSError:
        _USER_MTIME = 0.0
    return _USER


def install_user(path: Path) -> dict[str, list[str]]:
    """由 app 启动时调用：把 data/apps.json 装进模块级缓存，所有启动路径共用。"""
    return _load_fresh(path)


def user_table() -> dict[str, list[str]]:
    """别名表。客户端窗口或网页改过 apps.json（mtime 变了）就重载，不用重启待命进程。"""
    p = _USER_PATH
    if p is not None:
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime != _USER_MTIME:
            log.info("应用别名有改动，重新载入 %s", p)
            _load_fresh(p)
    return _USER


def load_user(path: Path) -> dict[str, list[str]]:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                # 以 "_" 开头的键当注释（模板里的 _说明），不当别名
                clean = {k: v for k, v in data.items() if not str(k).startswith("_")}
                log.info("已载入自定义应用 %d 条", len(clean))
                return clean
    except Exception as e:
        log.warning("读 %s 失败：%s", path, e)
    return {}


def describe(user: dict[str, list[str]] | None = None) -> str:
    """给系统提示词用的一句话清单。"""
    names = sorted({label for label, _ in build_table(user if user is not None else _USER).values()})
    return ("、".join(names)
            + "。清单外的软件也可以直接说名字，会按开始菜单和商店应用自动查找")


def lookup(name: str, user: dict[str, list[str]] | None = None) -> tuple[str | None, tuple[str, ...]]:
    table = build_table(user if user is not None else user_table())
    hit = table.get(norm(name))
    if hit:
        return hit
    return None, ()


def _start_path(path: str, plat: str) -> bool:
    try:
        if plat == "Windows":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.Popen([path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        log.warning("启动 %s 失败：%s", path, e)
        return False


def _start_bare(cand: str, plat: str) -> bool:
    """裸可执行名或协议，交给 shell 的 start。中文说法直接放弃，留给应用索引。"""
    if plat == "Windows" and not cand.isascii():
        # 「cmd start 白板」只会弹出搜索框/商店，什么也开不了，别浪费时间
        return False
    try:
        if plat == "Windows":
            # 三个流都给 DEVNULL：`start` 起来的 GUI 进程会继承管道句柄，
            # 用 capture_output 时 reader 线程等不到 EOF，communicate 的 timeout 也救不回来
            # （Windows CI 上实测卡死 5 分钟以上）。
            res = subprocess.run(["cmd", "/c", "start", "", cand],
                                 stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 timeout=10)
            if res.returncode != 0:
                log.warning("start %s 返回 %s", cand, res.returncode)
                return False
            return True
        import shutil

        exe = shutil.which(cand)
        if not exe:
            return False
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        log.warning("启动 %s 失败：%s", cand, e)
        return False


def _start_shell(uri: str, plat: str) -> bool:
    """shell:AppsFolder\\<AppID> 这类目标交给 explorer，别当路径去 stat。"""
    if plat != "Windows":
        log.info("%s 是 shell 目标，只能在 Windows 上开", uri)
        return False
    try:
        subprocess.Popen(["explorer.exe", uri],
                         stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        log.warning("启动 %s 失败：%s", uri, e)
        return False


def launch(name: str, user: dict[str, list[str]] | None = None,
           plat: str | None = None) -> tuple[str, bool]:
    """打开 name 指向的应用。返回 (给用户念的话, 是否成功)。"""
    plat = plat or platform.system()
    label, targets = lookup(name, user)
    candidates = targets or (name.strip(),)
    if not candidates or not candidates[0]:
        return "没说是哪个应用。", False

    for cand in candidates:
        expanded = expand(cand)
        if expanded.lower().startswith("shell:"):
            if _start_shell(expanded, plat):
                return f"开了{label or expanded}。", True
            continue
        if looks_like_path(expanded):
            if Path(expanded).exists():
                if _start_path(expanded, plat):
                    return f"开了{label or Path(expanded).stem}。", True
            continue
        if _start_bare(expanded, plat):
            return f"开了{label or expanded}。", True

    # 别名表没命中（或命中但启动失败）：查系统应用索引。
    # 「打开剪映」这类没登记过的名字全靠这一层，说非全称也能摸到。
    try:
        hit, cands = appindex.resolve(name)
    except Exception as e:
        log.debug("应用索引不可用：%s", e)
        hit, cands = None, []
    if hit:
        msg, started = appindex.start(hit, plat)
        if started:
            return f"{msg}。", True
        log.warning(msg)
    if cands:
        return (f"没找到{label or name}。机器上装的有：{appindex.describe(cands)}，"
                f"说清楚点是哪个？"), False

    tried = "、".join(expand(c) for c in candidates[:3])
    log.info("没找到可启动的目标：%s", tried)
    return (f"没找到{label or name}。可以在 data/apps.json 里写它的完整路径。", False)
