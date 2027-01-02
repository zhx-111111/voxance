"""tkinter 视觉组件：圆角卡片、胶囊按钮、开关行、滑条行与矢量图标。

不继承 tkinter 控件（而是组合），这样无显示环境下测试替换 client.tk 时仍能跑；
所有 Pillow / ImageTk 调用都做异常兜底，缺 Tk 显示时返回 None 不影响装配逻辑。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0b1220", "bg_alt": "#0f182b", "card": "#141f33", "card2": "#1b2942",
        "line": "#283958", "fg": "#edf3ff", "muted": "#97a8c7", "dim": "#6b7d9e",
        "accent": "#5b96ff", "accent2": "#a78bfa", "accent_soft": "#1d335b",
        "on_accent": "#ffffff", "ok": "#4ade80", "warn": "#fbbf24", "err": "#fb7185",
        "sel": "#1f3f78", "head_bg": "#192640", "hover": "#223454",
    },
    "light": {
        "bg": "#eef3fb", "bg_alt": "#e6eefb", "card": "#ffffff", "card2": "#f3f6fc",
        "line": "#d6e1f2", "fg": "#15213a", "muted": "#5c6d89", "dim": "#8a97b0",
        "accent": "#2f6bff", "accent2": "#7c3aed", "accent_soft": "#e8efff",
        "on_accent": "#ffffff", "ok": "#0f9d58", "warn": "#b45309", "err": "#dc2626",
        "sel": "#dfeaff", "head_bg": "#f1f5fc", "hover": "#eaf1ff",
    },
}

_ICONS: dict[tuple, Any] = {}


def _rgba(hex_color: str) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255


def icon_photo(tk_mod: Any, kind: str, color: str, size: int = 20):
    """画一个 4 倍超采样线框图标，失败（如无 Tk root）返回 None。"""
    key = (kind, color, size)
    if key in _ICONS:
        return _ICONS[key]
    try:
        import tkinter as _realtk
        if getattr(_realtk, "_default_root", None) is None:
            return None
        from PIL import Image, ImageDraw, ImageTk

        S = size * 4
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        c = _rgba(color)
        w = max(4, int(S * 0.085))
        u = S / 24.0

        def ln(pts, close=False):
            p = [(x * u, y * u) for x, y in pts]
            if close:
                p.append(p[0])
            d.line(p, fill=c, width=w, joint="curve")

        if kind in ("apps", "grid"):
            for x, y in ((4, 4), (14, 4), (4, 14), (14, 14)):
                d.rounded_rectangle([x * u, y * u, (x + 6) * u, (y + 6) * u],
                                    radius=1.6 * u, outline=c, width=w)
        elif kind == "spark":
            ln([(13, 2), (5, 13), (12, 13), (10, 22), (19, 10), (12, 10)], True)
        elif kind == "tag":
            ln([(3, 11), (11, 3), (20, 3), (20, 12), (12, 20)], True)
            ln([(5, 5), (5, 5.2)])
            d.ellipse([15 * u, 6 * u, 17.2 * u, 8.2 * u], outline=c, width=w)
        elif kind == "finger":
            d.arc([4 * u, 4 * u, 20 * u, 21 * u], 150, 400, fill=c, width=w)
            d.arc([7 * u, 7 * u, 17 * u, 19 * u], 150, 390, fill=c, width=w)
            d.arc([10 * u, 10 * u, 14 * u, 16 * u], 160, 360, fill=c, width=w)
            ln([(8, 20), (7, 22)])
        elif kind in ("speaker", "sound"):
            ln([(4, 9), (8, 9), (13, 5), (13, 19), (8, 15), (4, 15)], True)
            d.arc([13 * u, 7 * u, 20 * u, 17 * u], -50, 50, fill=c, width=w)
            d.arc([15 * u, 4 * u, 24 * u, 20 * u], -50, 50, fill=c, width=w)
        elif kind == "mic":
            d.rounded_rectangle([9 * u, 3 * u, 15 * u, 13 * u], radius=3 * u, outline=c, width=w)
            d.arc([5.5 * u, 7 * u, 18.5 * u, 19 * u], 0, 180, fill=c, width=w)
            ln([(12, 19), (12, 22)])
            ln([(8, 22), (16, 22)])
        elif kind in ("power", "startup"):
            d.arc([4 * u, 4 * u, 20 * u, 21 * u], 300, 600, fill=c, width=w)
            ln([(12, 2.5), (12, 11)])
        elif kind == "download":
            ln([(12, 3), (12, 15)])
            ln([(7, 11), (12, 16), (17, 11)])
            ln([(4, 20), (20, 20)])
        elif kind == "search":
            d.ellipse([4 * u, 4 * u, 15.5 * u, 15.5 * u], outline=c, width=w)
            ln([(14, 14), (20, 20)])
        elif kind == "globe":
            d.ellipse([3 * u, 3 * u, 21 * u, 21 * u], outline=c, width=w)
            ln([(3, 12), (21, 12)])
            d.ellipse([8 * u, 3 * u, 16 * u, 21 * u], outline=c, width=w)
        elif kind == "sun":
            d.ellipse([7.5 * u, 7.5 * u, 16.5 * u, 16.5 * u], outline=c, width=w)
            for a, b in (((12, 2), (12, 4.5)), ((12, 19.5), (12, 22)),
                         ((2, 12), (4.5, 12)), ((19.5, 12), (22, 12)),
                         ((4.8, 4.8), (6.6, 6.6)), ((17.4, 17.4), (19.2, 19.2)),
                         ((19.2, 4.8), (17.4, 6.6)), ((6.6, 17.4), (4.8, 19.2))):
                ln([a, b])
        elif kind == "moon":
            d.arc([5 * u, 3 * u, 21 * u, 21 * u], 65, 290, fill=c, width=w)
            d.arc([9 * u, 2 * u, 22 * u, 15 * u], 85, 235, fill=c, width=w)
        elif kind == "shield":
            ln([(12, 2.5), (20, 6), (20, 12), (17, 18), (12, 21.5), (7, 18), (4, 12), (4, 6)], True)
            ln([(8.5, 12), (11, 14.5), (15.5, 9.5)])
        elif kind == "plus":
            ln([(12, 4), (12, 20)])
            ln([(4, 12), (20, 12)])
        elif kind == "trash":
            ln([(4, 6.5), (20, 6.5)])
            ln([(7, 6.5), (8, 20), (16, 20), (17, 6.5)])
            ln([(9.5, 3.5), (14.5, 3.5)])
            ln([(10, 10), (10.5, 16.5)])
            ln([(14, 10), (13.5, 16.5)])
        elif kind == "edit":
            ln([(4, 20), (8, 19), (19, 8), (16, 5), (5, 16)], True)
        elif kind == "play":
            ln([(7, 4.5), (20, 12), (7, 19.5)], True)
        elif kind == "folder":
            ln([(3, 6), (9, 6), (11, 8), (21, 8), (21, 19), (3, 19)], True)
        elif kind == "check":
            ln([(4.5, 12.5), (9.5, 17.5), (19.5, 6.5)])
        else:
            d.rounded_rectangle([5 * u, 5 * u, 19 * u, 19 * u], radius=4 * u, outline=c, width=w)

        out = ImageTk.PhotoImage(im.resize((size, size), Image.Resampling.LANCZOS))
        _ICONS[key] = out
        return out
    except Exception:
        return None


def brand_photo(tk_mod: Any, path: Path, size: int):
    key = ("brand", str(path), size)
    if key in _ICONS:
        return _ICONS[key]
    try:
        import tkinter as _realtk
        if getattr(_realtk, "_default_root", None) is None:
            return None
        from PIL import Image, ImageTk

        with Image.open(path) as src:
            im = src.convert("RGBA")
            im.thumbnail((size, size), Image.Resampling.LANCZOS)
            out = ImageTk.PhotoImage(im)
        _ICONS[key] = out
        return out
    except Exception:
        return None


def _poly(cv: Any, x1: float, y1: float, x2: float, y2: float, r: float, **kw):
    r = max(1.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return cv.create_polygon(*pts, smooth=True, splinesteps=16, **kw)


def _text_width(text: str) -> int:
    return round(sum(14.5 if ord(ch) > 127 else 8.4 for ch in text))


class RoundedCard:
    """带圆角描边的容器。内容往 .body 里 pack；调用方 pack(self.outer)。"""

    def __init__(self, tk_mod: Any, parent: Any, palette: dict[str, str],
                 bg_key: str = "card", pad: int = 18, radius: int = 16) -> None:
        self.tk = tk_mod
        self.palette = palette
        self.bg_key = bg_key
        self.pad = pad
        self.radius = radius
        parent_bg = palette["bg"]
        try:
            parent_bg = parent.cget("bg")
        except Exception:
            pass
        self.cv = tk_mod.Canvas(parent, bg=parent_bg, highlightthickness=0, bd=0, height=80)
        self.body = tk_mod.Frame(self.cv, bg=palette[bg_key])
        self._win = self.cv.create_window((pad, pad), window=self.body, anchor="nw")
        self.cv.bind("<Configure>", self._layout)
        self.body.bind("<Configure>", self._layout)
        self._layout()
        self.redraw()

    def pack(self, *a, **k):
        self.cv.pack(*a, **k)
        return self

    def grid(self, *a, **k):
        self.cv.grid(*a, **k)
        return self

    def place(self, *a, **k):
        self.cv.place(*a, **k)
        return self

    def destroy(self):
        self.cv.destroy()

    def _layout(self, event=None):
        try:
            w = self.cv.winfo_width()
            if w <= 2 and event is not None:
                w = event.width
            if w > 2:
                self.cv.itemconfigure(self._win, width=max(20, w - self.pad * 2))
            h = self.body.winfo_reqheight() + self.pad * 2
            if h > 4:
                self.cv.configure(height=h)
            self.redraw()
        except Exception:
            pass

    def redraw(self, palette: dict[str, str] | None = None):
        p = palette or self.palette
        self.palette = p
        parent_bg = p["bg"]
        try:
            parent_bg = self.cv.master.cget("bg")
        except Exception:
            pass
        self.body.configure(bg=p[self.bg_key])
        self.cv.configure(bg=parent_bg)
        try:
            self.cv.delete("card-bg")
            w = max(120, self.cv.winfo_width() or 800)
            h = max(24, self.cv.winfo_height() or 80)
            # 极轻的投影层 + 圆角主面 + 细描边（只重画背景，绝不 delete 内嵌窗口）
            s1 = _poly(self.cv, 2, 4, w - 1, h + 2, self.radius, fill=p["bg_alt"], outline="")
            s2 = _poly(self.cv, 0, 0, w - 3, h - 4, self.radius, fill=p[self.bg_key], outline=p["line"], width=1)
            try:
                self.cv.addtag_withtag("card-bg", s1)
                self.cv.addtag_withtag("card-bg", s2)
            except Exception:
                pass
            self.cv.tag_lower("card-bg")
        except Exception:
            pass


class PillButton:
    """圆角胶囊按钮，支持 configure(text=..., state=...) 和 pack。"""

    def __init__(self, tk_mod: Any, parent: Any, text: str, command: Callable[[], Any] | None,
                 palette: dict[str, str], primary: bool = False, font=None, danger: bool = False) -> None:
        self.tk = tk_mod
        self.palette = palette
        self.command = command
        self.primary = primary
        self.danger = danger
        self.font = font
        self._text = text
        self._state = "normal"
        self._hover = False
        self.cv = tk_mod.Canvas(parent, height=36, width=150, highlightthickness=0, bd=0,
                                cursor="hand2")
        self.cv.bind("<Enter>", self._enter)
        self.cv.bind("<Leave>", self._leave)
        self.cv.bind("<Button-1>", self._click)
        self.redraw()

    def pack(self, *a, **k):
        self.cv.pack(*a, **k)
        return self

    def grid(self, *a, **k):
        self.cv.grid(*a, **k)
        return self

    def place(self, *a, **k):
        self.cv.place(*a, **k)
        return self

    def destroy(self):
        self.cv.destroy()

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return self.cv.cget(key)

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
        if "text" in kw:
            self._text = str(kw.pop("text"))
        if "state" in kw:
            self._state = str(kw.pop("state"))
        if "primary" in kw:
            self.primary = bool(kw.pop("primary"))
        if "command" in kw:
            self.command = kw.pop("command")
        if kw:
            try:
                self.cv.configure(**kw)
            except Exception:
                pass
        self.redraw()
        return self

    config = configure

    def _enter(self, _e=None):
        self._hover = True
        self.redraw()

    def _leave(self, _e=None):
        self._hover = False
        self.redraw()

    def _click(self, _e=None):
        if self._state != "disabled" and self.command is not None:
            self.command()

    def redraw(self, palette: dict[str, str] | None = None):
        p = palette or self.palette
        self.palette = p
        bg = p["bg"]
        try:
            bg = self.cv.master.cget("bg")
        except Exception:
            pass
        w = int(_text_width(self._text) + 32)
        w = max(82, min(280, w))
        self.cv.configure(bg=bg, width=w)
        try:
            self.cv.delete("all")
            disabled = self._state == "disabled"
            if disabled:
                fill, fg = p["card2"], p["dim"]
            elif self.primary:
                fill = p["accent"] if not (self._hover or self.danger) else ("#3d78f0" if p["accent"] == "#2f6bff" else "#4b8af8")
                if self.danger:
                    fill = p["err"]
                fg = p["on_accent"]
            else:
                fill = p["hover"] if self._hover else p["card2"]
                fg = p["err"] if self.danger else (p["accent"] if self._hover else p["fg"])
            _poly(self.cv, 0, 0, w - 2, 35, 15, fill=fill,
                  outline=fill if self.primary else p["line"], width=1)
            self.cv.create_text(w // 2 - 1, 17, text=self._text, fill=fg, font=self.font)
        except Exception:
            pass


class SwitchRow:
    """胶囊开关 + 说明文字。绑定 BooleanVar；点击开关后可触发 command。"""

    def __init__(self, tk_mod: Any, parent: Any, text: str, variable: Any,
                 palette: dict[str, str], font=None, command: Callable[[], Any] | None = None) -> None:
        self.tk = tk_mod
        self.palette = palette
        self.var = variable
        self.command = command
        self.font = font
        self.text = text
        bg = palette["card"]
        self.row = tk_mod.Frame(parent, bg=bg)
        self.pill = tk_mod.Canvas(self.row, width=44, height=26, highlightthickness=0, bd=0, cursor="hand2")
        self.pill.pack(side="left", padx=(0, 10))
        self.lbl = tk_mod.Label(self.row, text=text, bg=bg, fg=palette["fg"], font=font,
                                anchor="w", justify="left")
        self.lbl.pack(side="left")
        self.pill.bind("<Button-1>", self._toggle)
        self.lbl.bind("<Button-1>", self._toggle)
        try:
            variable.trace_add("write", lambda *_a: self.redraw())
        except Exception:
            pass
        self.redraw()

    def pack(self, *a, **k):
        self.row.pack(*a, **k)
        return self

    def _toggle(self, _e=None):
        self.var.set(not bool(self.var.get()))
        self.redraw()
        if self.command is not None:
            self.command()

    def redraw(self, palette: dict[str, str] | None = None):
        p = palette or self.palette
        self.palette = p
        try:
            bg = self.row.master.cget("bg")
        except Exception:
            bg = p["card"]
        self.row.configure(bg=bg)
        self.lbl.configure(bg=bg, fg=p["fg"])
        self.pill.configure(bg=bg)
        on = bool(self.var.get())
        self.pill.delete("all")
        _poly(self.pill, 1, 1, 42, 24, 11, fill=p["accent"] if on else p["line"], outline="")
        x = 27 if on else 4
        self.pill.create_oval(x, 4, x + 17, 21, fill="#ffffff", outline="")


class SliderRow:
    """自定义滑条：左标题 + 可拖动圆角轨道 + 右侧数值胶囊。"""

    def __init__(self, tk_mod: Any, parent: Any, label: str, variable: Any,
                 lo: float, hi: float, step: float, palette: dict[str, str],
                 width: int = 320, fmt: Callable[[Any], str] | None = None, font=None) -> None:
        self.tk = tk_mod
        self.palette = palette
        self.var = variable
        self.lo, self.hi, self.step = lo, hi, step
        self.width = width
        self.fmt = fmt or (lambda v: f"{float(v):.2f}" if step < 1 else str(int(round(float(v)))))
        self.row = tk_mod.Frame(parent, bg=palette["card"])
        self.lbl = tk_mod.Label(self.row, text=label, bg=palette["card"], fg=palette["muted"],
                                width=9, anchor="w", font=font)
        self.lbl.pack(side="left")
        self.cv = tk_mod.Canvas(self.row, width=width, height=34, highlightthickness=0, bd=0, cursor="hand2")
        self.cv.pack(side="left")
        self.val_lbl = tk_mod.Label(self.row, text="", bg=palette["accent_soft"], fg=palette["accent"],
                                    font=font, padx=8, pady=3)
        self.val_lbl.pack(side="left", padx=(10, 0))
        self.cv.bind("<Button-1>", self._drag)
        self.cv.bind("<B1-Motion>", self._drag)
        try:
            variable.trace_add("write", lambda *_a: self.redraw())
        except Exception:
            pass
        self.redraw()

    def pack(self, *a, **k):
        self.row.pack(*a, **k)
        return self

    def _drag(self, event):
        x = max(12, min(self.width - 12, float(getattr(event, "x", 0))))
        raw = self.lo + (x - 12) / (self.width - 24) * (self.hi - self.lo)
        val = round(raw / self.step) * self.step
        val = max(self.lo, min(self.hi, val))
        self.var.set(round(val, 4) if self.step < 1 else int(round(val)))
        self.redraw()

    def redraw(self, palette: dict[str, str] | None = None):
        p = palette or self.palette
        self.palette = p
        try:
            bg = self.row.master.cget("bg")
        except Exception:
            bg = p["card"]
        self.row.configure(bg=bg)
        self.lbl.configure(bg=bg, fg=p["muted"])
        self.val_lbl.configure(bg=p["accent_soft"], fg=p["accent"])
        self.cv.configure(bg=bg)
        try:
            v = float(self.var.get())
        except Exception:
            v = self.lo
        v = max(self.lo, min(self.hi, v))
        frac = (v - self.lo) / (self.hi - self.lo) if self.hi > self.lo else 0
        x = 12 + frac * (self.width - 24)
        self.cv.delete("all")
        _poly(self.cv, 10, 12, self.width - 10, 20, 4, fill=p["line"], outline="")
        _poly(self.cv, 10, 12, max(14, x), 20, 4, fill=p["accent"], outline="")
        self.cv.create_oval(x - 9, 7, x + 9, 25, fill="#ffffff", outline=p["accent"], width=3)
        self.val_lbl.configure(text=self.fmt(v))
