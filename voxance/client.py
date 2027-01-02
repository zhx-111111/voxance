"""voxance 客户端：装在本机上的设置窗口。

五个页签，都是「改了马上生效」，不用重启语音待命：

  · 开始使用 —— 装完必做的三步：下模型、开开机待命、通麦克风权限。
    后两步直接 `ms-settings:` 跳到系统设置页，不用自己去一层层点。
  · 本机应用 —— 显示扫描到的路径（开始菜单 / 商店应用 / 卸载注册表），
    选中一条就能一键存成应用别名，以后说别名就能开。
  · 应用别名 —— 增删改 data/apps.json（和网页管理站、云同步是同一份）。
  · 声纹    —— 开关、阈值、免唤醒续说秒数，以及注册 / 测试 / 清除。
  · 朗读    —— 念不念、用哪个音色、多快，带试听；和网页「语音朗读」是同一份 tts.json。

为什么不需要重启：声纹的开关、阈值、续说秒数每次判定都重新读 voiceprint.json；
应用别名在 apps.user_table() 里按文件 mtime 热重载；朗读设置由主循环每 2 秒对一次
tts.json 的 mtime。网页改完也是同一条路。
"""
from __future__ import annotations

import json
import logging
import os
import platform
import queue
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any

from . import apps, clientlogic as L, cmdhelp, config, envcheck, index, paths as P, ttssettings, ui_kit, voiceprint

try:  # 没有 tkinter 的机器（少数 Linux 服务器）也要能 import 这个模块
    import tkinter as tk
    from tkinter import messagebox, ttk

    TK_OK = True
except Exception:  # pragma: no cover
    tk = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]
    messagebox = None  # type: ignore[assignment]
    TK_OK = False

log = logging.getLogger("voxance.client")

TITLE = "希沃语音 · voxance"
BG = "#0b1220"
CARD = "#141f33"
LINE = "#283958"
FG = "#edf3ff"
MUTED = "#97a8c7"
ACCENT = "#5b96ff"
OK = "#4ade80"
WARN = "#fbbf24"
ERR = "#fb7185"

WEB_URL = "https://tiana-odnq0enxzm7d.pages.dev/"
TAB_META = (
    ("开始使用", "装好就能用：模型、开机待命和麦克风权限都在这一页直接办"),
    ("本机应用", "扫描到的程序都能一键存成别名，之后说「打开某某」就能启动"),
    ("应用别名", "口头说法与启动程序的对应表，和网页管理站、云同步共用同一份"),
    ("声纹", "只认你的声音：开关、相似度阈值、免唤醒续说与本机声纹模板"),
    ("朗读", "把助手的回话念出来：开关、音色和语速，网页改动两秒内同步到本机"),
    ("指令", "全部固定指令，按分组列出"),
)

_CJK_FONTS = ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC",
              "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "SimHei")


def _pick_font(root: Any, size: int = 10, bold: bool = False) -> tuple:
    try:
        families = set(root.tk.call("font", "families"))
    except Exception:
        families = set()
    for name in _CJK_FONTS:
        if name in families:
            return (name, size, "bold" if bold else "normal")
    return ("TkDefaultFont", size, "bold" if bold else "normal")


