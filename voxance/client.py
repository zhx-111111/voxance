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

import logging
import os
import platform
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from . import apps, clientlogic as L, config, envcheck, index, paths as P, ttssettings, voiceprint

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

TITLE = "希沃语音 客户端"
BG = "#0a0f17"
CARD = "#131b27"
LINE = "#22304a"
FG = "#e6f0ff"
MUTED = "#8ea4c0"
ACCENT = "#39d0ff"
OK = "#63e6a4"
WARN = "#ffd166"
ERR = "#ff6b6b"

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

        self.font = _pick_font(root, 10)
        self.font_small = _pick_font(root, 9)
        self.font_big = _pick_font(root, 13, bold=True)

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
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=FG,
                        rowheight=26, borderwidth=0, font=self.font)
        style.configure("Treeview.Heading", background="#1b2433", foreground=MUTED,
                        relief="flat", font=self.font_small)
        style.map("Treeview", background=[("selected", "#1f3a56")],
                  foreground=[("selected", "#ffffff")])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=CARD, foreground=MUTED,
                        padding=(16, 8), font=self.font)
        style.map("TNotebook.Tab", background=[("selected", "#1b2433")],
                  foreground=[("selected", ACCENT)])

    def _build(self) -> None:
        self.root.title(TITLE)
        self.root.configure(bg=BG)
        self.root.geometry("1020x680")
        self.root.minsize(880, 580)

        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 6))

        left = tk.Frame(head, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="希沃语音", bg=BG, fg=ACCENT, font=self.font_big).pack(anchor="w")
        tk.Label(left, text=f"数据目录 {self.data_dir}", bg=BG, fg=MUTED,
                 font=self.font_small).pack(anchor="w", pady=(2, 0))

        right = tk.Frame(head, bg=BG)
        right.pack(side="right")
        self._button(right, "重新扫描本机程序", self._scan_async).pack(side="left", padx=(0, 8))
        self._button(right, "桌面快捷方式", self._make_shortcut).pack(side="left")

        self.book = ttk.Notebook(self.root)
        self.book.pack(fill="both", expand=True, padx=16, pady=6)

        tab0 = tk.Frame(self.book, bg=BG)
        tab1 = tk.Frame(self.book, bg=BG)
        tab2 = tk.Frame(self.book, bg=BG)
        tab3 = tk.Frame(self.book, bg=BG)
        tab4 = tk.Frame(self.book, bg=BG)
        self.book.add(tab0, text="  开始使用  ")
        self.book.add(tab1, text="  本机应用  ")
        self.book.add(tab2, text="  应用别名  ")
        self.book.add(tab3, text="  声纹  ")
        self.book.add(tab4, text="  朗读  ")

        self._build_setup_tab(tab0)
        self._build_apps_tab(tab1)
        self._build_alias_tab(tab2)
        self._build_voice_tab(tab3)
        self._build_tts_tab(tab4)

        bar = tk.Frame(self.root, bg=CARD)
        bar.pack(fill="x", side="bottom")
        self.status = tk.Label(bar, text="就绪", bg=CARD, fg=MUTED, font=self.font_small,
                               anchor="w")
        self.status.pack(side="left", padx=12, pady=6)
        self.sync_lbl = tk.Label(bar, text="", bg=CARD, fg=MUTED, font=self.font_small,
                                 anchor="e")
        self.sync_lbl.pack(side="right", padx=12, pady=6)

    def _button(self, parent: Any, text: str, command, primary: bool = False):
        return tk.Button(parent, text=text, command=command,
                         bg=ACCENT if primary else CARD,
                         fg="#04121c" if primary else FG,
                         activebackground=LINE, activeforeground=FG,
                         relief="flat", bd=0, padx=14, pady=6, cursor="hand2",
                         font=self.font)

    # ------------------------------------------------------------ 开始使用页

    def _build_setup_tab(self, parent: Any) -> None:
        """装完必做的三步。模型和麦克风是「能不能用」，待命是「下次开机还用不用管」。"""
        intro = tk.Frame(parent, bg=CARD)
        intro.pack(fill="x", padx=12, pady=(12, 6))
        tk.Label(intro, text="装完先用这三步", bg=CARD, fg=ACCENT, font=self.font_big,
                 anchor="w").pack(fill="x", padx=16, pady=(14, 2))
        tk.Label(intro,
                 text="模型不在安装包里（识别约 230MB）、开机待命默认关闭、麦克风受系统隐私设置管。"
                      "这三件事都能在这里直接办，不用记命令行。",
                 bg=CARD, fg=MUTED, font=self.font_small, anchor="w",
                 justify="left").pack(fill="x", padx=16, pady=(0, 12))

        act1, self.model_lbl = self._setup_row(
            parent, "1", "识别与唤醒模型",
            "没下过就喊不应（在「声音」上没反应）。下载时可以用别的页签，不影响录音设置。")
        self.model_btn = self._button(act1, "下载模型（约 230MB）", self._download_models,
                                      primary=True)
        self.model_btn.pack(side="left")
        self._button(act1, "只检查状态", self._refresh_setup).pack(side="left", padx=8)

        act2, self.startup_lbl = self._setup_row(
            parent, "2", "开机待命",
            "商店规则不允许装完就自启，要在系统「启动」页里打开一次「希沃语音待命」。")
        self._button(act2, "打开启动设置", self._open_startup, primary=True).pack(side="left")
        self._button(act2, "复制说法", lambda: self._copy("设置 → 应用 → 启动")).pack(
            side="left", padx=8)

        act3, self.mic_lbl = self._setup_row(
            parent, "3", "麦克风权限",
            "隐私设置挡住时，设备列表里还看得见麦克风，一录音就失败，报错也很含糊。")
        self._button(act3, "打开麦克风权限", self._open_mic, primary=True).pack(
            side="left", padx=(0, 8))
        self._button(act3, "检测麦克风", self._probe_mic).pack(side="left")

        tk.Label(parent,
                 text="大模型接口与 Key 在网页管理站「AI 模型」里填（配过会云同步下来）；"
                      "不填也能用网格、标记、固定短语这些离线能力。",
                 bg=BG, fg=MUTED, font=self.font_small, anchor="w",
                 justify="left").pack(fill="x", padx=12, pady=(8, 0))

    def _setup_row(self, parent: Any, num: str, title: str, hint: str):
        """一行一步：标题 + 右侧状态 + 说明 + 按钮条。返回（按钮条, 状态标签）。"""
        card = tk.Frame(parent, bg=CARD)
        card.pack(fill="x", padx=12, pady=4)
        top = tk.Frame(card, bg=CARD)
        top.pack(fill="x", padx=16, pady=(10, 0))
        tk.Label(top, text=f"{num}. {title}", bg=CARD, fg=FG, font=self.font,
                 anchor="w").pack(side="left")
        state = tk.Label(top, text="检查中…", bg=CARD, fg=MUTED, font=self.font_small,
                         anchor="e")
        state.pack(side="right")
        tk.Label(card, text=hint, bg=CARD, fg=MUTED, font=self.font_small, anchor="w",
                 justify="left").pack(fill="x", padx=16)
        bar = tk.Frame(card, bg=CARD)
        bar.pack(fill="x", padx=16, pady=(8, 12))
        return bar, state

    def _refresh_setup(self) -> None:
        try:
            st = envcheck.model_status(self.data_dir)
        except Exception as e:
            self.model_lbl.configure(text=f"查不到：{e}", fg=ERR)
            return
        if st["ready"]:
            self.model_lbl.configure(text="已就绪", fg=OK)
            try:
                self.model_btn.configure(state="disabled", text="模型已在本地")
            except Exception:
                pass
        else:
            self.model_lbl.configure(text="缺 " + "、".join(st["missing"]), fg=WARN)
            try:
                self.model_btn.configure(state="normal", text="下载模型（约 230MB）")
            except Exception:
                pass
        if not getattr(self, "_mic_checked", False):
            self.mic_lbl.configure(text="点「检测麦克风」试一下", fg=MUTED)
        self.startup_lbl.configure(
            text="要手动开一次" if envcheck.is_windows() else "只在 Windows 有效", fg=MUTED)

    def _download_models(self) -> None:
        if self._downloading:
            self._status("模型正在下载，下完会在这里提示")
            return
        self._downloading = True
        try:
            self.model_btn.configure(state="disabled", text="正在下载…")
        except Exception:
            pass
        self.model_lbl.configure(text="下载中…", fg=ACCENT)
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
            self.startup_lbl.configure(text="设置页已打开", fg=ACCENT)
            self._status(envcheck.startup_hint())
        else:
            self.startup_lbl.configure(text="没打开，手动去设置", fg=WARN)
            self._status(f"{detail}｜手动：设置 → 应用 → 启动")

    def _open_mic(self) -> None:
        ok, detail = envcheck.open_settings("microphone")
        if ok:
            self.mic_lbl.configure(text="设置页已打开：允许桌面应用访问麦克风", fg=ACCENT)
            self._status("在打开的页面里把「让桌面应用访问你的麦克风」打开，再点「检测麦克风」")
        else:
            self.mic_lbl.configure(text="没打开，手动去设置", fg=WARN)
            self._status(f"{detail}｜手动：设置 → 隐私和安全性 → 麦克风")

    def _probe_mic(self) -> None:
        self._mic_checked = True
        self.mic_lbl.configure(text="检测中…", fg=MUTED)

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
        bar = tk.Frame(parent, bg=BG)
        bar.pack(fill="x", padx=12, pady=(12, 6))
        tk.Label(bar, text="搜索", bg=BG, fg=MUTED, font=self.font).pack(side="left")
        self.q_var = tk.StringVar()
        entry = tk.Entry(bar, textvariable=self.q_var, bg=CARD, fg=FG, relief="flat",
                         insertbackground=FG, font=self.font)
        entry.pack(side="left", fill="x", expand=True, padx=8, ipady=5)
        self.q_var.trace_add("write", lambda *_a: self._filter())
        self.count_lbl = tk.Label(bar, text="", bg=BG, fg=MUTED, font=self.font_small)
        self.count_lbl.pack(side="left")

        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(fill="both", expand=True, padx=12)
        cols = ("label", "kind", "target", "source")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in (
            ("label", "名称", 260, "w"),
            ("kind", "类型", 90, "w"),
            ("target", "启动目标 / 路径", 460, "w"),
            ("source", "来源", 110, "w"),
        ):
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col == "target"))
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", lambda _e: self._alias_from_selection())

        foot = tk.Frame(parent, bg=BG)
        foot.pack(fill="x", padx=12, pady=10)
        self._button(foot, "设为应用别名…", self._alias_from_selection, primary=True).pack(side="left")
        self._button(foot, "启动一次", self._launch_selection).pack(side="left", padx=8)
        self._button(foot, "打开所在位置", self._reveal_selection).pack(side="left")
        tk.Label(foot, text="双击一行也能存别名；存过之后说这个别名就能打开",
                 bg=BG, fg=MUTED, font=self.font_small).pack(side="right")

    def _filter(self) -> None:
        self.view = L.filter_rows(self.rows, self.q_var.get())
        self._fill_tree()

    def _fill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, row in enumerate(self.view):
            self.tree.insert("", "end", iid=str(i),
                             values=(row[0], row[1], row[2], row[3]))
        self.count_lbl.configure(text=f"{len(self.view)} / {len(self.rows)} 条")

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
        dlg = tk.Toplevel(self.root)
        dlg.title("设为应用别名")
        dlg.configure(bg=BG)
        dlg.geometry("560x260")
        dlg.transient(self.root)
        dlg.grab_set()

        tk.Label(dlg, text="说出口的名字（不用全称）", bg=BG, fg=MUTED,
                 font=self.font_small).pack(anchor="w", padx=16, pady=(16, 4))
        var = tk.StringVar(value=preset)
        box = tk.Entry(dlg, textvariable=var, bg=CARD, fg=FG, relief="flat",
                       insertbackground=FG, font=self.font)
        box.pack(fill="x", padx=16, ipady=6)
        box.focus_set()
        box.select_range(0, "end")

        tk.Label(dlg, text="启动目标（程序路径，或 shell:AppsFolder\\<AppID>）", bg=BG, fg=MUTED,
                 font=self.font_small).pack(anchor="w", padx=16, pady=(12, 4))
        tvar = tk.StringVar(value=target)
        tbox = tk.Entry(dlg, textvariable=tvar, bg=CARD, fg=FG, relief="flat",
                        insertbackground=FG, font=self.font_small)
        tbox.pack(fill="x", padx=16, ipady=5)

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

        row = tk.Frame(dlg, bg=BG)
        row.pack(fill="x", padx=16, pady=14)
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
        note = tk.Frame(parent, bg=BG)
        note.pack(fill="x", padx=12, pady=(12, 6))
        tk.Label(note, text="这里是 data/apps.json：和网页管理站、云同步用的是同一份。"
                            "改名/新增后不用重启待命进程，下一句就生效。",
                 bg=BG, fg=MUTED, font=self.font_small, anchor="w",
                 justify="left").pack(fill="x")

        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(fill="both", expand=True, padx=12)
        self.alias_tree = ttk.Treeview(wrap, columns=("alias", "target"),
                                       show="headings", selectmode="browse")
        self.alias_tree.heading("alias", text="说法")
        self.alias_tree.heading("target", text="启动目标")
        self.alias_tree.column("alias", width=220, anchor="w")
        self.alias_tree.column("target", width=560, anchor="w", stretch=True)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.alias_tree.yview)
        self.alias_tree.configure(yscrollcommand=vsb.set)
        self.alias_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")

        foot = tk.Frame(parent, bg=BG)
        foot.pack(fill="x", padx=12, pady=10)
        self._button(foot, "新增…", self._add_alias_dialog, primary=True).pack(side="left")
        self._button(foot, "编辑…", self._edit_alias_dialog).pack(side="left", padx=8)
        self._button(foot, "删除", self._delete_alias).pack(side="left")

    def _fill_alias_tree(self) -> None:
        self.alias_tree.delete(*self.alias_tree.get_children())
        for i, (alias, target) in enumerate(L.alias_rows(self.user)):
            self.alias_tree.insert("", "end", iid=str(i), values=(alias, target))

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
        """念不念、用什么音色、多快。"讲台"场景最常被问的两个问题都在这一页。"""
        card = tk.Frame(parent, bg=CARD)
        card.pack(fill="x", padx=12, pady=(12, 8))

        self.tts_state = tk.Label(card, text="", bg=CARD, fg=FG, font=self.font,
                                  anchor="w", justify="left")
        self.tts_state.pack(fill="x", padx=16, pady=(14, 4))
        self.tts_hint = tk.Label(card, text="", bg=CARD, fg=MUTED, font=self.font_small,
                                 anchor="w", justify="left")
        self.tts_hint.pack(fill="x", padx=16, pady=(0, 12))

        self.t_enabled = tk.BooleanVar(value=True)
        tk.Checkbutton(card, text="让助手把回话念出来（关掉只看屏幕提示条，功能照常）",
                       variable=self.t_enabled, bg=CARD, fg=FG, selectcolor=CARD,
                       activebackground=CARD, activeforeground=ACCENT, font=self.font,
                       anchor="w").pack(fill="x", padx=16, pady=(0, 6))

        row1 = tk.Frame(card, bg=CARD)
        row1.pack(fill="x", padx=16, pady=4)
        tk.Label(row1, text="音色", bg=CARD, fg=MUTED, font=self.font_small,
                 width=10, anchor="w").pack(side="left")
        names = ttssettings.voices()
        self.t_voice_names = names
        self.t_voice = tk.StringVar(value="")
        box = ttk.Combobox(row1, textvariable=self.t_voice, width=34, values=names,
                           font=self.font_small)
        box.pack(side="left")
        if not names:
            box.configure(state="normal")
        tk.Label(row1, text="（可只填关键字，如 Huihui / Xiaoxiao）", bg=CARD, fg=MUTED,
                 font=self.font_small).pack(side="left", padx=8)

        row2 = tk.Frame(card, bg=CARD)
        row2.pack(fill="x", padx=16, pady=(4, 12))
        tk.Label(row2, text="语速", bg=CARD, fg=MUTED, font=self.font_small,
                 width=10, anchor="w").pack(side="left")
        self.t_rate = tk.IntVar(value=ttssettings.DEFAULT_RATE)
        tk.Scale(row2, from_=ttssettings.MIN_RATE, to=ttssettings.MAX_RATE, resolution=10,
                 orient="horizontal", variable=self.t_rate, bg=CARD, fg=FG,
                 troughcolor=LINE, highlightthickness=0, length=320,
                 font=self.font_small, activebackground=ACCENT).pack(side="left")
        tk.Label(row2, text="200 是常态；赶时间往 240~280 调，讲台吵就往 180 调",
                 bg=CARD, fg=MUTED, font=self.font_small).pack(side="left", padx=10)

        act = tk.Frame(parent, bg=BG)
        act.pack(fill="x", padx=12)
        self._button(act, "试听一句", self._preview_tts, primary=True).pack(side="left")
        self._button(act, "保存朗读设置", self._save_tts).pack(side="left", padx=8)

        note = tk.Label(
            parent,
            text="和网页管理站「语音朗读」那一页是同一份 data/tts.json：这边改完立刻生效，"
                 "网页改完 2 秒内跟上，都不用重启待命。试听用的是保存前的当前选择。",
            bg=BG, fg=MUTED, font=self.font_small, anchor="w", justify="left")
        note.pack(fill="x", padx=12, pady=(10, 0))

    def _refresh_tts(self) -> None:
        try:
            st = ttssettings.settings(ttssettings.file_path(), lang=self.cfg.language)
        except Exception as e:
            self.tts_state.configure(text=f"读不到朗读设置：{e}", fg=ERR)
            return
        self.tts_state.configure(
            text=f"朗读：{'开' if st['enabled'] else '关'}　音色 {st['voice']}　语速 {st['rate']}",
            fg=OK if st["enabled"] else WARN)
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
        card = tk.Frame(parent, bg=CARD)
        card.pack(fill="x", padx=12, pady=(12, 8))

        self.voice_state = tk.Label(card, text="", bg=CARD, fg=FG, font=self.font,
                                    anchor="w", justify="left")
        self.voice_state.pack(fill="x", padx=16, pady=(14, 4))
        self.voice_hint = tk.Label(card, text="", bg=CARD, fg=MUTED, font=self.font_small,
                                   anchor="w", justify="left")
        self.voice_hint.pack(fill="x", padx=16, pady=(0, 12))

        self.v_enabled = tk.BooleanVar(value=False)
        tk.Checkbutton(card, text="只认我的声音（关掉就是谁喊都应）", variable=self.v_enabled,
                       bg=CARD, fg=FG, selectcolor=CARD, activebackground=CARD,
                       activeforeground=ACCENT, font=self.font,
                       anchor="w").pack(fill="x", padx=16, pady=(0, 6))

        row1 = tk.Frame(card, bg=CARD)
        row1.pack(fill="x", padx=16, pady=4)
        tk.Label(row1, text="判定阈值", bg=CARD, fg=MUTED, font=self.font_small,
                 width=10, anchor="w").pack(side="left")
        self.v_threshold = tk.DoubleVar(value=0.62)
        tk.Scale(row1, from_=0.30, to=0.90, resolution=0.01, orient="horizontal",
                 variable=self.v_threshold, bg=CARD, fg=FG, troughcolor=LINE,
                 highlightthickness=0, length=320, font=self.font_small,
                 activebackground=ACCENT).pack(side="left")
        tk.Label(row1, text="本人通常 ≥0.70，别人通常 ≤0.40；老被拒往 0.55 调",
                 bg=CARD, fg=MUTED, font=self.font_small).pack(side="left", padx=10)

        row2 = tk.Frame(card, bg=CARD)
        row2.pack(fill="x", padx=16, pady=(4, 12))
        tk.Label(row2, text="免唤醒续说", bg=CARD, fg=MUTED, font=self.font_small,
                 width=10, anchor="w").pack(side="left")
        self.v_followup = tk.Spinbox(row2, from_=5, to=120, increment=5, width=6,
                                     bg=BG, fg=FG, insertbackground=FG,
                                     relief="flat", font=self.font)
        self.v_followup.pack(side="left", ipady=3)
        tk.Label(row2, text="秒（确认是本人后，这段时间里接着说不用再喊唤醒词）",
                 bg=CARD, fg=MUTED, font=self.font_small).pack(side="left", padx=8)

        act = tk.Frame(parent, bg=BG)
        act.pack(fill="x", padx=12)
        self._button(act, "注册声纹（录 3 句）", self._enroll, primary=True).pack(side="left")
        self._button(act, "只测一句", self._test_voice).pack(side="left", padx=8)
        self._button(act, "清除模板", self._clear_template).pack(side="left")
        self._button(act, "保存声纹设置", self._save_voice).pack(side="right")

        note = tk.Label(parent, text="注册时按提示说 3 句、每句 3 秒；模型约 27MB，"
                                     "没下过会先下载（voxance --prepare 也会下）。",
                        bg=BG, fg=MUTED, font=self.font_small, anchor="w", justify="left")
        note.pack(fill="x", padx=12, pady=(10, 0))

    def _refresh_voice(self) -> None:
        try:
            st = L.voiceprint_state()
        except Exception as e:
            self.voice_state.configure(text=f"读不到声纹配置：{e}", fg=ERR)
            return
        if st["enrolled"]:
            head = f"已注册（{st['enrolled_at'] or '时间未知'}）"
            color = OK
        else:
            head = "还没注册"
            color = WARN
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
                    self.tts_state.configure(fg=OK if ok else ERR)
                elif kind == "mic":
                    res = payload or {}
                    state = res.get("state", "unknown")
                    color = OK if state == "ok" else (ERR if state in ("blocked", "error") else WARN)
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
