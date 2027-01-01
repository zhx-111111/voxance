"""文件索引：把桌面 / 文档 / 下载里常用的文档扫成一张表，支持「打开上周那个课件」。

和 apps-index 是两套东西：
  * 应用索引回答「这台机器装了什么软件」（开始菜单 / 商店 / 注册表）
  * 文件索引回答「我说得出半个名字，你帮我找那份文档在哪」

只扫常见文档扩展名，跳过缓存/系统/隐藏目录，最多记 8000 条 —— 照片墙和 node_modules
扫进来只会让匹配变慢、变糊。

匹配带时间偏好：「最新的课件」「上周那个报告」会先按名字筛，再按修改时间排。
"""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger("voxance.files")

from . import paths as _paths

INDEX_PATH = _paths.data_dir() / "files-index.json"

EXTS = {
    ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".pdf", ".txt", ".md",
    ".wps", ".et", ".dps", ".csv", ".rtf", ".epub",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp",
    ".mp4", ".mov", ".avi", ".mkv", ".mp3", ".wav", ".m4a",
    ".zip", ".rar", ".7z",
}

SKIP_DIRS = {
    "node_modules", ".git", ".svn", "__pycache__", "appdata", "windows",
    "program files", "program files (x86)", "programdata", "$recycle.bin",
    "system volume information", ".cache", "temp", "tmp", "venv", ".venv",
    "site-packages", "dist", "build", ".idea", ".vscode",
}

MAX_FILES = 8000
MAX_DEPTH = 4

_PUNCT = re.compile(r"[\s\-_·、,，.。:：;；'\"“”‘’()（）\[\]【】<>《》/\\|+*#&@!！?？~]+")
_EXT_RE = re.compile(r"\.[A-Za-z0-9]{1,5}$")
_RECENT_WORDS = ("最新", "最近", "刚才", "刚刚", "上周", "这周", "昨天", "前天", "今天")


def norm(text: str) -> str:
    # 先砍扩展名，再去标点：反过来的话 ".docx" 里的点会被吞掉，剩个 "docx" 尾巴
    t = _EXT_RE.sub("", str(text or "").strip())
    return _PUNCT.sub("", t).lower()


def default_dirs() -> list[Path]:
    """桌面 / 文档 / 下载。优先用户目录，再补 OneDrive 重定向后的中文名。"""
    env = os.environ.get("VOXANCE_FILES_DIRS", "").strip()
    if env:
        return [Path(os.path.expandvars(p.strip())) for p in env.split(",") if p.strip()]
    home = Path(os.path.expanduser("~"))
    cands = [
        home / "Desktop", home / "桌面",
        home / "Documents", home / "文档",
        home / "Downloads", home / "下载",
        home / "OneDrive" / "Desktop", home / "OneDrive" / "桌面",
        home / "OneDrive" / "Documents", home / "OneDrive" / "文档",
    ]
    out: list[Path] = []
    seen: set[str] = set()
    for p in cands:
        key = str(p).lower()
        if key in seen or not p.is_dir():
            continue
        seen.add(key)
        out.append(p)
    return out


def _skip(path: Path) -> bool:
    name = path.name.lower()
    if name.startswith(".") or name.startswith("~$"):
        return True
    return name in SKIP_DIRS


def scan(dirs: Iterable[Path | str] | None = None, max_files: int = MAX_FILES) -> list[dict[str, Any]]:
    roots = [Path(d) for d in (dirs if dirs is not None else default_dirs())]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        try:
            it = root.rglob("*")
            for p in it:
                if len(out) >= max_files:
                    break
                try:
                    if p.is_dir() or p.suffix.lower() not in EXTS or _skip(p):
                        continue
                    parts = [x.lower() for x in p.relative_to(root).parts[:-1]]
                    if any(x in SKIP_DIRS for x in parts):
                        continue
                    if len(parts) > MAX_DEPTH:
                        continue
                    key = str(p).lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    st = p.stat()
                except Exception:
                    continue
                out.append({
                    "name": p.name,
                    "path": str(p),
                    "size": int(st.st_size),
                    "mtime": int(st.st_mtime),
                    "root": str(root),
                })
        except Exception as e:
            log.warning("扫 %s 失败：%s", root, e)
    return out


def load(path: Path | None = None) -> list[dict[str, Any]]:
    p = Path(path or INDEX_PATH)
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            rows = data.get("files", data) if isinstance(data, dict) else data
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict) and r.get("path")]
    except Exception as e:
        log.warning("读文件索引失败：%s", e)
    return []


