"""Windows UI Automation：按名字找控件再点。

截图估坐标对外观变化很敏感（换分辨率、换主题、缩放一变就偏），但应用里的
按钮其实都有名字。这里先用 UIA 找控件：命中就直接走 InvokePattern 点下去，
几十毫秒、不花 token、不会点歪；找不到就如实返回失败，让模型退回网格。

对外三个入口（由 ext.py 包成工具）：
  click_element(name, kind)   找控件并点
  list_elements(limit)        当前窗口有哪些能点的
  find(query, kind)          只找不点，给上层判断
"""
from __future__ import annotations

import logging
import platform
import re
import time
from typing import Any

log = logging.getLogger("voxance.uia")

IS_WINDOWS = platform.system() == "Windows"

# 口头说法 -> UIA 控件类型名
KINDS: dict[str, str] = {
    "button": "ButtonControl", "按钮": "ButtonControl",
    "menu": "MenuItemControl", "菜单": "MenuItemControl", "菜单项": "MenuItemControl",
    "list": "ListItemControl", "列表项": "ListItemControl",
    "tab": "TabItemControl", "标签": "TabItemControl",
    "edit": "EditControl", "输入框": "EditControl",
    "check": "CheckBoxControl", "复选框": "CheckBoxControl",
    "radio": "RadioButtonControl", "单选框": "RadioButtonControl",
    "link": "HyperlinkControl", "链接": "HyperlinkControl",
    "combo": "ComboBoxControl", "下拉框": "ComboBoxControl",
}

# 能点的类型；未指定 kind 时优先在这些里面找
CLICKABLE = frozenset({
    "ButtonControl", "MenuItemControl", "ListItemControl", "TabItemControl",
    "CheckBoxControl", "RadioButtonControl", "HyperlinkControl", "SplitButtonControl",
})

_NORM_RE = re.compile(r"[\s\-_·。，,.]+")


def norm(text: str) -> str:
    return _NORM_RE.sub("", (text or "").strip().lower())


def score(query: str, name: str, automation_id: str = "", cls: str = "") -> int:
    """说法与一个控件的匹配分：名字权重最高，其次 AutomationId，最后 ClassName。"""
    q = norm(query)
    if not q:
        return 0
    best = 0
    for weight, raw in ((100, name), (80, automation_id), (60, cls)):
        c = norm(raw)
        if not c:
            continue
        if c == q:
            best = max(best, weight)
        elif c.startswith(q):
            best = max(best, weight - 10)
        elif q in c:
            best = max(best, weight - 20)
    return best


def available() -> bool:
    """能真正用 UIA 吗（非 Windows 或没装 uiautomation 都是 False）。"""
    if not IS_WINDOWS:
        return False
    try:
        import importlib.util
        return importlib.util.find_spec("uiautomation") is not None
    except Exception:
        return False


def _info(control: Any) -> dict[str, Any]:
    def attr(name: str, default: str = "") -> str:
        try:
            v = getattr(control, name)
            return v if isinstance(v, str) else default
        except Exception:
            return default

    rect = None
    try:
        r = control.BoundingRectangle
        w, h = int(r.right - r.left), int(r.bottom - r.top)
        if w > 0 and h > 0:
            rect = (int(r.left), int(r.top), w, h)
    except Exception:
        rect = None
    return {
        "name": attr("Name"),
        "type": attr("ControlTypeName"),
        "id": attr("AutomationId"),
        "cls": attr("ClassName"),
        "rect": rect,
        "control": control,
    }


def collect(limit: int = 400, max_depth: int = 10, budget: float = 1.5) -> list[dict[str, Any]]:
    """广度优先枚举前台窗口里有名字、有尺寸的控件。"""
    if not available():
        return []
    try:
        import uiautomation as auto

        root = auto.GetForegroundControl()
    except Exception as e:
        log.debug("拿不到前台控件：%s", e)
        return []
    if root is None:
        return []

    deadline = time.time() + budget
    out: list[dict[str, Any]] = []
    queue: list[tuple[Any, int]] = [(root, 0)]
    while queue and len(out) < limit and time.time() < deadline:
        node, depth = queue.pop(0)
        try:
            children = list(node.GetChildren() or [])
        except Exception:
            children = []
        for child in children:
            info = _info(child)
            if info["rect"] and (info["name"] or info["id"]):
                out.append(info)
            if depth + 1 < max_depth:
                queue.append((child, depth + 1))
    return out


def find(query: str, kind: str | None = None, limit: int = 400) -> tuple[dict[str, Any] | None, int]:
    """找一个最匹配的控件，返回 (控件信息, 分数)。"""
    wanted = KINDS.get((kind or "").strip().lower()) or (kind if (kind or "").endswith("Control") else None)
    best: dict[str, Any] | None = None
    best_score = 0
    for it in collect(limit=limit):
        if wanted and it["type"] != wanted:
            continue
        s = score(query, it["name"], it["id"], it["cls"])
        if s and not wanted and it["type"] not in CLICKABLE:
            s -= 15  # 非可点类型排后面，但不排除（有的按钮类型名不标准）
        if s > best_score:
            best, best_score = it, s
    return best, best_score


def _press(control: Any) -> bool:
    """优先用模式接口（不移动鼠标），不行再真点。"""
    for getter, method in (
        ("GetInvokePattern", "Invoke"),
        ("GetSelectionItemPattern", "Select"),
        ("GetTogglePattern", "Toggle"),
    ):
        try:
            pattern = getattr(control, getter)()
            getattr(pattern, method)()
            return True
        except Exception:
            continue
    try:
        control.Click()
        return True
    except Exception as e:
        log.warning("点控件失败：%s", e)
        return False


def _label(info: dict[str, Any], fallback: str = "") -> str:
    return info.get("name") or info.get("id") or info.get("cls") or fallback


def click_element(name: str, kind: str | None = None) -> tuple[str, bool]:
    """按名字点控件。

    分数低于 40 当作没找到：宁可让模型退回网格，也不要点错一个看起来像的控件。
    """
    name = (name or "").strip()
    if not name:
        return "没说要哪个控件。", False
    if not available():
        return ("这台机器用不了控件级点击（没装 uiautomation 或不是 Windows），"
                "改用「网格」报编号点。"), False
    it, s = find(name, kind)
    if it is None or s < 40:
        return (f"没在界面上找到「{name}」这个控件。可以说「网格」用编号点，或者换个按钮名再试。"), False
    ok = _press(it["control"])
    label = _label(it, name)
    if ok:
        return f"点了控件「{label}」", True
    return f"找到了「{label}」，但点不动（可能被禁用、或在折叠面板里）。", False


def list_elements(limit: int = 30) -> tuple[str, bool]:
    """列出当前窗口能点的控件名，给用户/模型挑。"""
    if not available():
        return "这台机器用不了控件枚举（没装 uiautomation 或不是 Windows）。", False
    items = [it for it in collect() if it["type"] in CLICKABLE]
    if not items:
        return "当前窗口没枚举到能点的控件，用「网格」报编号吧。", False
    seen: list[str] = []
    for it in items:
        label = _label(it)
        if label and label not in seen:
            seen.append(label)
        if len(seen) >= max(1, int(limit)):
            break
    return "能点的有：" + "、".join(seen), True
