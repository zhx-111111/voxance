"""python -m voxance 入口。

顺序要紧：DPI 感知和扩展工具要抢在窗口、截图、pyautogui 之前装好，
否则第一帧截图拿到的还是被系统缩放过的坐标。
"""
from __future__ import annotations

import sys

from . import display, ext, hotwords, voiceprint

display.enable_dpi()
ext.install()
hotwords.install_wrap()   # 识别结果过一遍热词表（改表不用重启）
hotwords.cloud_watch()    # 配了云同步就每 45 秒对一次云端热词，网页改完不必重启
voiceprint.install()         # 声纹：网页开了「只认我」就拦下别人的声音（没开就等于不存在）

from .app import main  # noqa: E402  （装配完成后再起主程序）

if __name__ == "__main__":
    sys.exit(main())
