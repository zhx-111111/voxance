"""唤醒词灵敏度校准：同三段录音在多档阈值下重放，不靠拍脑袋。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable


def suggest_threshold(results: dict[float, int], samples: int = 3) -> tuple[float, str]:
    """选能识别全部样本的最低档，再留 0.05 余量；没有任何一档全中就建议重录。"""
    passing = sorted(t for t, hits in results.items() if hits >= samples)
    if not passing:
        return 0.25, "三句没有在任何档位全部命中；换安静环境或检查 keywords.txt 后重录"
    threshold = min(0.60, round(passing[0] + 0.05, 2))
    return threshold, f"三句在 {passing[0]:.2f} 档全部命中，推荐 {threshold:.2f}（已留 0.05 余量）"


def calibrate(cfg: Any, data_dir: Path, on_progress: Callable[[str], None],
              record_seconds: float = 2.0) -> tuple[float, str]:
    from . import audio, wake

    samples = []
    for i in range(3):
        on_progress(f"第 {i + 1}/3 遍：请自然地说唤醒词（{record_seconds:g} 秒）")
        recorder = audio.Recorder(cfg.asr_device)
        recorder.start()
        import time
        time.sleep(record_seconds)
        samples.append(recorder.stop())
    listener = wake.WakeListener(cfg.wake_phrase_list, lambda: None, cfg.resolve_wake_dir(),
                                 device=cfg.asr_device, threshold=cfg.wake_threshold, score=cfg.wake_score)
    results: dict[float, int] = {}
    for threshold in (0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50):
        on_progress(f"回放评分：阈值 {threshold:.2f}")
        listener.threshold = threshold
        listener._kws = None
        kws = listener._ensure_kws()
        hits = 0
        for pcm in samples:
            stream = kws.create_stream()
            stream.accept_waveform(audio.SAMPLE_RATE, pcm)
            while kws.is_ready(stream):
                kws.decode_stream(stream)
            if kws.get_result(stream):
                hits += 1
        results[threshold] = hits
    return suggest_threshold(results, len(samples))
