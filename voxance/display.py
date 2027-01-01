"""屏幕几何：DPI 感知、多显示器、按光标所在屏抓图。

Windows 上缩放开到 125%/150% 时不先声明 DPI 感知，pyautogui 和 mss 拿到的是
「被系统缩放过的逻辑坐标」，网格编号和点击位置会整体偏一截；接上投影或副屏
之后，只认主屏的写法还会把点打到另一块屏上。这里把三件事收口：

  * enable_dpi()    进程启动时最早调用一次（见 __main__.py）
  * monitors()      mss 枚举到的物理矩形，含负坐标的副屏
  * current_rect()  光标所在屏的 (left, top, width, height)，取不到回主屏
  * grab()          抓光标所在屏，返回 HxWx3 RGB
"""
from __future__ import annotations

import logging
import platform
from typing import Any

log = logging.getLogger("voxance.display")

IS_WINDOWS = platform.system() == "Windows"


def enable_dpi() -> None:
    """声明 per-monitor DPI 感知；非 Windows 或全部 API 不存在时静默跳过。"""
    if not IS_WINDOWS:
        return
    try:
        import ctypes

        # -4 = PER_MONITOR_AWARE_V2（Win10 1703+）
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            log.info("DPI 感知：per-monitor v2")
            return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        log.info("DPI 感知：per-monitor")
        return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
        log.info("DPI 感知：system（单屏老系统）")
    except Exception as e:
        log.debug("DPI 感知设置失败：%s", e)


def monitors() -> list[dict[str, int]]:
    """物理像素的显示器矩形；第 0 项是所有屏的合并区（mss 的约定）。"""
    try:
        import mss

        with mss.mss() as sct:
            return [dict(m) for m in sct.monitors]
    except Exception as e:
        log.debug("枚举显示器失败：%s", e)
        return []


def pick(rects: list[dict[str, int]], x: int, y: int) -> dict[str, int]:
    """挑出包含 (x, y) 的那块屏；都不包含就用第一块真实屏。"""
    real = rects[1:] or rects
    for m in real:
        try:
            if (m["left"] <= x < m["left"] + m["width"]
                    and m["top"] <= y < m["top"] + m["height"]):
                return m
        except Exception:
            continue
    if real:
        return real[0]
    return {"left": 0, "top": 0, "width": 1920, "height": 1080}


def cursor() -> tuple[int, int]:
    """光标物理坐标。"""
    if IS_WINDOWS:
        try:
            import ctypes

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            p = POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
            return int(p.x), int(p.y)
        except Exception:
            pass
    try:
        import pyautogui

        p = pyautogui.position()
        return int(p.x), int(p.y)
    except Exception:
        return 0, 0


def current_rect() -> tuple[int, int, int, int]:
    """光标所在屏的 (left, top, width, height)。"""
    m = pick(monitors(), *cursor())
    return int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"])


def screen_size() -> tuple[int, int]:
    """当前屏尺寸（替掉 tools.screen_size 里只认主屏的写法）。"""
    _, _, w, h = current_rect()
    return w, h


def grab() -> Any | None:
    """抓光标所在屏，返回 HxWx3 RGB。"""
    try:
        import numpy as np
        from PIL import Image

        left, top, width, height = current_rect()
        import mss

        with mss.mss() as sct:
            raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
            return np.asarray(Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"))
    except Exception as e:
        log.warning("截屏失败：%s", e)
        return None


def foreground_title() -> str:
    """当前前台窗口标题（撤销切窗口时用来记「切之前是哪」。"""
    if not IS_WINDOWS:
        return ""
    try:
        import ctypes

        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return ""
        n = u.GetWindowTextLengthW(hwnd) + 1
        buf = ctypes.create_unicode_buffer(n)
        u.GetWindowTextW(hwnd, buf, n)
        return buf.value
    except Exception:
        return ""
