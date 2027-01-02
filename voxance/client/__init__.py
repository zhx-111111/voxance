"""客户端窗口：保持 voxance.client.Client / main 的公开入口不变。"""
from . import runtime
from .runtime import TK_OK, messagebox, tk, ttk
from .constants import TAB_META, TITLE, WEB_URL
from .core import Client, main
from .. import envcheck

__all__ = ["Client", "main", "runtime", "envcheck", "TK_OK", "messagebox", "tk", "ttk", "TAB_META", "TITLE", "WEB_URL"]
