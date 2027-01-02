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

from .. import clientlogic as L, config, crash, envcheck, index, paths as P, ui_kit
from . import runtime as rt
from .constants import TAB_META, TITLE, WEB_URL
from .tabs.setup import SetupTab
from .tabs.apps import AppsTab
from .tabs.aliases import AliasesTab
from .tabs.voice import VoiceTab
from .tabs.tts import TtsTab
from .tabs.commands import CommandsTab
from .tabs.health import HealthTab

log = logging.getLogger("voxance.client")
_CJK_FONTS = ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "SimHei")

def _pick_font(root: Any, size: int = 10, bold: bool = False) -> tuple:
    try:
        families = set(root.tk.call("font", "families"))
    except Exception:
        families = set()
    for name in _CJK_FONTS:
        if name in families:
            return (name, size, "bold" if bold else "normal")
    return ("TkDefaultFont", size, "bold" if bold else "normal")


class Client(SetupTab, AppsTab, AliasesTab, VoiceTab, TtsTab, CommandsTab, HealthTab):
    def __init__(self, root: Any) -> None:
        self.root = root
        self.cfg = config.Config.from_env()
        self.data_dir = Path(self.cfg.data_dir)
        self.apps_file = Path(self.cfg.apps_file)
        self.user: dict[str, list[str]] = L.load_user_file(self.apps_file)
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
        style = rt.ttk.Style(self.root)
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
        img = ui_kit.brand_photo(rt.tk, P.resource_dir() / "assets" / "store" / "icon-1024.png", size)
        if img is not None:
            self._brand_imgs[size] = img
        return img

    def _card(self, parent: Any, pad: int = 18, pady: int = 10, bg_key: str = "card"):
        holder = rt.tk.Frame(parent, bg=self.pal["bg"])
        c = ui_kit.RoundedCard(rt.tk, holder, self.pal, bg_key=bg_key, pad=pad)
        c.pack(fill="both", expand=True)
        self._cards.append(c)
        holder._vox_card = c  # type: ignore[attr-defined]
        return c.body, holder

    def _pack_card(self, parent: Any, pad: int = 18, pady: tuple[int, int] = (6, 6), bg_key: str = "card"):
        body, holder = self._card(parent, pad=pad, bg_key=bg_key)
        holder.pack(fill="x", padx=14, pady=pady)
        return body

    def _button(self, parent: Any, text: str, command, primary: bool = False, danger: bool = False):
        b = ui_kit.PillButton(rt.tk, parent, text, command, self.pal, primary=primary,
                              font=self.font, danger=danger)
        self._buttons.append(b)
        return b

    def _entry(self, parent: Any, variable: Any, width: int = 30, font=None):
        shell = rt.tk.Frame(parent, bg=self.pal["line"], padx=1, pady=1)
        e = rt.tk.Entry(shell, textvariable=variable, bg=self.pal["card2"], fg=self.pal["fg"],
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
        head = rt.tk.Frame(self.root, bg=p["bg"])
        head.pack(fill="x", padx=26, pady=(14, 6))
        logo = self._load_brand(56)
        if logo is not None:
            rt.tk.Label(head, image=logo, bg=p["bg"]).pack(side="left", padx=(0, 12))
        left = rt.tk.Frame(head, bg=p["bg"])
        left.pack(side="left", fill="x", expand=True)
        brand_row = rt.tk.Frame(left, bg=p["bg"])
        brand_row.pack(anchor="w")
        rt.tk.Label(brand_row, text="希沃语音", bg=p["bg"], fg=p["fg"], font=self.font_h1).pack(side="left")
        rt.tk.Label(brand_row, text="  PRO ", bg=p["accent_soft"], fg=p["accent"], font=self.font_small).pack(side="left", padx=(10, 0), ipady=2)
        rt.tk.Label(left, text=f"voxance 控制台  ·  {self.data_dir}", bg=p["bg"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", pady=(2, 0))

        right = rt.tk.Frame(head, bg=p["bg"])
        right.pack(side="right")
        theme_label = "切到浅色" if self.theme == "dark" else "切到深色"
        self.theme_btn = self._button(right, theme_label, self._toggle_theme)
        self.theme_btn.pack(side="left", padx=(0, 8))
        self._button(right, "网页管理站", self._open_web).pack(side="left", padx=(0, 8))
        self._button(right, "桌面快捷方式", self._make_shortcut).pack(side="left", padx=(0, 8))
        self._button(right, "重新扫描本机程序", self._scan_async, primary=True).pack(side="left")

        # 页标题与一句说明
        intro = rt.tk.Frame(self.root, bg=p["bg"])
        intro.pack(fill="x", padx=28, pady=(2, 6))
        self.page_eyebrow = rt.tk.Label(intro, text="VOXANCE  ·  DESKTOP STUDIO", bg=p["bg"], fg=p["accent"],
                                     font=self.font_small)
        self.page_eyebrow.pack(anchor="w")
        self.page_title = rt.tk.Label(intro, text="开始使用", bg=p["bg"], fg=p["fg"], font=self.font_h1)
        self.page_title.pack(anchor="w", pady=(3, 0))
        # 副标题只在 TAB_META 里写了才显示（现在统一不写，界面上只留标题）
        self.page_sub = rt.tk.Label(intro, text=TAB_META[0][1], bg=p["bg"], fg=p["muted"], font=self.font)
        if TAB_META[0][1]:
            self.page_sub.pack(anchor="w", pady=(2, 0))

        # 图标页签
        self.book = rt.ttk.Notebook(self.root, takefocus=0)
        self.book.pack(fill="both", expand=True, padx=22, pady=(0, 6))
        names = tuple(x[0] for x in TAB_META)
        kinds = ("spark", "apps", "tag", "finger", "speaker", "check", "shield")
        tab_frames = []
        for i, (name, kind) in enumerate(zip(names, kinds)):
            frame = rt.tk.Frame(self.book, bg=p["bg"])
            tab_frames.append(frame)
            icon = ui_kit.icon_photo(rt.tk, kind, p["accent"] if i == 0 else p["muted"], 19)
            off = ui_kit.icon_photo(rt.tk, kind, p["muted"], 19)
            on = ui_kit.icon_photo(rt.tk, kind, p["accent"], 19)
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
        self._build_health_tab(tab_frames[6])
        self.book.bind("<<NotebookTabChanged>>", self._on_tab_change)

        # 底部状态栏
        top_line = rt.tk.Frame(self.root, bg=p["line"], height=1)
        top_line.pack(fill="x", side="bottom")
        bar = rt.tk.Frame(self.root, bg=p["card"])
        bar.pack(fill="x", side="bottom")
        self.status_dot = rt.tk.Label(bar, text="●", bg=p["card"], fg=p["ok"], font=self.font)
        self.status_dot.pack(side="left", padx=(20, 6), pady=9)
        self.status = rt.tk.Label(bar, text="就绪", bg=p["card"], fg=p["fg"], font=self.font_small, anchor="w")
        self.status.pack(side="left", padx=(0, 12), pady=9)
        self.sync_lbl = rt.tk.Label(bar, text="", bg=p["card"], fg=p["muted"], font=self.font_small, anchor="e")
        self.sync_lbl.pack(side="right", padx=20, pady=9)

    def _on_tab_change(self, _e=None):
        try:
            idx = int(self.book.index("current"))
        except Exception:
            return
        if 0 <= idx < len(TAB_META):
            title, sub = TAB_META[idx]
            self.page_title.configure(text=title)
            if sub:
                self.page_sub.configure(text=sub)
                self.page_sub.pack(anchor="w", pady=(2, 0))
            else:
                self.page_sub.pack_forget()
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
        kinds = ("spark", "apps", "tag", "finger", "speaker", "check", "shield")
        for i, kind in enumerate(kinds):
            self._tab_icons[i] = (
                ui_kit.icon_photo(rt.tk, kind, self.pal["muted"], 19),
                ui_kit.icon_photo(rt.tk, kind, self.pal["accent"], 19),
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
        self._refresh_health()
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
                    rt.messagebox.showwarning(TITLE, str(payload))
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
                elif kind == "commandtestdone":
                    self._cmd_listening = False
                    self.cmd_try_btn.configure(state="normal", text="试说一句")
                elif kind == "health":
                    key, text, color = payload
                    self._set_health(key, text, color)
                elif kind == "healthdone":
                    self.health_summary.configure(text="体检完成")
                elif kind == "healthrefresh":
                    self._refresh_health()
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
    if not rt.TK_OK:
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
    root = rt.tk.Tk()
    try:
        client = Client(root)
        crash.install(lambda: client.cloud)
        root.after(1000, lambda: crash.offer_pending(client.cloud))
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
