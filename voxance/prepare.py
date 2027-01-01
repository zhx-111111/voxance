"""把运行需要的模型提前下好（商店版尤其需要这一步）。

MSIX 包体里不带模型：识别模型约 230MB、声纹模型约 27MB，全塞进包里会把安装包
做到几百 MB，审核和安装体验都吃亏。程序本身是懒加载的——模型没下也能启动，只是
喊不应。所以给一个显式命令，把「要等多久」变成看得见的进度：

    voxance.exe --prepare            # 识别 + 唤醒词 + 声纹，一次下全
    voxance.exe --prepare --asr-only # 只下识别与唤醒词（声纹按需）
    voxance.exe --prepare --check    # 只检查，不下载

源码运行等价于 `python -m voxance --prepare`。
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Callable


def _size(target) -> str:
    p = Path(target)
    try:
        if p.is_file():
            return f"{p.stat().st_size / 1e6:.0f}MB"
        total = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        return f"{total / 1e6:.0f}MB"
    except OSError:
        return "?"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voxance --prepare", description="预取识别 / 唤醒词 / 声纹模型")
    ap.add_argument("--asr-only", action="store_true", help="跳出声纹模型（约 27MB）")
    ap.add_argument("--check", action="store_true", help="只报告状态，不下载")
    args = ap.parse_args(argv)

    from . import models, paths

    data = paths.ensure_data_dir()
    print(f"数据目录：{data}")
    print(f"打包运行：{paths.is_packaged()}\n")

    # (标签, 下载函数, 判断是否已就绪, 落地位置)
    items: list[tuple[str, Callable[[], object], Callable[[], bool], Path]] = [
        (
            "识别 SenseVoice（约 230MB）",
            lambda: models.ensure_sherpa_model("sensevoice", data),
            lambda: (data / models.SENSEVOICE_DIR).is_dir(),
            data / models.SENSEVOICE_DIR,
        ),
        (
            "唤醒词 KWS（几 MB）",
            lambda: models.ensure_kws_model(data / models.KWS_DIR),
            lambda: (data / models.KWS_DIR).is_dir(),
            data / models.KWS_DIR,
        ),
    ]

    if not args.asr_only:
        from . import voiceprint

        items.append(
            (
                "声纹 CAM++（约 27MB）",
                voiceprint.ensure_model,
                lambda: voiceprint.model_path().is_file(),
                voiceprint.model_path(),
            )
        )

    missing = 0
    for label, fetch, ready, where in items:
        if args.check:
            ok = ready()
            print(f"[{'已就绪' if ok else '缺失  '}] {label}  -> {where}")
            missing += 0 if ok else 1
            continue

        print(f"[下载中] {label}", flush=True)
        started = time.time()
        try:
            got = fetch()
        except Exception as e:  # 单个模型失败不该把整个流程带走
            print(f"         失败：{e}")
            missing += 1
            continue
        if got is None:
            print(f"         没下下来（网络受限？）。可手动下载放到 {where} 再 --check 一次。")
            missing += 1
        else:
            print(f"         就绪 {got}（{_size(got)}，用时 {time.time() - started:.0f}s）")

    if args.check:
        print(f"\n还缺 {missing} 项。跑 `voxance --prepare` 补齐。" if missing else "\n全部就绪。")
        return 0 if missing == 0 else 1

    print("\n完成。" + ("有项目失败，见上面的提示。" if missing else "现在可以喊「希沃希沃」了。"))
    return 0 if missing == 0 else 1
