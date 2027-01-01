"""客户端窗口的纯逻辑：扫描结果 -> 别名、apps.json 读写、声纹状态。

单独一个文件，是因为 Tk 一建窗口就要显示服务器，而这些判断在无头环境
（CI、Linux 沙箱）里也必须能测：别名怎么起、商店应用的目标怎么包、
写 apps.json 时要不要保住 `_说明` 这类注释键。
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Iterable

from . import index

log = logging.getLogger("voxance.clientlogic")

# 这些词在说出口的别名里没有意义，剪掉更像人话
TRIM_WORDS = (
    "专业版", "旗舰版", "企业版", "精简版", "绿色版", "便携版",
    "32 位", "64 位", "32位", "64位", "测试版", "Beta", "beta",
)

KIND_LABEL = {"lnk": "快捷方式", "uwp": "商店应用", "exe": "程序"}
SOURCE_LABEL = {
    "startmenu": "开始菜单",
    "startapps": "开始菜单（商店）",
    "registry": "卸载注册表",
}

TARGET_SEP = "  |  "


def alias_from_label(label: str) -> str:
    """把应用名压成一个好念的别名。

    「希沃白板5」-> 「希沃白板」，「剪映专业版」-> 「剪映」，
    「Microsoft Edge」-> 原样（没有可剪的尾巴）。
    """
    text = (label or "").strip()
    for word in TRIM_WORDS:
        text = text.replace(word, "")
    # 末尾的版本号（5 / 5.2 / 2021）剪掉，但「记事本」这种没有数字的不动
    text = re.sub(r"\s*[vV]?[0-9]+(?:\.[0-9]+)*\s*$", "", text)
    text = re.sub(r"\s+", " ", text).strip(" -_·—+")
    return text or (label or "").strip()


def launch_target(entry: dict[str, Any]) -> str:
    """别名的目标写法。

    商店应用（kind=uwp）的 target 只是 AppID，直接写进 apps.json 的话
    shell 认不出来，要包成 `shell:AppsFolder\\<AppID>`；其余保持原路径。
    """
    kind = str(entry.get("kind") or "exe").lower()
    target = str(entry.get("target") or "").strip()
    if kind == "uwp":
        if target.lower().startswith("shell:"):
            return target
        return "shell:AppsFolder\\" + target if target else ""
    return target


def index_rows(entries: Iterable[dict[str, Any]]) -> list[tuple[str, str, str, str, dict[str, Any]]]:
    """表格行：(名称, 类型, 启动目标, 来源, 原始条目)。"""
    rows = []
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("label"):
            continue
        kind = str(entry.get("kind") or "exe").lower()
        source = str(entry.get("source") or "").lower()
        rows.append((
            str(entry.get("label")),
            KIND_LABEL.get(kind, kind or "程序"),
            launch_target(entry),
            SOURCE_LABEL.get(source, source or "—"),
            entry,
        ))
    return rows


def filter_rows(rows: list[tuple[str, str, str, str, dict[str, Any]]],
                query: str) -> list[tuple[str, str, str, str, dict[str, Any]]]:
    """按口头名或路径筛；空查询回全部。用和语音同一个归一化，才和说出来的对得上。"""
    q = index.norm(query)
    if not q:
        return list(rows)
    out = []
    for row in rows:
        if q in index.norm(row[0]) or q in index.norm(row[2]):
            out.append(row)
    return out


# ---------------------------------------------------------------- apps.json

def load_user_file(path: Path) -> dict[str, list[str]]:
    """读 apps.json。以 `_` 开头的键当注释，不算别名。"""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except Exception as e:
        log.warning("读 %s 失败：%s", p, e)
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, value in data.items():
        if str(key).startswith("_"):
            continue
        targets = [str(v) for v in value] if isinstance(value, list) else [str(value)]
        targets = [t for t in targets if t.strip()]
        if targets:
            out[str(key).strip()] = targets
    return out


def save_user_file(path: Path, user: dict[str, list[str]]) -> Path:
    """写 apps.json，顺手保住原来那些 `_说明` 注释键（模板里就有）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    kept: dict[str, Any] = {}
    try:
        old = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(old, dict):
            kept = {k: v for k, v in old.items() if str(k).startswith("_")}
    except Exception:
        kept = {}
    body = {str(k).strip(): [str(t) for t in v if str(t).strip()]
            for k, v in user.items() if str(k).strip() and v}
    p.write_text(json.dumps({**kept, **body}, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")
    return p


def add_alias(user: dict[str, list[str]], alias: str, targets: Iterable[str]) -> dict[str, list[str]]:
    """加/改一条别名（同名覆盖）。空别名或空目标直接报错，别写进去。"""
    key = (alias or "").strip()
    if not key:
        raise ValueError("别名不能为空")
    if key.startswith("_"):
        raise ValueError("别名不能以 _ 开头（那是注释）")
    clean = [str(t).strip() for t in targets if str(t).strip()]
    if not clean:
        raise ValueError("至少要有一个启动目标")
    out = dict(user or {})
    out[key] = clean
    return out


def remove_alias(user: dict[str, list[str]], alias: str) -> dict[str, list[str]]:
    out = dict(user or {})
    out.pop((alias or "").strip(), None)
    return out


def alias_rows(user: dict[str, list[str]]) -> list[tuple[str, str]]:
    """别名页的行：(别名, 目标串)。"""
    return [(k, TARGET_SEP.join(v)) for k, v in (user or {}).items()]


# ---------------------------------------------------------------- 声纹状态

def voiceprint_state(path: Path | None = None) -> dict[str, Any]:
    """窗口上要显示的那几个数：有没有注册、开关、阈值、续说秒数、模型在不在。"""
    from . import voiceprint

    st = voiceprint.settings(path)
    tpl = voiceprint.template(path)
    raw: dict[str, Any] = {}
    try:
        raw = json.loads((Path(path) if path else voiceprint.file_path()).read_text(encoding="utf-8"))
    except Exception:
        raw = {}
    return {
        "enrolled": tpl is not None,
        "enabled": bool(st["enabled"]),
        "threshold": float(st["threshold"]),
        "followup": int(st["followup"]),
        "model": voiceprint.model_path().exists(),
        "enrolled_at": str(raw.get("enrolled_at") or ""),
    }


DESKTOP_LNK_NAME = "希沃语音 客户端.lnk"
SHORTCUT_MARKER = "desktop-shortcut.done"


def shortcut_target(frozen: bool, exe: Path, has_pythonw: bool) -> tuple[Path, str]:
    """快捷方式指向谁、带什么参数。

    打包版（MSIX/onedir）直接指 exe，参数 `--client`；
    源码版优先用同目录的 pythonw.exe，双击不弹黑框，参数 `-m voxance --client`。
    """
    exe = Path(exe)
    if frozen:
        return exe, "--client"
    target = exe.with_name("pythonw.exe") if has_pythonw else exe
    return target, "-m voxance --client"


def should_create_shortcut(lnk: Path, marker: Path, disabled: bool = False) -> bool:
    """开机/开窗时要不要自动补桌面图标：没被关掉、还没建过、这台机器也没建过。"""
    if disabled:
        return False
    if Path(lnk).exists():
        return False
    return not Path(marker).exists()


def shortcut_script(exe: Path, args: str, lnk: Path) -> str:
    """生成桌面快捷方式用的 PowerShell 一行式（Windows only）。

    单独抽出来是为了能测：引号、反斜杠写错的话，用户点一下就报「路径无效」。
    """
    lnk_s = str(Path(lnk)).replace("'", "''")
    exe_s = str(Path(exe)).replace("'", "''")
    args_s = (args or "").replace('"', '\\"')
    return (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('" + lnk_s + "');"
        "$s.TargetPath='" + exe_s + "';"
        + ('$s.Arguments="' + args_s + '";' if args_s else "")
        + "$s.IconLocation='" + exe_s + ",0';"
        "$s.Description='希沃语音 客户端';"
        "$s.Save()"
    )
