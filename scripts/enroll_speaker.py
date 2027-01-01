"""注册声纹（命令行薄壳）。

实现已经挪到 `voxance/enroll.py`，这样装成 MSIX 的商店版能用同一个入口：

    voxance.exe --enroll-speaker

源码运行时照旧可以跑这个脚本：

    python scripts/enroll_speaker.py              # 录三句，注册
    python scripts/enroll_speaker.py --test       # 录一句，只打分
    python scripts/enroll_speaker.py --clear      # 删掉模板（换人/换麦克风）
    python scripts/enroll_speaker.py --wav a.wav  # 从文件注册，不占麦克风
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance.enroll import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
