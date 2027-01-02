"""确定性的固定短语命令表（来自 Vocalance，加了中文说法）。

这一层的价值：高频操作根本不需要经过大模型。“关闭标签”“撤销”这种事，
模型不会比一个按键快，而且每次都要花钱、要等。所以先用正则把整句
exactly 匹配成动作，命中就直接执行，延迟 ~10ms。

匹配规则：
  * 大小写无关，忽略标点和多余空格
  * "三次" / "五下" 这类后缀会拆成 repeat，默认 1 次
  * 动作类型：key / text / shell / func / wait
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CommandDef:
    key: str                 # 英文主说法（唯一）
    action: str              # key / text / shell / func / wait
    value: str               # 动作参数
    group: str = "general"   # 分类，便于文档与调试
    zh: tuple[str, ...] = field(default_factory=tuple)  # 中文别名
    repeatable: bool = False


def _c(key: str, action: str, value: str, group: str, zh: tuple[str, ...],
       repeatable: bool = False) -> CommandDef:
    return CommandDef(key, action, value, group, zh, repeatable)


# 快捷键用小写描述："ctrl+shift+t"。应用层负责换回 pynput 的写法。
COMMANDS: tuple[CommandDef, ...] = (
    # ---------------- 浏览器 / 标签 ----------------
    _c("new tab", "key", "ctrl+t", "browser", ("新建标签", "新标签", "新开标签")),
    _c("close tab", "key", "ctrl+w", "browser", ("关闭标签", "关标签", "关掉标签")),
    _c("reopen tab", "key", "ctrl+shift+t", "browser", ("恢复标签", "撤回标签", "重开标签")),
    _c("next tab", "key", "ctrl+tab", "browser", ("下一个标签", "下个标签"), repeatable=True),
    _c("previous tab", "key", "ctrl+shift+tab", "browser", ("上一个标签", "上个标签", "前一个标签"), repeatable=True),
    _c("address bar", "key", "ctrl+l", "browser", ("地址栏", "地址兰", "地址")),
    _c("refresh", "key", "f5", "browser", ("刷新", "重新加载"), repeatable=True),
    _c("back", "key", "alt+left", "browser", ("返回", "后退"), repeatable=True),
    _c("forward", "key", "alt+right", "browser", ("前进",), repeatable=True),
    _c("find", "key", "ctrl+f", "browser", ("查找", "搜索页内", "页内查找")),
    _c("zoom in", "key", "ctrl+plus", "browser", ("放大",), repeatable=True),
    _c("zoom out", "key", "ctrl+minus", "browser", ("缩小",), repeatable=True),
    _c("zoom reset", "key", "ctrl+0", "browser", ("原始大小", "重置缩放")),

    # ---------------- 编辑 / 剪贴板 ----------------
    _c("copy", "key", "ctrl+c", "edit", ("复制",)),
    _c("paste", "key", "ctrl+v", "edit", ("粘贴",)),
    _c("cut", "key", "ctrl+x", "edit", ("剪切",)),
    _c("undo", "key", "ctrl+z", "edit", ("撤销",), repeatable=True),
    _c("redo", "key", "ctrl+y", "edit", ("重做", "取消撤销"), repeatable=True),
    _c("select all", "key", "ctrl+a", "edit", ("全选", "全部选中")),
    _c("save", "key", "ctrl+s", "edit", ("保存",)),
    _c("save as", "key", "ctrl+shift+s", "edit", ("另存为",)),
    _c("enter", "key", "enter", "edit", ("回车", "确认", "确定"), repeatable=True),
    _c("escape", "key", "escape", "edit", ("退出", "取消")),
    _c("tab key", "key", "tab", "edit", ("制表符", "下一项"), repeatable=True),
    _c("backspace", "key", "backspace", "edit", ("退格", "删除一个字"), repeatable=True),
    _c("delete", "key", "delete", "edit", ("删除",), repeatable=True),
    _c("space", "key", "space", "edit", ("空格",), repeatable=True),

    # ---------------- 滚动 / 鼠标 ----------------
    _c("scroll up", "func", "scroll:-1", "mouse", ("向上滚", "上滚", "向上滚动"), repeatable=True),
    _c("scroll down", "func", "scroll:1", "mouse", ("向下滚", "下滚", "向下滚动"), repeatable=True),
    _c("scroll top", "key", "ctrl+home", "mouse", ("回到顶部", "到顶部")),
    _c("scroll bottom", "key", "ctrl+end", "mouse", ("回到底部", "到底部")),
    _c("click", "func", "click:", "mouse", ("点击", "点一下"), repeatable=True),
    _c("right click", "func", "right_click:", "mouse", ("右键", "右键点击"), repeatable=True),
    _c("double click", "func", "double_click:", "mouse", ("双击",), repeatable=True),
    _c("triple click", "func", "triple_click:", "mouse",
       ("三击", "点三下", "点三次", "连点三下", "点它三下")),
    _c("long press", "func", "long_press:", "mouse",
       ("长按", "按住", "一直按住", "按住不放")),
    _c("screenshot", "func", "screenshot", "system", ("截图", "截个图")),

    # ---------------- 窗口 / 系统 ----------------
    _c("alt tab", "key", "alt+tab", "window", ("切换窗口",), repeatable=True),
    _c("close window", "key", "alt+f4", "window", ("关闭窗口", "关窗口")),
    _c("maximize", "key", "win+up", "window", ("最大化",)),
    _c("minimize", "key", "win+down", "window", ("最小化",)),
    _c("snap left", "key", "win+left", "window", ("靠左", "贴左")),
    _c("snap right", "key", "win+right", "window", ("靠右", "贴右")),
    _c("task view", "key", "win+tab", "window", ("任务视图", "所有窗口")),
    _c("show desktop", "key", "win+d", "window", ("显示桌面", "回桌面")),
    _c("lock screen", "key", "win+l", "system", ("锁屏", "锁定")),
    _c("volume up", "key", "volumeup", "system", ("音量加", "大声点"), repeatable=True),
    _c("volume down", "key", "volumedown", "system", ("音量减", "小声点"), repeatable=True),
    _c("mute", "key", "volumemute", "system", ("静音", "关声音")),
    _c("media play", "key", "mediaplaypause", "system", ("播放", "暂停", "继续"),),
    _c("media next", "key", "medianexttrack", "system", ("下一首", "切歌")),
    _c("media previous", "key", "mediaprevtrack", "system", ("上一首",)),

    # ---------------- 文件 ----------------
    _c("open file", "key", "ctrl+o", "file", ("打开文件",)),
    _c("new file", "key", "ctrl+n", "file", ("新建文件",)),
    _c("print", "key", "ctrl+p", "file", ("打印",)),

    # ---------------- 语音自己的 ----------------
    _c("start dictation", "func", "dictation", "voice", ("开始听写", "听写模式", "听写")),
    _c("stop listening", "func", "stop", "voice", ("停止监听", "别听了", "停止录")),
    _c("list marks", "func", "marks", "voice", ("列出标记", "有哪些标记", "看标记")),
    _c("show grid", "func", "grid", "voice", ("网格", "显示网格", "开网格")),
    _c("hide grid", "func", "hide_grid", "voice", ("关网格", "收起网格")),
)


# 归一化：去掉标点与多余空格
_PUNCT = re.compile(r"[\s\u3000,，。.!！?？;；:：、\"'“”‘’()（）\[\]【】]+")

# 中文数字→阿拉伯，处理「向下滚五下」这类
_CN_NUM = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def _norm(text: str) -> str:
    t = text.strip().lower()
    t = _PUNCT.sub(" ", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def _extract_repeat(text: str) -> tuple[str, int]:
    """把「向下滚 五下」拆成 ("向下滚", 5)。没有次数时返回 (text, 1)。"""
    m = re.search(r"(\d+|[一二两三四五六七八九十])\s*(?:次|下|遍|回|秒)?\s*$", text)
    if not m:
        return text, 1
    token = m.group(1)
    n = int(token) if token.isdigit() else _CN_NUM.get(token, 1)
    head = text[: m.start()].strip()
    if not head:
        return text, 1
    # 只有带量词后缀时才认为是重复计数，避免「点击 3」这种误拆分
    if not re.search(r"(?:次|下|遍|回)\s*$", text):
        return text, 1
    return head, max(1, min(n, 20))


def _alias_table() -> dict[str, CommandDef]:
    table: dict[str, CommandDef] = {}
    for c in COMMANDS:
        table[_norm(c.key)] = c
        for zh in c.zh:
            table[_norm(zh)] = c
    return table


_ALIASES = _alias_table()


def match(text: str) -> tuple[CommandDef, int] | None:
    """整句匹配一条命令。返回 (定义, 重复次数)，未命中返回 None。"""
    t = _norm(text)
    if not t:
        return None
    if t in _ALIASES:
        return _ALIASES[t], 1

    head, n = _extract_repeat(t)
    if n > 1 and head in _ALIASES:
        cmd = _ALIASES[head]
        if cmd.repeatable:
            return cmd, n
        return cmd, 1

    # 「长按 两 秒」：秒在这里是时长，不是重复次数
    ms = re.search(r"(\d+|[一二两三四五六七八九十]+)\s*秒\s*$", t)
    if ms:
        head = t[: ms.start()].strip()
        cmd = _ALIASES.get(head)
        if cmd is not None and cmd.value.startswith("long_press"):
            token = ms.group(1)
            secs = int(token) if token.isdigit() else _CN_NUM.get(token, 1)
            return cmd, max(1, min(secs, 10))

    # 没有量词、但句尾带个数字：「点击 3」-> 点击一次
    m = re.search(r"[\s]?(\d+|[一二两三四五六七八九十])$", t)
    if m:
        bare = t[: m.start()].strip()
        if bare in _ALIASES:
            return _ALIASES[bare], 1
    return None


def all_phrases() -> list[str]:
    """给帮助/提示用的全部说法（中文优先）。"""
    out: list[str] = []
    for c in COMMANDS:
        out.extend(c.zh or (c.key,))
    return out


def by_group() -> dict[str, list[CommandDef]]:
    groups: dict[str, list[CommandDef]] = {}
    for c in COMMANDS:
        groups.setdefault(c.group, []).append(c)
    return groups
