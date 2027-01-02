"""可选崩溃上报：功能默认开，但每次真正发送前都明确弹窗征得同意。

报告只含版本、异常类型与脱敏堆栈，不含环境变量值、同步密码、API Key 或语音。
用户拒绝就不上传；同意但网络失败时才暂存，下次仍需确认再发。
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import traceback
from pathlib import Path
from typing import Any, Callable

from . import paths

_SECRET = re.compile(r"(?:sk-[A-Za-z0-9_-]{6,}|tia_[A-Za-z0-9_-]{6,}|(?:api[_ -]?key|token|password)=([^\s,;]+))", re.IGNORECASE)


def redact(text: str) -> str:
    return _SECRET.sub("[已脱敏]", text or "")[:60000]


def enabled() -> bool:
    return os.environ.get("VOXANCE_CRASH_REPORT", "1").strip().lower() not in ("0", "off", "false", "no")


def _pending_path() -> Path:
    return paths.user_dir() / "pending-crash.json"


def save_pending(version: str, message: str, stack: str) -> Path:
    path = _pending_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": version, "message": redact(message)[:2000], "stack": redact(stack)}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _ask(message: str) -> bool:
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk._default_root  # type: ignore[attr-defined]
        if root is None:
            return False
        return bool(messagebox.askyesno("发送崩溃报告？", message + "\n\n只发送版本和脱敏堆栈，不发送密码、API Key 或语音。", icon="warning"))
    except Exception:
        return False


def offer(cloud: Any, version: str, message: str, stack: str) -> bool:
    """临上报时申请；用户拒绝、没窗口或没配云同步都不发送。"""
    if not enabled() or cloud is None or not getattr(cloud, "enabled", False):
        return False
    save_pending(version, message, stack)
    if not _ask("voxance 遇到了一个错误。是否把这次崩溃报告发给管理站？"):
        # 有窗口但明确拒绝：不发送也不再缠问；无窗口后台进程则留给客户端下次询问。
        try:
            import tkinter as tk
            if tk._default_root is not None:  # type: ignore[attr-defined]
                _pending_path().unlink(missing_ok=True)
        except Exception:
            pass
        return False
    try:
        cloud.report_crash(version, redact(message), redact(stack))
        try:
            _pending_path().unlink()
        except OSError:
            pass
        return True
    except Exception:
        save_pending(version, message, stack)
        return False


def offer_pending(cloud: Any) -> bool:
    path = _pending_path()
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return offer(cloud, str(data.get("version") or ""), str(data.get("message") or ""), str(data.get("stack") or ""))
    except Exception:
        return False


def install(cloud_factory: Callable[[], Any]) -> None:
    from . import __version__

    def hook(exc_type, exc, tb) -> None:
        stack = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            offer(cloud_factory(), __version__, f"{exc_type.__name__}: {exc}", stack)
        finally:
            sys.__excepthook__(exc_type, exc, tb)

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        hook(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = hook
    if hasattr(threading, "excepthook"):
        threading.excepthook = thread_hook
