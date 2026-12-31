"""常驻唤醒词：sherpa-onnx 关键词识别（KWS）。

为什么不用「先转写再比字符串」：中文短语经 ASR 出来常变成同音字，
比对命中率很低，而且每次唤醒都要跑一整段 ASR。KWS 直接按音素匹配，
3M 参数的小模型，常驻 CPU 占用很低，自定义唤醒词也无需重新训练。

唤醒词支持多个（VOXANCE_WAKE_PHRASE 用逗号分隔），中文和英文拼写可以同时开：
    希沃希沃,seewoseewo

中文走官方 text2token（「希」= 声母 x），英文走脚本里的读音映射（see = /s/），
两类各生成一条关键词，说哪种都能命中。英文写法会先归一化，
seewo seewo / seewo-seewo / seewoseewo 都对应同一个 tag。

模型目录和 keywords.txt 都是「缺了就自己补」：
    模型   —— 目录里没有 tokens.txt 就按 KWS_URLS 下载解包（几 MB，首次运行一次）
    keywords.txt —— 1) 已有就用 2) 用仓库自带 assets/keywords.txt 补（离线免装包）
                     3) 还不够才调 scripts/make_keywords.py 现场转拼音
"""
from __future__ import annotations

import logging
import queue
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import sounddevice as sd

log = logging.getLogger("voxance.wake")

SAMPLE_RATE = 16000
BLOCK = 1600  # 0.1s

BUNDLED = Path(__file__).resolve().parent.parent / "assets" / "keywords.txt"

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
                _download(url, archive)
            log.info("解包 %s", archive.name)
            with tarfile.open(archive, "r:bz2") as tf:
                tf.extractall(parent)
            archive.unlink(missing_ok=True)
            if (model_dir / "tokens.txt").exists():
                return model_dir
        except Exception as e:  # 网络不通 / 解包失败：说明清楚，别猜
            log.warning("唤醒词模型下载失败 %s: %s", url, e)

    log.error("唤醒词模型不可用。手动下载 %s 解压到 %s", KWS_URLS[0], parent)
    return None


def _download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "voxance"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)


def _read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    out: list[str] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("#"):
            out.append(ln)
    return out


def _tag_of(line: str) -> str:
    """从 `x ī w ò @希沃希沃` 里取出 `希沃希沃`。"""
    return line.rsplit("@", 1)[-1].strip() if "@" in line else ""


_LATIN_RE = re.compile(r"[A-Za-z0-9 _-]+")


def _norm_tag(phrase: str) -> str:
    """英文拼写归一化：seewo seewo / seewo-seewo / seewoseewo 都是 seewoseewo。"""
    p = phrase.strip()
    if _LATIN_RE.fullmatch(p):
        return re.sub(r"[\s_-]+", "", p).lower()
    return p


