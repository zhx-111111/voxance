from __future__ import annotations

import threading
from typing import Any

from ... import clientlogic as L, ui_kit, voiceprint, wakesettings
from .. import runtime as rt
from ..constants import TITLE


class VoiceTab:
    def _build_voice_tab(self, parent: Any) -> None:
        p = self.pal
        stc = self._pack_card(parent, pad=18, pady=(8, 5), bg_key="card2")
        rt.tk.Label(stc, text="声纹识别状态", bg=p["card2"], fg=p["muted"], font=self.font_small).pack(anchor="w")
        self.voice_state = rt.tk.Label(stc, text="", bg=p["card2"], fg=p["fg"], font=self.font_h2,
                                    anchor="w", justify="left")
        self.voice_state.pack(fill="x", pady=(4, 4))
        self.voice_hint = rt.tk.Label(stc, text="", bg=p["card2"], fg=p["muted"], font=self.font_small,
                                   anchor="w", justify="left")
        self.voice_hint.pack(fill="x")

        card = self._pack_card(parent, pad=20, pady=(5, 5))
        self.v_enabled = rt.tk.BooleanVar(value=False)
        sw = ui_kit.SwitchRow(rt.tk, card, "只认我的声音（关掉就是谁喊都应）",
                              self.v_enabled, p, font=self.font, command=self._save_voice)
        sw.pack(fill="x", pady=(0, 14))
        self._switches.append(sw)

        self.v_threshold = rt.tk.DoubleVar(value=0.62)
        sl = ui_kit.SliderRow(rt.tk, card, "判定阈值", self.v_threshold, 0.30, 0.90, 0.01, p,
                              width=330, fmt=lambda v: f"{float(v):.2f}", font=self.font)
        sl.pack(fill="x", pady=(0, 8))
        self._sliders.append(sl)
        rt.tk.Label(card, text="本人通常 ≥0.70，别人通常 ≤0.40；老被拒往 0.55 调，偶尔放进别人往 0.68 调",
                 bg=p["card"], fg=p["dim"], font=self.font_small).pack(anchor="w", pady=(0, 12))

        row2 = rt.tk.Frame(card, bg=p["card"])
        row2.pack(fill="x")
        rt.tk.Label(row2, text="免唤醒续说", bg=p["card"], fg=p["muted"], font=self.font,
                 width=10, anchor="w").pack(side="left")
        self.v_followup = rt.tk.Spinbox(row2, from_=5, to=120, increment=5, width=6,
                                     bg=p["card2"], fg=p["fg"], insertbackground=p["accent"],
                                     buttonbackground=p["card2"], relief="flat",
                                     highlightthickness=1, highlightbackground=p["line"], font=self.font)
        self.v_followup.pack(side="left", ipady=4)
        rt.tk.Label(row2, text="秒（确认是本人后，这段时间接着说不用再喊唤醒词）",
                 bg=p["card"], fg=p["muted"], font=self.font_small).pack(side="left", padx=10)

        wcard = self._pack_card(parent, pad=20, pady=(5, 5))
        rt.tk.Label(wcard, text="唤醒词", bg=p["card"], fg=p["muted"], font=self.font).pack(anchor="w")
        self.v_wake = rt.tk.Entry(wcard, bg=p["card2"], fg=p["fg"], insertbackground=p["accent"],
                                  relief="flat", highlightthickness=1, highlightbackground=p["line"],
                                  font=self.font)
        self.v_wake.pack(fill="x", ipady=6, pady=(8, 8))
        row3 = rt.tk.Frame(wcard, bg=p["card"])
        row3.pack(fill="x")
        rt.tk.Label(row3, text="灵敏度", bg=p["card"], fg=p["muted"], font=self.font,
                    width=6, anchor="w").pack(side="left")
        self.v_wake_thr = rt.tk.DoubleVar(value=0.25)
        ws = ui_kit.SliderRow(rt.tk, row3, "", self.v_wake_thr, 0.10, 0.60, 0.01, p,
                              width=260, fmt=lambda v: f"{float(v):.2f}", font=self.font)
        ws.pack(side="left", fill="x", expand=True)
        self._sliders.append(ws)
        self._button(row3, "保存唤醒词", self._save_wake).pack(side="right", padx=6)

        act = rt.tk.Frame(parent, bg=p["bg"])
        act.pack(fill="x", padx=14, pady=(8, 2))
        self._button(act, "注册声纹（录 3 句）", self._enroll, primary=True).pack(side="left")
        self._button(act, "只测一句", self._test_voice).pack(side="left", padx=8)
        self._button(act, "清除模板", self._clear_template, danger=True).pack(side="left")
        self._button(act, "保存声纹设置", self._save_voice).pack(side="right")
        self._button(act, "校准唤醒灵敏度", self._calibrate_wake).pack(side="left", padx=8)

        rt.tk.Label(parent, text="注册时按提示说 3 句、每句 3 秒；模型约 27MB，没下过会先下载。模板只留本机，不上传云端。",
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
        try:
            wk = wakesettings.settings(lang=self.cfg.language)
            self.v_wake.delete(0, "end")
            self.v_wake.insert(0, wakesettings.phrase_text(wk["phrases"]))
            self.v_wake_thr.set(float(wk["threshold"]))
        except Exception as e:
            self._status(f"读不到唤醒词设置：{e}")

    def _save_voice(self) -> None:
        try:
            follow = int(float(self.v_followup.get()))
            st = voiceprint.set_switch(bool(self.v_enabled.get()),
                                       threshold=float(self.v_threshold.get()),
                                       followup=follow)
        except Exception as e:
            rt.messagebox.showerror(TITLE, f"保存失败：{e}")
            return
        self._status(f"声纹已保存：{'开' if st['enabled'] else '关'}，"
                     f"阈值 {st['threshold']:.2f}，续说 {st['followup']} 秒（下一句就生效）")
        self._refresh_voice()
        self._sync_async()

    def _save_wake(self) -> None:
        try:
            data = wakesettings.save(phrases=self.v_wake.get(), threshold=float(self.v_wake_thr.get()))
        except Exception as e:
            rt.messagebox.showerror(TITLE, f"保存失败：{e}")
            return
        self._status(f"唤醒词已保存：{wakesettings.phrase_text(data['phrases'])}，"
                     f"灵敏度 {data['threshold']:.2f}（下一句就生效）")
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
        from ... import enroll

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
        from ... import enroll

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


    def _calibrate_wake(self) -> None:
        if self._voicing:
            return
        self._voicing = True
        self._status("准备校准唤醒词：接下来会录三遍，只做评分，不执行指令")

        def work() -> None:
            try:
                from ... import wakecheck

                threshold, message = wakecheck.calibrate(
                    self.cfg, self.data_dir, lambda text: self._q.put(("status", text)))
                if "推荐" in message:
                    wakesettings.save(threshold=threshold)
                self._q.put(("done", message + ("；已写入唤醒词设置" if "推荐" in message else "")))
            except Exception as e:
                self._q.put(("error", f"校准失败：{e}"))
            finally:
                self._q.put(("voicebusy", None))

        threading.Thread(target=work, daemon=True, name="wake-calibrate").start()

    def _clear_template(self) -> None:
        if not rt.messagebox.askyesno(TITLE, "清掉声纹模板？\n换人或换麦克风时才需要，开关和阈值会保留。"):
            return
        try:
            voiceprint.clear()
        except Exception as e:
            rt.messagebox.showerror(TITLE, f"清除失败：{e}")
            return
        self._status("声纹模板已清除")
        self._refresh_voice()
        self._sync_async()
