"""PyInstaller 入口：等价于 `python -m voxance`。

单独一个文件是因为 PyInstaller 需要一个脚本入口，不能直接喂 `-m voxance`。
逻辑全在 `voxance.__main__.run()` 里——它先处理 --enroll-speaker 这类一次性动作，
没有动作才装配并启动助手本体。两个入口共用同一份代码，避免「脚本能跑、exe 不行」。
"""
from __future__ import annotations

import sys

from voxance.__main__ import run

if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
