from __future__ import annotations

from typing import Any

from ... import apps, clientlogic as L
from .. import runtime as rt
from ..constants import TITLE


class AliasesTab:
    def _build_alias_tab(self, parent: Any) -> None:
        p = self.pal
        head = self._pack_card(parent, pad=16, pady=(8, 6))
        left = rt.tk.Frame(head, bg=p["card"])
        left.pack(side="left", fill="x", expand=True)
        rt.tk.Label(left, text="说「打开某某」，它就按这里的对应关系启动", bg=p["card"], fg=p["fg"],
                 font=self.font_h2).pack(anchor="w")
        rt.tk.Label(left, text="与 data/apps.json、网页管理站和云同步共用一份，保存后下一句就生效。",
                 bg=p["card"], fg=p["muted"], font=self.font_small).pack(anchor="w", pady=(4, 0))
        self.alias_count = rt.tk.Label(head, text="0 条别名", bg=p["accent_soft"], fg=p["accent"],
                                    font=self.font_small, padx=10, pady=4)
        self.alias_count.pack(side="right")

        body, wrap_holder = self._card(parent, pad=8, bg_key="card")
        wrap_holder.pack(fill="both", expand=True, padx=14, pady=4)
        self.alias_tree = rt.ttk.Treeview(body, columns=("alias", "target"),
                                       show="headings", selectmode="browse")
        self.alias_tree.heading("alias", text="说法")
        self.alias_tree.heading("target", text="启动目标")
        self.alias_tree.column("alias", width=230, anchor="w")
        self.alias_tree.column("target", width=580, anchor="w", stretch=True)
        vsb = rt.ttk.Scrollbar(body, orient="vertical", command=self.alias_tree.yview)
        self.alias_tree.configure(yscrollcommand=vsb.set)
        self.alias_tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        try:
            self.alias_tree.tag_configure("odd", background=p["card"])
            self.alias_tree.tag_configure("even", background=p["bg_alt"])
        except Exception:
            pass

        foot = rt.tk.Frame(parent, bg=p["bg"])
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
            rt.messagebox.showerror(TITLE, str(e))
            return
        if self._save_user():
            self._fill_alias_tree()

    def _commit_alias(self, alias: str, targets: list[str]) -> None:
        try:
            self.user = L.add_alias(self.user, alias, targets)
        except ValueError as e:
            rt.messagebox.showerror(TITLE, str(e))
            return
        if self._save_user():
            self._fill_alias_tree()

    def _delete_alias(self) -> None:
        alias = self._selected_alias()
        if alias is None:
            self._status("先选一条别名")
            return
        if not rt.messagebox.askyesno(TITLE, f"删掉别名「{alias}」？\n（只是这条映射，不影响应用本身）"):
            return
        self.user = L.remove_alias(self.user, alias)
        if self._save_user():
            self._fill_alias_tree()

    def _save_user(self) -> bool:
        try:
            L.save_user_file(self.apps_file, self.user)
            apps.install_user(self.apps_file)  # 本进程的启动逻辑立刻用上新表
        except Exception as e:
            rt.messagebox.showerror(TITLE, f"写 apps.json 失败：{e}")
            return False
        self._status(f"已保存 {len(self.user)} 条应用别名 → {self.apps_file.name}")
        self._sync_async()
        return True
