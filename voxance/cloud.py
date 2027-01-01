"""云端同步：让网页管理站和这台 Windows 上的 voxance 用同一份配置。

云端是 Tiana 上的一个 Go 后端（function：voxance 配置同步），
它自己不存东西，读写的是云数据库里那张 kv 表，六行对应本机的六个文件：
macros.json / marks.json / apps.json / aliases.json / llm.json / hotwords.json。

hotwords.json 是「识别热词」那一页的落点（听错 -> 正确的替换表），
本机按 mtime 热更新（见 hotwords.py），网页保存后下一句话就生效。

llm.json 是「AI 模型」那一页的落点（接口地址、模型名、API Key 等），
本机读它时环境变量优先（见 config.py），网页改完之后，本机下一次说话就会用上新的模型配置。

同步策略刻意做得笨一点，好在出问题时能看懂：

  · 启动时先 GET 一次；云端的 updated_at 比本机记的 new 才覆盖本地文件
  · 本地一改（存快捷多步操作、加标记、改热词）就整包 POST 上去，云端打新的 updated_at
  · 冲突按「最后一次写赢」，不合并；data/sync.json 只记上次对齐的云时间

没有配 VOXANCE_SYNC_URL / VOXANCE_SYNC_GATE / VOXANCE_SYNC_TOKEN 时全程静默跳过，
所以没上云的人装上去也照常用。
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

log = logging.getLogger("voxance.cloud")

KEYS = ("macros", "marks", "apps", "aliases", "llm", "hotwords")

# 这些文件名和 KEYS 一一对应，顺序别改
FILES = {
    "macros": "macros.json",
    "marks": "marks.json",
    "apps": "apps.json",
    "aliases": "aliases.json",
    "llm": "llm.json",
    "hotwords": "hotwords.json",
}


class Cloud:
    """一个很薄的 HTTP 客户端。token 走请求头，不拼在 URL 上。"""

    def __init__(self, url: str, token: str, data_dir: Path, gate: str = "",
                 timeout: float = 10.0) -> None:
        self.url = (url or "").rstrip("/")
        self.token = token or ""
        # 网关准入用的是后端实例令牌，和业务令牌不是一回事，两个都要
        self.gate = gate or ""
        self.data_dir = Path(data_dir)
        self.timeout = timeout
        self.state_file = self.data_dir / "sync.json"

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.token)

    # ---------------- 底层 ----------------

    def _call(self, method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.enabled:
            raise RuntimeError("没配同步地址或令牌")
        path = "/state" if self.url.endswith("state") else self.url + "/state"
        body = None
        headers = {"X-Voxance-Token": self.token}
        if self.gate:
            headers["Authorization"] = "Bearer " + self.gate
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(path, data=body, headers=headers, method=method)
        with urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 固定 https 端点
            text = resp.read().decode("utf-8", "replace")
        data = json.loads(text or "{}")
        if data.get("ok") is False:
            raise RuntimeError(data.get("error") or "云端返回失败")
        return data

    def fetch(self) -> dict[str, Any]:
        return self._call("GET")

    def send(self, items: dict[str, Any]) -> dict[str, Any]:
        return self._call("POST", {"items": items})

    # ---------------- 本地文件 ----------------

    def _read_local(self, key: str) -> dict[str, Any]:
        path = self.data_dir / FILES[key]
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception as e:
            log.warning("读 %s 失败：%s", path.name, e)
        return {}

    def _write_local(self, key: str, value: Any) -> None:
        path = self.data_dir / FILES[key]
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:
            log.warning("写 %s 失败：%s", path.name, e)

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
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:
            log.warning("写 sync.json 失败：%s", e)

    # ---------------- 两个方向 ----------------

    def pull(self, force: bool = False) -> list[str]:
        """把云端更晚的版本拉下来，返回真正被覆盖的文件键。

        force=True 时不看时间，一律覆盖（命令行 --force 用）。
        """
        if not self.enabled:
            return []
        data = self.fetch()
        items = data.get("items") or {}
        remote_at = str(data.get("updated_at") or "")
        last = str(self._state().get("remote_updated_at") or "")
        if not force and remote_at and last and remote_at <= last:
            return []
        changed = []
        for key in KEYS:
            if key in items and isinstance(items[key], (dict, list)):
                self._write_local(key, items[key])
                changed.append(key)
        self._save_state(remote_updated_at=remote_at)
        return changed

    def push(self) -> dict[str, Any]:
        """整包上传本地六份文件。"""
        if not self.enabled:
            return {"ok": False, "error": "没配置"}
        items = {key: self._read_local(key) for key in KEYS}
        data = self.send(items)
        self._save_state(remote_updated_at=str(data.get("updated_at") or ""))
        return data

    def sync(self, force: bool = False) -> str:
        """启动时用：云端更新就拉，否则把本地推上去对齐一次。"""
        if not self.enabled:
            return "未启用"
        try:
            changed = self.pull(force=force)
            if changed:
                return "拉了 " + "、".join(changed)
            self.push()
            return "已对齐"
        except Exception as e:  # 网络不通不该拖慢启动
            log.warning("同步失败：%s", e)
            return "同步失败：" + str(e)
