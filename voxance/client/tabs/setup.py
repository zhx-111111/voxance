from __future__ import annotations

import threading
from typing import Any

from ... import envcheck, ui_kit
from .. import runtime as rt


class SetupTab:
    def _build_setup_tab(self, parent: Any) -> None:
        """装完必做的三步：卡片化 + 图标徽章 + 状态胶囊。"""
        hero_c = ui_kit.RoundedCard(rt.tk, parent, self.pal, bg_key="card", pad=14)
        hero_c.pack(fill="x", padx=14, pady=(4, 4))
        self._cards.append(hero_c)
        hero = hero_c.body
        brand = self._load_brand(52)
        if brand is not None:
            rt.tk.Label(hero, image=brand, bg=self.pal["card"]).pack(side="left", padx=(2, 18))
        htext = rt.tk.Frame(hero, bg=self.pal["card"])
        htext.pack(side="left", fill="x", expand=True)
        rt.tk.Label(htext, text="三步让希沃语音在这台电脑上跑起来", bg=self.pal["card"], fg=self.pal["fg"],
                 font=self.font_h2).pack(anchor="w")
        rt.tk.Label(htext,
                 text="模型不在安装包里（约 230MB），开机待命按商店规则默认关闭，麦克风受系统隐私设置管。",
                 bg=self.pal["card"], fg=self.pal["muted"], font=self.font_small,
                 anchor="w", justify="left", wraplength=840).pack(anchor="w", pady=(4, 0))
        self.setup_summary = rt.tk.Label(hero, text="准备度 · 检查中", bg=self.pal["accent_soft"], fg=self.pal["accent"],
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

        foot_c = ui_kit.RoundedCard(rt.tk, parent, self.pal, bg_key="card2", pad=12)
        foot_c.pack(fill="x", padx=14, pady=(4, 10))
        self._cards.append(foot_c)
        foot = foot_c.body
        rt.tk.Label(foot, text="大模型接口与 Key 在网页管理站「AI 模型」里配，云端会自动同步到这台电脑。",
                 bg=self.pal["card2"], fg=self.pal["muted"], font=self.font_small,
                 anchor="w", justify="left", wraplength=660).pack(side="left", fill="x", expand=True)
        self._button(foot, "打开网页管理站", self._open_web, primary=True).pack(side="right")

    def _setup_row(self, parent: Any, icon_kind: str, title: str, hint: str):
        card = self._pack_card(parent, pad=13, pady=(4, 4))
        head = rt.tk.Frame(card, bg=self.pal["card"])
        head.pack(fill="x")
        badge = rt.tk.Label(head, text="  ", bg=self.pal["accent_soft"], fg=self.pal["accent"], font=self.font_small)
        ic = ui_kit.icon_photo(rt.tk, icon_kind, self.pal["accent"], 20)
        if ic is not None:
            badge.configure(image=ic, text="")
            self._photo_keep.append(ic)
        badge.pack(side="left", padx=(0, 12), ipadx=4, ipady=4)
        rt.tk.Label(head, text=title, bg=self.pal["card"], fg=self.pal["fg"], font=self.font_h2,
                 anchor="w").pack(side="left")
        state = rt.tk.Label(head, text="检查中…", bg=self.pal["accent_soft"], fg=self.pal["accent"],
                         font=self.font_small, anchor="e", padx=10, pady=4)
        state.pack(side="right")
        bar = rt.tk.Frame(card, bg=self.pal["card"])
        bar.pack(fill="x", pady=(8, 0))
        btns = rt.tk.Frame(bar, bg=self.pal["card"])
        btns.pack(side="right")
        rt.tk.Label(bar, text=hint, bg=self.pal["card"], fg=self.pal["muted"], font=self.font_small,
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
