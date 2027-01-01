"""识别热词纠错：把 SenseVoice 常听错的说法改回来。

为什么要这一层：SenseVoice 对生词（「板中板」「EasiNote」「希沃白板」）容易按同音
写成别的字，而课堂里这些词出现频率极高。调唤醒阈值解决不了识别错字，改热词表
才有效。

做法刻意简单：识别出来的文本过一张「错 -> 对」的表，纯字符串替换，不重训模型、
不改解码参数。表是 data/hotwords.json，网页管理站「识别热词」那一页改的就是它，
本机按文件 mtime 热更新——网页保存后下一句话就生效，不用重启。

规则约束（避免误伤）：
  · 键至少两个字，短到一个字的替换不做（「的/得」这类最容易越改越错）
  · 长键先替换，避免短键把长键的一部分先吃掉
  · 值必须是字符串；以 "_" 开头的键当注释，跳过
  · 最多 500 条，超出的忽略
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Iterable

log = logging.getLogger("voxance.hotwords")

MAX_RULES = 500
MIN_KEY_LEN = 2

_CACHE: dict[str, object] = {"path": "", "mtime": 0.0, "data": {}}
_WRAPPED = False
_WATCHING = False

DEFAULTS: dict[str, str] = {
    "_说明": "听错的写法 -> 正确的写法。左边是识别出来的错字，右边是想要的字；保存后下一句话生效。",
    "板中班": "板中板",
    "板中版": "板中板",
    "板中办": "板中板",
    "希沃白版": "希沃白板",
    "希沃白班": "希沃白板",
    "西沃白板": "希沃白板",
    "几何画版": "几何画板",
    "剪影专业版": "剪映专业版",
}


def file_path() -> Path:
    """热词表位置：环境变量优先，其次 data 目录。"""
    env = os.environ.get("VOXANCE_HOTWORDS_FILE")
    if env:
        return Path(env).expanduser()
    data = os.environ.get("VOXANCE_DATA_DIR")
    if data:
        return Path(data).expanduser() / "hotwords.json"
    try:
        from .config import ROOT

        return Path(ROOT) / "data" / "hotwords.json"
    except Exception:
        return Path("data") / "hotwords.json"


def parse(raw: object) -> dict[str, str]:
    """把 JSON 内容整理成干净的替换表（非法项直接丢掉，不报错）。"""
    table: dict[str, str] = {}
    if not isinstance(raw, dict):
        return table
    for key, value in raw.items():
        k = str(key).strip()
        if not k or k.startswith("_"):
            continue
        if len(k) < MIN_KEY_LEN or not isinstance(value, str):
            continue
        v = value.strip()
        if not v or v == k:
            continue
        table[k] = v
        if len(table) >= MAX_RULES:
            break
    return table


def table(path: Path | None = None) -> dict[str, str]:
    """读热词表；文件 mtime 没变就用缓存（每句话都会过这里，别反复读盘）。"""
    p = Path(path) if path is not None else file_path()
    try:
        st = p.stat()
    except Exception:
        _CACHE.update({"path": str(p), "mtime": 0.0, "data": {}})
        return {}
    if _CACHE.get("path") == str(p) and _CACHE.get("mtime") == st.st_mtime:
        return dict(_CACHE["data"])  # type: ignore[arg-type]
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        log.warning("读热词表 %s 失败：%s", p, e)
        return dict(_CACHE["data"])  # type: ignore[arg-type]
    data = parse(raw)
    _CACHE.update({"path": str(p), "mtime": st.st_mtime, "data": data})
    if data:
        log.info("热词表已载入 %d 条：%s", len(data), p)
    return dict(data)


def correct(text: str, mapping: dict[str, str] | None = None) -> tuple[str, list[str]]:
    """按表纠正一段识别文本，返回 (新文本, 命中的规则)。"""
    if not text:
        return text, []
    if mapping is None:
        mapping = {}
    if not mapping:
        return text, []
    out = text
    hits: list[str] = []
    for wrong in sorted(mapping, key=len, reverse=True):
        right = mapping[wrong]
        if len(wrong) < MIN_KEY_LEN:
            continue
        try:
            pattern = re.compile(re.escape(wrong), re.IGNORECASE)
        except Exception:  # pragma: no cover
            continue
        if pattern.search(out):
            out = pattern.sub(right, out)
            hits.append(f"{wrong}→{right}")
    return out, hits


def apply(text: str) -> str:
    """识别结果出口：过一遍热词表。表空就当没这层，零开销。"""
    if not text:
        return text
    rules = table()
    if not rules:
        return text
    fixed, hits = correct(text, rules)
    if hits:
        log.info("热词纠正：%s", "、".join(hits))
    return fixed


def ensure_file(path: Path | None = None) -> Path:
    """表不存在时写一份带默认规则的模板，网页和本机都有起点。"""
    p = Path(path) if path is not None else file_path()
    if p.exists():
        return p
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=1), encoding="utf-8")
        log.info("已生成热词表模板：%s", p)
    except Exception as e:
        log.warning("写热词表模板失败：%s", e)
    return p


def save(mapping: dict[str, str], path: Path | None = None) -> Path:
    """整表写回（网页端改完由后端写，本机工具/脚本也能用）。"""
    p = Path(path) if path is not None else file_path()
    clean = parse(mapping)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")
    _CACHE.update({"path": "", "mtime": 0.0, "data": {}})   # 下次读盘重载
    return p


def install_wrap() -> None:
    """给 Transcriber.transcribe 套一层纠正，入口处调用一次（幂等）。"""
    global _WRAPPED
    if _WRAPPED:
        return
    try:
        from . import audio
    except Exception as e:  # pragma: no cover
        # 没有音频依赖的机器（比如只跑测试的环境）也要有模板文件，方便网页去改
        log.debug("热词层没装上（audio 没导入）：%s", e)
        ensure_file()
        return
    orig = audio.Transcriber.transcribe
    if getattr(orig, "_vx_wrapped", False):
        _WRAPPED = True
        return

    def transcribe(self, wave) -> str:  # noqa: ANN001
        return apply(orig(self, wave))

    transcribe._vx_wrapped = True  # type: ignore[attr-defined]
    audio.Transcriber.transcribe = transcribe
    _WRAPPED = True
    ensure_file()


def known_sounds(text: str) -> Iterable[str]:
    """调试用：这段文本命中了哪些热词（给诊断面板留口子）。"""
    rules = table()
    _, hits = correct(text, rules)
    return hits


def cloud_watch(interval: float = 45.0, path: Path | None = None) -> bool:
    """后台每 interval 秒对一次云端热词表，变了就写盘——网页改完不用重启。

    只在配了同步（VOXANCE_SYNC_URL / VOXANCE_SYNC_TOKEN）时才起；
    起过一次就不再起（幂等）。网络失败一律静默：热词是锦上添花，
    不能因为拉不到表把主流程拖住。
    """
    global _WATCHING
    if _WATCHING:
        return True
    try:
        from . import cloud as _cloud
        from .config import Config
    except Exception as e:  # pragma: no cover
        log.debug("没装云同步，热词在线更新跳过：%s", e)
        return False
    cfg = Config.from_env()
    url = getattr(cfg, "sync_url", "")
    token = getattr(cfg, "sync_token", "")
    if not (url and token):
        return False
    p = Path(path) if path is not None else file_path()
    client = _cloud.Cloud(url, token, p.parent, getattr(cfg, "sync_gate", "") or "")

    def loop() -> None:
        import time as _time

        while True:
            _time.sleep(interval)
            try:
                items = client.fetch().get("items") or {}
                remote = items.get("hotwords")
                if not isinstance(remote, dict) or not remote:
                    continue
                local: object = {}
                try:
                    local = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    local = {}
                if parse(local) == parse(remote):
                    continue
                save(remote, p)
                log.info("云端热词表变了，已写到 %s（下一句话生效）", p)
            except Exception as e:
                log.debug("拉云端热词失败（忽略）：%s", e)

    threading.Thread(target=loop, name="voxance-hotwords-watch", daemon=True).start()
    _WATCHING = True
    log.info("热词在线更新已开启：每 %ss 对一次云端", interval)
    return True
