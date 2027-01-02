"""指令表的人话说明：给客户端「指令」页和网页管理站「指令」页共用。

单一事实源就是 commands.COMMANDS（真正跑起来的那张表），这里只补两样东西：
  * 每个动作到底按了什么键 / 做了什么（action_desc）
  * 什么时候用它、要注意什么（note）
网页端的 src/commands.ts 由 scripts/gen_command_ts.py 从本模块导出，别手工抄。
"""
from __future__ import annotations

from .commands import COMMANDS, CommandDef

# 分类的人话名字与一句用途
GROUPS: dict[str, tuple[str, str]] = {
    "browser": ("浏览器与标签", "管标签页、地址栏、页内查找和缩放"),
    "edit": ("编辑与剪贴板", "复制粘贴、撤销重做、回车退格这类高频键"),
    "mouse": ("滚动与鼠标", "整屏滚动、原地点击、截图"),
    "window": ("窗口", "切窗口、最大化、贴边、任务视图"),
    "system": ("系统与音量", "锁屏、音量、播放控制"),
    "file": ("文件", "打开、新建、打印"),
    "voice": ("语音自身", "听写、停止、网格、标记"),
}

_GROUP_ORDER = ("browser", "edit", "mouse", "window", "system", "file", "voice")

# 按键 → 人话
_KEY_WORDS = {
    "ctrl+t": "Ctrl + T",
    "ctrl+w": "Ctrl + W",
    "ctrl+shift+t": "Ctrl + Shift + T",
    "ctrl+tab": "Ctrl + Tab",
    "ctrl+shift+tab": "Ctrl + Shift + Tab",
    "ctrl+l": "Ctrl + L",
    "ctrl+f": "Ctrl + F",
    "f5": "F5",
    "alt+left": "Alt + ←",
    "alt+right": "Alt + →",
    "ctrl+plus": "Ctrl + =",
    "ctrl+minus": "Ctrl + -",
    "ctrl+0": "Ctrl + 0",
    "ctrl+c": "Ctrl + C",
    "ctrl+v": "Ctrl + V",
    "ctrl+x": "Ctrl + X",
    "ctrl+z": "Ctrl + Z",
    "ctrl+y": "Ctrl + Y",
    "ctrl+a": "Ctrl + A",
    "ctrl+s": "Ctrl + S",
    "ctrl+shift+s": "Ctrl + Shift + S",
    "ctrl+home": "Ctrl + Home",
    "ctrl+end": "Ctrl + End",
    "ctrl+o": "Ctrl + O",
    "ctrl+n": "Ctrl + N",
    "ctrl+p": "Ctrl + P",
    "enter": "回车",
    "escape": "Esc",
    "tab": "Tab",
    "backspace": "退格",
    "delete": "Delete",
    "space": "空格",
    "alt+tab": "Alt + Tab",
    "alt+f4": "Alt + F4",
    "win+up": "Win + ↑",
    "win+down": "Win + ↓",
    "win+left": "Win + ←",
    "win+right": "Win + →",
    "win+tab": "Win + Tab",
    "win+d": "Win + D",
    "win+l": "Win + L",
    "volumeup": "音量 +",
    "volumedown": "音量 -",
    "volumemute": "静音开关",
    "mediaplaypause": "播放 / 暂停",
    "medianexttrack": "下一首",
    "mediaprevtrack": "上一首",
}

_FUNC_WORDS = {
    "scroll:-1": "鼠标滚轮向上滚一屏（3 格）",
    "scroll:1": "鼠标滚轮向下滚一屏（3 格）",
    "click:": "在鼠标当前位置左键点一下",
    "right_click:": "在鼠标当前位置右键",
    "double_click:": "在鼠标当前位置双击",
    "triple_click:": "在鼠标当前位置连点三下",
    "long_press:": "在鼠标当前位置按住不放，默认 0.8 秒（可说「长按两秒」）",
    "screenshot": "截一张全屏图，存到数据目录的 shots 里",
    "dictation": "切到听写模式：听到什么就原样打出来，不执行",
    "stop": "停下当前这一轮，收起网格、退出听写",
    "marks": "把存过的标记念一遍（名字 + 坐标）",
    "grid": "屏幕铺一层九宫格编号，等你说编号",
    "hide_grid": "收起九宫格",
}