def save(entries: Iterable[dict[str, Any]], path: Path | None = None) -> Path:
    p = Path(path or INDEX_PATH)
    rows = sorted(entries, key=lambda r: r.get("mtime", 0), reverse=True)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "platform": platform.system(),
        "count": len(rows),
        "files": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


_LAST_EMPTY = 0.0


def ensure(path: Path | None = None, max_age_days: float = 7.0) -> list[dict[str, Any]]:
    """有缓存且不过期就用；否则重扫（首次或一周一次，几秒）。

    扫出来是空的时候（桌面/文档/下载都没有文档，或压根不是 Windows）不写盘，
    但记一个时间戳，5 分钟内不再重扫 —— 否则每次「打开 X」都白扫一遍硬盘。
    """
    global _LAST_EMPTY
    p = Path(path or INDEX_PATH)
    cached = load(p)
    if cached:
        newest = max((r.get("mtime", 0) for r in cached), default=0)
        scanned = 0.0
        try:
            scanned = p.stat().st_mtime
        except Exception:
            pass
        if time.time() - scanned < max_age_days * 86400 or time.time() - newest < 3600:
            return cached
    if time.time() - _LAST_EMPTY < 300:
        return []
    entries = scan()
    if not entries:
        _LAST_EMPTY = time.time()
        return []
    try:
        save(entries, p)
        log.info("文件索引已生成：%s 条 -> %s", len(entries), p)
    except Exception as e:
        log.warning("写文件索引失败：%s", e)
    return entries


# ---------------------------------------------------------------- 匹配

def _score(query: str, name: str) -> int:
    if not query or not name:
        return 0
    if name == query:
        return 100
    if name.startswith(query):
        return 80 - min(len(name) - len(query), 20)
    if query in name:
        return 60 - min(len(name) - len(query), 20)
    if name in query:
        return 50
    it = iter(name)
    if all(ch in it for ch in query):
        return 20
    return 0


def wants_recent(query: str) -> bool:
    return any(w in (query or "") for w in _RECENT_WORDS)


def clean_query(query: str) -> str:
    """把「最新的」「那个」这类口语去掉，只留名字部分。"""
    q = query or ""
    for w in ("最新的", "最近的", "刚才的", "刚刚的", "那个", "那份", "这份", "一下", "帮我", "找"):
        q = q.replace(w, "")
    q = q.strip().strip("的")
    return q.strip()


def search(query: str, entries: list[dict[str, Any]] | None = None,
           limit: int = 5) -> list[dict[str, Any]]:
    """返回按「像不像 / 新不新」排好的候选，最多 limit 条。"""
    q = norm(clean_query(query))
    if not q:
        q = norm(query)
    if not q:
        return []
    rows = entries if entries is not None else ensure()
    recent = wants_recent(query)
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for r in rows:
        s = _score(q, norm(r.get("name", "")))
        if s:
            scored.append((s, int(r.get("mtime", 0)), r))
    if not scored:
        return []
    scored.sort(key=lambda t: (-t[0], -t[1]) if recent else (-t[0], -t[1], len(t[2].get("name", ""))))
    return [r for _, _, r in scored[:limit]]


def find_best(query: str, entries: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """名字够明确（唯一相关）才直给，否则返回 None 让上层列候选。"""
    q = norm(clean_query(query))
    hits = search(query, entries, limit=6)
    if not hits:
        return None
    # 只要有两份文件的名字真的包含这个说法，就不替用户挑：
    # 「三角函数课件」既能匹配「三角函数 课件」又能匹配「三角函数 课件（新版）」，
    # 分数还相近，猜错的代价是打开错文件，多问一句更稳妥。
    # 55 分是「包含」的下限，再低就只是字形擦边（子序列），不算真相关。
    tops = [r for r in hits if _score(q, norm(r.get("name", ""))) >= 55]
    if len(tops) == 1:
        return tops[0]
    return None


def describe(entries: list[dict[str, Any]], limit: int = 5) -> str:
    out = []
    for r in entries[:limit]:
        when = time.strftime("%m-%d", time.localtime(r.get("mtime", 0))) if r.get("mtime") else "?"
        out.append(f"{r.get('name', '?')}（{when}，{r.get('path', '')}）")
    return "；".join(out)


def open_path(path: str, plat: str | None = None) -> tuple[str, bool]:
    plat = plat or platform.system()
    p = Path(os.path.expandvars(str(path)))
    if not p.exists():
        return f"文件不在了：{path}", False
    try:
        if plat == "Windows":
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif plat == "Darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"打开了 {p.name}", True
    except Exception as e:
        log.warning("打开 %s 失败：%s", p, e)
        return f"打开失败：{e}", False
