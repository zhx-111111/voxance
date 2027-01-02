"""云端同步：短期会话票、多设备隔离、乐观并发与 API Key 密文投递。

VOXANCE_SYNC_URL / VOXANCE_SYNC_GATE / VOXANCE_SYNC_TOKEN 只从环境变量读取。
长期密码仅用于换会话票，不随 /state 请求发送，也不写进任何 JSON。
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import device as device_mod

log = logging.getLogger("voxance.cloud")

KEYS = ("macros", "marks", "apps", "aliases", "llm", "hotwords", "voiceprint", "tts", "wake")
FILES = {
    "macros": "macros.json", "marks": "marks.json", "apps": "apps.json",
    "aliases": "aliases.json", "llm": "llm.json", "hotwords": "hotwords.json",
    "voiceprint": "voiceprint.json", "tts": "tts.json", "wake": "wake.json",
}


class SyncConflict(RuntimeError):
    """云端在我们读取之后被另一端改过；调用方必须让用户决定，不能静默覆盖。"""

    def __init__(self, current: str, items: dict[str, Any] | None = None) -> None:
        super().__init__("这台设备的云端配置刚被另一端改过")
        self.current = current
        self.items = items or {}


def public_items(items: dict[str, Any]) -> dict[str, Any]:
    """确保旧版本遗留的 api_key 明文不会再次被推上云；新格式只保存变量名与掩码。"""
    out = dict(items)
    llm = out.get("llm")
    if isinstance(llm, dict):
        copied = dict(llm)
        copied.pop("api_key", None)
        providers = copied.get("providers")
        if isinstance(providers, list):
            clean = []
            for p in providers:
                if isinstance(p, dict):
                    q = {k: v for k, v in p.items() if k != "api_key"}
                    clean.append(q)
            copied["providers"] = clean
        out["llm"] = copied
    return out


class Cloud:
    def __init__(self, url: str, token: str, data_dir: Path, gate: str = "", timeout: float = 10.0) -> None:
        self.url = (url or "").rstrip("/")
        self.token = token or ""
        self.gate = gate or ""
        self.data_dir = Path(data_dir)
        self.timeout = timeout
        self.state_file = self.data_dir / "sync.json"
        self._session = ""
        self._device: device_mod.Device | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.token)

    @property
    def device(self) -> device_mod.Device:
        if self._device is None:
            self._device = device_mod.ensure_device(self.data_dir)
        return self._device

    def _url(self, path: str) -> str:
        base = self.url[:-6] if self.url.endswith("/state") else self.url
        return base.rstrip("/") + path

    def _raw(self, method: str, path: str, payload: dict[str, Any] | None = None,
             session: bool = True) -> dict[str, Any]:
        if not self.enabled:
            raise RuntimeError("没配同步地址或同步密码环境变量")
        body = None
        headers = {"X-Voxance-Client": "windows"}
        if self.gate:
            headers["Authorization"] = "Bearer " + self.gate
        if session:
            if not self._session:
                self.login()
            headers["X-Voxance-Session"] = self._session
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(self._url(path), data=body, headers=headers, method=method)
        try:
            with urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 固定 https 端点
                text = resp.read().decode("utf-8", "replace")
        except HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            try:
                data = json.loads(text or "{}")
            except json.JSONDecodeError:
                data = {"error": f"HTTP {e.code}"}
            if e.code == 409:
                raise SyncConflict(str(data.get("current_updated_at") or ""), data.get("items") or {}) from None
            if e.code == 401:
                self._session = ""
            raise RuntimeError(str(data.get("error") or f"云端返回 HTTP {e.code}")) from None
        data = json.loads(text or "{}")
        if data.get("ok") is False:
            raise RuntimeError(data.get("error") or "云端返回失败")
        return data

    def login(self) -> None:
        self._login_with_password()

    def _login_with_password(self) -> None:
        d = self.device
        body = json.dumps({"client": "windows", "device_id": d.id, "device_name": d.name, "public_key": d.public_key}, ensure_ascii=False).encode()
        headers = {"X-Voxance-Client": "windows", "X-Voxance-Token": self.token, "Content-Type": "application/json"}
        if self.gate:
            headers["Authorization"] = "Bearer " + self.gate
        req = Request(self._url("/session"), data=body, headers=headers, method="POST")
        try:
            with urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8", "replace")).get("error")
            except Exception:
                detail = f"HTTP {e.code}"
            raise RuntimeError(str(detail or "登录失败")) from None
        self._session = str(data.get("session") or "")
        if not self._session:
            raise RuntimeError("后端没有返回会话票")

    def _call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._session:
            self._login_with_password()
        try:
            return self._raw(method, path, payload)
        except RuntimeError:
            # 会话过期只自动续一次；密码错误仍会在 _login_with_password 明确抛出。
            if self._session:
                raise
            self._login_with_password()
            return self._raw(method, path, payload)

    def fetch(self) -> dict[str, Any]:
        return self._call("GET", "/state")

    def send(self, items: dict[str, Any], base_updated_at: str | None = None) -> dict[str, Any]:
        if base_updated_at is None:
            base_updated_at = str(self._state().get("remote_updated_at") or "")
        return self._call("POST", "/state", {"items": public_items(items), "base_updated_at": base_updated_at})

    def _read_local(self, key: str) -> Any:
        path = self.data_dir / FILES[key]
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            raise RuntimeError(f"本机 {path.name} 读不出来，已停止同步以免覆盖云端：{e}") from e

    def _write_local(self, key: str, value: Any) -> None:
        path = self.data_dir / FILES[key]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(public_items({key: value})[key], ensure_ascii=False, indent=1), encoding="utf-8")

    def _state(self) -> dict[str, Any]:
        try:
            if self.state_file.exists():
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save_state(self, **kw: Any) -> None:
        state = self._state()
        state.update(kw)
        state["last_sync"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    @staticmethod
    def _digest(value: Any) -> str:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def pull(self, force: bool = False) -> list[str]:
        if not self.enabled:
            return []
        data = self.fetch()
        items = public_items(data.get("items") or {})
        remote_at = str(data.get("updated_at") or "")
        state = self._state()
        last = str(state.get("remote_updated_at") or "")
        if not force and remote_at == last:
            self.receive_keys()
            return []
        raw_local = state.get("local_hashes")
        raw_remote = state.get("remote_hashes")
        old_local: dict[str, str] = dict(raw_local) if isinstance(raw_local, dict) else {}
        old_remote: dict[str, str] = dict(raw_remote) if isinstance(raw_remote, dict) else {}
        new_remote = {key: self._digest(value) for key, value in items.items()
                      if key in KEYS and isinstance(value, (dict, list))}
        current_local: dict[str, str] = {}
        for key in KEYS:
            path = self.data_dir / FILES[key]
            if path.exists():
                current_local[key] = self._digest(public_items({key: self._read_local(key)})[key])

        # 远端删除也按版本处理；同一项在本地又改过则必须让用户选择，不能静默丢一边。
        for key in KEYS:
            remote_changed = force or new_remote.get(key) != old_remote.get(key)
            tracked = key in old_local
            dirty = tracked and current_local.get(key) != old_local.get(key)
            if not old_remote and not old_local and key in current_local and key in new_remote:
                dirty = current_local.get(key) != new_remote.get(key)
            if not force and remote_changed and dirty:
                raise SyncConflict(remote_at, items)
            if key in new_remote and (remote_changed or force):
                self._write_local(key, items[key])
                old_local[key] = new_remote[key]
            elif key not in new_remote and remote_changed and (tracked or force):
                (self.data_dir / FILES[key]).unlink(missing_ok=True)
                old_local.pop(key, None)

        self._save_state(remote_updated_at=remote_at, remote_hashes=new_remote, local_hashes=old_local)
        self.receive_keys()
        return [key for key in KEYS if (force or new_remote.get(key) != old_remote.get(key))
                and (key in new_remote or key in old_remote)]

    def push(self, force: bool = False) -> dict[str, Any]:
        if not self.enabled:
            return {"ok": False, "error": "没配置"}
        base = None
        if force:
            base = str(self.fetch().get("updated_at") or "")
        items = {key: self._read_local(key) for key in KEYS}
        items = public_items(items)
        data = self.send(items, base_updated_at=base)
        hashes = {key: self._digest(value) for key, value in items.items()
                  if isinstance(value, (dict, list))}
        self._save_state(remote_updated_at=str(data.get("updated_at") or ""),
                         remote_hashes=hashes, local_hashes=hashes)
        self.receive_keys()
        return data

    def receive_keys(self) -> int:
        """网页加密下发的 Key：写入环境变量成功后，服务端才删除密文。"""
        data = self._call("GET", "/key-deliveries")
        deliveries = data.get("deliveries") or []
        ack = device_mod.receive_key_deliveries(self.data_dir, deliveries)
        if ack:
            self._call("POST", "/key-deliveries/ack", {"ids": ack})
            # 只回传掩码和环境变量名，让网页知道哪台设备已配置；绝不回传 Key 本体。
            metadata = self.send({"llm": self._read_local("llm")})
            self._save_state(remote_updated_at=str(metadata.get("updated_at") or ""))
        return len(ack)

    def report_crash(self, version: str, message: str, stack: str) -> None:
        self._call("POST", "/crash", {"version": version, "message": message[:2000], "stack": stack[:60000]})

    def poll_macro_runs(self) -> list[dict[str, Any]]:
        body = self._call("GET", "/macro-run")
        return [x for x in body.get("items", []) if isinstance(x, dict)]

    def ack_macro_run(self, request_id: int, ok: bool) -> None:
        self._call("POST", "/macro-run/ack", {"id": int(request_id), "status": "done" if ok else "failed"})

    def sync(self, force: bool = False) -> str:
        if not self.enabled:
            return "未启用"
        try:
            changed = self.pull(force=force)
            if changed:
                return "拉了 " + "、".join(changed)
            self.push()
            return "已对齐"
        except SyncConflict as e:
            log.warning("同步冲突：%s", e)
            return "同步冲突：另一端刚改过，请在客户端体检页选择保留哪一边"
        except Exception as e:
            log.warning("同步失败：%s", e)
            return "同步失败：" + str(e)
