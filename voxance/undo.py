"""撤销上一动作。

鼠标点击本身没法撤销（点下去的效果在对方程序里），所以这里记的是能反向的
动作：移动鼠标、改剪贴板、输入文字、切窗口。说法：「撤销刚才那下」「撤销上一步」。

不假装能撤的就不记：点击不入栈，栈空了会直说撤不回来，而不是给一个假成功。
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

log = logging.getLogger("voxance.undo")

LIMIT = 6          # 只留最近几次，课堂场景够用，也不至于把旧动作翻出来乱撤


class UndoStack:
    def __init__(self, limit: int = LIMIT) -> None:
        self._items: list[tuple[str, Callable[[], None], float]] = []
        self._lock = threading.Lock()
        self.limit = limit

    def push(self, desc: str, fn: Callable[[], None]) -> None:
        with self._lock:
            self._items.append((desc, fn, time.time()))
            del self._items[: max(0, len(self._items) - self.limit)]

    def pop(self) -> tuple[str, Callable[[], None], float] | None:
        with self._lock:
            return self._items.pop() if self._items else None

    def recent(self, n: int = 3) -> list[str]:
        with self._lock:
            return [d for d, _, _ in self._items][-n:]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


STACK = UndoStack()


def record(desc: str, fn: Callable[[], None]) -> None:
    """记一条可撤销动作（动作已经发生，这里只存逆操作）。"""
    try:
        STACK.push(desc, fn)
    except Exception as e:  # pragma: no cover
        log.debug("记撤销项失败：%s", e)


def undo_last() -> tuple[str, bool]:
    item = STACK.pop()
    if item is None:
        return ("没有能撤销的动作了。点击本身撤不回来，能撤的是移动鼠标、剪贴板、输入的文字、切走的窗口。"), False
    desc, fn, _ = item
    try:
        fn()
        return f"已撤销：{desc}。", True
    except Exception as e:
        log.warning("撤销「%s」失败：%s", desc, e)
        return f"撤销「{desc}」时出错了：{e}", False
