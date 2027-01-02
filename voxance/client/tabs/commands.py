from __future__ import annotations

import threading
from typing import Any

from ... import cmdhelp
from .. import runtime as rt


class CommandsTab:
    def _build_commands_tab(self, parent: Any) -> None:
        """固定指令：搜索、详情展开、真实识别试说；试说只匹配不执行。"""
        p = self.pal
        bar = rt.tk.Frame(parent, bg=p["bg"])
        bar.pack(fill="x", padx=14, pady=(8, 2))
        self.cmd_query = rt.tk.StringVar()
        self.cmd_query.trace_add("write", lambda *_: self._rebuild_commands())
        shell, _entry = self._entry(bar, self.cmd_query, width=28)
        shell.pack(side="left", fill="x", expand=True)
        self.cmd_count = rt.tk.Label(bar, text="", bg=p["bg"], fg=p["muted"], font=self.font_small)
        self.cmd_count.pack(side="left", padx=10)
        self.cmd_try_btn = self._button(bar, "试说一句", self._try_command, primary=True)
        self.cmd_try_btn.pack(side="right", padx=(8, 0))
        self._button(bar, "全部收起", self._collapse_commands).pack(side="right")
        self._cmd_container = self._scroll_area(parent)
        self._cmd_frames = []
        self._cmd_listening = False
        self._rebuild_commands()

    def _filtered_command_groups(self) -> list[dict[str, Any]]:
        q = self.cmd_query.get().strip().lower().replace(" ", "") if hasattr(self, "cmd_query") else ""
        out = []
        for group in cmdhelp.groups():
            items = []
            for item in group["items"]:
                hay = "".join([item["label"], item["desc"], item.get("note") or "", *item["zh"]]).lower().replace(" ", "")
                if not q or q in hay:
                    items.append(item)
            if items:
                out.append({"name": group["name"], "items": items})
        return out

    def _rebuild_commands(self) -> None:
        if not hasattr(self, "_cmd_container"):
            return
        for frame in getattr(self, "_cmd_frames", []):
            try:
                frame.destroy()
            except Exception:
                pass
        self._cmd_frames = []
        self._cmd_open = []
        groups = self._filtered_command_groups()
        count = sum(len(g["items"]) for g in groups)
        self.cmd_count.configure(text=f"{count} / {len(cmdhelp.rows())} 条")
        for group in groups:
            body = self._pack_card(self._cmd_container, pad=16, pady=(4, 4))
            self._cmd_frames.append(body)
            head = rt.tk.Frame(body, bg=self.pal["card"])
            head.pack(fill="x", pady=(0, 2))
            rt.tk.Label(head, text=group["name"], bg=self.pal["card"], fg=self.pal["fg"], font=self.font_h2).pack(side="left")
            rt.tk.Label(head, text=f'{len(group["items"])} 条', bg=self.pal["card"], fg=self.pal["dim"], font=self.font_small).pack(side="right")
            for item in group["items"]:
                self._cmd_row(body, item)

    def _try_command(self) -> None:
        if self._cmd_listening:
            self._status("正在听，请把一句话说完")
            return
        self._cmd_listening = True
        try:
            self.cmd_try_btn.configure(state="disabled", text="正在听…")
        except Exception:
            pass
        threading.Thread(target=self._try_command_worker, daemon=True, name="command-test").start()

    def _try_command_worker(self) -> None:
        try:
            import time
            from ... import audio, commands, router

            rec = audio.Recorder(self.cfg.asr_device)
            rec.start()
            self._q.put(("status", "请说一句固定指令，4 秒；只识别和匹配，不会执行"))
            time.sleep(4.0)
            samples = rec.stop()
            transcriber = audio.Transcriber(self.cfg.asr_engine, self.cfg.asr_model,
                                            self.cfg.language, self.data_dir)
            text = transcriber.transcribe(samples)
            if not text:
                self._q.put(("error", "没听清，模型或麦克风状态见「体检」页"))
                return
            hit = commands.match(router.strip_tail(text))
            if hit:
                cmd, times = hit
                self._q.put(("done", f"识别：{text} → 固定指令 {cmd.key}，{cmd.action}={cmd.value}，次数 {times}（未执行）"))
            else:
                intent = router.Router(stop_phrase=self.cfg.stop_phrase).route(text)
                self._q.put(("done", f"识别：{text} → 路由 {intent.kind}（不是固定指令，未执行）"))
        except Exception as e:
            self._q.put(("error", f"试说失败：{e}"))
        finally:
            self._q.put(("commandtestdone", None))

    def _scroll_area(self, parent: Any) -> Any:
        """一列可滚的内容区；没有真 tkinter（单测里的桩）时退化成普通 Frame。"""
        p = self.pal
        wrap = rt.tk.Frame(parent, bg=p["bg"])
        wrap.pack(fill="both", expand=True, pady=(0, 4))
        plain = rt.tk.Frame(wrap, bg=p["bg"])
        cv = rt.tk.Canvas(wrap, bg=p["bg"], highlightthickness=0, bd=0)
        if not (hasattr(cv, "yview") and hasattr(cv, "create_window")):
            plain.pack(fill="both", expand=True)
            return plain
        try:
            vsb = rt.ttk.Scrollbar(wrap, orient="vertical", command=cv.yview)
            cv.configure(yscrollcommand=vsb.set)
            vsb.pack(side="right", fill="y", padx=(6, 10))
        except Exception:
            pass
        cv.pack(side="left", fill="both", expand=True)
        inner = rt.tk.Frame(cv, bg=p["bg"])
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
        row = rt.tk.Frame(parent, bg=p["card"])
        row.pack(fill="x", pady=(1, 0))
        rt.tk.Label(row, text=item["label"], bg=p["card"], fg=p["fg"], font=self.font,
                 width=12, anchor="w").pack(side="left")
        btn = self._button(row, "详情", None)
        btn.pack(side="right", padx=(8, 0))
        rt.tk.Label(row, text=item["desc"], bg=p["card"], fg=p["muted"], font=self.font_small,
                 anchor="w", justify="left").pack(side="left", fill="x", expand=True)

        detail = rt.tk.Label(parent, text=self._cmd_detail_text(item), bg=p["card2"], fg=p["muted"],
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
