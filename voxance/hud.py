"""屏幕底部的小动画：在听、在想、好了。全程不出声。

为什么要有它：原来唤醒后 TTS 回一句「我在」，教室里很吵，而且 TTS 播放期间得把唤醒词
静音，用户会感觉「应了一声才轮到我说」。改成纯视觉反馈后：喊完直接说事，胶囊条自己
跳波形；识别完变三个点；执行完打勾淡出。

设计上的几个要点：
  * tkinter 必须在自己的线程里 mainloop，所以状态通过队列送进去，不能在别的线程碰控件
  * Windows 上用 -transparentcolor 把圆角外的区域抠成透明；别的系统上退化成实心矩形
  * 窗口 overrideredirect + topmost，不抢焦点，点到也就点到了，不影响你正在干的事
  * 字体按本机可用性挑（雅黑→苹方→Noto CJK），否则 tk 会给中文字画出豆腐块
"""
from __future__ import annotations

import logging
import math
import queue
import platform
import threading
import time
from typing import Callable

log = logging.getLogger("voxance.hud")

KEY = "#010203"          # 透明色键（Windows）
W, H = 276, 90
MARGIN_BOTTOM = 120
CARD = "#0b1220"
STROKE = "#39d0ff"
THINK = "#ffd166"
DONE = "#63e6a4"
ERR = "#ff6b6b"
TEXT = "#e8f4ff"


