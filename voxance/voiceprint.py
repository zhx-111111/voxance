"""声纹：只认注册过的那个人。

原理：说话人嵌入（speaker embedding）。同一支麦克风下，同一个人说不同的话，
向量之间余弦相似度高（一般 0.7 以上）；不同人一般掉到 0.4 以下。所以拿
「注册模板」和「这一句」比一个余弦值，过阈值就放行。

三条必须记住的边界（写在代码里，免得以后当成密码用）：
  · 不是身份认证。录一段你的声音回放就能过，没有活体检测。
    它解决的是「旁边人随口喊一句，它就去点屏幕」这种误触发。
  · 模板不能跨设备共用。同一句话在内置麦克风和 USB 麦上算出来的向量不一样，
    所以模板只留在本机（云端只同步开关、阈值、注册时间，见 cloud.py 的 LOCAL_ONLY）。
  · 会掉准。感冒、离麦两米、开风扇，分数会往下掉。阈值留了调的空间。

模型：3D-Speaker 的 CAM++ 中文说话人向量（192 维，约 28MB），
和 sherpa-onnx 里那套 API 是同一个来源，不额外引入依赖。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger("voxance.voiceprint")

MODEL_FILE = "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"
MODEL_URLS = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/" + MODEL_FILE,
    "https://hf-mirror.com/csukuangfj/speaker-embedding-models/resolve/main/" + MODEL_FILE,
)

SAMPLE_RATE = 16000
DEFAULT_THRESHOLD = 0.62
DEFAULT_FOLLOWUP = 30      # 唤醒后多少秒内可以接着说（只对确认过的本人）
MIN_FOLLOWUP = 5
MAX_FOLLOWUP = 120
MIN_SECONDS = 0.5          # 太短的一段算不出稳定向量，直接判不过
MIN_RMS = 0.003            # 比这还安静的片段当成「没人说话」，不进比对

_CACHE: dict[str, Any] = {"path": "", "mtime": 0.0, "data": {}}
_EXTRACTOR: Any = None
_INSTALLED = False


# ---------------------------------------------------------------- 文件位置


def file_path() -> Path:
    """声纹配置位置：环境变量优先，其次 data 目录。"""
    env = os.environ.get("VOXANCE_SPEAKER_FILE")
    if env:
        return Path(env).expanduser()
    data = os.environ.get("VOXANCE_DATA_DIR")
    if data:
        return Path(data).expanduser() / "voiceprint.json"
    try:
        from .config import ROOT

        return Path(ROOT) / "data" / "voiceprint.json"
    except Exception:
        return Path("data") / "voiceprint.json"


def model_path() -> Path:
    env = os.environ.get("VOXANCE_SPEAKER_MODEL")
    if env:
        return Path(env).expanduser()
    return file_path().parent / MODEL_FILE


# ---------------------------------------------------------------- 配置读写


def _read_raw(path: Path | None = None) -> dict[str, Any]:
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
        data = raw if isinstance(raw, dict) else {}
    except Exception as e:
        log.warning("读声纹配置 %s 失败：%s", p, e)
        data = {}
    _CACHE.update({"path": str(p), "mtime": st.st_mtime, "data": data})
    return dict(data)


def settings(path: Path | None = None) -> dict[str, Any]:
    """只要开关和阈值，脏值一律回落到默认，别让一句坏 JSON 拦住启动。"""
    raw = _read_raw(path)
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        enabled = str(enabled).strip().lower() in ("1", "true", "on", "yes", "y")
    try:
        threshold = float(raw.get("threshold", DEFAULT_THRESHOLD))
    except (TypeError, ValueError):
        threshold = DEFAULT_THRESHOLD
    if not (0.0 < threshold < 1.0):
        threshold = DEFAULT_THRESHOLD
    try:
        followup = int(float(raw.get("followup", DEFAULT_FOLLOWUP)))
    except (TypeError, ValueError):
        followup = DEFAULT_FOLLOWUP
    followup = max(MIN_FOLLOWUP, min(MAX_FOLLOWUP, followup))
    return {"enabled": enabled, "threshold": threshold, "followup": followup}


def template(path: Path | None = None) -> np.ndarray | None:
    """注册模板（192 维向量）。没有注册过就是 None。"""
    vec = _read_raw(path).get("template")
    if not isinstance(vec, list) or len(vec) < 16:
        return None
    try:
        arr = np.array([float(x) for x in vec], dtype=np.float32)
    except (TypeError, ValueError):
        return None
    norm = float(np.linalg.norm(arr))
    if norm < 1e-6:
        return None
    return arr / norm


def save(path: Path | None = None, **fields: Any) -> Path:
    """改若干字段，其余原样保留（网页改开关、脚本写模板都走这里）。"""
    p = Path(path) if path is not None else file_path()
    data = _read_raw(p)
    data.update(fields)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    _CACHE.update({"path": str(p), "mtime": time.time(), "data": data})
    return p


def set_switch(enabled: bool, threshold: float | None = None,
               path: Path | None = None, followup: int | None = None) -> dict[str, Any]:
    """网页上开/关声纹（模板不动）。"""
    fields: dict[str, Any] = {"enabled": bool(enabled)}
    if threshold is not None:
        t = max(0.30, min(0.90, float(threshold)))
        fields["threshold"] = round(t, 3)
    if followup is not None:
        fields["followup"] = max(MIN_FOLLOWUP, min(MAX_FOLLOWUP, int(followup)))
    save(path, **fields)
    return settings(path)


def clear(path: Path | None = None) -> Path:
    """删掉模板（换人、换麦克风时用），开关和阈值保留。"""
    p = Path(path) if path is not None else file_path()
    data = _read_raw(p)
    data.pop("template", None)
    data["enrolled_at"] = ""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    _CACHE.update({"path": str(p), "mtime": time.time(), "data": data})
    return p


# ---------------------------------------------------------------- 模型


def ensure_model(target: Path | None = None, download: bool = True) -> Path | None:
    """模型在不在？不在就下一份（失败不抛，交给调用方降级）。"""
    p = Path(target) if target is not None else model_path()
    if p.exists() and p.stat().st_size > 1_000_000:
        return p
    if not download:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    for url in MODEL_URLS:
        tmp = p.with_suffix(".part")
        try:
            log.info("下载声纹模型 %s（约 27MB）", p.name)
            req = urllib.request.Request(url, headers={"User-Agent": "voxance"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
            if tmp.stat().st_size < 1_000_000:
                raise RuntimeError("下载到的文件太小，可能被拦了")
            tmp.replace(p)
            log.info("声纹模型就绪：%s", p)
            return p
        except Exception as e:
            log.warning("声纹模型下载失败 %s：%s", url, e)
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
    return None


def extractor(model: Path | None = None) -> Any:
    """惰性建一次提取器（加载模型要几百毫秒，别每次都建）。"""
    global _EXTRACTOR
    if _EXTRACTOR is not None:
        return _EXTRACTOR
    import sherpa_onnx

    p = model if model is not None else model_path()
    cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(p), num_threads=1, debug=False)
    _EXTRACTOR = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
    return _EXTRACTOR


def embedding(audio: np.ndarray) -> np.ndarray | None:
    """一段波形 -> 单位向量。太短、太静、模型没就绪都给 None。"""
    if audio is None or audio.size < int(SAMPLE_RATE * MIN_SECONDS):
        return None
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    if float(np.sqrt(np.mean(x * x))) < MIN_RMS:
        return None
    try:
        ext = extractor()
        stream = ext.create_stream()
        stream.accept_waveform(SAMPLE_RATE, x)
        stream.input_finished()
        if not ext.is_ready(stream):
            return None
        vec = np.array(ext.compute(stream), dtype=np.float32)
    except Exception as e:
        log.warning("算声纹向量失败：%s", e)
        return None
    norm = float(np.linalg.norm(vec))
    if norm < 1e-6:
        return None
    return vec / norm


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na < 1e-6 or nb < 1e-6:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


# ---------------------------------------------------------------- 注册与判定


def enroll(samples: list[np.ndarray], path: Path | None = None,
           threshold: float | None = None) -> dict[str, Any]:
    """几句录音 -> 一个模板。返回每句的向量与两两相似度，方便判断录得好不好。"""
    vecs = []
    for i, wav in enumerate(samples):
        vec = embedding(wav)
        if vec is None:
            log.warning("第 %d 句太短或太静，丢了", i + 1)
            continue
        vecs.append(vec)
    if not vecs:
        return {"ok": False, "error": "一句可用的录音都没有（太短或太静）"}
    mean = np.mean(vecs, axis=0)
    norm = float(np.linalg.norm(mean))
    if norm < 1e-6:
        return {"ok": False, "error": "几句的向量互相抵消了，重录一次"}
    mean = mean / norm
    pair = []
    for i in range(len(vecs)):
        for j in range(i + 1, len(vecs)):
            pair.append(round(cosine(vecs[i], vecs[j]), 3))
    t = settings(path)["threshold"] if threshold is None else float(threshold)
    weak = [s for s in pair if s < t]
    save(path, template=[round(float(x), 6) for x in mean],
         enrolled_at=time.strftime("%Y-%m-%d %H:%M:%S"),
         enabled=True, threshold=round(max(0.30, min(0.90, t)), 3))
    log.info("声纹已注册：%d 句，句间相似度 %s", len(vecs), pair or "单句")
    return {"ok": True, "count": len(vecs), "pairs": pair, "weak": weak,
            "threshold": round(t, 3),
            "path": str(file_path() if path is None else path)}


def check(audio: np.ndarray, path: Path | None = None) -> tuple[bool, float | None]:
    """这一句是不是本人。返回 (放行?, 相似度)。

    没开、没注册、模型没下下来，一律放行并把原因写进日志——
    宁可少拦一次，也不能因为环境没准备好就把人挡在门外。
    """
    st = settings(path)
    if not st["enabled"]:
        return True, None
    tpl = template(path)
    if tpl is None:
        log.warning("声纹开着但还没注册（跑 python scripts/enroll_speaker.py），这次放行")
        return True, None
    if not model_path().exists():
        log.warning("声纹模型不在（%s），这次放行", model_path())
        return True, None
    vec = embedding(audio)
    if vec is None:
        log.info("这句话没算出向量（太短或太静），按不通过处理")
        return False, 0.0
    score = cosine(tpl, vec)
    ok = score >= float(st["threshold"])
    log.info("声纹 %s：相似度 %.3f（阈值 %.2f）", "通过" if ok else "没通过", score, st["threshold"])
    return ok, round(score, 3)


# ---------------------------------------------------------------- 接到主流程


def install(delay_model: bool = True) -> bool:
    """把声纹校验插进 Assistant 的「录完一句话」之后、识别之前（幂等）。

    为什么不直接改 app.py：那边的流程一直在小幅调整，这里用外层包一层的写法，
    和 hotwords / ext 的做法一致，app.py 一个字都不用动。
    代价是：如果以后 app.py 的 _listen_and_handle 改了，这里要跟着改（只差中间那一段）。
    """
    global _INSTALLED
    if _INSTALLED:
        return True
    try:
        from . import app as app_module
    except Exception as e:  # pragma: no cover
        log.debug("没装上声纹（app 没导入）：%s", e)
        return False

    if not model_path().exists() and delay_model:
        threading.Thread(target=ensure_model, daemon=True, name="voxance-speaker-model").start()

    def _wait_speech(self) -> None:
        """等自己的话念完再开麦。TTS 是异步队列，不等就会把回复录进去自激。"""
        deadline = time.time() + 15
        while getattr(self.speaker, "is_speaking", False) and time.time() < deadline:
            time.sleep(0.1)
        time.sleep(0.15)

    def _listen_and_handle(self) -> None:  # noqa: ANN001
        st = settings()
        # 续说只给「确认过是本人」的唤醒：没开声纹、没注册、这一句没过声纹，
        # 都是说一句就结束，下次还得喊唤醒词。
        follow = int(st["followup"]) if st["enabled"] else 0
        deadline = 0.0
        first = True
        while True:
            self.hud.listen()
            audio = self._capture()
            if audio is None:
                self.hud.hide()
                return
            ok, score = check(audio)
            if not ok:
                # 不出声、不进模型：只闪一下红圈，日志里留分数
                log.info("这句不是本人说的（相似度 %s），不处理", score)
                self.hud.error()
                return
            if first:
                first = False
                if follow and score is not None:
                    deadline = time.time() + follow
                    log.info("续说窗口 %.0f 秒：这段时间内不用再喊唤醒词", follow)
            self.hud.think()
            text = self.transcriber.transcribe(audio)
            if not text:
                self.hud.error()
                self._say("没听清。")
            else:
                log.info("识别：%s", text)
                self.handle_text(self.aliases.apply(text))
                self.hud.done()
            if not deadline or time.time() >= deadline:
                return
            log.info("还在续说窗口里（剩 %.0f 秒），接着说就行", deadline - time.time())
            self._wait_speech()

    _listen_and_handle._vx_wrapped = True  # type: ignore[attr-defined]
    app_module.Assistant._listen_and_handle = _listen_and_handle
    _INSTALLED = True
    log.info("声纹层已装上：%s", "开" if settings()["enabled"] else "关（网页上可开）")
    return True


__all__ = [
    "DEFAULT_THRESHOLD",
    "MODEL_FILE",
    "check",
    "clear",
    "cosine",
    "embedding",
    "ensure_model",
    "enroll",
    "extractor",
    "file_path",
    "install",
    "model_path",
    "save",
    "set_switch",
    "settings",
    "template",
]