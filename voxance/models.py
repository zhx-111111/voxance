"""模型文件的下载与解包（识别 / 唤醒词）。

单独一个模块的原因：这些是纯文件操作，和麦克风、sherpa 运行时没关系。
`--prepare` 与排障命令要能在「没有音频设备」的机器上跑（比如只在服务器上
检查模型在不在），所以不能顺手把 `sounddevice` 也一起拉进来。

audio.py 与 wake.py 从这里 import，模块名保持原样，老的引用点不用改。
"""
from __future__ import annotations

import logging
import shutil
import tarfile
import urllib.request
from pathlib import Path

log = logging.getLogger("voxance.models")

# ---------------------------------------------------------------- 识别模型

ASR_URLS = {
    "sensevoice": [
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
        "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
        "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2",
    ],
    "paraformer": [
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
        "sherpa-onnx-paraformer-zh-small-2024-03-09.tar.bz2",
    ],
}

SENSEVOICE_DIR = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
PARAFORMER_DIR = "sherpa-onnx-paraformer-zh-small-2024-03-09"


def ensure_sherpa_model(kind: str, data_dir: Path) -> Path | None:
    """确保 <data_dir>/<模型目录> 存在；必要时下载解包。失败返回 None（调用方可降级）。"""
    want = SENSEVOICE_DIR if kind == "sensevoice" else PARAFORMER_DIR
    target = Path(data_dir) / want
    if target.is_dir():
        return target

    for url in ASR_URLS.get(kind, []):
        try:
            Path(data_dir).mkdir(parents=True, exist_ok=True)
            archive = Path(data_dir) / url.rsplit("/", 1)[-1]
            if not archive.exists():
                log.info("下载 %s（%s）", kind, archive.name)
                download(url, archive)
            log.info("解包 %s", archive.name)
            with tarfile.open(archive, "r:bz2") as tf:
                tf.extractall(data_dir)
            archive.unlink(missing_ok=True)
            if target.is_dir():
                return target
        except Exception as e:  # 换下一个候选地址
            log.warning("模型下载失败 %s: %s", url, e)

    log.error("没有可用的 %s 模型。请手动下载 %s 解压到 %s", kind, want, data_dir)
    return None


# ---------------------------------------------------------------- 唤醒词模型

KWS_DIR = "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"
KWS_URLS = [
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
    "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01.tar.bz2",
]


def ensure_kws_model(model_dir: Path) -> Path | None:
    """确保唤醒词模型可用：目录里没有 tokens.txt 就下载解包到它的父目录。

    返回可用的目录，失败返回 None（调用方给出明确提示，不静默降级）。
    """
    model_dir = Path(model_dir)
    if (model_dir / "tokens.txt").exists():
        return model_dir

    parent = model_dir.parent if str(model_dir.parent) else Path(".")
    for url in KWS_URLS:
        try:
            parent.mkdir(parents=True, exist_ok=True)
            archive = parent / url.rsplit("/", 1)[-1]
            if not archive.exists():
                log.info("下载唤醒词模型 %s（约 32MB，只需一次）", archive.name)
                download(url, archive)
            log.info("解包 %s", archive.name)
            with tarfile.open(archive, "r:bz2") as tf:
                tf.extractall(parent)
            archive.unlink(missing_ok=True)
            if (model_dir / "tokens.txt").exists():
                return model_dir
        except Exception as e:  # 网络不通 / 解包失败：说明清楚，别猜
            log.warning("唤醒词模型下载失败 %s: %s", url, e)

    hint = KWS_URLS[0] if KWS_URLS else "（没有配置候选地址）"
    log.error("唤醒词模型不可用。手动下载 %s 解压到 %s", hint, parent)
    return None


# ---------------------------------------------------------------- 工具

def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "voxance"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)
