"""四层漏斗路由：网格 / 标记 -> 固定命令 -> 高频正则 -> 大模型。

目标是把“不需要脑子的指令”完全挡在本地，只有真需要理解意图的时候才调 API。
返回一个 Intent，由 app 层负责执行与播报。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from . import commands
from .targets import parse_index

log = logging.getLogger("voxance.router")


@dataclass
class Intent:
    kind: str                    # grid / mark / command / regex / llm / dictation / stop / none
    data: Any = None
    say: str = ""                # 给用户念的一句
    meta: dict[str, Any] = field(default_factory=dict)


# SenseVoice 开了 ITN，识别结果基本都带句号：「打开浏览器。」。
# 命令层自己会去标点，正则层和标记匹配不会，于是应用名被捕获成「浏览器。」。
# 统一在路由入口剥掉句末标点（听写通道不经这里，那边的标点是有意保留的）。
_TAIL_PUNCT = "。．.，,、；;：:！!？?…~～ \t\r\n\"'”’」』）)】]》"


def strip_tail(text: str) -> str:
    t = (text or "").strip()
    while t and t[-1] in _TAIL_PUNCT:
        t = t[:-1].rstrip()
    return t


def norm(text: str) -> str:
    """宏名比对用：去空格、转小写（「打开 板中板」=「打开板中板」）。"""
    return "".join((text or "").split()).lower()


_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}

_REC_START = {"开始录制", "开始记录", "录制宏", "录宏", "录制"}
_REC_STOP = {"结束录制", "录制结束", "停止录制", "录完", "录好了"}
_FILE_RE = re.compile(r"^(?:找文件|找一下文件|找个文件|找那份|找到)\s*(.+)$")

_OPEN_RE = re.compile(r"^(?:打开|启动|运行|开一下)\s*(.+)$")
_SEARCH_RE = re.compile(r"^(?:搜索|搜一下|查一下|百度一下)\s*(.+)$")
_TYPE_RE = re.compile(r"^(?:输入|打字)\s*(.+)$")
_MARK_RE = re.compile(r"^(?:标记|记住|mark)\s*(.+)$")
_UNMARK_RE = re.compile(r"^(?:删除标记|忘了标记)\s*(.+)$")
_CLICK_RE = re.compile(r"^点一下?(\d+)$")
_SCROLL_RE = re.compile(r"^(向上|向下|上|下)滚(\d+|[一-十]+)?(?:下|次)?$")


def _cn_to_int(token: str) -> int | None:
    if not token:
        return None
    if token.isdigit():
        return int(token)
    # 逐字念：“一四三” -> 143；“十五” -> 15
    if "十" in token:
        parts = token.split("十")
        left = _CN_DIGITS.get(parts[0], 1) if parts[0] else 1
        right = _CN_DIGITS.get(parts[1], 0) if len(parts) > 1 and parts[1] else 0
        return left * 10 + right
    digits = "".join(str(_CN_DIGITS[c]) for c in token if c in _CN_DIGITS)
    return int(digits) if digits else None


class Router:
    def __init__(self, mark_names: Any = None, stop_phrase: str = "结束",
                 macro_names: Any = None) -> None:
        self.mark_names = mark_names or (lambda: [])
        self.macro_names = macro_names or (lambda: [])
        self.stop_phrase = stop_phrase
        self.awaiting_grid = False
        self.awaiting_move = False

    def reset(self) -> None:
        self.awaiting_grid = False
        self.awaiting_move = False

    # ---------------- 主入口 ----------------

    def route(self, text: str) -> Intent:
        t = strip_tail(text)
        if not t:
            return Intent("none", say="没听清，再说一遍？")

        # 第 0 层：录制宏 + 宏名直呼（宏名优先于网格等待，随时能喊）
        if t in _REC_START:
            return Intent("macro_record_start", say="开始记，做完说结束录制。")
        if t in _REC_STOP:
            return Intent("macro_record_stop")
        macros = {norm(n): n for n in self.macro_names()}
        if t.lower().replace(" ", "") in macros:
            return Intent("macro", data=macros[t.lower().replace(" ", "")])

        # 网格等待中：下一句只当编号
        if self.awaiting_grid:
            idx = parse_index(t)
            self.awaiting_grid = False
            if idx is None:
                return Intent("none", say="没听出编号，再说一次「网格」重来。")
            if self.awaiting_move:
                self.awaiting_move = False
                return Intent("grid_move", idx)
            return Intent("grid", idx)

        # 第 1 层：标记
        intent = self._try_marks(t)
        if intent:
            return intent

        # 第 2 层：固定命令表
        hit = commands.match(t)
        if hit:
            cmd, times = hit
            if cmd.action == "func" and cmd.value in ("grid", "hide_grid", "marks", "dictation", "stop"):
                return self._special(cmd.value, times)
            return Intent("command", data=(cmd, times), say="")

        # 第 3 层：高频正则
        intent = self._try_regex(t)
        if intent:
            return intent

        # 第 4 层：大模型
        return Intent("llm", data=t)

    # ---------------- 层内实现 ----------------

    def _try_marks(self, t: str) -> Intent | None:
        m = _MARK_RE.match(t)
        if m:
            return Intent("mark_add", data=m.group(1).strip(), say="记下了。")
        m = _UNMARK_RE.match(t)
        if m:
            return Intent("mark_del", data=m.group(1).strip(), say="已删。")
        names = {n.lower(): n for n in self.mark_names()}
        if t.lower() in names:
            return Intent("mark_click", data=names[t.lower()])
        return None

    def _special(self, value: str, times: int) -> Intent:
        if value == "grid":
            self.awaiting_grid = True
            return Intent("grid_show", say="好，报编号。")
        if value == "hide_grid":
            self.reset()
            return Intent("stop", say="收起了。")
        if value == "marks":
            return Intent("mark_list", say="")
        if value == "dictation":
            return Intent("dictation_start", say="开始听写。")
        if value == "stop":
            return Intent("stop", say="好。")
        return Intent("none", say="")

    def _try_regex(self, t: str) -> Intent | None:
        m = _OPEN_RE.match(t)
        if m:
            return Intent("open", data=m.group(1).strip())

        m = _FILE_RE.match(t)
        if m:
            return Intent("file_find", data=m.group(1).strip())

        m = _SEARCH_RE.match(t)
        if m:
            return Intent("search", data=m.group(1).strip())

        m = _TYPE_RE.match(t)
        if m:
            return Intent("type", data=m.group(1))

        m = _CLICK_RE.match(t)
        if m:
            return Intent("grid", data=int(m.group(1)))

        m = _SCROLL_RE.match(t)
        if m:
            n = _cn_to_int(m.group(2) or "3") or 3
            return Intent("scroll", data=(m.group(1), n))

        if t in ("悬停", "hover", "只移动"):
            self.awaiting_grid = True
            self.awaiting_move = True
            return Intent("grid_show", say="报编号，只移动不点。")

        return None
