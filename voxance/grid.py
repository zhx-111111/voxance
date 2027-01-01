"""全屏编号网络：非阻塞显示，语音选中后先关窗再点击。

为什么要有这个模块：原来网络窗塞在 app 的工作线程里跑阻塞式 mainloop，
两个后果——整程序卡 8 秒、报完编号后模拟点击落在遮罩自己身上（它绑了
「点一下即关闭」），目标应用根本收不到点击。

现在：
  * 窗口在自己线程里跑（tk 必须在自己的线程 mainloop，同进程多个 Tk root
    跳线程操作在 Windows 上会崩，所以跟 hud.py 一样走队列）。
  * show() 立刻返回，主线程继续；close() 阻塞到窗口真的 withdraw 了再返回，
    这样紧跟着的 click_cell 不会点到自己身上。
  * 铺在「光标所在那块屏」上（display.current_rect），接投影、用副屏都能对得上。
  * Windows 上给窗口加 WS_EX_TRANSPARENT / WS_EX_NOACTIVATE，鼠标和焦点都穿透。
  * 15 秒没人报编号就自己收起来（AUTO_CLOSE），不会长期盖着屏幕。
"""
from __future__ import annotations

import logging
import platform
import queue
import threading
import time
from typing import Any, Callable

log = logging.getLogger("voxance.grid")

AUTO_CLOSE = 15.0          # 一直没人报编号就自己收起来，避免长期盖着屏幕
BG = "#0b1220"
LINE = "#39d0ff"
TEXT = "#f2fbff"


class GridOverlay:
    """可显示 / 可关闭的编号网络。没有 tkinter 或没有显示环境时自动降级。"""

    def __init__(self, cells: int = 500, grab: Callable[[], Any] | None = None) -> None:
        self.cells = cells
        self.grab = grab
        self._q: "queue.Queue[tuple[str, float]]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._ok = False          # tk 真的起来了才置 True
        self._hidden = threading.Event()
        self._hidden.set()
        self._stopped = False

    # ---------------- 对外 ----------------

    @property
    def visible(self) -> bool:
        return not self._hidden.is_set()

    def show(self) -> bool:
        """显示网络，立刻返回；没有可用的显示环境时返回 False。"""
        self._ensure_started()
        if not self._ready.wait(4.0) or not self._ok:
            log.warning("网络窗口没起来（没有 tkinter 或没有显示环境），改用编号直点")
            return False
        self._hidden.clear()
        self._q.put(("show", 0.0))
        return True

    def close(self, timeout: float = 2.0) -> bool:
        """关掉网络，等它真的隐藏后再返回。"""
        if self._thread is None or self._hidden.is_set():
            return True
        self._q.put(("close", 0.0))
        return self._hidden.wait(timeout)

    def stop(self) -> None:
        self._stopped = True
        self.close(1.0)

    # ---------------- 线程内部 ----------------

    def _ensure_started(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="grid")
        self._thread.start()

    def _run(self) -> None:
        try:
            import tkinter as tk
            from PIL import Image, ImageTk  # noqa: F401
        except Exception as e:  # pragma: no cover
            log.warning("网络不可用：%s", e)
            self._ready.set()
            return
        try:
            root = tk.Tk()
        except Exception as e:  # pragma: no cover
            log.warning("网络窗口开不起来：%s", e)
            self._ready.set()
            return

        root.withdraw()
        root.overrideredirect(True)
        try:
            root.attributes("-topmost", True)
            root.attributes("-alpha", 0.55)
            if platform.system() == "Windows":
                root.attributes("-toolwindow", True)
        except Exception:
            pass

        # 铺在光标所在那块屏上：投影、副屏的编号才对得上；取不到才退回主屏
        try:
            from .display import current_rect

            ox, oy, sw, sh = current_rect()
        except Exception:  # pragma: no cover
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            ox, oy = 0, 0
        root.geometry(f"{sw}x{sh}+{ox}+{oy}")
        canvas = tk.Canvas(root, width=sw, height=sh, highlightthickness=0, bg=BG)
        canvas.pack()

        state = {"drawn": False, "deadline": 0.0}

        def draw() -> None:
            from PIL import Image, ImageTk
            from .targets import cell_center, grid_layout

            canvas.delete("all")
            canvas.create_rectangle(0, 0, sw, sh, fill=BG, outline="")
            shot = None
            if self.grab is not None:
                try:
                    shot = self.grab()
                except Exception:
                    shot = None
            if shot is not None:
                try:
                    img = Image.fromarray(shot)
                    photo = ImageTk.PhotoImage(img)
                    canvas.create_image(sw // 2, sh // 2, image=photo)
                    root._photo = photo  # 防止被回收
                except Exception:
                    pass

            cols, rows = grid_layout(sw, sh, self.cells)
            cw, ch = sw / cols, sh / rows
            for r in range(rows):
                for c in range(cols):
                    idx = r * cols + c + 1
                    x, y = cell_center(idx, cols, rows, sw, sh)
                    canvas.create_rectangle(x - cw / 2, y - ch / 2, x + cw / 2, y + ch / 2,
                                            outline=LINE, width=1)
                    if cw > 30 and ch > 22:
                        canvas.create_text(x, y, text=str(idx), fill=TEXT,
                                           font=("Consolas", max(7, int(min(cw, ch) / 3))))
            state["drawn"] = True

        def click_through() -> None:
            if platform.system() != "Windows":
                return
            try:
                import ctypes

                u = ctypes.windll.user32
                hwnd = u.GetParent(root.winfo_id()) or root.winfo_id()
                gwl_exstyle = -20
                ex = u.GetWindowLongW(hwnd, gwl_exstyle)
                # TRANSPARENT: 鼠标穿透；NOACTIVATE: 不抢焦点；TOOLWINDOW: 不进任务栏
                u.SetWindowLongW(hwnd, gwl_exstyle,
                                 ex | 0x00000020 | 0x08000000 | 0x00000080 | 0x00080000)
            except Exception as e:  # pragma: no cover
                log.debug("设置点击穿透失败：%s", e)

        def tick() -> None:
            try:
                while True:
                    cmd, _ = self._q.get_nowait()
                    if cmd == "show":
                        state["deadline"] = time.time() + AUTO_CLOSE
                        if not state["drawn"]:
                            draw()
                            click_through()
                        try:
                            root.deiconify()
                            root.attributes("-topmost", True)
                        except Exception:
                            pass
                    elif cmd == "close":
                        state["deadline"] = 0.0
                        try:
                            root.withdraw()
                            state["drawn"] = False
                        except Exception:
                            pass
                        self._hidden.set()
            except queue.Empty:
                pass

            if state["drawn"] and state["deadline"] and time.time() > state["deadline"]:
                try:
                    root.withdraw()
                except Exception:
                    pass
                state["drawn"] = False
                state["deadline"] = 0.0
                self._hidden.set()

            if self._stopped:
                try:
                    root.destroy()
                except Exception:
                    pass
                self._hidden.set()
                return
            root.after(40, tick)

        self._ok = True
        self._ready.set()
        root.after(0, tick)
        try:
            root.mainloop()
        except Exception as e:  # pragma: no cover
            log.warning("网络窗口异常退出：%s", e)
        finally:
            self._hidden.set()


def wait_closed(overlay: GridOverlay, gap: float = 0.12) -> None:
    """关窗后留一点时间让窗口真的从屏幕上消失，再开始点。"""
    overlay.close()
    time.sleep(gap)
