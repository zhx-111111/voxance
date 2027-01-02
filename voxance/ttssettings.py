"""朗读（TTS）设置：开关、音色、语速。

落点是 `data/tts.json`，和网页管理站「语音朗读」那一页、云同步的 `tts` 键是同一份。
写成单独一个模块，原因和 voiceprint 一样：窗口、命令行、网页三处都要读它，
判断不能在三个地方各写一遍；脏值一律回落默认，别让一句坏 JSON 拦住启动。

字段只有三个：

  · enabled —— 要不要念。关掉之后 HUD 照常，只是不出声。
  · voice   —— 音色关键字，按名字里的一段子串去挑（Huihui / Xiaoxiao / Zira…）。
               留空就是「按语言给默认」：中文 Huihui、英文 Zira。
  · rate    —— 语速，词/分钟，200 是 SAPI 的中位。SAPI 那边只收 -10~10，
               换算在 speech.py 里做，这里存的是人好理解的数。

环境变量优先（VOXANCE_TTS / VOXANCE_TTS_VOICE / VOXANCE_VOICE_RATE），
没配环境变量才用这个文件——和 llm.json 的规矩一致，临时调试不必改文件。
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger("voxance.ttssettings")

FILE = "tts.json"
DEFAULT_RATE = 200
MIN_RATE = 120
MAX_RATE = 320
DEFAULT_VOICE_ZH = "Huihui"
DEFAULT_VOICE_EN = "Zira"
# 注册表/SAPI 里没人念得出的名字，用来给窗口下拉框兜个底
COMMON_VOICES = (
    "Huihui", "Xiaoxiao", "Yaoyao", "Kangkang", "Yunxi", "Yunyang", "Xiaoyi",
    "Zira", "David", "Mark", "Jenny", "Aria",
)


def file_path() -> Path:
    """朗读设置的位置：环境变量优先，其次可写 data 目录（MSIX 里是 %LOCALAPPDATA%）。"""
    env = os.environ.get("VOXANCE_TTS_FILE")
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


def _as_bool(v: Any, default: bool) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    text = str(v).strip().lower()
    if text in ("1", "true", "on", "yes", "y"):
        return True
    if text in ("0", "false", "off", "no", "n"):
        return False
    return default


def settings(path: Path | None = None, lang: str = "zh") -> dict[str, Any]:
    """开关、语速、音色。语速夹在 120~320，音色只留关键字，不做存在性校验。"""
    raw = _read_raw(path)
    rate = raw.get("rate", DEFAULT_RATE)
    try:
        rate = int(float(rate))
    except (TypeError, ValueError):
        rate = DEFAULT_RATE
    rate = max(MIN_RATE, min(MAX_RATE, rate))
    voice = str(raw.get("voice") or "").strip()
    return {
        "enabled": _as_bool(raw.get("enabled"), True),
        "rate": rate,
        "voice": voice or (DEFAULT_VOICE_ZH if lang == "zh" else DEFAULT_VOICE_EN),
        "voice_is_default": not bool(raw.get("voice")),
    }


def save(path: Path | None = None, **fields: Any) -> Path:
    """只覆盖传进来的字段，别的一律不动（网页改语速不该把音色冲掉）。"""
    p = Path(path) if path is not None else file_path()
    data = _read_raw(p)
    for key, value in fields.items():
        if value is None:
            continue
        data[key] = value
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(p)
    except Exception as e:
        log.warning("写 %s 失败：%s", p, e)
        raise
    return p


def set_all(enabled: bool | None = None, rate: int | float | None = None,
            voice: str | None = None, path: Path | None = None,
            lang: str = "zh") -> dict[str, Any]:
    """窗口和网页都走这里：能改哪几个字段就传哪几个，写完回读一份归一化的。"""
    fields: dict[str, Any] = {}
    if enabled is not None:
        fields["enabled"] = bool(enabled)
    if rate is not None:
        try:
            fields["rate"] = max(MIN_RATE, min(MAX_RATE, int(float(rate))))
        except (TypeError, ValueError):
            pass
    if voice is not None:
        fields["voice"] = str(voice).strip()
    if fields:
        save(path, **fields)
    return settings(path, lang=lang)


def voices() -> list[str]:
    """这台机器上真能用的音色名。

    Windows 走 SAPI 的 SpVoice.GetVoices；拿不到就退 pyttsx3；都没有就返回空表
    （Linux 沙箱、没装 SAPI 的精简系统都是这种）。窗口里列表空着就只让人填关键字。
    """
    out: list[str] = []
    try:
        import win32com.client  # type: ignore

        voice = win32com.client.Dispatch("SAPI.SpVoice")
        for item in voice.GetVoices():
            name = str(item.GetDescription() or "").strip()
            if name:
                out.append(name)
    except Exception:
        pass
    if not out:
        try:
            import pyttsx3  # type: ignore

            engine = pyttsx3.init()
            for v in engine.getProperty("voices") or []:
                name = str(getattr(v, "name", "") or "").strip()
                if name:
                    out.append(name)
            try:
                engine.stop()
            except Exception:
                pass
        except Exception:
            pass
    # 去重但保序
    seen: set[str] = set()
    uniq = [x for x in out if not (x in seen or seen.add(x))]
    return uniq


def preview(text: str, path: Path | None = None, lang: str = "zh") -> tuple[bool, str]:
    """按当前设置念一句，给窗口的「试听」用。失败返回原因，不抛异常。"""
    st = settings(path, lang=lang)
    try:
        from .speech import Speaker

        sp = Speaker(enabled=True, rate=int(st["rate"]), voice_hint=str(st["voice"]))
        if not sp.can_speak():
            return False, "这台机器没有可用的语音引擎（Windows 上需要 SAPI）"
        sp.say(text)
        return True, "已按当前音色念了一句"
    except Exception as e:  # pragma: no cover - 取决于本机引擎
        return False, f"念不出来：{e}"


__all__ = [
    "COMMON_VOICES",
    "DEFAULT_RATE",
    "DEFAULT_VOICE_EN",
    "DEFAULT_VOICE_ZH",
    "FILE",
    "MAX_RATE",
    "MIN_RATE",
    "file_path",
    "preview",
    "save",
    "set_all",
    "settings",
    "voices",
]