class WakeListener:
    """监听唤醒词；命中时回调 on_wake()。"""

    def __init__(
        self,
        phrases: Iterable[str] | str,
        on_wake: Callable[[], None],
        model_dir: Path,
        device: int | None = None,
        threshold: float = 0.25,
        score: float = 1.0,
    ) -> None:
        if isinstance(phrases, str):
            # 只按标点拆，不按空格——“seewo seewo” 是一个词
            phrases = [p for p in re.split(r"[，,;；|、]+", phrases) if p.strip()]
        self.phrases = [p.strip() for p in phrases if p and p.strip()]
        self.tags = [_norm_tag(p) for p in self.phrases]
        self.on_wake = on_wake
        self.model_dir = Path(model_dir)
        self.device = device
        self.threshold = threshold
        self.score = score

        self._kws = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._released = threading.Event()
        self._muted = threading.Event()   # TTS 播放期间静音，避免自己叫醒自己
        self._q: queue.Queue[np.ndarray] = queue.Queue()
        self._last_fire = 0.0

    @property
    def phrase(self) -> str:
        return "、".join(self.phrases)

    # ---------------- 生命周期 ----------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def pause(self, timeout: float = 2.0) -> bool:
        """录音要独占麦克风时先调用；返回是否已真正释放设备。"""
        self._released.clear()
        self._paused.set()
        return self._released.wait(timeout)

    def resume(self) -> None:
        self._released.clear()
        self._paused.clear()

    def mute(self, on: bool = True) -> None:
        if on:
            self._muted.set()
        else:
            self._muted.clear()

    # ---------------- keywords.txt ----------------

    def keywords_path(self) -> Path:
        return self.model_dir / "keywords.txt"

    def _existing(self) -> tuple[list[str], set[str]]:
        lines = _read_lines(self.keywords_path())
        return lines, {_norm_tag(_tag_of(ln)) for ln in lines if _tag_of(ln)}

    def _ensure_keywords(self) -> bool:
        path = self.keywords_path()
        lines, have = self._existing()
        missing = [t for t in self.tags if t not in have]
        if not missing:
            return True

        # 1) 用仓库自带的 keywords.txt 补齐（不需要联网、不需要额外 pip 包）
        for ln in _read_lines(BUNDLED):
            tag = _norm_tag(_tag_of(ln))
            if tag and tag in missing and tag not in have:
                lines.append(ln)
                have.add(tag)
        missing = [t for t in self.tags if t not in have]
        if not missing:
            self._write_keywords(lines)
            log.info("已从 assets/keywords.txt 补齐唤醒词：%s", self.phrase)
            return True

        # 2) 现场转拼音
        log.info("keywords.txt 缺 %s，尝试用 sherpa-onnx-cli 生成…", "、".join(missing))
        script = Path(__file__).resolve().parent.parent / "scripts" / "make_keywords.py"
        args = [sys.executable, str(script)]
        for p in self.phrases:
            args += ["--phrase", p]
        args += ["--model-dir", str(self.model_dir)]
        try:
            res = subprocess.run(args, capture_output=True, text=True, timeout=180)
            if res.returncode != 0:
                log.warning("生成唤醒词失败：%s", (res.stderr or res.stdout).strip()[:300])
        except Exception as e:
            log.warning("生成唤醒词失败：%s", e)

        _, have2 = self._existing()
        return all(t in have2 for t in self.tags)

    def _write_keywords(self, lines: list[str]) -> None:
        try:
            self.model_dir.mkdir(parents=True, exist_ok=True)
            self.keywords_path().write_text("\n".join(lines) + "\n", encoding="utf-8")
        except Exception as e:
            log.warning("写 keywords.txt 失败：%s", e)

    # ---------------- 模型 ----------------

    def _ensure_kws(self):
        if self._kws is not None:
            return self._kws
        import sherpa_onnx

        if ensure_kws_model(self.model_dir) is None:
            raise RuntimeError(
                f"KWS 模型不可用：{self.model_dir}\n"
                f"可以手动下载 {KWS_URLS[0]}\n然后解压到 {self.model_dir.parent}，"
                f"或把 VOXANCE_WAKE=off 先关掉唤醒词。"
            )
        if not self._ensure_keywords():
            raise RuntimeError(
                f"缺少 {self.keywords_path()}；请先运行 "
                f"python scripts/make_keywords.py --phrase {' --phrase '.join(self.phrases)} "
                f"--model-dir {self.model_dir}"
            )

        def pick(*names: str) -> str:
            for n in names:
                p = self.model_dir / n
                if p.exists():
                    return str(p)
            raise RuntimeError(f"{self.model_dir} 里找不到 {names}")

        self._kws = sherpa_onnx.KeywordSpotter(
            tokens=pick("tokens.txt"),
            # 顺序很重要：这个模型包里 epoch-12 的权重实测检测不到任何关键词，
            # epoch-99-avg-1 才正常，所以优先用后者。
            encoder=pick("encoder.onnx",
                         "encoder-epoch-99-avg-1-chunk-16-left-64.onnx",
                         "encoder-epoch-12-avg-2-chunk-16-left-64.onnx",
                         "encoder-epoch-13-avg-2-chunk-8-left-64.onnx"),
            decoder=pick("decoder.onnx",
                         "decoder-epoch-99-avg-1-chunk-16-left-64.onnx",
                         "decoder-epoch-12-avg-2-chunk-16-left-64.onnx",
                         "decoder-epoch-13-avg-2-chunk-8-left-64.onnx"),
            joiner=pick("joiner.onnx",
                        "joiner-epoch-99-avg-1-chunk-16-left-64.onnx",
                        "joiner-epoch-12-avg-2-chunk-16-left-64.onnx",
                        "joiner-epoch-13-avg-2-chunk-8-left-64.onnx"),
            num_threads=2,
            keywords_file=str(self.keywords_path()),
            keywords_score=self.score,
            keywords_threshold=self.threshold,
            num_trailing_blanks=1,
            provider="cpu",
        )
        log.info("唤醒词已就绪：%s", self.phrase)
        return self._kws

    # ---------------- 主循环 ----------------

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if status:
            return
        self._q.put(indata.copy().flatten())

    def _run(self) -> None:
        try:
            kws = self._ensure_kws()
        except Exception as e:
            log.warning("唤醒词不可用，已停用：%s", e)
            return

        stream = kws.create_stream()
        mic: sd.InputStream | None = None

        while not self._stop.is_set():
            if self._paused.is_set():
                if mic is not None:
                    mic.stop()
                    mic.close()
                    mic = None
                    stream = kws.create_stream()
                    while not self._q.empty():
                        try:
                            self._q.get_nowait()
                        except queue.Empty:
                            break
                self._released.set()
                time.sleep(0.1)
                continue

            if mic is None:
                try:
                    mic = sd.InputStream(
                        samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                        blocksize=BLOCK, callback=self._callback, device=self.device,
                    )
                    mic.start()
                    log.info("麦克风已就绪，等待唤醒词 %s", self.phrase)
                except Exception as e:
                    log.warning("麦克风打不开：%s", e)
                    time.sleep(1.0)
                    continue

            try:
                block = self._q.get(timeout=0.2)
            except queue.Empty:
                continue

            if self._muted.is_set():
                kws.reset_stream(stream)
                continue

            stream.accept_waveform(SAMPLE_RATE, block)
            while kws.is_ready(stream):
                kws.decode_stream(stream)

            hit = kws.get_result(stream)
            if not hit:
                continue
            kws.reset_stream(stream)
            if time.time() - self._last_fire < 1.5:
                continue
            self._last_fire = time.time()
            log.info("唤醒命中：%s", hit)
            try:
                self.on_wake()
            except Exception:
                log.exception("on_wake 回调异常")

        if mic is not None:
            mic.stop()
            mic.close()