class Client:
    """窗口本体。逻辑全在 clientlogic / apps / voiceprint 里，这里只做绑定。"""

    def __init__(self, root: Any) -> None:
        self.root = root
        self.cfg = config.Config.from_env()
        self.data_dir = Path(self.cfg.data_dir)
        self.apps_file = Path(self.cfg.apps_file)
        self.user = L.load_user_file(self.apps_file)
        # 索引路径跟着 data_dir 走（装成 MSIX 时是 %LOCALAPPDATA%），不用模块里的默认常量
        self.index_file = self.data_dir / "apps-index.json"

        self.entries: list[dict[str, Any]] = index.load(self.index_file)
        self.rows: list[tuple] = L.index_rows(self.entries)
        self.view: list[tuple] = list(self.rows)

        self._q: queue.Queue = queue.Queue()
        self._scanning = False
        self._voicing = False
        self._downloading = False
        self._mic_checked = False
        self.cloud = self._make_cloud()

        self.theme = self._load_theme()
        self.pal = ui_kit.PALETTES[self.theme]
        self._cards: list = []
        self._buttons: list = []
        self._switches: list = []
        self._sliders: list = []
        self._tab_icons: dict[int, tuple] = {}
        self._brand_imgs: dict[int, Any] = {}
        self._photo_keep: list[Any] = []

        self.font = _pick_font(root, 10)
        self.font_small = _pick_font(root, 9)
        self.font_big = _pick_font(root, 16, bold=True)
        self.font_h1 = _pick_font(root, 21, bold=True)
        self.font_h2 = _pick_font(root, 11, bold=True)

        self._style()
        self._build()
        self._refresh_all()
        self.root.after(150, self._pump)
        if not self.entries:
            self.root.after(500, self._scan_async)

    # ------------------------------------------------------------ 装配

    def _make_cloud(self):
        try:
            from .cloud import Cloud

            return Cloud(self.cfg.sync_url, self.cfg.sync_token, self.data_dir,
                         gate=self.cfg.sync_gate)
        except Exception as e:  # pragma: no cover
            log.debug("云同步不可用：%s", e)
            return None

    def _style(self) -> None:
        p = self.pal
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Treeview", background=p["card"], fieldbackground=p["card"], foreground=p["fg"],
                        rowheight=34, borderwidth=0, relief="flat", font=self.font)
        style.configure("Treeview.Heading", background=p["head_bg"], foreground=p["muted"],
                        relief="flat", borderwidth=0, padding=(10, 9), font=self.font_small)
        style.map("Treeview", background=[("selected", p["sel"])],
                  foreground=[("selected", p["fg"])])
        try:
            style.layout("TNotebook", [("TNotebook.client", {"sticky": "nswe"})])
        except Exception:
            pass
        style.configure("TNotebook", background=p["bg"], borderwidth=0, tabmargins=(0, 0, 0, 4),
                        bordercolor=p["bg"], lightcolor=p["bg"], darkcolor=p["bg"], focuscolor=p["bg"])
        style.configure("TNotebook.Tab", background=p["bg"], foreground=p["muted"],
                        padding=(18, 10), borderwidth=1, font=self.font,
                        bordercolor=p["bg"], lightcolor=p["bg"], darkcolor=p["bg"], focuscolor=p["bg"])
        style.map("TNotebook.Tab", background=[("selected", p["card"]), ("active", p["card2"])],
                  foreground=[("selected", p["accent"]), ("active", p["fg"])],
                  bordercolor=[("selected", p["line"]), ("active", p["bg"])],
                  lightcolor=[("selected", p["card"]), ("active", p["card2"])],
                  darkcolor=[("selected", p["card"]), ("active", p["card2"])])
        style.configure("TCombobox", fieldbackground=p["card2"], background=p["card2"],
                        foreground=p["fg"], arrowcolor=p["accent"], bordercolor=p["line"],
                        lightcolor=p["line"], darkcolor=p["line"], highlightthickness=0, padding=5)
        style.map("TCombobox", bordercolor=[("readonly", p["line"])],
                  lightcolor=[("readonly", p["line"])], darkcolor=[("readonly", p["line"])])
        style.map("TCombobox", fieldbackground=[("readonly", p["card2"])],
                  selectbackground=[("readonly", p["card2"])],
                  selectforeground=[("readonly", p["fg"])])
        style.configure("Vertical.TScrollbar", background=p["card2"], troughcolor=p["card"],
                        bordercolor=p["card"], arrowcolor=p["muted"])

    def _load_theme(self) -> str:
        try:
            data = json.loads((self.data_dir / "client-ui.json").read_text(encoding="utf-8"))
            if data.get("theme") == "light":
                return "light"
        except Exception:
            pass
        return "dark"

    def _save_theme(self) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / "client-ui.json").write_text(
                json.dumps({"theme": self.theme}), encoding="utf-8")
        except Exception:
            pass

    def _load_brand(self, size: int):
        img = ui_kit.brand_photo(tk, P.resource_dir() / "assets" / "store" / "icon-1024.png", size)
        if img is not None:
            self._brand_imgs[size] = img
        return img

    def _card(self, parent: Any, pad: int = 18, pady: int = 10, bg_key: str = "card"):
        holder = tk.Frame(parent, bg=self.pal["bg"])
        c = ui_kit.RoundedCard(tk, holder, self.pal, bg_key=bg_key, pad=pad)
        c.pack(fill="both", expand=True)
        self._cards.append(c)
        holder._vox_card = c  # type: ignore[attr-defined]
        return c.body, holder

    def _pack_card(self, parent: Any, pad: int = 18, pady: tuple[int, int] = (6, 6), bg_key: str = "card"):
        body, holder = self._card(parent, pad=pad, bg_key=bg_key)
        holder.pack(fill="x", padx=14, pady=pady)
        return body

    def _button(self, parent: Any, text: str, command, primary: bool = False, danger: bool = False):
        b = ui_kit.PillButton(tk, parent, text, command, self.pal, primary=primary,
                              font=self.font, danger=danger)
        self._buttons.append(b)
        return b

    def _entry(self, parent: Any, variable: Any, width: int = 30, font=None):
        shell = tk.Frame(parent, bg=self.pal["line"], padx=1, pady=1)
        e = tk.Entry(shell, textvariable=variable, bg=self.pal["card2"], fg=self.pal["fg"],
                     relief="flat", insertbackground=self.pal["accent"], font=font or self.font,
                     width=width, highlightthickness=0)
        e.pack(fill="x", expand=True, ipady=7, padx=0)
        shell._entry = e  # type: ignore[attr-defined]
        return shell, e

    def _build(self) -> None:
        p = self.pal
        self.root.title(TITLE)
        self.root.configure(bg=p["bg"])
        self.root.geometry("1120x760")
        self.root.minsize(940, 620)
        imgs = [im for im in (self._load_brand(32), self._load_brand(96)) if im is not None]
        if imgs:
            try:
                self.root.iconphoto(True, *imgs)
            except Exception:
                pass

        # 顶栏：蓝色透明 Voice 卡片 + 品牌 + 操作按钮
        head = tk.Frame(self.root, bg=p["bg"])
        head.pack(fill="x", padx=26, pady=(14, 6))
        logo = self._load_brand(56)
        if logo is not None:
            tk.Label(head, image=logo, bg=p["bg"]).pack(side="left", padx=(0, 12))
        left = tk.Frame(head, bg=p["bg"])
        left.pack(side="left", fill="x", expand=True)
        brand_row = tk.Frame(left, bg=p["bg"])
        brand_row.pack(anchor="w")
        tk.Label(brand_row, text="希沃语音", bg=p["bg"], fg=p["fg"], font=self.font_h1).pack(side="left")
        tk.Label(brand_row, text="  PRO ", bg=p["accent_soft"], fg=p["accent"], font=self.font_small).pack(side="left", padx=(10, 0), ipady=2)
        tk.Label(left, text=f"voxance 控制台  ·  {self.data_dir}", bg=p["bg"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", pady=(2, 0))

        right = tk.Frame(head, bg=p["bg"])
        right.pack(side="right")
        theme_label = "切到浅色" if self.theme == "dark" else "切到深色"
        self.theme_btn = self._button(right, theme_label, self._toggle_theme)
        self.theme_btn.pack(side="left", padx=(0, 8))
        self._button(right, "网页管理站", self._open_web).pack(side="left", padx=(0, 8))
        self._button(right, "桌面快捷方式", self._make_shortcut).pack(side="left", padx=(0, 8))
        self._button(right, "重新扫描本机程序", self._scan_async, primary=True).pack(side="left")

        # 页标题与一句说明
        intro = tk.Frame(self.root, bg=p["bg"])
        intro.pack(fill="x", padx=28, pady=(2, 6))
        self.page_eyebrow = tk.Label(intro, text="VOXANCE  ·  DESKTOP STUDIO", bg=p["bg"], fg=p["accent"],
                                     font=self.font_small)
        self.page_eyebrow.pack(anchor="w")
        self.page_title = tk.Label(intro, text="开始使用", bg=p["bg"], fg=p["fg"], font=self.font_h1)
        self.page_title.pack(anchor="w", pady=(3, 0))
        self.page_sub = tk.Label(intro, text=TAB_META[0][1], bg=p["bg"], fg=p["muted"], font=self.font)
        self.page_sub.pack(anchor="w", pady=(2, 0))

        # 图标页签
        self.book = ttk.Notebook(self.root, takefocus=0)
        self.book.pack(fill="both", expand=True, padx=22, pady=(0, 6))
        names = ("开始使用", "本机应用", "应用别名", "声纹", "朗读", "指令")
        kinds = ("spark", "apps", "tag", "finger", "speaker", "check")
        tab_frames = []
        for i, (name, kind) in enumerate(zip(names, kinds)):
            frame = tk.Frame(self.book, bg=p["bg"])
            tab_frames.append(frame)
            icon = ui_kit.icon_photo(tk, kind, p["accent"] if i == 0 else p["muted"], 19)
            off = ui_kit.icon_photo(tk, kind, p["muted"], 19)
            on = ui_kit.icon_photo(tk, kind, p["accent"], 19)
            self._tab_icons[i] = (off, on)
            if icon is not None:
                self._photo_keep.append(icon)
            kw = {"image": icon, "compound": "left"} if icon is not None else {}
            self.book.add(frame, text=f"  {name}  ", **kw)

        self._build_setup_tab(tab_frames[0])
        self._build_apps_tab(tab_frames[1])
        self._build_alias_tab(tab_frames[2])
        self._build_voice_tab(tab_frames[3])
        self._build_tts_tab(tab_frames[4])
        self._build_commands_tab(tab_frames[5])
        self.book.bind("<<NotebookTabChanged>>", self._on_tab_change)

        # 底部状态栏
        top_line = tk.Frame(self.root, bg=p["line"], height=1)
        top_line.pack(fill="x", side="bottom")
        bar = tk.Frame(self.root, bg=p["card"])
        bar.pack(fill="x", side="bottom")
        self.status_dot = tk.Label(bar, text="●", bg=p["card"], fg=p["ok"], font=self.font)
        self.status_dot.pack(side="left", padx=(20, 6), pady=9)
        self.status = tk.Label(bar, text="就绪", bg=p["card"], fg=p["fg"], font=self.font_small, anchor="w")
        self.status.pack(side="left", padx=(0, 12), pady=9)
        self.sync_lbl = tk.Label(bar, text="", bg=p["card"], fg=p["muted"], font=self.font_small, anchor="e")
        self.sync_lbl.pack(side="right", padx=20, pady=9)

    def _on_tab_change(self, _e=None):
        try:
            idx = int(self.book.index("current"))
        except Exception:
            return
        if 0 <= idx < len(TAB_META):
            title, sub = TAB_META[idx]
            self.page_title.configure(text=title)
            self.page_sub.configure(text=sub)
            for i, pair in self._tab_icons.items():
                on = pair[1] if i == idx else pair[0]
                if on is None:
                    continue
                try:
                    self.book.tab(self.book.tabs()[i], image=on)
                except Exception:
                    pass

    def _open_web(self):
        try:
            webbrowser.open(WEB_URL)
            self._status("已在默认浏览器打开网页管理站")
        except Exception as e:
            self._status(f"打不开浏览器：{e}")

    def _toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self.pal = ui_kit.PALETTES[self.theme]
        self._save_theme()
        self.theme_btn.configure(text="切到浅色" if self.theme == "dark" else "切到深色")
        self._style()
        self._recolor(self.root, self.pal)
        for tr in (getattr(self, "tree", None), getattr(self, "alias_tree", None)):
            if tr is not None:
                try:
                    tr.tag_configure("odd", background=self.pal["card"])
                    tr.tag_configure("even", background=self.pal["bg_alt"])
                except Exception:
                    pass
        for c in self._cards:
            c.redraw(self.pal)
        for b in self._buttons:
            b.redraw(self.pal)
        for sw in self._switches:
            sw.redraw(self.pal)
        for sl in self._sliders:
            sl.redraw(self.pal)
        self._tab_icons.clear()
        kinds = ("spark", "apps", "tag", "finger", "speaker", "check")
        for i, kind in enumerate(kinds):
            self._tab_icons[i] = (
                ui_kit.icon_photo(tk, kind, self.pal["muted"], 19),
                ui_kit.icon_photo(tk, kind, self.pal["accent"], 19),
            )
        self._on_tab_change()
        self._status(f"已切换到{'浅色' if self.theme == 'light' else '深色'}主题（已记住）")

    def _recolor(self, w: Any, p: dict[str, str]):
        old = ui_kit.PALETTES["dark" if self.theme == "light" else "light"]
        mapping = {old[k]: p[k] for k in old}
        mapping.update({old.get("card", ""): p["card"], old.get("bg", ""): p["bg"]})
        for key in ("bg", "fg", "highlightbackground", "selectcolor", "troughcolor"):
            try:
                val = w.cget(key)
            except Exception:
                continue
            if val in mapping:
                try:
                    w.configure(**{key: mapping[val]})
                except Exception:
                    pass
        for opt in ("bg", "activebackground"):
            try:
                val = w.cget(opt)
            except Exception:
                continue
            if val in mapping:
                try:
                    w.configure(**{opt: mapping[val]})
                except Exception:
                    pass
        try:
            children = w.winfo_children()
        except Exception:
            return
        for ch in children:
            self._recolor(ch, p)

    # ------------------------------------------------------------ 开始使用页

    def _build_setup_tab(self, parent: Any) -> None:
        """装完必做的三步：卡片化 + 图标徽章 + 状态胶囊。"""
        hero_c = ui_kit.RoundedCard(tk, parent, self.pal, bg_key="card", pad=14)
        hero_c.pack(fill="x", padx=14, pady=(4, 4))
        self._cards.append(hero_c)
        hero = hero_c.body
        brand = self._load_brand(52)
        if brand is not None:
            tk.Label(hero, image=brand, bg=self.pal["card"]).pack(side="left", padx=(2, 18))
        htext = tk.Frame(hero, bg=self.pal["card"])
        htext.pack(side="left", fill="x", expand=True)
        tk.Label(htext, text="三步让希沃语音在这台电脑上跑起来", bg=self.pal["card"], fg=self.pal["fg"],
                 font=self.font_h2).pack(anchor="w")
        tk.Label(htext,
                 text="模型不在安装包里（约 230MB），开机待命按商店规则默认关闭，麦克风受系统隐私设置管。",
                 bg=self.pal["card"], fg=self.pal["muted"], font=self.font_small,
                 anchor="w", justify="left", wraplength=840).pack(anchor="w", pady=(4, 0))
        self.setup_summary = tk.Label(hero, text="准备度 · 检查中", bg=self.pal["accent_soft"], fg=self.pal["accent"],
                                      font=self.font_small, padx=12, pady=6)
        self.setup_summary.pack(side="right", padx=(10, 0))

        act1, self.model_lbl = self._setup_row(
            parent, "download", "识别与唤醒模型",
            "没下过就喊不应。下载时切到别的页签照常操作，不会卡住窗口。")
        self.model_btn = self._button(act1, "下载模型（约 230MB）", self._download_models, primary=True)
        self.model_btn.pack(side="left")
        self._button(act1, "只检查状态", self._refresh_setup).pack(side="left", padx=8)

        act2, self.startup_lbl = self._setup_row(
            parent, "power", "开机待命",
            "商店版默认不自启。点右侧跳到系统「启动」页，打开「希沃语音待命」即可。")
        self._button(act2, "打开启动设置", self._open_startup, primary=True).pack(side="left")
        self._button(act2, "复制设置路径", lambda: self._copy("设置 → 应用 → 启动")).pack(side="left", padx=8)

        act3, self.mic_lbl = self._setup_row(
            parent, "mic", "麦克风权限",
            "隐私开关关掉时，麦克风仍能被看到、一录就失败，点右侧打开即可。")
        self._button(act3, "打开麦克风权限", self._open_mic, primary=True).pack(side="left", padx=(0, 8))
        self._button(act3, "检测麦克风", self._probe_mic).pack(side="left")

        foot_c = ui_kit.RoundedCard(tk, parent, self.pal, bg_key="card2", pad=12)
        foot_c.pack(fill="x", padx=14, pady=(4, 10))
        self._cards.append(foot_c)
        foot = foot_c.body
        tk.Label(foot, text="大模型接口与 Key 在网页管理站「AI 模型」里配，云端会自动同步到这台电脑。",
                 bg=self.pal["card2"], fg=self.pal["muted"], font=self.font_small,
                 anchor="w", justify="left", wraplength=660).pack(side="left", fill="x", expand=True)
        self._button(foot, "打开网页管理站", self._open_web, primary=True).pack(side="right")

    def _setup_row(self, parent: Any, icon_kind: str, title: str, hint: str):
        card = self._pack_card(parent, pad=13, pady=(4, 4))
        head = tk.Frame(card, bg=self.pal["card"])
        head.pack(fill="x")
        badge = tk.Label(head, text="  ", bg=self.pal["accent_soft"], fg=self.pal["accent"], font=self.font_small)
        ic = ui_kit.icon_photo(tk, icon_kind, self.pal["accent"], 20)
        if ic is not None:
            badge.configure(image=ic, text="")
            self._photo_keep.append(ic)
        badge.pack(side="left", padx=(0, 12), ipadx=4, ipady=4)
        tk.Label(head, text=title, bg=self.pal["card"], fg=self.pal["fg"], font=self.font_h2,
                 anchor="w").pack(side="left")
        state = tk.Label(head, text="检查中…", bg=self.pal["accent_soft"], fg=self.pal["accent"],
                         font=self.font_small, anchor="e", padx=10, pady=4)
        state.pack(side="right")
        bar = tk.Frame(card, bg=self.pal["card"])
        bar.pack(fill="x", pady=(8, 0))
        btns = tk.Frame(bar, bg=self.pal["card"])
        btns.pack(side="right")
        tk.Label(bar, text=hint, bg=self.pal["card"], fg=self.pal["muted"], font=self.font_small,
                 anchor="w", justify="left", wraplength=520).pack(side="left", fill="x", expand=True, padx=(2, 10))
        return btns, state

    def _refresh_setup(self) -> None:
        try:
            st = envcheck.model_status(self.data_dir)
        except Exception as e:
            self.model_lbl.configure(text=f"查不到：{e}", fg=self.pal["err"])
            return
        if st["ready"]:
            self.model_lbl.configure(text="已就绪", fg=self.pal["ok"])
            try:
                self.model_btn.configure(state="disabled", text="模型已在本地")
            except Exception:
                pass
        else:
            self.model_lbl.configure(text="缺 " + "、".join(st["missing"]), fg=self.pal["warn"])
            try:
                self.model_btn.configure(state="normal", text="下载模型（约 230MB）")
            except Exception:
                pass
        if not getattr(self, "_mic_checked", False):
            self.mic_lbl.configure(text="点「检测麦克风」试一下", fg=self.pal["muted"])
        if hasattr(self, "setup_summary"):
            ready_n = 1 if st["ready"] else 0
            if getattr(self, "_mic_checked", False) and self.mic_lbl.cget("fg") == self.pal["ok"]:
                ready_n += 1
            self.setup_summary.configure(text=f"准备度 {ready_n} / 3")
        self.startup_lbl.configure(
            text="要手动开一次" if envcheck.is_windows() else "只在 Windows 有效", fg=self.pal["muted"])

    def _download_models(self) -> None:
        if self._downloading:
            self._status("模型正在下载，下完会在这里提示")
            return
        self._downloading = True
        try:
            self.model_btn.configure(state="disabled", text="正在下载…")
        except Exception:
            pass
        self.model_lbl.configure(text="下载中…", fg=self.pal["accent"])
        self._status("开始下载模型，过程中可以继续用别的页签")

        def work() -> None:
            try:
                envcheck.download_models(self.data_dir,
                                         lambda t: self._q.put(("setup", t)))
            except Exception as e:
                self._q.put(("error", f"下载模型失败：{e}"))
            finally:
                self._q.put(("modelbusy", None))

        threading.Thread(target=work, daemon=True, name="models").start()

    def _open_startup(self) -> None:
        ok, detail = envcheck.open_settings("startup")
        if ok:
            self.startup_lbl.configure(text="设置页已打开", fg=self.pal["accent"])
            self._status(envcheck.startup_hint())
        else:
            self.startup_lbl.configure(text="没打开，手动去设置", fg=self.pal["warn"])
            self._status(f"{detail}｜手动：设置 → 应用 → 启动")

    def _open_mic(self) -> None:
        ok, detail = envcheck.open_settings("microphone")
        if ok:
            self.mic_lbl.configure(text="设置页已打开：允许桌面应用访问麦克风", fg=self.pal["accent"])
            self._status("在打开的页面里把「让桌面应用访问你的麦克风」打开，再点「检测麦克风」")
        else:
            self.mic_lbl.configure(text="没打开，手动去设置", fg=self.pal["warn"])
            self._status(f"{detail}｜手动：设置 → 隐私和安全性 → 麦克风")

    def _probe_mic(self) -> None:
        self._mic_checked = True
        self.mic_lbl.configure(text="检测中…", fg=self.pal["muted"])

        def work() -> None:
            try:
                res = envcheck.mic_status()
            except Exception as e:
                res = {"state": "unknown", "detail": f"检测失败：{e}"}
            self._q.put(("mic", res))

        threading.Thread(target=work, daemon=True, name="mic").start()

    def _copy(self, text: str) -> None:
        """把「去哪个设置页」这句话塞进剪贴板：说给同事听或照着手点都方便。"""
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self._status(f"已复制：{text}")
        except Exception:
            self._status(text)

    # ------------------------------------------------------------ 本机应用页

    def _build_apps_tab(self, parent: Any) -> None:
        p = self.pal
        search = self._pack_card(parent, pad=14, pady=(8, 6), bg_key="card")
        ic = ui_kit.icon_photo(tk, "search", p["accent"], 20)
        if ic is not None:
            tk.Label(search, image=ic, bg=p["card"]).pack(side="left", padx=(2, 10))
        self._photo_keep.extend([x for x in (ic,) if x is not None])
        tk.Label(search, text="搜索", bg=p["card"], fg=p["muted"], font=self.font).pack(side="left", padx=(0, 8))
        self.q_var = tk.StringVar()
        _, entry = self._entry(search, self.q_var)
        entry.master.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.count_lbl = tk.Label(search, text="", bg=p["accent_soft"], fg=p["accent"],
                                  font=self.font_small, padx=10, pady=4)
        self.count_lbl.pack(side="right")

        body, wrap_holder = self._card(parent, pad=8, bg_key="card")
        wrap_holder.pack(fill="both", expand=True, padx=14, pady=4)
        cols = ("label", "kind", "target", "source")
        self.tree = ttk.Treeview(body, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in (
            ("label", "名称", 260, "w"),
            ("kind", "类型", 90, "w"),
            ("target", "启动目标 / 路径", 480, "w"),
            ("source", "来源", 110, "w"),
        ):
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col == "target"))
        vsb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        try:
            self.tree.tag_configure("odd", background=p["card"])
            self.tree.tag_configure("even", background=p["bg_alt"])
        except Exception:
            pass
        self.tree.bind("<Double-1>", lambda _e: self._alias_from_selection())

        foot = tk.Frame(parent, bg=p["bg"])
        foot.pack(fill="x", padx=14, pady=(8, 10))
        self._button(foot, "设为应用别名…", self._alias_from_selection, primary=True).pack(side="left")
        self._button(foot, "启动一次", self._launch_selection).pack(side="left", padx=8)
        self._button(foot, "打开所在位置", self._reveal_selection).pack(side="left")
        tk.Label(foot, text="双击一行也能存别名", bg=p["bg"], fg=p["muted"],
                 font=self.font_small).pack(side="right")

    def _filter(self) -> None:
        self.view = L.filter_rows(self.rows, self.q_var.get())
        self._fill_tree()

    def _fill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, row in enumerate(self.view):
            self.tree.insert("", "end", iid=str(i),
                             values=(row[0], row[1], row[2], row[3]))
        self.count_lbl.configure(text=f"{len(self.view)} / {len(self.rows)} 条")
        for i in self.tree.get_children():
            try:
                self.tree.item(i, tags=("even" if int(i) % 2 else "odd",))
            except Exception:
                pass

    def _selected_entry(self) -> dict[str, Any] | None:
        sel = self.tree.selection()
        if not sel:
            return None
        try:
            return self.view[int(sel[0])][4]
        except (IndexError, ValueError):
            return None

    def _alias_from_selection(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            self._status("先在上面选一个应用")
            return
        target = L.launch_target(entry)
        preset = L.alias_from_label(str(entry.get("label") or ""))
        result = self._ask_alias(preset, target)
        if not result:
            return
        alias, targets = result
        if alias in self.user and not messagebox.askyesno(
                TITLE, f"别名「{alias}」已经有了：\n{self.user[alias]}\n\n覆盖它？"):
            return
        try:
            self.user = L.add_alias(self.user, alias, targets)
        except ValueError as e:
            messagebox.showerror(TITLE, str(e))
            return
        if self._save_user():
            self._fill_alias_tree()
            self._status(f"「{alias}」已存成应用别名，说「打开{alias}」就能开")

    def _ask_alias(self, preset: str, target: str) -> tuple[str, list[str]] | None:
        p = self.pal
        dlg = tk.Toplevel(self.root)
        dlg.title("设为应用别名")
        dlg.configure(bg=p["bg"])
        dlg.geometry("620x310")
        dlg.transient(self.root)
        dlg.grab_set()

        tk.Label(dlg, text="设为应用别名", bg=p["bg"], fg=p["fg"], font=self.font_h2).pack(anchor="w", padx=24, pady=(22, 2))
        tk.Label(dlg, text="以后说一句短名字，就能打开这个程序。", bg=p["bg"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", padx=24, pady=(0, 12))

        card = ui_kit.RoundedCard(tk, dlg, p, bg_key="card", pad=16)
        card.pack(fill="x", padx=20)
        body = card.body
        tk.Label(body, text="说出口的名字（不用全称）", bg=p["card"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", pady=(0, 4))
        var = tk.StringVar(value=preset)
        sh1, box = self._entry(body, var, width=50)
        sh1.pack(fill="x", pady=(0, 10))

        tk.Label(body, text="启动目标（程序路径，或 shell:AppsFolder\\<AppID>）", bg=p["card"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", pady=(2, 4))
        tvar = tk.StringVar(value=target)
        sh2, tbox = self._entry(body, tvar, width=50, font=self.font_small)
        sh2.pack(fill="x")
        box.focus_set()
        box.select_range(0, "end")

        out: dict[str, Any] = {}

        def ok() -> None:
            name = var.get().strip()
            if not name:
                messagebox.showerror(TITLE, "别名不能为空")
                return
            goal = tvar.get().strip()
            if not goal:
                messagebox.showerror(TITLE, "启动目标不能为空（填程序路径，或商店应用的 shell:AppsFolder\\…）")
                return
            out["value"] = (name, [goal])
            dlg.destroy()

        row = tk.Frame(dlg, bg=p["bg"])
        row.pack(fill="x", padx=20, pady=16)
        self._button(row, "存下来", ok, primary=True).pack(side="right")
        self._button(row, "取消", dlg.destroy).pack(side="right", padx=8)
        dlg.bind("<Return>", lambda _e: ok())
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        self.root.wait_window(dlg)
        return out.get("value")

    def _launch_selection(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            self._status("先选一个应用")
            return
        msg, started = index.start(entry)
        self._status(msg)
        if not started:
            messagebox.showwarning(TITLE, msg)

    def _reveal_selection(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            self._status("先选一个应用")
            return
        target = str(entry.get("target") or "")
        if str(entry.get("kind") or "").lower() == "uwp" or not target:
            self._status("商店应用没有可直接打开的文件夹")
            return
        if platform.system() != "Windows":
            self._status(f"只能在 Windows 上打开位置：{target}")
            return
        try:
            subprocess.Popen(["explorer.exe", f"/select,{target}"])
        except Exception as e:
            self._status(f"打开位置失败：{e}")

    def _scan_async(self) -> None:
        if self._scanning:
            return
        self._scanning = True
        self._status("正在扫描本机程序（第一次要几十秒）…")
        threading.Thread(target=self._scan_worker, daemon=True, name="scan").start()

    def _scan_worker(self) -> None:
        try:
            found = index.scan()
            if found:
                try:
                    index.save(found, self.index_file)
                except Exception as e:
                    log.warning("写应用索引失败：%s", e)
            self._q.put(("scan", found))
        except Exception as e:
            self._q.put(("error", f"扫描失败：{e}"))
            self._q.put(("scan", None))

    # ------------------------------------------------------------ 别名页

    def _build_alias_tab(self, parent: Any) -> None:
        p = self.pal
        head = self._pack_card(parent, pad=16, pady=(8, 6))
        left = tk.Frame(head, bg=p["card"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="说「打开某某」，它就按这里的对应关系启动", bg=p["card"], fg=p["fg"],
                 font=self.font_h2).pack(anchor="w")
        tk.Label(left, text="与 data/apps.json、网页管理站和云同步共用一份，保存后下一句就生效。",
                 bg=p["card"], fg=p["muted"], font=self.font_small).pack(anchor="w", pady=(4, 0))
        self.alias_count = tk.Label(head, text="0 条别名", bg=p["accent_soft"], fg=p["accent"],
                                    font=self.font_small, padx=10, pady=4)
        self.alias_count.pack(side="right")

        body, wrap_holder = self._card(parent, pad=8, bg_key="card")
        wrap_holder.pack(fill="both", expand=True, padx=14, pady=4)
        self.alias_tree = ttk.Treeview(body, columns=("alias", "target"),
                                       show="headings", selectmode="browse")
        self.alias_tree.heading("alias", text="说法")
        self.alias_tree.heading("target", text="启动目标")
        self.alias_tree.column("alias", width=230, anchor="w")
        self.alias_tree.column("target", width=580, anchor="w", stretch=True)
        vsb = ttk.Scrollbar(body, orient="vertical", command=self.alias_tree.yview)
        self.alias_tree.configure(yscrollcommand=vsb.set)
        self.alias_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        try:
            self.alias_tree.tag_configure("odd", background=p["card"])
            self.alias_tree.tag_configure("even", background=p["bg_alt"])
        except Exception:
            pass

        foot = tk.Frame(parent, bg=p["bg"])
        foot.pack(fill="x", padx=14, pady=(8, 10))
        self._button(foot, "新增…", self._add_alias_dialog, primary=True).pack(side="left")
        self._button(foot, "编辑…", self._edit_alias_dialog).pack(side="left", padx=8)
        self._button(foot, "删除", self._delete_alias, danger=True).pack(side="left")

    def _fill_alias_tree(self) -> None:
        self.alias_tree.delete(*self.alias_tree.get_children())
        for i, (alias, target) in enumerate(L.alias_rows(self.user)):
            self.alias_tree.insert("", "end", iid=str(i), values=(alias, target))
        try:
            for i in self.alias_tree.get_children():
                self.alias_tree.item(i, tags=("even" if int(i) % 2 else "odd",))
            if hasattr(self, "alias_count"):
                self.alias_count.configure(text=f"{len(self.user)} 条别名")
        except Exception:
            pass

    def _selected_alias(self) -> str | None:
        sel = self.alias_tree.selection()
        if not sel:
            return None
        keys = list(self.user.keys())
        try:
            return keys[int(sel[0])]
        except (IndexError, ValueError):
            return None

    def _add_alias_dialog(self) -> None:
        result = self._ask_alias("", "")
        if result:
            self._commit_alias(*result)

    def _edit_alias_dialog(self) -> None:
        alias = self._selected_alias()
        if alias is None:
            self._status("先选一条别名")
            return
        targets = self.user.get(alias) or [""]
        result = self._ask_alias(alias, targets[0])
        if result is None:
            return
        new_alias, new_targets = result
        user = L.remove_alias(self.user, alias) if new_alias != alias else dict(self.user)
        try:
            self.user = L.add_alias(user, new_alias, new_targets)
        except ValueError as e:
            messagebox.showerror(TITLE, str(e))
            return
        if self._save_user():
            self._fill_alias_tree()

    def _commit_alias(self, alias: str, targets: list[str]) -> None:
        try:
            self.user = L.add_alias(self.user, alias, targets)
        except ValueError as e:
            messagebox.showerror(TITLE, str(e))
            return
        if self._save_user():
            self._fill_alias_tree()

    def _delete_alias(self) -> None:
        alias = self._selected_alias()
        if alias is None:
            self._status("先选一条别名")
            return
        if not messagebox.askyesno(TITLE, f"删掉别名「{alias}」？\n（只是这条映射，不影响应用本身）"):
            return
        self.user = L.remove_alias(self.user, alias)
        if self._save_user():
            self._fill_alias_tree()

    def _save_user(self) -> bool:
        try:
            L.save_user_file(self.apps_file, self.user)
            apps.install_user(self.apps_file)  # 本进程的启动逻辑立刻用上新表
        except Exception as e:
            messagebox.showerror(TITLE, f"写 apps.json 失败：{e}")
            return False
        self._status(f"已保存 {len(self.user)} 条应用别名 → {self.apps_file.name}")
        self._sync_async()
        return True

    # ------------------------------------------------------------ 声纹页

    # ------------------------------------------------------------ 朗读页

    def _build_tts_tab(self, parent: Any) -> None:
        """念不念、用什么音色、多快。"""
        p = self.pal
        stc = self._pack_card(parent, pad=18, pady=(8, 5), bg_key="card2")
        tk.Label(stc, text="当前朗读状态", bg=p["card2"], fg=p["muted"], font=self.font_small).pack(anchor="w")
        self.tts_state = tk.Label(stc, text="", bg=p["card2"], fg=p["fg"], font=self.font_h2, anchor="w", justify="left")
        self.tts_state.pack(fill="x", pady=(4, 4))
        self.tts_hint = tk.Label(stc, text="", bg=p["card2"], fg=p["muted"], font=self.font_small,
                                 anchor="w", justify="left")
        self.tts_hint.pack(fill="x")

        card = self._pack_card(parent, pad=20, pady=(5, 5))
        self.t_enabled = tk.BooleanVar(value=True)
        sw = ui_kit.SwitchRow(tk, card, "让助手把回话念出来（关掉只看屏幕提示条，功能照常）",
                              self.t_enabled, p, font=self.font, command=self._save_tts)
        sw.pack(fill="x", pady=(0, 14))
        self._switches.append(sw)

        row1 = tk.Frame(card, bg=p["card"])
        row1.pack(fill="x", pady=(0, 10))
        tk.Label(row1, text="音色", bg=p["card"], fg=p["muted"], font=self.font,
                 width=10, anchor="w").pack(side="left")
        names = ttssettings.voices()
        self.t_voice_names = names
        self.t_voice = tk.StringVar(value="")
        box = ttk.Combobox(row1, textvariable=self.t_voice, width=30, values=names, font=self.font_small)
        box.pack(side="left")
        if not names:
            box.configure(state="normal")
        tk.Label(row1, text="可只填关键字，例如 Huihui / Xiaoxiao", bg=p["card"], fg=p["muted"],
                 font=self.font_small).pack(side="left", padx=10)

        chips = tk.Frame(card, bg=p["card"])
        chips.pack(fill="x", padx=(0, 0), pady=(0, 12))
        tk.Label(chips, text="快捷音色", bg=p["card"], fg=p["dim"], font=self.font_small).pack(side="left", padx=(0, 8))
        for vname in ("Huihui", "Xiaoxiao", "Yaoyao", "Yunxi", "Yunyang", "Aria"):
            b = self._button(chips, vname, lambda n=vname: (self.t_voice.set(n), self._save_tts()))
            b.pack(side="left", padx=(0, 6))

        row2 = tk.Frame(card, bg=p["card"])
        row2.pack(fill="x")
        self.t_rate = tk.IntVar(value=ttssettings.DEFAULT_RATE)
        sl = ui_kit.SliderRow(tk, card, "语速", self.t_rate, ttssettings.MIN_RATE, ttssettings.MAX_RATE,
                              10, p, width=330, fmt=lambda v: str(int(round(float(v)))), font=self.font)
        sl.pack(fill="x", pady=(2, 6))
        self._sliders.append(sl)
        tk.Label(card, text="200 是常态；赶时间往 240~280 调，讲台吵就往 180 调",
                 bg=p["card"], fg=p["dim"], font=self.font_small).pack(anchor="w", padx=(0, 0))

        act = tk.Frame(parent, bg=p["bg"])
        act.pack(fill="x", padx=14, pady=(8, 2))
        self._button(act, "试听一句", self._preview_tts, primary=True).pack(side="left")
        self._button(act, "保存朗读设置", self._save_tts).pack(side="left", padx=8)
        tk.Label(parent,
                 text="与网页「语音朗读」共用 data/tts.json：这边改完立即生效，网页改完 2 秒内跟上，不用重启待命。",
                 bg=p["bg"], fg=p["muted"], font=self.font_small, anchor="w", justify="left",
                 wraplength=820).pack(fill="x", padx=18, pady=(4, 0))

    # ------------------------------------------------------------ 指令页

    def _build_commands_tab(self, parent: Any) -> None:
        """全部固定指令：按分组列出，每条一个「详情」就地展开。"""
        p = self.pal
        total = len(cmdhelp.rows())
        bar = tk.Frame(parent, bg=p["bg"])
        bar.pack(fill="x", padx=14, pady=(8, 2))
        tk.Label(bar, text=f"共 {total} 条", bg=p["bg"], fg=p["muted"], font=self.font_small).pack(side="left")
        self._button(bar, "全部收起", self._collapse_commands).pack(side="right")

        inner = self._scroll_area(parent)

        self._cmd_open: list[dict[str, Any]] = []
        for g in cmdhelp.groups():
            body = self._pack_card(inner, pad=16, pady=(4, 4))
            head = tk.Frame(body, bg=p["card"])
            head.pack(fill="x", pady=(0, 2))
            tk.Label(head, text=g["name"], bg=p["card"], fg=p["fg"], font=self.font_h2).pack(side="left")
            tk.Label(head, text=f'{len(g["items"])} 条', bg=p["card"], fg=p["dim"],
                     font=self.font_small).pack(side="right")
            for item in g["items"]:
                self._cmd_row(body, item)

    def _scroll_area(self, parent: Any) -> Any:
        """一列可滚的内容区；没有真 tkinter（单测里的桩）时退化成普通 Frame。"""
        p = self.pal
        wrap = tk.Frame(parent, bg=p["bg"])
        wrap.pack(fill="both", expand=True, pady=(0, 4))
        plain = tk.Frame(wrap, bg=p["bg"])
        cv = tk.Canvas(wrap, bg=p["bg"], highlightthickness=0, bd=0)
        if not (hasattr(cv, "yview") and hasattr(cv, "create_window")):
            plain.pack(fill="both", expand=True)
            return plain
        try:
            vsb = ttk.Scrollbar(wrap, orient="vertical", command=cv.yview)
            cv.configure(yscrollcommand=vsb.set)
            vsb.pack(side="right", fill="y", padx=(6, 10))
        except Exception:
            pass
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=p["bg"])
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))

        def _wheel(e):
            cv.yview_scroll(-3 if getattr(e, "delta", 0) > 0 else 3, "units")

        cv.bind("<Enter>", lambda _e: self.root.bind_all("<MouseWheel>", _wheel))
        cv.bind("<Leave>", lambda _e: self.root.unbind_all("<MouseWheel>"))
        return inner

    def _cmd_row(self, parent: Any, item: dict[str, Any]) -> None:
        p = self.pal
        row = tk.Frame(parent, bg=p["card"])
        row.pack(fill="x", pady=(1, 0))
        tk.Label(row, text=item["label"], bg=p["card"], fg=p["fg"], font=self.font,
                 width=12, anchor="w").pack(side="left")
        btn = self._button(row, "详情", None)
        btn.pack(side="right", padx=(8, 0))
        tk.Label(row, text=item["desc"], bg=p["card"], fg=p["muted"], font=self.font_small,
                 anchor="w", justify="left").pack(side="left", fill="x", expand=True)

        detail = tk.Label(parent, text=self._cmd_detail_text(item), bg=p["card2"], fg=p["muted"],
                          font=self.font_small, anchor="w", justify="left", wraplength=740,
                          padx=12, pady=7)
        state: dict[str, Any] = {"detail": detail, "shown": False, "btn": btn, "after": row}

        def toggle():
            if state["shown"]:
                detail.pack_forget()
            else:
                detail.pack(fill="x", padx=(6, 2), pady=(3, 6), after=state["after"])
            state["shown"] = not state["shown"]
            btn.configure(text="收起" if state["shown"] else "详情")

        btn.configure(command=toggle)
        self._cmd_open.append(state)

    @staticmethod
    def _cmd_detail_text(item: dict[str, Any]) -> str:
        zh = " / ".join(item["zh"]) or item["label"]
        repeat = ("可以带次数：说「" + item["label"] + "三下」就连做三次") if item["repeatable"] else "一次一句"
        lines = [f'怎么说：{zh}', f'执行什么：{item["desc"]}', f'连说：{repeat}']
        if item["note"]:
            lines.append(f'什么时候用：{item["note"]}')
        return "\n".join(lines)

    def _collapse_commands(self) -> None:
        for st in getattr(self, "_cmd_open", []):
            if st["shown"]:
                st["detail"].pack_forget()
                st["shown"] = False
                st["btn"].configure(text="详情")
        self._status("指令页已全部收起")

    def _refresh_tts(self) -> None:
        try:
            st = ttssettings.settings(ttssettings.file_path(), lang=self.cfg.language)
        except Exception as e:
            self.tts_state.configure(text=f"读不到朗读设置：{e}", fg=self.pal["err"])
            return
        self.tts_state.configure(
            text=f"朗读：{'开' if st['enabled'] else '关'}　音色 {st['voice']}　语速 {st['rate']}",
            fg=self.pal["ok"] if st["enabled"] else self.pal["warn"])
        extra = "音色列表读不到（非 Windows 或没装 SAPI），可以手填关键字" \
            if not self.t_voice_names else f"本机可用音色 {len(self.t_voice_names)} 个"
        comp = "被环境变量 VOXANCE_TTS* 固定，改文件不生效" \
            if ("VOXANCE_TTS" in os.environ or "VOXANCE_TTS_VOICE" in os.environ) else \
            "网页和窗口改的是同一个文件"
        self.tts_hint.configure(text=f"{extra}　·　{comp}")
        self.t_enabled.set(bool(st["enabled"]))
        self.t_voice.set(str(st["voice"]))
        self.t_rate.set(int(st["rate"]))

    def _save_tts(self) -> None:
        try:
            st = ttssettings.set_all(enabled=bool(self.t_enabled.get()),
                                     rate=int(float(self.t_rate.get())),
                                     voice=str(self.t_voice.get()).strip(),
                                     lang=self.cfg.language)
        except Exception as e:
            messagebox.showerror(TITLE, f"保存失败：{e}")
            return
        self._status(f"朗读已保存：{'开' if st['enabled'] else '关'}，"
                     f"音色 {st['voice']}，语速 {st['rate']}（2 秒内生效）")
        self._refresh_tts()
        self._sync_async()

    def _preview_tts(self) -> None:
        """先按窗口上当前的三个值存一份再念，这样试听听到的就是待会儿要用的。"""
        try:
            ttssettings.set_all(enabled=True, rate=int(float(self.t_rate.get())),
                                voice=str(self.t_voice.get()).strip(), lang=self.cfg.language)
        except Exception:
            pass
        self._status("正在试听…")
        text = "你好，我是希沃语音。这句话用的是现在的音色和语速。"

        def work() -> None:
            ok, msg = ttssettings.preview(text, lang=self.cfg.language)
            self._q.put(("tts", (ok, msg)))

        threading.Thread(target=work, daemon=True).start()

    def _build_voice_tab(self, parent: Any) -> None:
        p = self.pal
        stc = self._pack_card(parent, pad=18, pady=(8, 5), bg_key="card2")
        tk.Label(stc, text="声纹识别状态", bg=p["card2"], fg=p["muted"], font=self.font_small).pack(anchor="w")
        self.voice_state = tk.Label(stc, text="", bg=p["card2"], fg=p["fg"], font=self.font_h2,
                                    anchor="w", justify="left")
        self.voice_state.pack(fill="x", pady=(4, 4))
        self.voice_hint = tk.Label(stc, text="", bg=p["card2"], fg=p["muted"], font=self.font_small,
                                   anchor="w", justify="left")
        self.voice_hint.pack(fill="x")

        card = self._pack_card(parent, pad=20, pady=(5, 5))
        self.v_enabled = tk.BooleanVar(value=False)
        sw = ui_kit.SwitchRow(tk, card, "只认我的声音（关掉就是谁喊都应）",
                              self.v_enabled, p, font=self.font, command=self._save_voice)
        sw.pack(fill="x", pady=(0, 14))
        self._switches.append(sw)

        self.v_threshold = tk.DoubleVar(value=0.62)
        sl = ui_kit.SliderRow(tk, card, "判定阈值", self.v_threshold, 0.30, 0.90, 0.01, p,
                              width=330, fmt=lambda v: f"{float(v):.2f}", font=self.font)
        sl.pack(fill="x", pady=(0, 8))
        self._sliders.append(sl)
        tk.Label(card, text="本人通常 ≥0.70，别人通常 ≤0.40；老被拒往 0.55 调，偶尔放进别人往 0.68 调",
                 bg=p["card"], fg=p["dim"], font=self.font_small).pack(anchor="w", pady=(0, 12))

        row2 = tk.Frame(card, bg=p["card"])
        row2.pack(fill="x")
        tk.Label(row2, text="免唤醒续说", bg=p["card"], fg=p["muted"], font=self.font,
                 width=10, anchor="w").pack(side="left")
        self.v_followup = tk.Spinbox(row2, from_=5, to=120, increment=5, width=6,
                                     bg=p["card2"], fg=p["fg"], insertbackground=p["accent"],
                                     buttonbackground=p["card2"], relief="flat",
                                     highlightthickness=1, highlightbackground=p["line"], font=self.font)
        self.v_followup.pack(side="left", ipady=4)
        tk.Label(row2, text="秒（确认是本人后，这段时间接着说不用再喊唤醒词）",
                 bg=p["card"], fg=p["muted"], font=self.font_small).pack(side="left", padx=10)

        act = tk.Frame(parent, bg=p["bg"])
        act.pack(fill="x", padx=14, pady=(8, 2))
        self._button(act, "注册声纹（录 3 句）", self._enroll, primary=True).pack(side="left")
        self._button(act, "只测一句", self._test_voice).pack(side="left", padx=8)
        self._button(act, "清除模板", self._clear_template, danger=True).pack(side="left")
        self._button(act, "保存声纹设置", self._save_voice).pack(side="right")

        tk.Label(parent, text="注册时按提示说 3 句、每句 3 秒；模型约 27MB，没下过会先下载。模板只留本机，不上传云端。",
                 bg=p["bg"], fg=p["muted"], font=self.font_small, anchor="w", justify="left",
                 wraplength=820).pack(fill="x", padx=18, pady=(4, 0))

    def _refresh_voice(self) -> None:
        try:
            st = L.voiceprint_state()
        except Exception as e:
            self.voice_state.configure(text=f"读不到声纹配置：{e}", fg=self.pal["err"])
            return
        if st["enrolled"]:
            head = f"已注册（{st['enrolled_at'] or '时间未知'}）"
            color = self.pal["ok"]
        else:
            head = "还没注册"
            color = self.pal["warn"]
        self.voice_state.configure(
            text=f"声纹：{head}　开关 {'开' if st['enabled'] else '关'}　"
                 f"阈值 {st['threshold']:.2f}　续说 {st['followup']} 秒",
            fg=color)
        self.voice_hint.configure(
            text=("模型已就绪" if st["model"] else "声纹模型还没下载（注册时会自动下）")
            + "　·　模板只留在这台机器，云同步不含它")
        self.v_enabled.set(bool(st["enabled"]))
        self.v_threshold.set(float(st["threshold"]))
        self.v_followup.delete(0, "end")
        self.v_followup.insert(0, str(int(st["followup"])))

    def _save_voice(self) -> None:
        try:
            follow = int(float(self.v_followup.get()))
            st = voiceprint.set_switch(bool(self.v_enabled.get()),
                                       threshold=float(self.v_threshold.get()),
                                       followup=follow)
        except Exception as e:
            messagebox.showerror(TITLE, f"保存失败：{e}")
            return
        self._status(f"声纹已保存：{'开' if st['enabled'] else '关'}，"
                     f"阈值 {st['threshold']:.2f}，续说 {st['followup']} 秒（下一句就生效）")
        self._refresh_voice()
        self._sync_async()

    def _enroll(self) -> None:
        if self._voicing:
            self._status("还在录音，先说眼前这一句")
            return
        self._voicing = True
        self._status("准备注册声纹…")
        threading.Thread(target=self._enroll_worker, daemon=True, name="enroll").start()

    def _enroll_worker(self) -> None:
        from . import enroll

        try:
            self._q.put(("status", "检查声纹模型（没下过会先下载，约 27MB）…"))
            model = voiceprint.ensure_model()
            if model is None:
                self._q.put(("error", "声纹模型没下下来，注册不了。先联网跑一次 voxance --prepare"))
                return
            wavs = []
            for i in range(1, 4):
                self._q.put(("status", f"第 {i}/3 句：现在说话（3 秒）…"))
                wavs.append(enroll.record(3.0))
            self._q.put(("status", "计算声纹模板…"))
            res = voiceprint.enroll(wavs)
            if not res.get("ok"):
                self._q.put(("error", "注册失败：" + str(res.get("error"))))
            else:
                weak = res.get("weak") or []
                extra = f"，有 {len(weak)} 对相似度偏低，建议重录" if weak else ""
                self._q.put(("done", f"注册成功：{res['count']} 句，阈值 {res['threshold']}{extra}"))
        except Exception as e:
            self._q.put(("error", f"注册出错：{e}"))
        finally:
            self._q.put(("voicebusy", None))
            self._q.put(("voicerefresh", None))

    def _test_voice(self) -> None:
        if self._voicing:
            return
        self._voicing = True
        self._status("准备测试…")
        threading.Thread(target=self._test_worker, daemon=True, name="vtest").start()

    def _test_worker(self) -> None:
        from . import enroll

        try:
            if voiceprint.template() is None:
                self._q.put(("error", "还没注册过，先点「注册声纹」"))
                return
            self._q.put(("status", "说一句（3 秒），只打分不改模板…"))
            wav = enroll.record(3.0)
            ok, score = voiceprint.check(wav)
            thr = voiceprint.settings()["threshold"]
            self._q.put(("done", f"相似度 {score}，阈值 {thr:.2f} → {'通过' if ok else '没通过'}"))
        except Exception as e:
            self._q.put(("error", f"测试出错：{e}"))
        finally:
            self._q.put(("voicebusy", None))

    def _clear_template(self) -> None:
        if not messagebox.askyesno(TITLE, "清掉声纹模板？\n换人或换麦克风时才需要，开关和阈值会保留。"):
            return
        try:
            voiceprint.clear()
        except Exception as e:
            messagebox.showerror(TITLE, f"清除失败：{e}")
            return
        self._status("声纹模板已清除")
        self._refresh_voice()
        self._sync_async()

    # ------------------------------------------------------------ 桌面快捷方式

    @staticmethod
    def _shortcut_parts() -> tuple[Path, Path, str]:
        """桌面 lnk 路径、目标 exe、参数 —— 手动按钮和自动补建共用一份推导。"""
        exe = Path(sys.executable)
        frozen = bool(getattr(sys, "frozen", False))
        target_exe, args = L.shortcut_target(frozen, exe, exe.with_name("pythonw.exe").exists())
        lnk = Path(os.path.expanduser("~")) / "Desktop" / L.DESKTOP_LNK_NAME
        return lnk, target_exe, args

    def ensure_shortcut(self) -> bool:
        """静默补建桌面图标：商店版装完桌面上是空的，用户第一反应是「装哪去了」。

        只建一次，成功后在 %LOCALAPPDATA%\\voxance\\ 留一个 marker；
        不想要这套行为就把环境变量 VOXANCE_NO_SHORTCUT 设成 1。
        """
        if platform.system() != "Windows":
            return False
        lnk, target_exe, args = self._shortcut_parts()
        marker = P.user_dir() / L.SHORTCUT_MARKER
        disabled = os.environ.get("VOXANCE_NO_SHORTCUT", "").strip() not in ("", "0")
        if not L.should_create_shortcut(lnk, marker, disabled):
            return False
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                L.shortcut_script(target_exe, args, lnk)],
                               capture_output=True, text=True, timeout=30)
        except Exception:
            log.warning("自动创建桌面快捷方式失败", exc_info=True)
            return False
        if r.returncode != 0 or not lnk.exists():
            log.warning("自动创建桌面快捷方式失败：%s", (r.stderr or r.stdout or "").strip()[:200])
            return False
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("ok\n", encoding="utf-8")
        except Exception:
            log.warning("写快捷方式 marker 失败", exc_info=True)
        log.info("桌面快捷方式已补建：%s", lnk)
        return True

    def _make_shortcut(self) -> None:
        if platform.system() != "Windows":
            self._status("只支持 Windows")
            return
        lnk, target_exe, args = self._shortcut_parts()
        script = L.shortcut_script(target_exe, args, lnk)
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                               capture_output=True, text=True, timeout=30)
        except Exception as e:
            self._status(f"创建快捷方式失败：{e}")
            return
        if r.returncode == 0 and lnk.exists():
            self._status(f"桌面快捷方式已创建：{lnk}")
        else:
            detail = (r.stderr or r.stdout or "").strip()[:160]
            self._status(f"创建失败：{detail or '桌面路径不存在'}")

    # ------------------------------------------------------------ 云同步

    def _sync_async(self) -> None:
        c = self.cloud
        if c is None or not getattr(c, "enabled", False):
            self._sync_text("仅本机（没配云同步）")
            return
        self._sync_text("同步中…")

        def work() -> None:
            try:
                c.push()
                self._q.put(("synced", "已同步到云端"))
            except Exception as e:
                self._q.put(("syncfail", f"同步失败：{str(e)[:100]}"))

        threading.Thread(target=work, daemon=True, name="sync").start()

    # ------------------------------------------------------------ 状态与轮询

    def _status(self, text: str) -> None:
        self.status.configure(text=text)

    def _sync_text(self, text: str) -> None:
        self.sync_lbl.configure(text=text)

    def _refresh_all(self) -> None:
        self._refresh_setup()
        self._fill_tree()
        self._fill_alias_tree()
        self._refresh_voice()
        self._refresh_tts()
        self._sync_text("仅本机" if not getattr(self.cloud, "enabled", False) else "已配云同步")
        if not self.entries:
            self._status("还没扫到本机程序：点右上「重新扫描本机程序」")

    def _pump(self) -> None:
        try:
            while True:
                kind, payload = self._q.get_nowait()
                if kind == "status":
                    self._status(str(payload))
                elif kind == "done":
                    self._status(str(payload))
                elif kind == "error":
                    self._status(str(payload))
                    messagebox.showwarning(TITLE, str(payload))
                elif kind == "scan":
                    self._scanning = False
                    if payload:
                        self.entries = list(payload)
                        self.rows = L.index_rows(self.entries)
                        self._filter()
                        self._status(f"扫描完成：{len(self.entries)} 个应用")
                    else:
                        self._status("这台机器扫不到应用清单（不是 Windows，或者没有开始菜单）")
                elif kind == "voicebusy":
                    self._voicing = False
                elif kind == "voicerefresh":
                    self._refresh_voice()
                elif kind == "synced":
                    self._sync_text(str(payload))
                elif kind == "syncfail":
                    self._sync_text(str(payload))
                elif kind == "setup":
                    self._status(str(payload))
                elif kind == "modelbusy":
                    self._downloading = False
                    self._refresh_setup()
                elif kind == "tts":
                    ok, msg = payload if isinstance(payload, tuple) else (False, str(payload))
                    self._status(str(msg))
                    self.tts_state.configure(fg=self.pal["ok"] if ok else self.pal["err"])
                elif kind == "mic":
                    res = payload or {}
                    state = res.get("state", "unknown")
                    color = self.pal["ok"] if state == "ok" else (self.pal["err"] if state in ("blocked", "error") else self.pal["warn"])
                    self.mic_lbl.configure(text=envcheck.mic_hint(state), fg=color)
                    self._status(res.get("detail") or "")
        except queue.Empty:
            pass
        self.root.after(150, self._pump)


def main(argv: list[str] | None = None) -> int:
    """`voxance --client` 的入口。"""
    _ = argv or []
    if not TK_OK:
        print("这台机器没有 tkinter，客户端窗口起不来。")
        print("命令行仍可用：voxance --enroll-speaker / voxance --paths")
        return 2
    if platform.system() == "Windows":
        try:
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                ctypes.windll.user32.SetProcessDPIAware()
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("voxance.Voxance")
        except Exception:
            pass
    root = tk.Tk()
    try:
        client = Client(root)
        client.ensure_shortcut()   # 商店版装完桌面是空的，第一次开窗顺手补一个图标
    except Exception as e:  # pragma: no cover
        log.exception("客户端启动失败")
        try:
            root.destroy()
        except Exception:
            pass
        print(f"客户端启动失败：{e}")
        return 1
    root.mainloop()
    return 0
