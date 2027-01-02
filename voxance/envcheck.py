"""装完后的三步自检：识别模型 / 开机待命 / 麦克风。

商店版装完不是「点开就能说」，三件事各自都能把新手卡住：

1. **模型不在包里**（识别约 230MB、声纹约 27MB），没下过就喊不应；
2. **开机待命默认是关的**（商店不允许装完静默自启），要去系统启动项里手动打开；
3. **麦克风**受 Windows 隐私设置管，被关了以后录音会直接失败，而且报错很含糊。

这个模块只做两件事：把状态查出来（给界面显示），以及把那两个系统设置页
用 URI 直接打开（`ms-settings:`），省得用户自己在设置里一层层点。
不 import tkinter，也不 import 音频/模型库的顶层——查状态时才按需 import，
这样在没装 sounddevice 的机器上 `voxance --paths` 之类也不会被拖垮。
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("voxance.envcheck")

# 系统设置页。URI 走 ShellExecute，Win10 1809 起都可用。
SETTINGS_PAGES: dict[str, tuple[str, str]] = {
    "startup": ("ms-settings:startupapps", "启动"),
    "microphone": ("ms-settings:privacy-microphone", "麦克风"),
    "apps": ("ms-settings:appsfeatures", "应用"),
}

# 模型三项：界面上的行与 prepare 的下载项一一对应，别在这里写死大小以外的细节。
MODEL_ROWS: tuple[tuple[str, str, str], ...] = (
    ("sensevoice", "识别模型 SenseVoice", "约 230MB"),
    ("kws", "唤醒词模型 KWS", "几 MB"),
    ("voiceprint", "声纹模型 CAM++", "约 27MB"),
)

MIC_HINTS = {
    "ok": "可以用",
    "blocked": "被 Windows 隐私设置挡住",
    "no_device": "没有可用录音设备",
    "error": "打不开录音流",
    "unknown": "查不到",
}


def is_windows() -> bool:
    return sys.platform.startswith("win")


def settings_uri(kind: str) -> str:
    """设置页 URI。kind 只认 SETTINGS_PAGES 里的键，写错就明确报错。"""
    try:
        return SETTINGS_PAGES[kind][0]
    except KeyError:
        raise ValueError(f"未知的设置页：{kind}（可选：{'、'.join(SETTINGS_PAGES)}）") from None


def settings_label(kind: str) -> str:
    return SETTINGS_PAGES[kind][1]


def settings_command(kind: str) -> list[str]:
    """命令行打开设置页的写法。

    `start "" <uri>` 里那个空标题不能省：不加的话 start 会把带引号的 URI 当窗口标题，
    结果什么都不打开。
    """
    return ["cmd", "/c", "start", "", settings_uri(kind)]


def open_settings(kind: str, runner: Callable[..., Any] | None = None) -> tuple[bool, str]:
    """打开系统设置页，返回 (是否成功, 说明或错误)。非 Windows 直接说清楚。"""
    uri = settings_uri(kind)
    if not is_windows():
        return False, "只能在 Windows 上跳到系统设置"
    runner = runner or subprocess.run
    try:  # ShellExecute：比 cmd 稳，路径/URI 都不用转义
        os.startfile(uri)  # type: ignore[attr-defined]
        return True, uri
    except Exception as e:  # 个别机器上 startfile 不通，退回 cmd start
        log.debug("startfile 打不开 %s：%s", uri, e)
    try:
        r = runner(settings_command(kind), capture_output=True, text=True, timeout=20)
    except Exception as e:
        return False, f"打不开设置页：{e}"
    if getattr(r, "returncode", 1) == 0:
        return True, uri
    detail = (getattr(r, "stderr", "") or getattr(r, "stdout", "") or "").strip()
    return False, detail[:160] or "打不开设置页"


# ---------------------------------------------------------------- 模型


def model_status(data_dir: Path | str) -> dict[str, Any]:
    """三项模型各自的就绪情况。缺文件不下载，只报告。"""
    data = Path(data_dir)
    rows: list[dict[str, Any]] = []
    try:
        from . import models
    except Exception as e:  # pragma: no cover  极端情况下依赖缺失
        return {"ready": False, "rows": [], "missing": ["识别模型"], "error": str(e)}

    checks = {
        "sensevoice": lambda: (data / models.SENSEVOICE_DIR).is_dir(),
        "kws": lambda: (data / models.KWS_DIR).is_dir(),
        "voiceprint": None,  # 下面按需补，避免没装 numpy 的机器炸掉
    }
    try:
        from . import voiceprint

        vp_path = voiceprint.model_path()
        checks["voiceprint"] = lambda: vp_path.is_file()
    except Exception:
        checks["voiceprint"] = lambda: False

    for key, label, size in MODEL_ROWS:
        fn = checks.get(key)
        try:
            ok = bool(fn and fn())
        except Exception:
            ok = False
        rows.append({"key": key, "label": label, "size": size, "ready": ok})

    missing = [r["label"] for r in rows if not r["ready"]]
    return {"ready": not missing, "rows": rows, "missing": missing}


def download_models(data_dir: Path | str,
                    on_progress: Callable[[str], None] | None = None,
                    include_voiceprint: bool = True) -> dict[str, Any]:
    """下载缺失的模型，返回结果摘要。调用方负责放到后台线程里跑。

    单个模型失败不影响其它项：教室网络经常是「识别下来了、声纹没下来」，
    这种半成功也要如实报告，不能当成整体失败。
    """
    data = Path(data_dir)
    say = on_progress or (lambda _t: None)
    status = model_status(data)
    todo = [r for r in status["rows"] if not r["ready"]]
    if not include_voiceprint:
        todo = [r for r in todo if r["key"] != "voiceprint"]
    if not todo:
        return {"ok": True, "done": [], "failed": []}

    done: list[str] = []
    failed: list[str] = []
    for row in todo:
        say(f"正在下载{row['label']}（{row['size']}）…")
        try:
            if row["key"] == "sensevoice":
                from . import models

                ok = models.ensure_sherpa_model("sensevoice", data) is not None
            elif row["key"] == "kws":
                from . import models

                ok = models.ensure_kws_model(data / models.KWS_DIR) is not None
            else:
                from . import voiceprint

                ok = voiceprint.ensure_model() is not None
        except Exception as e:
            log.warning("下载 %s 失败", row["label"], exc_info=True)
            failed.append(f"{row['label']}（{str(e)[:60]}）")
            continue
        if ok:
            done.append(row["label"])
            say(f"{row['label']} 就绪")
        else:
            failed.append(row["label"])

    final = model_status(data)
    say("模型全部就绪，可以喊「希沃希沃」了" if final["ready"]
        else "还有模型没下全，见「开始使用」里的状态")
    return {"ok": final["ready"], "done": done, "failed": failed, "status": final}


# ---------------------------------------------------------------- 麦克风


def mic_status(probe: bool = True) -> dict[str, Any]:
    """麦克风可用性。

    只看设备列表不够——隐私设置关掉时设备还在、名字也在，一开流就失败，
    所以默认真的开一小段流读一次。探针失败按错误信息猜「被权限挡住」还是
    「设备问题」，猜错也只是提示文案不同，不影响后面的处理。
    """
    try:
        import sounddevice as sd
    except Exception as e:
        return {"state": "unknown", "detail": f"没装音频库：{str(e)[:80]}"}

    try:
        devices = list(sd.query_devices())
    except Exception as e:
        return {"state": "unknown", "detail": f"读不到设备列表：{str(e)[:80]}"}

    inputs = [d for d in devices if int(d.get("max_input_channels") or 0) > 0]
    if not inputs:
        return {"state": "no_device", "detail": "系统里没有可用的录音设备（插一个麦克风或耳机）",
                "devices": 0}
    if not probe:
        return {"state": "ok", "detail": f"{len(inputs)} 个输入设备", "devices": len(inputs)}

    try:
        stream = sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1600)
        with stream:
            stream.read(1600)
    except Exception as e:
        msg = str(e)
        low = msg.lower()
        if any(k in low for k in ("denied", "access", "permission", "not allowed", "-9999")):
            return {"state": "blocked",
                    "detail": "麦克风被挡住了：设置 → 隐私和安全性 → 麦克风，允许桌面应用访问",
                    "devices": len(inputs), "error": msg[:120]}
        return {"state": "error", "detail": f"打不开录音流：{msg[:100]}",
                "devices": len(inputs)}
    return {"state": "ok", "detail": "能录到声音", "devices": len(inputs)}


def mic_hint(state: str) -> str:
    return MIC_HINTS.get(state, MIC_HINTS["unknown"])


# ---------------------------------------------------------------- 开机待命


def startup_hint() -> str:
    """开机待命这句提示在两处（页面卡片、状态栏）都得说一样，别各写一份。"""
    return "在打开的「启动」页里找到「希沃语音待命」，把开关打开（商店规则不允许装完就自启）"
