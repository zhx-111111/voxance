"""启动装配层：扩展工具 + 多屏实现 + 撤销记录。

为什么单独一层：tools.py 的 call() 是一条 if 链，新工具都往链里塞会越来越长；
而 app.py 本来就是「注入」风格（set_grid_overlay / set_macro_store）。这里用一张
外部表接住新工具，未命中就落回原实现，顺手做三件装配：

  * tools.screen_size / tools.grab_screen 换成 display 的多屏版本（原来只认主屏）
  * 输入文字、改剪贴板、切窗口发生的时候记一条撤销项
  * open_app 的工具描述改回「说名字就行」，不再暗示「浏览器=Edge」

由 __main__.py 在起窗口、截图之前调 install()，幂等，重复调不会重复提案。
"""
from __future__ import annotations

import logging
from typing import Any, Callable

log = logging.getLogger("voxance.ext")

INSTALLED = False
_ORIG_CALL: Callable[[str, dict], tuple[str, bool]] | None = None

_S = {"type": "string"}
_I = {"type": "integer"}


def _tool(name, desc, props, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


SPECS = [
    _tool(
        "click_element",
        "按控件名字点界面上的按钮/菜单项（Windows UIA）。比截图估坐标稳、不花 token，"
        "点小按钮或要求准的时候优先用它。name 用界面上看得见的文字，如「开始授课」「下一页」；"
        "kind 可选 button/menu/list/tab/edit/check。它说没找到时，再退回 show_grid。",
        {"name": _S, "kind": _S},
        ["name"],
    ),
    _tool(
        "list_elements",
        "列出当前窗口里能点的控件名字。拿不准按钮叫什么时先问一遍。",
        {"limit": _I},
        [],
    ),
    _tool(
        "undo_last",
        "撤销上一个动作（移动鼠标、输入文字、改剪贴板、切窗口）。"
        "用户说「撤销刚才那下」时用它；点击本身撤不回来，会如实告知。",
        {},
        [],
    ),
]


def _click_element(args: dict) -> tuple[str, bool]:
    from . import uia

    return uia.click_element(str(args.get("name") or ""), args.get("kind") or None)


def _list_elements(args: dict) -> tuple[str, bool]:
    from . import uia

    return uia.list_elements(int(args.get("limit") or 30))


def _undo_last_action(args: dict) -> tuple[str, bool]:
    from . import undo

    return undo.undo_last()


_HANDLERS: dict[str, Callable[[dict], tuple[str, bool]]] = {
    "click_element": _click_element,
    "list_elements": _list_elements,
    "undo_last": _undo_last_action,
}


def _call(name: str, args: dict) -> tuple[str, bool]:
    handler = _HANDLERS.get(name)
    if handler is not None:
        return handler(args)
    if _ORIG_CALL is None:  # pragma: no cover - install() 里已抓好
        return "扩展层还没装配好。", False
    return _ORIG_CALL(name, args)


def _press_ctrl_z() -> None:
    from .tools import _press

    _press("ctrl+z")


def _wrap_typing(tools: Any) -> None:
    orig = tools.type_text
    if getattr(orig, "_vx_wrapped", False):
        return

    def inner(text: str) -> tuple[str, bool]:
        from . import undo

        undo.record("刚才输入的那段文字", _press_ctrl_z)
        return orig(text)

    inner._vx_wrapped = True  # type: ignore[attr-defined]
    tools.type_text = inner


def _wrap_clipboard(tools: Any) -> None:
    orig_set, orig_get = tools.set_clipboard, tools.get_clipboard
    if getattr(orig_set, "_vx_wrapped", False):
        return

    def inner(text: str) -> tuple[str, bool]:
        from . import undo

        try:
            old, ok = orig_get()
        except Exception:
            old, ok = "", False
        if ok and old and old != text:
            undo.record("剪贴板原来的内容", lambda: orig_set(old))
        return orig_set(text)

    inner._vx_wrapped = True  # type: ignore[attr-defined]
    tools.set_clipboard = inner


def _wrap_window(tools: Any) -> None:
    orig = tools.activate_window
    if getattr(orig, "_vx_wrapped", False):
        return

    def inner(title: str) -> tuple[str, bool]:
        from . import display, undo

        before = display.foreground_title()
        result = orig(title)
        if result[1] and before and before != title:
            undo.record(f"切到「{title}」", lambda: orig(before))
        return result

    inner._vx_wrapped = True  # type: ignore[attr-defined]
    tools.activate_window = inner


def _patch_open_app(tools: Any) -> None:
    """open_app 的描述改成「说名字就行」；内置硬映射已经全删了。"""
    for spec in tools.OPENAI_TOOLS:
        fn = spec.get("function") or {}
        if fn.get("name") == "open_app":
            fn["description"] = (
                "启动应用。name 给应用名就行，中文英文都认，不必全称（「希沃白板5」「Edge」「剪映」）；"
                "只说「白板」「剪映」这类简称也会按开始菜单/商店应用索引去匹配，匹配不清时会给你候选、去问用户。"
                "也可以给可执行文件名或完整路径。"
            )
            break


def install() -> None:
    """装配一次：多屏实现、扩展工具、撤销记录。重复调直接返回。"""
    global INSTALLED, _ORIG_CALL
    if INSTALLED:
        return
    from . import display, tools

    if _ORIG_CALL is None:
        _ORIG_CALL = tools.call
    tools.call = _call

    tools.screen_size = display.screen_size
    tools.grab_screen = display.grab

    have = {t.get("function", {}).get("name") for t in tools.OPENAI_TOOLS}
    for spec in SPECS:
        if spec["function"]["name"] not in have:
            tools.OPENAI_TOOLS.append(spec)

    _patch_open_app(tools)
    _wrap_typing(tools)
    _wrap_clipboard(tools)
    _wrap_window(tools)

    INSTALLED = True
    log.info("扩展层已装配：控件级点击 / 多屏截图 / 撤销栈")
