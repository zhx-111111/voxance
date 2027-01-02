"""tkinter 运行时单独放置，便于无显示环境导入与测试桩替换。"""
from __future__ import annotations

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
    TK_OK = True
except Exception:  # pragma: no cover
    tk = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]
    messagebox = None  # type: ignore[assignment]
    TK_OK = False
