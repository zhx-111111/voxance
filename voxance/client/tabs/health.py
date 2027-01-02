"""体检页：把已有环境检查、云同步、环境变量 Key 与诊断集中在一页。"""
from __future__ import annotations

import json
import os
import platform
import threading
from typing import Any

from ... import config, crash, device, envcheck, paths
from .. import runtime as rt
from ..constants import TITLE


class HealthTab:
    def _build_health_tab(self, parent: Any) -> None:
        p = self.pal
        card = self._pack_card(parent, pad=18, pady=(8, 6))
        top = rt.tk.Frame(card, bg=p["card"])
        top.pack(fill="x", pady=(0, 10))
        rt.tk.Label(top, text="本机与云端体检", bg=p["card"], fg=p["fg"], font=self.font_h2).pack(side="left")
        self.health_summary = rt.tk.Label(top, text="待检查", bg=p["accent_soft"], fg=p["accent"], font=self.font_small, padx=10, pady=4)
        self.health_summary.pack(side="right")
        self.health_rows: dict[str, Any] = {}
        for key, title in (
            ("version", "程序与系统"), ("models", "识别 / 唤醒 / 声纹模型"),
            ("mic", "麦克风"), ("sync", "云端会话与同步"),
            ("keys", "模型 API Key 环境变量"), ("crash", "崩溃报告"),
        ):
            row = rt.tk.Frame(card, bg=p["card"])
            row.pack(fill="x", pady=5)
            rt.tk.Label(row, text=title, width=25, anchor="w", bg=p["card"], fg=p["fg"], font=self.font).pack(side="left")
            label = rt.tk.Label(row, text="检查中", anchor="w", justify="left", wraplength=650,
                                bg=p["card"], fg=p["muted"], font=self.font_small)
            label.pack(side="left", fill="x", expand=True)
            self.health_rows[key] = label

        actions = rt.tk.Frame(parent, bg=p["bg"])
        actions.pack(fill="x", padx=14, pady=8)
        self._button(actions, "重新体检", self._refresh_health, primary=True).pack(side="left")
        self._button(actions, "设置同步环境变量", self._configure_sync_env).pack(side="left", padx=8)
        self._button(actions, "立即同步", self._health_sync).pack(side="left")
        self._button(actions, "打开日志目录", self._open_logs).pack(side="left", padx=8)
        self._button(actions, "复制脱敏诊断", self._copy_diagnostic).pack(side="left")

        conflict = rt.tk.Frame(parent, bg=p["bg"])
        conflict.pack(fill="x", padx=14, pady=(0, 8))
        self._button(conflict, "保留本机并覆盖云端", lambda: self._force_cloud("push")).pack(side="left")
        self._button(conflict, "采用云端并覆盖本机", lambda: self._force_cloud("pull")).pack(side="left", padx=8)
        self._button(conflict, "处理待发送崩溃报告", self._offer_crash).pack(side="left")

    def _set_health(self, key: str, text: str, color: str = "muted") -> None:
        if hasattr(self, "health_rows") and key in self.health_rows:
            self.health_rows[key].configure(text=text, fg=self.pal.get(color, self.pal["muted"]))

    def _refresh_health(self) -> None:
        from ... import __version__

        self._set_health("version", f"voxance {__version__} · {platform.system()} {platform.release()} · {platform.machine()}")
        try:
            models = envcheck.model_status(self.data_dir)
            missing = models.get("missing") or []
            self._set_health("models", "全部就绪" if not missing else "缺 " + "、".join(missing), "ok" if not missing else "warn")
        except Exception as e:
            self._set_health("models", str(e), "err")
        providers = config.llm_profiles(config.llm_file(self.data_dir))
        if providers:
            bits = [f'{p.name}: {p.api_key_env} ' + ("已配置 ••••" if p.api_key else "未配置") for p in providers]
            self._set_health("keys", "；".join(bits), "ok" if all(p.api_key for p in providers) else "warn")
        else:
            self._set_health("keys", "网页还没有配置模型通道；Key 不会写进 JSON", "warn")
        self._set_health("crash", "默认开启；每次发送前弹窗申请，可用 VOXANCE_CRASH_REPORT=0 关闭")
        if not getattr(self.cloud, "enabled", False):
            self._set_health("sync", "未配置 VOXANCE_SYNC_URL / TOKEN；仅本机可用", "warn")
        self._set_health("mic", "点按钮开始真实录音流检测")
        if hasattr(self, "health_summary"):
            self.health_summary.configure(text="检查中")
        threading.Thread(target=self._health_worker, daemon=True, name="health").start()

    def _health_worker(self) -> None:
        mic = envcheck.mic_status()
        self._q.put(("health", ("mic", mic.get("detail", ""), "ok" if mic.get("state") == "ok" else "warn")))
        if getattr(self.cloud, "enabled", False):
            try:
                self.cloud.fetch()
                self.cloud.receive_keys()
                self._q.put(("health", ("sync", f"已连接 · 设备 {self.cloud.device.name} · 会话有效", "ok")))
            except Exception as e:
                self._q.put(("health", ("sync", str(e)[:180], "err")))
        self._q.put(("healthdone", None))

    def _health_sync(self) -> None:
        if not getattr(self.cloud, "enabled", False):
            self._status("先在「设置同步环境变量」里配置")
            return

        def work() -> None:
            result = self.cloud.sync()
            self._q.put(("synced", result))
            self._q.put(("healthrefresh", None))

        threading.Thread(target=work, daemon=True, name="health-sync").start()

    def _force_cloud(self, direction: str) -> None:
        if not getattr(self.cloud, "enabled", False):
            return
        if not rt.messagebox.askyesno(TITLE, "这会明确覆盖另一端的当前版本，继续吗？"):
            return

        def work() -> None:
            try:
                if direction == "pull":
                    changed = self.cloud.pull(force=True)
                    self._q.put(("synced", "已采用云端：" + "、".join(changed)))
                else:
                    self.cloud.push(force=True)
                    self._q.put(("synced", "已用本机覆盖云端"))
            except Exception as e:
                self._q.put(("syncfail", str(e)))
            self._q.put(("healthrefresh", None))

        threading.Thread(target=work, daemon=True, name="cloud-force").start()

    def _configure_sync_env(self) -> None:
        p = self.pal
        dlg = rt.tk.Toplevel(self.root)
        dlg.title("设置同步环境变量")
        dlg.configure(bg=p["bg"])
        dlg.geometry("640x360")
        dlg.transient(self.root)
        dlg.grab_set()
        rt.tk.Label(dlg, text="值只写入 Windows 当前用户环境变量；窗口不会回显已保存密码。",
                    bg=p["bg"], fg=p["muted"], font=self.font_small).pack(anchor="w", padx=22, pady=(20, 12))
        vars_: dict[str, Any] = {}
        for key, label, secret in (
            ("VOXANCE_SYNC_URL", "同步地址", False),
            ("VOXANCE_SYNC_GATE", "网关令牌", True),
            ("VOXANCE_SYNC_TOKEN", "新同步密码", True),
        ):
            rt.tk.Label(dlg, text=label, bg=p["bg"], fg=p["fg"], font=self.font).pack(anchor="w", padx=22)
            var = rt.tk.StringVar(value=os.environ.get(key, "") if not secret else "")
            vars_[key] = var
            entry = rt.tk.Entry(dlg, textvariable=var, show="•" if secret else "", width=68,
                                bg=p["card2"], fg=p["fg"], insertbackground=p["accent"], relief="flat")
            entry.pack(padx=22, pady=(3, 10), ipady=6)

        def save() -> None:
            try:
                for key, var in vars_.items():
                    value = var.get().strip()
                    if value:
                        device.set_user_env(key, value)
                self.cfg = config.Config.from_env()
                self.cloud = self._make_cloud()
                dlg.destroy()
                self._status("同步环境变量已保存；密码与网关令牌不回显")
                self._refresh_health()
            except Exception as e:
                rt.messagebox.showerror(TITLE, str(e))

        self._button(dlg, "保存并重新连接", save, primary=True).pack(side="right", padx=22, pady=12)
        self._button(dlg, "取消", dlg.destroy).pack(side="right", pady=12)

    def _open_logs(self) -> None:
        folder = paths.log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if platform.system() == "Windows":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            else:
                self._status(str(folder))
        except Exception as e:
            self._status(str(e))

    def _copy_diagnostic(self) -> None:
        data = {
            "version": self.health_rows.get("version").cget("text") if hasattr(self, "health_rows") else "",
            "models": self.health_rows.get("models").cget("text") if hasattr(self, "health_rows") else "",
            "microphone": self.health_rows.get("mic").cget("text") if hasattr(self, "health_rows") else "",
            "sync": self.health_rows.get("sync").cget("text") if hasattr(self, "health_rows") else "",
            "paths": paths.describe(),
        }
        text = crash.redact(json.dumps(data, ensure_ascii=False, indent=1))
        self._copy(text)

    def _offer_crash(self) -> None:
        if crash.offer_pending(self.cloud):
            self._status("崩溃报告已发送")
        else:
            self._status("没有已同意的待发送报告，或本次未获同意")
