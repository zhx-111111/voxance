"""唤醒词设置：说什么能叫醒助手，以及唤醒的灵敏度。

落点是 `data/wake.json`，和网页管理站「唤醒词」那一页、云同步的 `wake` 键是同一份。
单独成模块的理由和 tts / voiceprint 一样：客户端窗口、网页、命令行三处都要读它，
判断不能各写一遍；坏 JSON、脏值一律回落默认，别让一句坏配置拦住启动。

字段只有两个：

  · phrases   —— 唤醒词列表，一到六个。中文写「希沃希沃」，英文写「seewoseewo」，
                 两种可以同时开，说哪种都算叫醒。KWS 按音素匹配，自定义的词不需要重训模型，
                 首次使用时会用 scripts/make_keywords.py 现场转成关键词。
  · threshold —— 唤醒灵敏度，0.10~0.60，默认 0.25。数字越大越难叫醒（也更不容易误唤醒）。

环境变量优先（VOXANCE_WAKE_PHRASE / VOXANCE_WAKE_THRESHOLD），没配才用这个文件——
和 llm.json / tts.json 的规矩一致，临时调试不必改文件。
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

log = logging.getLogger("voxance.wakesettings")

FILE = "wake.json"
# 出厂默认永远是这两条，不随界面语言变：只说「希沃希沃」或「seewoseewo」都能唤醒
DEFAULT_PHRASES_ZH = ("希沃希沃", "seewoseewo")
DEFAULT_PHRASES_EN = DEFAULT_PHRASES_ZH
MAX_PHRASES = 6
MAX_PHRASE_LEN = 20
MIN_THRESHOLD = 0.10
MAX_THRESHOLD = 0.60
DEFAULT_THRESHOLD = 0.25
SPLIT = re.compile(r"[，,;；|、]+")


def file_path() -> Path:
    """唤醒词设置的位置：环境变量优先，其次可写 data 目录（MSIX 里是 %LOCALAPPDATA%）。"""
    env = os.environ.get("VOXANCE_WAKE_FILE")
    if env:
        return Path(env).expanduser()
    from . import paths

    return paths.data_dir() / FILE


def _read_raw(path: Path | None = None) -> dict[str, Any]:
    p = Path(path) if path is not None else file_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        log.warning("读 %s 失败（%s），按默认来", p, e)
        return {}


def clean_phrases(value: Any) -> list[str]:
    """把「短语字符串 / 列表」统一成干净的列表：去空白、去重、限长、限个数。"""
    if isinstance(value, str):
        raw: list[Any] = SPLIT.split(value)
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raw = []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        text = str(item or "").strip()
        if not text:
            continue
        text = text[:MAX_PHRASE_LEN]
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= MAX_PHRASES:
            break
    return out


def _clamp_threshold(value: Any, default: float = DEFAULT_THRESHOLD) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN
        return default
    return max(MIN_THRESHOLD, min(MAX_THRESHOLD, round(num, 2)))


def settings(path: Path | None = None, lang: str = "zh") -> dict[str, Any]:
    """唤醒词与灵敏度；phrases 永远非空，threshold 永远在合法区间。"""
    raw = _read_raw(path)
    phrases = clean_phrases(raw.get("phrases", raw.get("phrase")))
    if not phrases:
        phrases = list(DEFAULT_PHRASES_ZH if lang == "zh" else DEFAULT_PHRASES_EN)
    return {
        "phrases": phrases,
        "threshold": _clamp_threshold(raw.get("threshold"), DEFAULT_THRESHOLD),
    }


def save(phrases: Any | None = None, threshold: Any | None = None,
         path: Path | None = None, lang: str = "zh") -> dict[str, Any]:
    """写回 data/wake.json；只传一项就只改一项。返回落盘后的完整设置。"""
    p = Path(path) if path is not None else file_path()
    current = settings(p, lang=lang)
    next_phrases = current["phrases"] if phrases is None else clean_phrases(phrases)
    next_threshold = current["threshold"] if threshold is None else _clamp_threshold(threshold)
    if not next_phrases:
        next_phrases = current["phrases"]
    data = {"phrases": next_phrases, "threshold": next_threshold}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def phrase_text(phrases: list[str]) -> str:
    """给界面看的连接串：中文全角逗号分隔。"""
    return "，".join(phrases)
