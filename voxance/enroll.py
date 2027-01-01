"""注册声纹：说三句，把「你」的向量存到 voiceprint.json。

这个模块是两个入口的共同实现：
  · 源码运行：`python scripts/enroll_speaker.py`（薄壳，只是转调这里）
  · 装成 MSIX 后：`voxance.exe --enroll-speaker`（商店版没有 Python，也没有 scripts\\ 目录）

用法：
    --test       录一句只打分，不改模板
    --clear      删掉模板（换人 / 换麦克风）
    --wav a.wav  不用麦克风，从文件注册（可给多个）
    --count / --seconds / --threshold / --model  见各自的 help

注册完顺便把 enabled 打开（这是你用它的意思），阈值默认 0.62，
觉得太松就加 --threshold 0.68，觉得老被拒就降到 0.55。
"""
from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

from . import audio, paths, voiceprint


def record(seconds: float, device=None) -> object:
    rec = audio.Recorder(device) if device is not None else audio.Recorder()
    print(f"  ● 请在 {seconds:.0f} 秒内说一句话……", flush=True)
    rec.start()
    deadline = time.time() + seconds
    peak = 0.0
    while time.time() < deadline:
        time.sleep(0.05)
        peak = max(peak, float(rec.level))
    wav = rec.stop()
    print(f"  音量峰值 {peak:.3f}" + ("（有点小，靠近麦克风或调大增益）" if peak < 0.02 else ""))
    return wav


def from_wav(path: str):
    import wave

    import numpy as np

    with wave.open(path, "rb") as w:
        if w.getframerate() != voiceprint.SAMPLE_RATE:
            print(f"  ! {path} 是 {w.getframerate()}Hz，需要 {voiceprint.SAMPLE_RATE}Hz，跳过")
            return None
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voxance --enroll-speaker", description="注册声纹（只认你的声音）")
    ap.add_argument("--count", type=int, default=3, help="录几句（默认 3）")
    ap.add_argument("--seconds", type=float, default=3.0, help="每句录多久（默认 3 秒）")
    ap.add_argument("--threshold", type=float, default=None, help="判定阈值（默认 0.62）")
    ap.add_argument("--test", action="store_true", help="只打分，不改模板")
    ap.add_argument("--clear", action="store_true", help="删掉模板")
    ap.add_argument("--wav", nargs="*", default=None, help="从 wav 文件注册，不占麦克风")
    ap.add_argument("--model", default=None, help="指定声纹模型路径")
    args = ap.parse_args(argv)

    if args.model:
        os.environ["VOXANCE_SPEAKER_MODEL"] = str(Path(args.model).expanduser())

    print(f"配置落在：{voiceprint.file_path()}")

    if args.clear:
        p = voiceprint.clear()
        print(f"模板已清空：{p}")
        return 0

    print("检查声纹模型……")
    model = voiceprint.ensure_model()
    if model is None:
        print("模型没下下来。手动下载后放到这个位置再跑一次：")
        print("  " + str(voiceprint.model_path()))
        for u in voiceprint.MODEL_URLS:
            print("  " + u)
        return 2
    print(f"模型就绪：{model}（{model.stat().st_size / 1e6:.1f}MB）")

    if args.test:
        tpl = voiceprint.template()
        if tpl is None:
            print("还没注册过，先跑一次不带 --test 的注册。")
            return 1
        wav = record(args.seconds)
        ok, score = voiceprint.check(wav)
        print(f"相似度 {score}，阈值 {voiceprint.settings()['threshold']} → {'通过' if ok else '没通过'}")
        return 0 if ok else 1

    if args.wav:
        wavs = [w for w in (from_wav(p) for p in args.wav) if w is not None]
        if not wavs:
            print("给的 wav 都不可用。")
            return 1
    else:
        print(f"录 {args.count} 句，每句 {args.seconds:.0f} 秒。说「希沃希沃」或者随便一句话都行，"
              "三句别用同样的语调，正常说话就好。")
        wavs = [record(args.seconds) for _ in range(args.count)]

    result = voiceprint.enroll(wavs, threshold=args.threshold)
    if not result.get("ok"):
        print("注册失败：" + str(result.get("error")))
        return 1
    print()
    print(f"✓ 用了 {result['count']} 句，句间相似度 {result['pairs'] or '（只有一句）'}")
    if result["weak"]:
        print(f"! 有 {len(result['weak'])} 对低于阈值 {result['threshold']}：{result['weak']}")
        print("  说明录音环境不稳（噪声、距离、音量忽大忽小），建议重录一次。")
    print(f"✓ 模板已存：{result['path']}")
    print(f"✓ 声纹已开启，阈值 {result['threshold']}；管理站「声纹」标签可以再改。")
    if paths.is_packaged():
        print("  下次启动 voxance 就生效（设置 → 应用 → 启动 里打开「voxance 语音待命」，"
              "或从开始菜单启动一次）。")
    else:
        print("  下次启动 voxance 就生效，喊一声试试；被拒时屏幕提示条闪红圈，日志里有相似度。")
    return 0
