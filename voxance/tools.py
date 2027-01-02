"""桌面工具集 + OpenAI 工具声明。

命名对齐 voxie 的做法（看得懂的短名），参数尽量扁。每个工具返回 (结果文本, 是否成功)。

坐标系：对外用真实屏幕像素坐标；如果模型是在缩过的截图上估的，可以用 scale 换算。
"""
from __future__ import annotations

import io
import json
import logging
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

log = logging.getLogger("voxance.tools")

IS_WINDOWS = platform.system() == "Windows"

# 危险命令关键词：这一层挡住明显的自毁动作，真正的确认交给 LLM 层
DANGER = (
    "rm -rf", "del /f", "del /q", "rd /s", "format ", "diskpart", "reg delete",
    "bcdedit", "vssadmin", "cipher /w", "shutdown", "taskkill /f",
    "curl ", "invoke-webrequest", "wget ", "| sh", "| bash",
)


def screen_size() -> tuple[int, int]:
    try:
        from PIL import ImageGrab

        return ImageGrab.grab().size
    except Exception:
        pass
    try:
        import pyautogui

        s = pyautogui.size()
        return int(s.width), int(s.height)
    except Exception:
        return 1920, 1080


def grab_screen() -> np.ndarray | None:
    """抓全屏，返回 HxWx3 RGB。"""
    try:
        import mss
        from PIL import Image

        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[1])
            return np.asarray(Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"))
    except Exception as e:
        log.warning("截屏失败: %s", e)
        return None


def encode_jpeg(image: np.ndarray, max_side: int = 1280, quality: int = 70) -> bytes | None:
    """缩到 max_side 再编码成 jpeg，控 token 也控带宽。"""
    try:
        from PIL import Image

        img = Image.fromarray(image if image.ndim == 3 else image[..., None].repeat(3, 2))
        w, h = img.size
        scale = min(1.0, max_side / max(w, h))
        if scale < 1.0:
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()
    except Exception as e:
        log.warning("编码截图失败: %s", e)
        return None


def screenshot_jpeg() -> bytes | None:
    shot = grab_screen()
    return encode_jpeg(shot) if shot is not None else None


# ---------------------------------------------------------------- 输入

def _press(combo: str, times: int = 1) -> None:
    import time

    import pyautogui

    keys = [k.strip() for k in combo.split("+") if k.strip()]
    special = {
        "win": "win", "windows": "win", "ctrl": "ctrl", "control": "ctrl",
        "alt": "alt", "shift": "shift", "enter": "enter", "回车": "enter",
        "esc": "esc", "escape": "esc", "tab": "tab", "space": "space",
        "backspace": "backspace", "delete": "delete", "up": "up", "down": "down",
        "left": "left", "right": "right", "home": "home", "end": "end",
        "pageup": "pageup", "pagedown": "pagedown", "plus": "+", "minus": "-",
    }
    mapped = [special.get(k.lower(), k) for k in keys]
    for i in range(max(1, int(times))):
        pyautogui.hotkey(*mapped) if len(mapped) > 1 else pyautogui.press(mapped[0])
        if i + 1 < times:
            time.sleep(0.05)


def press_and_hold(x: float, y: float, seconds: float = 0.8,
                   button: str = "left") -> tuple[str, bool]:
    """在坐标处按住不放再松开：Windows 上右键菜单、拖动前的「长按」都靠它。"""
    import pyautogui  # 延迟导入：Linux 上没装 pyautogui 也能跑纯逻辑

    hold = max(0.2, min(float(seconds or 0.8), 10.0))
    try:
        pyautogui.moveTo(int(x), int(y), duration=0.1)
        pyautogui.mouseDown(button=button)
        try:
            time.sleep(hold)
        finally:
            pyautogui.mouseUp(button=button)
    except Exception as e:
        log.warning("长按失败：%s", e)
        return f"长按失败：{e}", False
    return f"已在 ({int(x)}, {int(y)}) 按住 {hold:.1f} 秒", True


def click_at(x: float, y: float, button: str = "left", clicks: int = 1) -> tuple[str, bool]:
    try:
        import pyautogui

        pyautogui.FAILSAFE = False
        pyautogui.click(int(x), int(y), clicks=max(1, int(clicks)), button=button, interval=0.12)
        return f"已点击 ({int(x)}, {int(y)}) {button} x{clicks}", True
    except Exception as e:
        return f"点击失败: {e}", False


def _clipboard_is_rich() -> bool:
    """剪贴板里是不是图片/文件这类「一覆盖就找不回来」的内容。"""
    if not IS_WINDOWS:
        return False
    try:
        import win32clipboard as cb
        import win32con

        cb.OpenClipboard()
        try:
            for fmt in (win32con.CF_DIB, win32con.CF_BITMAP, win32con.CF_HDROP):
                if cb.IsClipboardFormatAvailable(fmt):
                    return True
            return False
        finally:
            cb.CloseClipboard()
    except Exception:
        return False


def type_text(text: str) -> tuple[str, bool]:
    try:
        import pyautogui

        try:
            import pyperclip

            # 只备份纯文本：pyperclip.paste() 遇到图片会返回空串，原来那套
            # 「备份-粘贴-恢复」等于把用户的图片静默换成了空内容。
            rich = _clipboard_is_rich()
            old = ""
            if not rich:
                try:
                    old = pyperclip.paste() or ""
                except Exception:
                    old = ""
            pyperclip.copy(text)
            pyautogui.hotkey("ctrl", "v")
            if old:
                try:
                    pyperclip.copy(old)
                except Exception:
                    pass
            note = "（剪贴板里原来的图片/文件已被这段文字替换）" if rich else ""
            return f"已粘贴 {len(text)} 个字符{note}", True
        except Exception:
            from pynput.keyboard import Controller

            kb = Controller()
            kb.type(text)
            return f"已打字 {len(text)} 个字符", True
    except Exception as e:
        return f"输入失败: {e}", False


# ---------------------------------------------------------------- 窗口 / 应用

def list_windows() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not IS_WINDOWS:
        return out
    try:
        import pygetwindow as gw

        for i, w in enumerate(gw.getAllTitles()):
            if not w:
                continue
            try:
                win = gw.getWindowsWithTitle(w)[0]
                out.append({
                    "title": w, "active": bool(win.isActive),
                    "rect": [win.left, win.top, win.width, win.height],
                })
            except Exception:
                out.append({"title": w, "active": False, "rect": None})
            if len(out) >= 40:
                break
    except Exception as e:
        log.warning("列窗口失败: %s", e)
    return out


def activate_window(title: str) -> tuple[str, bool]:
    if not IS_WINDOWS:
        return "只支持 Windows", False
    try:
        import pygetwindow as gw

        hits = gw.getWindowsWithTitle(title)
        if not hits:
            return f"没找到标题包含 {title!r} 的窗口", False
        win = hits[0]
        try:
            if win.isMinimized:
                win.restore()
            win.activate()
        except Exception:
            import pyautogui

            pyautogui.hotkey("alt", "tab")
        return f"已切到 {win.title}", True
    except Exception as e:
        return f"切换失败: {e}", False


def open_app(name: str) -> tuple[str, bool]:
    """启动应用。真正的映射与路径探测在 apps.py：中文说法、安装路径、协议都认。"""
    from . import apps

    return apps.launch(name)


# ---------------------------------------------------------------- 文件 / 剪贴板 / 命令

def read_file(path: str, max_chars: int = 4000) -> tuple[str, bool]:
    try:
        p = Path(os.path.expandvars(os.path.expanduser(path)))
        text = p.read_text(encoding="utf-8", errors="replace")
        return text[:max_chars], True
    except Exception as e:
        return f"读取失败: {e}", False


def write_file(path: str, content: str) -> tuple[str, bool]:
    try:
        p = Path(os.path.expandvars(os.path.expanduser(path)))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"已写入 {p}（{len(content)} 字）", True
    except Exception as e:
        return f"写入失败: {e}", False


def get_clipboard() -> tuple[str, bool]:
    try:
        import pyperclip

        return pyperclip.paste() or "", True
    except Exception as e:
        return f"读剪贴板失败: {e}", False


def set_clipboard(text: str) -> tuple[str, bool]:
    try:
        import pyperclip

        pyperclip.copy(text)
        return f"已复制到剪贴板（{len(text)} 字）", True
    except Exception as e:
        return f"写剪贴板失败: {e}", False


def run_shell(command: str) -> tuple[str, bool]:
    low = command.lower()
    if any(k in low for k in DANGER):
        return "这命令看着危险，已拦下。需要的话你自己去命令行跑。", False
    try:
        res = subprocess.run(
            command, shell=True, capture_output=True, text=True, timeout=25,
            encoding="utf-8", errors="replace",
        )
        out = (res.stdout or "")[-2000:]
        err = (res.stderr or "")[-800:]
        return (out + ("\n[stderr] " + err if err else "")) or f"退出码 {res.returncode}", res.returncode == 0
    except Exception as e:
        return f"执行失败: {e}", False


# ---------------------------------------------------------------- 网格 / 标记
_MARK_STORE = None


def set_mark_store(store) -> None:
    """由 app 注入同一个 MarkStore 实例。

    原来这里是独立单例、指着相对当前工作目录的 data/marks.json，结果模型
    save_mark 存的点语音层看不到，从别的目录启动还会写到另一个文件。
    """
    global _MARK_STORE
    _MARK_STORE = store


def mark_store():
    global _MARK_STORE
    if _MARK_STORE is None:
        from .targets import MarkStore

        _MARK_STORE = MarkStore()   # 兜底：独立使用 tools 时才有这种情况
    return _MARK_STORE


def click_mark(name: str) -> tuple[str, bool]:
    m = mark_store().get(name)
    if not m:
        names = "、".join(mark_store().names()[:10]) or "空"
        return f"没有叫 {name!r} 的标记。现有：{names}", False
    return click_at(m.x, m.y)


def save_mark(name: str) -> tuple[str, bool]:
    try:
        import pyautogui

        x, y = pyautogui.position()
        mark_store().add(name, x, y)
        return f"已记住 {name} -> ({x}, {y})", True
    except Exception as e:
        return f"标记失败: {e}", False


def click_cell(index: int) -> tuple[str, bool]:
    from .targets import cell_center, grid_layout

    w, h = screen_size()
    cols, rows = grid_layout(w, h)
    x, y = cell_center(int(index), cols, rows, w, h)
    return click_at(x, y)


# ---------------------------------------------------------------- 文件索引

def find_file(query: str, limit: int = 5) -> tuple[str, bool]:
    """在桌面/文档/下载的文件索引里按半个名字找。"""
    from . import fileindex

    try:
        hits = fileindex.search(query, limit=int(limit))
    except Exception as e:
        return f"文件索引不可用：{e}", False
    if not hits:
        return (f"没找到和「{query}」有关的文件。"
                f"（索引只覆盖桌面/文档/下载，可跑 scripts/scan_files.py 重扫）"), False
    return "找到这些（新→旧）：" + fileindex.describe(hits, len(hits)), True


def open_file(target: str) -> tuple[str, bool]:
    """按完整路径，或按文件名模糊找最近的那份打开。"""
    from . import fileindex

    p = Path(os.path.expandvars(str(target)))
    if p.exists() and p.is_file():
        return fileindex.open_path(str(p))
    best = fileindex.find_best(target)
    if best:
        return fileindex.open_path(best["path"])
    hits = fileindex.search(target, limit=3)
    if hits:
        return "有这几份，说清楚是哪份：" + fileindex.describe(hits), False
    return f"没找到「{target}」。", False


# ---------------------------------------------------------------- 声明

def _tool(name: str, desc: str, props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


_S = {"type": "string"}
_N = {"type": "number"}
_I = {"type": "integer"}
_B = {"type": "boolean"}

OPENAI_TOOLS: list[dict[str, Any]] = [
    _tool("screenshot", "重新截一张当前屏幕，返回尺寸与说明。看不清屏幕时用它。", {}, []),
    _tool("click_at",
          "在屏幕像素坐标处点击。clicks 是连击次数：点三下/点三次给 3，双击给 2。",
          {"x": _N, "y": _N, "button": _S, "clicks": _I}, ["x", "y"]),
    _tool("move_to", "把鼠标移到坐标并停住（悬停），不点击。", {"x": _N, "y": _N}, ["x", "y"]),
    _tool("press_and_hold",
          "在坐标处按住不放再松开（长按）。seconds 是按住多久，默认 0.8 秒，最长 10 秒。",
          {"x": _N, "y": _N, "seconds": _N, "button": _S}, ["x", "y"]),
    _tool("drag", "从起点拖到终点（框选、拖文件）。", {"x1": _N, "y1": _N, "x2": _N, "y2": _N}, ["x1", "y1", "x2", "y2"]),
    _tool("scroll", "滚动屏幕，向下为正。", {"amount": _I}, []),
    _tool("type_text", "在当前焦点处输入文字（会走粘贴，速度快且支持中文）。", {"text": _S}, ["text"]),
    _tool("press_keys", "按一个组合键，如 'ctrl+s'、'win+up'、'enter'。", {"combo": _S, "times": _I}, ["combo"]),
    _tool("list_windows", "列出当前打开的窗口标题。", {}, []),
    _tool("activate_window", "按标题切到某个窗口。", {"title": _S}, ["title"]),
    _tool("open_app",
          "启动应用。name 可以直接用中文说法（浏览器=Edge、白板=希沃白板、记事本、计算器、微信、WPS 等），"
          "也可以给可执行文件名或完整路径。",
          {"name": _S}, ["name"]),
    _tool("read_file", "读文本文件内容。", {"path": _S}, ["path"]),
    _tool("write_file", "写文本文件（会覆盖）。破坏性，需要确认。", {"path": _S, "content": _S, "__confirmed": _B}, ["path", "content"]),
    _tool("get_clipboard", "读剪贴板文字。", {}, []),
    _tool("set_clipboard", "把文字放进剪贴板。", {"text": _S}, ["text"]),
    _tool("run_shell", "跑一条 shell/PowerShell 命令。破坏性，需要确认。", {"command": _S, "__confirmed": _B}, ["command"]),
    _tool("show_grid", "把屏幕切分成编号网格并显示给用户，请用户报编号。点小按钮、不确定坐标时优先用。", {}, []),
    _tool("click_cell", "点击网格里某个编号的格子中心。", {"index": _I}, ["index"]),
    _tool("click_mark", "点击用户事先存好的命名标记。", {"name": _S}, ["name"]),
    _tool("save_mark", "把当前鼠标位置存成一个命名标记，以后可按名字点。", {"name": _S}, ["name"]),
    _tool("list_marks", "列出已存的标记。", {}, []),
    _tool("find_file",
          "按文件名在桌面/文档/下载里找文件，支持半个名字，如 '三角函数课件'、'最新的报告'。"
          "返回候选清单（含路径和日期）。",
          {"query": _S, "limit": _I}, ["query"]),
    _tool("open_file",
          "打开文件。target 可以是完整路径，也可以是文件名（会找最近的那份）。",
          {"target": _S}, ["target"]),
    _tool("list_macros", "列出一句话就能触发的宏（录好的连续点击序列）。", {}, []),
    _tool("run_macro", "执行一个已录好的宏，如「打开板中板」。", {"name": _S}, ["name"]),
]


# ---------------------------------------------------------------- 分发

_GRID_OVERLAY: Callable[[], str] | None = None


def set_grid_overlay(fn: Callable[[], str]) -> None:
    """由 app 注入：真正画网格并等用户报编号的那个函数。"""
    global _GRID_OVERLAY
    _GRID_OVERLAY = fn


_MACRO_STORE = None
_MACRO_RUNNER: Callable[[str], tuple[str, bool]] | None = None


def set_macro_store(store) -> None:
    """由 app 注入同一个 MacroStore，模型层和语音层看到同一批宏。"""
    global _MACRO_STORE
    _MACRO_STORE = store


def set_macro_runner(fn: Callable[[str], tuple[str, bool]]) -> None:
    """由 app 注入真正的宏回放（要关网格、按步骤点）。"""
    global _MACRO_RUNNER
    _MACRO_RUNNER = fn


def call(name: str, args: dict[str, Any]) -> tuple[str, bool]:
    try:
        if name == "screenshot":
            w, h = screen_size()
            return f"屏幕 {w}x{h}，新截图附在下一步。", True
        if name == "press_and_hold":
            return press_and_hold(args["x"], args["y"],
                                  float(args.get("seconds", 0.8)),
                                  args.get("button", "left"))
        if name == "click_at":
            return click_at(args["x"], args["y"], args.get("button", "left"), int(args.get("clicks", 1)))
        if name == "move_to":
            import pyautogui

            pyautogui.moveTo(int(args["x"]), int(args["y"]), duration=0.15)
            return f"鼠标到 ({args['x']}, {args['y']})", True
        if name == "drag":
            import pyautogui

            pyautogui.moveTo(int(args["x1"]), int(args["y1"]))
            pyautogui.dragTo(int(args["x2"]), int(args["y2"]), duration=0.3, button="left")
            return "已拖拽", True
        if name == "scroll":
            import pyautogui

            pyautogui.scroll(int(args.get("amount", 3)) * 120)
            return f"已滚动 {args.get('amount', 3)}", True
        if name == "type_text":
            return type_text(str(args["text"]))
        if name == "press_keys":
            _press(str(args["combo"]), int(args.get("times", 1)))
            return f"已按 {args['combo']}", True
        if name == "list_windows":
            wins = list_windows()
            return json.dumps(wins, ensure_ascii=False), bool(wins)
        if name == "activate_window":
            return activate_window(str(args["title"]))
        if name == "open_app":
            return open_app(str(args["name"]))
        if name == "read_file":
            return read_file(str(args["path"]))
        if name == "write_file":
            return write_file(str(args["path"]), str(args["content"]))
        if name == "get_clipboard":
            return get_clipboard()
        if name == "set_clipboard":
            return set_clipboard(str(args["text"]))
        if name == "run_shell":
            return run_shell(str(args["command"]))
        if name == "show_grid":
            if _GRID_OVERLAY is None:
                return "网格界面没接上，请直接用坐标点击。", False
            return _GRID_OVERLAY(), True
        if name == "click_cell":
            return click_cell(int(args["index"]))
        if name == "click_mark":
            return click_mark(str(args["name"]))
        if name == "save_mark":
            return save_mark(str(args["name"]))
        if name == "list_marks":
            names = mark_store().names()
            return ("已存标记：" + "、".join(names)) if names else "还没有标记。", True
        if name == "find_file":
            return find_file(str(args["query"]), int(args.get("limit", 5) or 5))
        if name == "open_file":
            return open_file(str(args["target"]))
        if name == "list_macros":
            names = _MACRO_STORE.names() if _MACRO_STORE is not None else []
            return ("已存宏：" + "、".join(names)) if names else "还没有录宏。", True
        if name == "run_macro":
            if _MACRO_RUNNER is None:
                return "宏回放没接上。", False
            return _MACRO_RUNNER(str(args["name"]))
        return f"没有叫 {name} 的工具。", False
    except Exception as e:
        log.exception("工具 %s 失败", name)
        return f"{name} 失败：{e}", False
