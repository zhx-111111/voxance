from __future__ import annotations

import logging
import platform
import subprocess
import threading
from typing import Any

from ... import clientlogic as L, index, ui_kit
from .. import runtime as rt

log = logging.getLogger("voxance.client.apps")
from ..constants import TITLE


class AppsTab:
    def _build_apps_tab(self, parent: Any) -> None:
        p = self.pal
        search = self._pack_card(parent, pad=14, pady=(8, 6), bg_key="card")
        ic = ui_kit.icon_photo(rt.tk, "search", p["accent"], 20)
        if ic is not None:
            rt.tk.Label(search, image=ic, bg=p["card"]).pack(side="left", padx=(2, 10))
        self._photo_keep.extend([x for x in (ic,) if x is not None])
        rt.tk.Label(search, text="搜索", bg=p["card"], fg=p["muted"], font=self.font).pack(side="left", padx=(0, 8))
        self.q_var = rt.tk.StringVar()
        _, entry = self._entry(search, self.q_var)
        entry.master.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.count_lbl = rt.tk.Label(search, text="", bg=p["accent_soft"], fg=p["accent"],
                                  font=self.font_small, padx=10, pady=4)
        self.count_lbl.pack(side="right")

        body, wrap_holder = self._card(parent, pad=8, bg_key="card")
        wrap_holder.pack(fill="both", expand=True, padx=14, pady=4)
        cols = ("label", "kind", "target", "source")
        self.tree = rt.ttk.Treeview(body, columns=cols, show="headings", selectmode="browse")
        for col, title, width, anchor in (
            ("label", "名称", 260, "w"),
            ("kind", "类型", 90, "w"),
            ("target", "启动目标 / 路径", 480, "w"),
            ("source", "来源", 110, "w"),
        ):
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor=anchor, stretch=(col == "target"))
        vsb = rt.ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        try:
            self.tree.tag_configure("odd", background=p["card"])
            self.tree.tag_configure("even", background=p["bg_alt"])
        except Exception:
            pass
        self.tree.bind("<Double-1>", lambda _e: self._alias_from_selection())

        foot = rt.tk.Frame(parent, bg=p["bg"])
        foot.pack(fill="x", padx=14, pady=(8, 10))
        self._button(foot, "设为应用别名…", self._alias_from_selection, primary=True).pack(side="left")
        self._button(foot, "启动一次", self._launch_selection).pack(side="left", padx=8)
        self._button(foot, "打开所在位置", self._reveal_selection).pack(side="left")
        rt.tk.Label(foot, text="双击一行也能存别名", bg=p["bg"], fg=p["muted"],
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
        if alias in self.user and not rt.messagebox.askyesno(
                TITLE, f"别名「{alias}」已经有了：\n{self.user[alias]}\n\n覆盖它？"):
            return
        try:
            self.user = L.add_alias(self.user, alias, targets)
        except ValueError as e:
            rt.messagebox.showerror(TITLE, str(e))
            return
        if self._save_user():
            self._fill_alias_tree()
            self._status(f"「{alias}」已存成应用别名，说「打开{alias}」就能开")

    def _ask_alias(self, preset: str, target: str) -> tuple[str, list[str]] | None:
        p = self.pal
        dlg = rt.tk.Toplevel(self.root)
        dlg.title("设为应用别名")
        dlg.configure(bg=p["bg"])
        dlg.geometry("620x310")
        dlg.transient(self.root)
        dlg.grab_set()

        rt.tk.Label(dlg, text="设为应用别名", bg=p["bg"], fg=p["fg"], font=self.font_h2).pack(anchor="w", padx=24, pady=(22, 2))
        rt.tk.Label(dlg, text="以后说一句短名字，就能打开这个程序。", bg=p["bg"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", padx=24, pady=(0, 12))

        card = ui_kit.RoundedCard(rt.tk, dlg, p, bg_key="card", pad=16)
        card.pack(fill="x", padx=20)
        body = card.body
        rt.tk.Label(body, text="说出口的名字（不用全称）", bg=p["card"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", pady=(0, 4))
        var = rt.tk.StringVar(value=preset)
        sh1, box = self._entry(body, var, width=50)
        sh1.pack(fill="x", pady=(0, 10))

        rt.tk.Label(body, text="启动目标（程序路径，或 shell:AppsFolder\\<AppID>）", bg=p["card"], fg=p["muted"],
                 font=self.font_small).pack(anchor="w", pady=(2, 4))
        tvar = rt.tk.StringVar(value=target)
        sh2, tbox = self._entry(body, tvar, width=50, font=self.font_small)
        sh2.pack(fill="x")
        box.focus_set()
        box.select_range(0, "end")

        out: dict[str, Any] = {}

        def ok() -> None:
            name = var.get().strip()
            if not name:
                rt.messagebox.showerror(TITLE, "别名不能为空")
                return
            goal = tvar.get().strip()
            if not goal:
                rt.messagebox.showerror(TITLE, "启动目标不能为空（填程序路径，或商店应用的 shell:AppsFolder\\…）")
                return
            out["value"] = (name, [goal])
            dlg.destroy()

        row = rt.tk.Frame(dlg, bg=p["bg"])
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
            rt.messagebox.showwarning(TITLE, msg)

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
