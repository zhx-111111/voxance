from __future__ import annotations

import os
import threading
from typing import Any

from ... import ttssettings, ui_kit
from .. import runtime as rt
from ..constants import TITLE


class TtsTab:
    def _build_tts_tab(self, parent: Any) -> None:
        """念不念、用什么音色、多快。"""
        p = self.pal
        stc = self._pack_card(parent, pad=18, pady=(8, 5), bg_key="card2")
        rt.tk.Label(stc, text="当前朗读状态", bg=p["card2"], fg=p["muted"], font=self.font_small).pack(anchor="w")
        self.tts_state = rt.tk.Label(stc, text="", bg=p["card2"], fg=p["fg"], font=self.font_h2, anchor="w", justify="left")
        self.tts_state.pack(fill="x", pady=(4, 4))
        self.tts_hint = rt.tk.Label(stc, text="", bg=p["card2"], fg=p["muted"], font=self.font_small,
                                 anchor="w", justify="left")
        self.tts_hint.pack(fill="x")

        card = self._pack_card(parent, pad=20, pady=(5, 5))
        self.t_enabled = rt.tk.BooleanVar(value=True)
        sw = ui_kit.SwitchRow(rt.tk, card, "让助手把回话念出来（关掉只看屏幕提示条，功能照常）",
                              self.t_enabled, p, font=self.font, command=self._save_tts)
        sw.pack(fill="x", pady=(0, 14))
        self._switches.append(sw)

        row1 = rt.tk.Frame(card, bg=p["card"])
        row1.pack(fill="x", pady=(0, 10))
        rt.tk.Label(row1, text="音色", bg=p["card"], fg=p["muted"], font=self.font,
                 width=10, anchor="w").pack(side="left")
        names = ttssettings.voices()
        self.t_voice_names = names
        self.t_voice = rt.tk.StringVar(value="")
        box = rt.ttk.Combobox(row1, textvariable=self.t_voice, width=30, values=names, font=self.font_small)
        box.pack(side="left")
        if not names:
            box.configure(state="normal")
        rt.tk.Label(row1, text="可只填关键字，例如 Huihui / Xiaoxiao", bg=p["card"], fg=p["muted"],
                 font=self.font_small).pack(side="left", padx=10)

        chips = rt.tk.Frame(card, bg=p["card"])
        chips.pack(fill="x", padx=(0, 0), pady=(0, 12))
        rt.tk.Label(chips, text="快捷音色", bg=p["card"], fg=p["dim"], font=self.font_small).pack(side="left", padx=(0, 8))
        for vname in ("Huihui", "Xiaoxiao", "Yaoyao", "Yunxi", "Yunyang", "Aria"):
            b = self._button(chips, vname, lambda n=vname: (self.t_voice.set(n), self._save_tts()))
            b.pack(side="left", padx=(0, 6))

        row2 = rt.tk.Frame(card, bg=p["card"])
        row2.pack(fill="x")
        self.t_rate = rt.tk.IntVar(value=ttssettings.DEFAULT_RATE)
        sl = ui_kit.SliderRow(rt.tk, card, "语速", self.t_rate, ttssettings.MIN_RATE, ttssettings.MAX_RATE,
                              10, p, width=330, fmt=lambda v: str(int(round(float(v)))), font=self.font)
        sl.pack(fill="x", pady=(2, 6))
        self._sliders.append(sl)
        rt.tk.Label(card, text="200 是常态；赶时间往 240~280 调，讲台吵就往 180 调",
                 bg=p["card"], fg=p["dim"], font=self.font_small).pack(anchor="w", padx=(0, 0))

        act = rt.tk.Frame(parent, bg=p["bg"])
        act.pack(fill="x", padx=14, pady=(8, 2))
        self._button(act, "试听一句", self._preview_tts, primary=True).pack(side="left")
        self._button(act, "保存朗读设置", self._save_tts).pack(side="left", padx=8)
        rt.tk.Label(parent,
                 text="与网页「语音朗读」共用 data/tts.json：这边改完立即生效，网页改完 2 秒内跟上，不用重启待命。",
                 bg=p["bg"], fg=p["muted"], font=self.font_small, anchor="w", justify="left",
                 wraplength=820).pack(fill="x", padx=18, pady=(4, 0))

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
            rt.messagebox.showerror(TITLE, f"保存失败：{e}")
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
