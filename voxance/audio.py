"""麦克风采集 + 语音识别。

识别后端（VOXANCE_ASR）：
  sensevoice  —— sherpa-onnx 上的 SenseVoice，中英日韩粤，自带标点，CPU 上很快（推荐）
  paraformer  —— sherpa-onnx 上的中文 Paraformer，体积小（~80MB）
  whisper     —— faster-whisper，跨语言兜底

模型默认放在 data/ 下，缺失时会尝试自动下载并解包。
"""
from __future__ import annotations

import logging
import shutil
import tarfile
import threading
import urllib.request
from pathlib import Path

import numpy as np
import sounddevice as sd

log = logging.getLogger("voxance.audio")

SAMPLE_RATE = 16000
BLOCK = 1600  # 0.1s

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


# ---------------------------------------------------------------- 模型下载

def ensure_sherpa_model(kind: str, data_dir: Path) -> Path | None:
    """确保 data/<模型目录> 存在；必要时下载解包。失败返回 None（调用方可降级）。"""
    want = SENSEVOICE_DIR if kind == "sensevoice" else PARAFORMER_DIR
    target = data_dir / want
    if target.is_dir():
        return target

    for url in ASR_URLS.get(kind, []):
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            archive = data_dir / url.rsplit("/", 1)[-1]
            if not archive.exists():
                log.info("下载 %s（%s）", kind, archive.name)
                _download(url, archive)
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


def _download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "voxance"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)


# ---------------------------------------------------------------- 录音

class Recorder:
    """触发开始录，停止时把整段音频还给调用方（float32 mono 16k）。"""

    def __init__(self, device: int | str | None = None) -> None:
        self.device = device
        self._frames: list[np.ndarray] = []
        self._level = 0.0
        self._stream: sd.InputStream | None = None
        self._noise_floor = 0.01
        self._lock = threading.Lock()

    @property
    def level(self) -> float:
        return self._level

    @property
    def noise_floor(self) -> float:
        return self._noise_floor

    @property
    def speech_threshold(self) -> float:
        return max(0.012, self._noise_floor * 2.5)

    @property
    def is_recording(self) -> bool:
        return self._stream is not None

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if status:
            log.debug("mic status: %s", status)
        block = indata.copy().flatten()
        with self._lock:
            self._frames.append(block)
            rms = float(np.sqrt(np.mean(np.square(block)))) if block.size else 0.0
            # 前 ~0.3s 用作环境噪声基线
            if len(self._frames) <= 3:
                self._noise_floor = min(rms if rms > 0 else self._noise_floor, 0.05)
            self._level = rms

    def start(self) -> None:
        if self._stream is not None:
            return
        self._frames.clear()
        self._level = 0.0
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32",
            blocksize=BLOCK, callback=self._callback, device=self.device,
        )
        self._stream.start()

    def stop(self) -> np.ndarray:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()
            stream.close()
        with self._lock:
            audio = np.concatenate(self._frames) if self._frames else np.zeros(0, dtype=np.float32)
            self._frames.clear()
        self._level = 0.0
        return audio.astype(np.float32)


def resolve_input_device(spec: str | None) -> tuple[int | None, str]:
    """VOXANCE_INPUT_DEVICE 可以是序号，也可以是设备名片段。"""
    if not spec:
        try:
            idx = sd.default.device[0]
            return (idx if isinstance(idx, int) and idx >= 0 else None), "系统默认"
        except Exception:
            return None, "系统默认"
    if spec.isdigit():
        return int(spec), spec
    for i, dev in enumerate(sd.query_devices()):
        if dev.get("max_input_channels", 0) >= 1 and spec.lower() in dev["name"].lower():
            return i, dev["name"]
    log.warning("没找到包含 %r 的输入设备，改用系统默认", spec)
    return None, "系统默认"


def log_audio_devices() -> None:
    try:
        default_in = sd.default.device[0]
        for i, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) >= 1:
                star = " *" if i == default_in else "  "
                log.info("输入设备 %s%d: %s", star, i, dev["name"])
    except Exception as e:
        log.warning("列不出音频设备: %s", e)


# ---------------------------------------------------------------- 识别

class Transcriber:
    def __init__(self, engine: str = "sensevoice", model: str = "medium",
                 language: str = "zh", data_dir: Path | None = None) -> None:
        self.engine = engine
        self.model = model
        self.language = language
        self.data_dir = data_dir or Path("data")
        self._rec = None
        self._whisper = None

    def _sense(self):
        if self._rec is not None:
            return self._rec
        import sherpa_onnx

        d = ensure_sherpa_model("sensevoice", self.data_dir)
        if d is None:
            raise RuntimeError("SenseVoice 模型缺失")
        model_file = d / "model.int8.onnx"
        if not model_file.exists():
            model_file = d / "model.onnx"
        self._rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model_file), tokens=str(d / "tokens.txt"),
            num_threads=2, use_itn=True, language=self.language, debug=False,
        )
        log.info("ASR ready: SenseVoice (%s)", model_file.name)
        return self._rec

    def _para(self):
        if self._rec is not None:
            return self._rec
        import sherpa_onnx

        d = ensure_sherpa_model("paraformer", self.data_dir)
        if d is None:
            raise RuntimeError("Paraformer 模型缺失")
        model_file = d / "model.int8.onnx"
        if not model_file.exists():
            model_file = d / "model.onnx"
        self._rec = sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=str(model_file), tokens=str(d / "tokens.txt"),
            num_threads=2, sample_rate=SAMPLE_RATE, feature_dim=80,
            decoding_method="greedy_search", debug=False,
        )
        log.info("ASR ready: Paraformer")
        return self._rec

    def _fw(self):
        if self._whisper is not None:
            return self._whisper
        from faster_whisper import WhisperModel

        log.info("加载 Whisper (%s)", self.model)
        self._whisper = WhisperModel(self.model, device="cpu", compute_type="int8")
        return self._whisper

    def warmup(self) -> None:
        """提前加载模型，别让第一句话等 3 秒。"""
        try:
            if self.engine == "sensevoice":
                self._sense()
            elif self.engine == "paraformer":
                self._para()
            else:
                self._fw()
        except Exception as e:
            log.warning("ASR 预热失败，稍后按需重试: %s", e)

    def transcribe(self, audio: np.ndarray) -> str:
        if audio is None or audio.size < SAMPLE_RATE * 0.15:
            return ""
        audio = audio.astype(np.float32)
        try:
            if self.engine in ("sensevoice", "paraformer"):
                rec = self._sense() if self.engine == "sensevoice" else self._para()
                stream = rec.create_stream()
                stream.accept_waveform(SAMPLE_RATE, audio)
                rec.decode_stream(stream)
                return (stream.result.text or "").strip()
            return self._transcribe_whisper(audio)
        except Exception as e:
            log.exception("识别失败: %s", e)
            # sensevoice/paraformer 挂了就退到 whisper，尽量别让整轮对话失败
            if self.engine != "whisper":
                try:
                    return self._transcribe_whisper(audio)
                except Exception:
                    pass
            return ""

    def _transcribe_whisper(self, audio: np.ndarray) -> str:
        model = self._fw()
        lang = None if self.language in ("auto", "") else self.language
        segs, _ = model.transcribe(
            audio, language=lang, beam_size=1, vad_filter=False,
            condition_on_previous_text=False, no_speech_threshold=0.6,
        )
        return " ".join(s.text for s in segs).strip()
