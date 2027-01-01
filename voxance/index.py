"""应用索引：把「这台机器上装了什么」扫成一张表，之后按名字模糊找。

为什么需要它：内置别名表只覆盖十几个常见应用。用户说「打开剪映」「打开希沃视频展台」
「打开几何画板」时，别名表没命中，代码就只会拿这四个字去 `cmd start` 试一下，
几乎必然失败。

现在的做法：
  1. 第一次真的需要时（或者手动跑 scripts/scan_apps.py）扫一遍系统
       * 开始菜单里的 .lnk（ProgramData + 用户目录）
       * UWP / 商店应用（PowerShell Get-StartApps）
       * 卸载注册表里的 DisplayName + DisplayIcon
  2. 结果写进 data/apps-index.json（大概一两百条），以后直接读缓存
  3. 说话用非全称也能命中：「白板」→「希沃白板5」，「剪映」→「剪映专业版」

启动方式按 kind 区分：
  lnk  -> os.startfile(快捷方式)，由 shell 自己解析
  uwp  -> explorer.exe shell:AppsFolder\\<AppID>
  exe  -> os.startfile(可执行文件)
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

log = logging.getLogger("voxance.index")

from . import paths as _paths

INDEX_PATH = _paths.data_dir() / "apps-index.json"

# 开始菜单里这些条目不是「应用」，扫进来只会干扰匹配
NOISE = (
    "uninstall", "卸载", "readme", "说明", "帮助", "help", "修复", "repair",
    "update", "更新", "website", "网址", "documentation", "文档", "许可证",
    "license", "changelog", "示例", "sample", "setup", "install",
)

_PUNCT = re.compile(r"[\s\-_·、,，.。:：;；'\"“”‘’()（）\[\]【】<>《》/\\|+*#&@!！?？~]+")


def norm(text: str) -> str:
    """比对用的归一化：去空格标点、转小写、去掉「(64 位)」这类尾巴。"""
    t = _PUNCT.sub("", str(text or "")).lower()
    t = re.sub(r"(64位|32位|64bit|32bit)$", "", t)
    return t


def _score(query: str, label: str) -> int:
    """0 表示不匹配。分数越高越像；同分时短的优先（在 resolve 里做）。"""
    if not query or not label:
        return 0
    if label == query:
        return 100
    if label.startswith(query):
        return 80 - min(len(label) - len(query), 20)
    if query in label:
        return 60 - min(len(label) - len(query), 20)
    if label in query:
        return 50
    # 字的子序列：说「希白」也能摸到「希沃白板5」
    it = iter(label)
    if all(ch in it for ch in query):
        return 20
    return 0


# ---------------------------------------------------------------- 存取

def load(path: Path | None = None) -> list[dict[str, Any]]:
    p = Path(path or INDEX_PATH)
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            entries = data.get("apps", data) if isinstance(data, dict) else data
            if isinstance(entries, list):
                return [e for e in entries if isinstance(e, dict) and e.get("label")]
    except Exception as e:
        log.warning("读应用索引失败：%s", e)
    return []


def save(entries: Iterable[dict[str, Any]], path: Path | None = None) -> Path:
    p = Path(path or INDEX_PATH)
    rows = sorted(entries, key=lambda e: norm(e.get("label", "")))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "platform": platform.system(),
        "count": len(rows),
        "apps": rows,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def ensure(path: Path | None = None) -> list[dict[str, Any]]:
    """有缓存就用缓存；没有就扫一遍并落盘（只在这台机器上没有索引时慢一次）。"""
    p = Path(path or INDEX_PATH)
    cached = load(p)
    if cached:
        return cached
    entries = scan()
    if entries:
        try:
            save(entries, p)
            log.info("应用索引已生成：%s 条 -> %s", len(entries), p)
        except Exception as e:
            log.warning("写应用索引失败：%s", e)
    return entries


# ---------------------------------------------------------------- 扫描

def _is_noise(label: str) -> bool:
    low = label.lower()
    return any(k in low for k in NOISE)


def _scan_start_menu() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if platform.system() != "Windows":
        return out
    roots = [
        os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
        os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
    ]
    for root in roots:
        base = Path(root)
        if not base.is_dir():
            continue
        for lnk in base.rglob("*.lnk"):
            try:
                if len(lnk.relative_to(base).parts) > 4:
                    continue
            except Exception:
                pass
            label = lnk.stem.strip()
            if not label or _is_noise(label):
                continue
            out.append({"label": label, "kind": "lnk", "target": str(lnk), "source": "startmenu"})
    return out


def _scan_uwp() -> list[dict[str, Any]]:
    if platform.system() != "Windows":
        return []
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
           "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                             encoding="utf-8", errors="replace")
    except Exception as e:
        log.warning("Get-StartApps 调用失败：%s", e)
        return []
    raw = (res.stdout or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    out = []
    for item in data:
        name = str(item.get("Name") or "").strip()
        appid = str(item.get("AppID") or "").strip()
        if not name or not appid or _is_noise(name):
            continue
        out.append({"label": name, "kind": "uwp", "target": appid, "source": "startapps"})
    return out


def _registry_roots() -> list[tuple[int, str]]:
    return [
        (0x80000001, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (0x80000001, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (0x80000002, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]


def _scan_registry() -> list[dict[str, Any]]:
    if platform.system() != "Windows":
        return []
    try:
        import winreg
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hive, sub in _registry_roots():
        try:
            root = winreg.OpenKey(hive, sub)
        except Exception:
            continue
        for i in range(0, 2000):
            try:
                key_name = winreg.EnumKey(root, i)
            except OSError:
                break
            try:
                key = winreg.OpenKey(root, key_name)
                name = winreg.QueryValueEx(key, "DisplayName")[0]
                icon = ""
                try:
                    icon = winreg.QueryValueEx(key, "DisplayIcon")[0]
                except OSError:
                    pass
            except OSError:
                continue
            if not name or _is_noise(str(name)):
                continue
            target = _exe_from_icon(str(icon))
            if not target:
                continue
            k = norm(str(name))
            if not k or k in seen:
                continue
            seen.add(k)
            out.append({"label": str(name), "kind": "exe", "target": target, "source": "registry"})
    return out


def _exe_from_icon(icon: str) -> str:
    """DisplayIcon 常见形式：C:\\path\\x.exe,0 或 "C:\\path\\x.exe" / 也可能是 dll。"""
    if not icon:
        return ""
    path = icon.strip().strip('"')
    if "," in path:
        path = path.split(",", 1)[0].strip().strip('"')
    if not path.lower().endswith(".exe"):
        return ""
    if not Path(path).exists():
        return ""
    return path


def scan() -> list[dict[str, Any]]:
    """扫一遍，按 label 归一化去重（先扫到的优先：开始菜单 > UWP > 注册表）。"""
    if platform.system() != "Windows":
        log.info("不是 Windows，跳过应用索引扫描")
        return []
    found: dict[str, dict[str, Any]] = {}
    for fn in (_scan_start_menu, _scan_uwp, _scan_registry):
        try:
            for entry in fn():
                k = norm(entry["label"])
                if k and k not in found:
                    found[k] = entry
        except Exception as e:
            log.warning("%s 扫描失败：%s", fn.__name__, e)
    return list(found.values())


# ---------------------------------------------------------------- 匹配与启动

def resolve(name: str, entries: list[dict[str, Any]] | None = None,
            limit: int = 5) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """按口头名字找应用。返回 (最确定的一个, 前几个候选)。

    只有一个明显最优时直接给；并列（比如「记事本」同时命中好几个）就返回
    None + 候选，让上层问一句「是哪个」。
    """
    q = norm(name)
    if not q:
        return None, []
    ents = entries if entries is not None else ensure()
    scored: list[tuple[int, dict[str, Any]]] = []
    for e in ents:
        s = _score(q, norm(e.get("label", "")))
        if s:
            scored.append((s, e))
    if not scored:
        return None, []
    scored.sort(key=lambda t: (-t[0], len(t[1].get("label", ""))))
    cands = [e for _, e in scored[:limit]]
    best = scored[0][0]
    tops = [e for s, e in scored if s == best]
    if len(tops) == 1:
        return tops[0], cands
    return None, cands


def describe(entries: list[dict[str, Any]], limit: int = 6) -> str:
    return "、".join(e.get("label", "") for e in entries[:limit])


def start(entry: dict[str, Any], plat: str | None = None) -> tuple[str, bool]:
    plat = plat or platform.system()
    label = entry.get("label") or "应用"
    kind = entry.get("kind") or "exe"
    target = str(entry.get("target") or "")
    if not target:
        return f"{label} 没有可用的启动路径", False
    try:
        if kind == "uwp":
            if plat != "Windows":
                return f"{label} 是商店应用，只能在 Windows 上开", False
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"])
            return f"开了{label}", True
        if plat == "Windows":
            os.startfile(target)  # type: ignore[attr-defined]
            return f"开了{label}", True
        subprocess.Popen([target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"开了{label}", True
    except Exception as e:
        log.warning("启动 %s 失败：%s", label, e)
        return f"启动{label}失败：{e}", False