class Hud:
    """非阻塞的屏幕提示条。窗口起不来也不影响主流程。"""

    def __init__(self, enabled: bool = True, level_fn: Callable[[], float] | None = None) -> None:
        self.enabled = enabled
        self.level_fn = level_fn or (lambda: 0.0)
        self._q: "queue.Queue[tuple[str, float]]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()

    # ---------------- 对外 API（任意线程可调） ----------------

    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="hud")
        self._thread.start()
        if not self._ready.wait(4.0):
            log.warning("屏幕提示条启动超时，已跳过（不影响使用）")

    def listen(self) -> None:
        self._put("listen", 0.0)

    def think(self) -> None:
        self._put("think", 0.0)

    def done(self, text: str = "") -> None:
        self._put("done", 0.0)
        if text:
            log.debug("hud done: %s", text)

    def error(self) -> None:
        self._put("error", 0.0)

    def hide(self) -> None:
        self._put("hide", 0.0)

    def stop(self) -> None:
        self._stop.set()
        self._put("hide", 0.0)

    def _put(self, state: str, arg: float) -> None:
        if self.enabled:
            try:
                self._q.put_nowait((state, arg))
            except Exception:
                pass

    # ---------------- 线程内部 ----------------

    def _run(self) -> None:
        try:
            import tkinter as tk
        except Exception as e:  # pragma: no cover - 取决于环境
            log.warning("没有 tkinter，屏幕提示条关闭：%s", e)
            self._ready.set()
            return

        try:
            root = tk.Tk()
        except Exception as e:  # pragma: no cover
            log.warning("屏幕提示条开不起来（没有显示环境？）：%s", e)
            self._ready.set()
            return

        root.withdraw()
        root.overrideredirect(True)
        try:
            root.attributes("-topmost", True)
            root.attributes("-alpha", 0.94)
            if platform.system() == "Windows":
                root.attributes("-transparentcolor", KEY)
                root.attributes("-toolwindow", True)
        except Exception:
            pass

        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x = max(0, (sw - W) // 2)
        y = max(0, sh - H - MARGIN_BOTTOM)
        root.geometry(f"{W}x{H}+{x}+{y}")

        canvas = tk.Canvas(root, width=W, height=H, highlightthickness=0,
                           bg=KEY if platform.system() == "Windows" else CARD)
        canvas.pack()

        def font(size: int, bold: bool = False):
            """挑一个本机真有的中文字体，否则 tk 会给汉字画豆腐块。"""
            import tkinter.font as tkfont

            try:
                have = set(tkfont.families(root))
            except Exception:
                have = set()
            for name in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC",
                         "Hiragino Sans GB", "Noto Sans CJK SC", "Noto Sans CJK TC",
                         "Noto Serif CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei",
                         "SimHei"):
                if name in have:
                    return (name, size, "bold") if bold else (name, size)
            return ("TkDefaultFont", size, "bold") if bold else ("TkDefaultFont", size)

        st = {"state": "hide", "t0": 0.0, "alpha": 0.94, "fading": False}

        def show() -> None:
            if st["state"] == "hide":
                root.deiconify()
                try:
                    root.attributes("-topmost", True)
                except Exception:
                    pass

        def hide() -> None:
            try:
                root.withdraw()
            except Exception:
                pass
            st["alpha"] = 0.94
            st["fading"] = False
            try:
                root.attributes("-alpha", 0.94)
            except Exception:
                pass

        def round_rect(x1, y1, x2, y2, r, **kw):  # noqa: ANN001
            pts = [
                x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
                x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
                x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
            ]
            return canvas.create_polygon(pts, smooth=True, **kw)

        def draw(now: float) -> None:
            canvas.delete("all")
            state = st["state"]
            pulse = 0.5 + 0.5 * math.sin(now * 3.2)
            edge = {"listen": STROKE, "think": THINK, "done": DONE, "error": ERR}.get(state, STROKE)

            round_rect(2, 2, W - 2, H - 2, 26, fill=CARD, outline=edge,
                       width=1 + 2 * pulse if state == "listen" else 1)

            if state == "listen":
                try:
                    lvl = max(0.0, min(1.0, float(self.level_fn())))
                except Exception:
                    lvl = 0.0
                n = 7
                cx, cy = W / 2, H / 2 + 8
                gap = 15
                for i in range(n):
                    wob = 0.5 + 0.5 * math.sin(now * 6.0 - i * 0.7)
                    h = 6 + 26 * (0.25 * wob + 0.75 * lvl) + 3 * math.sin(now * 2.0 + i)
                    xx = cx + (i - (n - 1) / 2) * gap
                    canvas.create_line(xx, cy - h / 2, xx, cy + h / 2,
                                       fill=STROKE, width=6, capstyle="round")
                canvas.create_text(W / 2, 20, text="在听", fill=TEXT, font=font(11))

            elif state == "think":
                canvas.create_text(W / 2, 21, text="在处理", fill=THINK, font=font(11))
                for i in range(3):
                    bump = max(0.0, math.sin(now * 5.0 - i * 0.9))
                    r = 5 + 4 * bump
                    canvas.create_oval(W / 2 + (i - 1) * 26 - r, H / 2 + 16 - r,
                                       W / 2 + (i - 1) * 26 + r, H / 2 + 16 + r,
                                       fill=THINK, outline="")

            elif state == "done":
                canvas.create_line(W / 2 - 12, H / 2 + 6, W / 2 - 3, H / 2 + 15,
                                   fill=DONE, width=5, capstyle="round")
                canvas.create_line(W / 2 - 3, H / 2 + 15, W / 2 + 14, H / 2 - 6,
                                   fill=DONE, width=5, capstyle="round")
                canvas.create_text(W / 2, 21, text="好了", fill=DONE, font=font(11))

            elif state == "error":
                canvas.create_oval(W / 2 - 13, H / 2 - 4, W / 2 + 13, H / 2 + 22,
                                   outline=ERR, width=3)
                canvas.create_text(W / 2, H / 2 + 10, text="!", fill=ERR, font=font(14, bold=True))
                canvas.create_text(W / 2, 21, text="出错了", fill=ERR, font=font(11))

        def tick() -> None:
            try:
                while True:
                    state, _arg = self._q.get_nowait()
                    if state == "hide":
                        st["state"] = "hide"
                        hide()
                        continue
                    if st["state"] == "hide":
                        show()
                    st["state"] = state
                    st["t0"] = time.time()
                    st["fading"] = False
            except queue.Empty:
                pass

            if st["state"] == "hide":
                root.after(40, tick)
                return

            now = time.time()
            age = now - st["t0"]
            if st["state"] in ("listen", "think") and age > 18.0:
                st["state"] = "hide"
                hide()
            elif st["state"] in ("done", "error") and age > 0.75:
                if not st["fading"]:
                    st["fading"] = True
                st["alpha"] = max(0.0, st["alpha"] - 0.08)
                try:
                    root.attributes("-alpha", st["alpha"])
                except Exception:
                    pass
                if st["alpha"] <= 0.02:
                    st["state"] = "hide"
                    hide()

            draw(now)
            root.after(33, tick)

        def on_close(_e=None) -> None:  # noqa: ANN001
            try:
                root.destroy()
            except Exception:
                pass

        root.protocol("WM_DELETE_WINDOW", on_close)
        self._ready.set()
        root.after(0, tick)
        try:
            root.mainloop()
        except Exception as e:  # pragma: no cover
            log.warning("屏幕提示条退出：%s", e)