# 需要多说一句的：为什么它值得有个固定说法，或者注意点
NOTE: dict[str, str] = {
    "new tab": "比手按快，而且不用先切到浏览器窗口——助手会把焦点带过去。",
    "close tab": "关掉的是当前标签，误关就用「恢复标签」找回来。",
    "reopen tab": "只认得刚关掉的那一个，关了好几个就多说几次。",
    "next tab": "一次一个标签，标签多的时候说「下一个标签三下」。",
    "previous tab": "和「下一个标签」方向相反，来回翻两个标签很好用。",
    "address bar": "说完这句接着念网址或搜索词即可，省一次 Ctrl+L。",
    "refresh": "网页没加载全、或者要重试时用。",
    "back": "浏览器后退；在资源管理器里是上一级目录。",
    "forward": "和「返回」配对。",
    "find": "打开页内查找框，接着念要找的字。",
    "zoom in": "放大网页，可以说「放大两下」。",
    "zoom out": "缩小网页。",
    "zoom reset": "回到 100%，缩放乱了的时候一句就正过来。",
    "copy": "先把文字选中再说，否则复制的是空。",
    "paste": "粘到光标处；剪贴板是系统级的，跨程序也通。",
    "cut": "剪切选中内容。",
    "undo": "撤销上一步；可以连说「撤销三下」。",
    "redo": "把刚撤销的再做回来。",
    "select all": "全选当前输入框或页面内容。",
    "save": "保存当前文档，弹不弹另存为看软件自己。",
    "save as": "另存为，课件改版本时常用。",
    "enter": "等同按回车，表单里是提交。",
    "escape": "关弹窗、退出全屏、取消当前操作。",
    "tab key": "在表单里跳到下一个输入项。",
    "backspace": "删一个字，可以说「退格五个字」。",
    "delete": "删掉选中的内容（往后删）。",
    "space": "播放器里是暂停/播放，翻页器里是下一页。",
    "scroll up": "滚轮往上，一屏 3 格；说「向上滚五下」就是 5 屏。",
    "scroll down": "翻课件、看长网页最常用的一条。",
    "scroll top": "一下回到页面最上面。",
    "scroll bottom": "一下到最下面。",
    "click": "点的是鼠标现在停的地方，不是屏幕中央——先把鼠标挪过去。",
    "right click": "右键菜单，配合「下一个」挑菜单项。",
    "double click": "双击打开文件或进入编辑。",
    "triple click": "有些界面要连点三下才展开，比如折叠的列表、画板图层。",
    "long press": "触屏式长按：按住 0.8 秒再松开，右键菜单、拖动把手都靠它；「长按三秒」会按三秒。",
    "screenshot": "截完会有提示，图存在数据目录里，不会自动进剪贴板。",
    "alt tab": "在最近用过的窗口之间切，说「切换窗口两下」连切。",
    "close window": "直接关当前窗口，没保存的会弹保存框。",
    "maximize": "窗口铺满屏幕。",
    "minimize": "缩到任务栏。",
    "snap left": "左半屏，配合「靠右」就是分屏。",
    "snap right": "右半屏。",
    "task view": "看所有打开的窗口。",
    "show desktop": "一下收走所有窗口，找桌面文件时用。",
    "lock screen": "离开座位前一句就走。",
    "volume up": "音量 +2；说「音量加五下」加十格。",
    "volume down": "音量 -2。",
    "mute": "一键静音，再喊一次恢复。",
    "media play": "播放器在后台也能控。",
    "media next": "下一首。",
    "media previous": "上一首。",
    "open file": "打开文件对话框。",
    "new file": "新建一个文档/文件。",
    "print": "直接调打印，课前印讲义用。",
    "start dictation": "说完这句，后面听到的话原样打出来，不再当命令执行；再喊「停止监听」退出。",
    "stop listening": "不管在听写还是网格等待，一句就收。",
    "list marks": "把标记念出来，确认名字对不对。",
    "show grid": "铺编号后直接报数字，比如「三」；比移动鼠标精准。",
    "hide grid": "网格挡住内容时说一句就收起。",
}


def describe(c: CommandDef) -> str:
    """这个动作实际干了什么。"""
    if c.action == "key":
        return "按下 " + _KEY_WORDS.get(c.value, c.value)
    if c.action == "func":
        return _FUNC_WORDS.get(c.value, "执行内置动作 " + c.value)
    if c.action == "text":
        return "输入文字：" + c.value
    if c.action == "shell":
        return "调用系统命令：" + c.value
    if c.action == "wait":
        return "等待 " + c.value + " 秒"
    return c.value


def row(c: CommandDef) -> dict:
    label = c.zh[0] if c.zh else c.key
    return {
        "key": c.key,
        "group": c.group,
        "label": label,
        "zh": list(c.zh),
        "en": c.key,
        "action": c.action,
        "value": c.value,
        "desc": describe(c),
        "repeatable": bool(c.repeatable),
        "note": NOTE.get(c.key, ""),
    }


def rows() -> list[dict]:
    return [row(c) for c in COMMANDS]


def groups() -> list[dict]:
    """按固定顺序分组，每组带名字、用途和它下面的指令。"""
    out: list[dict] = []
    for g in _GROUP_ORDER:
        items = [row(c) for c in COMMANDS if c.group == g]
        if not items:
            continue
        name, use = GROUPS.get(g, (g, ""))
        out.append({"group": g, "name": name, "use": use, "items": items})
    return out
