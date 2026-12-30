"""听写：把说的话变成带格式的文字（来自 Vocalance 的修饰词设计）。

用法：开始听写后一直说，说完整句就上屏；说「结束」或再按一次热键结束。

修饰词是“一次一句”生效，仅影响紧接着的那段文字：
    下划线 hello world        -> hello_world
    驼峰 user name           -> userName
    全大写 hello             -> HELLO
再说一次同名修饰词 = 关闭（跟 Vocalance 一致，避免状态莫名持续）

口语标点（逗号、句号、换行）默认开启。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


# 修饰词：中文说法 -> 处理函数名；按词长倒序参与交替，否则「标点」会把「去标点」吃掉
MODIFIERS: dict[str, str] = {
    "全大写": "upper",
    "全部大写": "upper",
    "首字母大写": "capitals",
    "驼峰": "camel",
    "驼峰命名": "camel",
    "小驼峰": "camel",
    "下划线": "snake",
    "蛇形": "snake",
    "短横线": "kebab",
    "中划线": "kebab",
    "逐个拼": "spelling",
    "拼写": "spelling",
    "逐字拼": "spelling",
    "小写": "diminish",
    "去标点": "strip",
    "加标点": "punctuate",
    "标点": "punctuate",
}

# 口语标点：默认开启
SPOKEN_PUNCT: dict[str, str] = {
    "逗号": "，",
    "句号": "。",
    "问号": "？",
    "感叹号": "！",
    "冒号": "：",
    "分号": "；",
    "换行": "\n",
    "回车": "\n",
    "空格": " ",
    "括号": "（）",
    "中括号": "【】",
    "引号": "“”",
}

_MOD_WORDS = sorted(MODIFIERS.keys(), key=len, reverse=True)
_MOD_PATTERN = re.compile("(" + "|".join(map(re.escape, _MOD_WORDS)) + ")")
_SPOKEN_PATTERN = re.compile("(" + "|".join(map(re.escape, sorted(SPOKEN_PUNCT, key=len, reverse=True))) + ")")

STOP_WORDS = ("结束", "结束听写", "停止听写", "停止", "stop dictation")


def _split_camel(text: str) -> list[str]:
    parts = re.split(r"[\s_\-]+", text.strip())
    return [p for p in parts if p]


def apply_case(text: str, kind: str) -> str:
    if kind == "upper":
        return text.upper()
    if kind == "diminish":
        return text.lower()
    if kind == "capitals":
        return " ".join(w[:1].upper() + w[1:] for w in text.split(" "))
    if kind == "camel":
        ws = _split_camel(text)
        if not ws:
            return text
        head = ws[0].lower()
        rest = "".join(w[:1].upper() + w[1:].lower() for w in ws[1:])
        return head + rest
    if kind == "snake":
        return "_".join(w.lower() for w in _split_camel(text))
    if kind == "kebab":
        return "-".join(w.lower() for w in _split_camel(text))
    if kind == "spelling":
        # 「拼写 h e l l o」或「拼写 hello」→ hello（去掉字间空格）
        return re.sub(r"\s+", "", text)
    if kind == "strip":
        return re.sub(r"[^\w\s\u4e00-\u9fff]", "", text)
    if kind == "punctuate":
        return text  # 标点由 SPOKEN_PUNCT 负责，这里只做开关语义
    return text


def spoken_punctuation(text: str, enabled: bool = True) -> str:
    if not enabled:
        return text
    return _SPOKEN_PATTERN.sub(lambda m: SPOKEN_PUNCT[m.group(1)], text)


def postprocess(text: str, punctuation: bool = True) -> str:
    """核心：把一句听写文本里的修饰词拆出来分别应用到对应片段。"""
    if not text.strip():
        return ""
    text = spoken_punctuation(text.strip(), punctuation)

    # 按修饰词切片，形如 [普通文本, 修饰词, 文本, 修饰词, 文本]
    pieces = _MOD_PATTERN.split(text)
    out: list[str] = []
    active: str | None = None

    for piece in pieces:
        if piece == "":
            continue
        if not piece.strip():
            # 纯空白不参与修饰词消费，保持当前状态
            out.append(piece)
            continue
        if piece in MODIFIERS:
            kind = MODIFIERS[piece]
            # 同名再说一次 = 关闭
            active = None if active == kind else kind
            continue
        seg = piece if active is None else apply_case(piece.strip(), active)
        # 已经应用过的修饰词只覆盖一段
        if active is not None:
            active = None
        out.append(seg)

    result = "".join(out).strip()
    result = re.sub(r"[ \t]{2,}", " ", result)
    return result


def is_stop(text: str) -> bool:
    t = re.sub(r"[^\w\u4e00-\u9fff]", "", text or "").strip()
    return t in {re.sub(r"[^\w\u4e00-\u9fff]", "", w) for w in STOP_WORDS}


@dataclass
class AliasTable:
    """替换词表：把常错的同音字改回来，也支持英文别名。"""
    mapping: dict[str, str] = field(default_factory=dict)

    def apply(self, text: str) -> str:
        if not self.mapping:
            return text
        # 长词优先，避免短词先吃掉
        for src in sorted(self.mapping, key=len, reverse=True):
            text = text.replace(src, self.mapping[src])
        return text

    def add(self, src: str, dst: str) -> None:
        self.mapping[src] = dst
