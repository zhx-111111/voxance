"""python -m voxance 入口。

顺序要紧：DPI 感知和扩展工具要抢在窗口、截图、pyautogui 之前装好，
否则第一帧截图拿到的还是被系统缩放过的坐标。

装进 MSIX 之后这一段还多两件事：把输出接到日志文件（商店版没有控制台），
以及先把可写目录建出来（包目录只读，data/ 落在 %LOCALAPPDATA%）。

另外提供命令行一次性动作（`voxance.exe --enroll-speaker`）：商店版没有 Python，
也没有 scripts\\ 目录，注册声纹这类动作只能从 exe 进来。
"""
from __future__ import annotations

import sys

from . import paths

# 必须在 logging 配置之前：windowed exe 里 sys.stderr 是 None，
# 不先接上文件，之后所有日志和 print 都会掉进黑洞。
_LOG = paths.redirect_output()
paths.ensure_data_dir()

USAGE = """voxance — Windows 中文语音助手

直接运行（不带参数）就是启动助手本体：唤醒词待命 + 全局热键。

命令行动作：
  --client              打开客户端窗口（声纹 / 本机应用路径 / 应用别名）
  --enroll-speaker      注册/测试/清除声纹（等同 scripts/enroll_speaker.py）
  --prepare             预取识别 / 唤醒词 / 声纹模型（商店版首次使用先跑这个）
  --paths               打印运行时实际使用的目录（排障第一条）
  --version             打印版本
  -h, --help            这一页

示例：
  voxance.exe --client
  voxance.exe --prepare
  voxance.exe --enroll-speaker
  voxance.exe --enroll-speaker --test
  voxance.exe --paths
"""


def _dispatch(argv: list[str]) -> int | None:
    """处理命令行一次性动作；没有动作就返回 None，由调用方启动助手本体。"""
    if not argv:
        return None
    head = argv[0].strip().lstrip("-").lower()

    if head in ("h", "help", "?"):
        paths.attach_console()
        print(USAGE)
        return 0

    if head == "version":
        from . import __version__

        paths.attach_console()
        print(f"voxance {__version__}")
        return 0

    if head in ("paths", "where", "info"):
        paths.attach_console()
        for key, value in paths.describe().items():
            print(f"{key:14s} {value}")
        print(f"{'log':14s} {_LOG or '（沿用控制台）'}")
        return 0

    if head == "prepare":
        paths.attach_console()
        from . import prepare

        return prepare.main(argv[1:])

    if head in ("client", "gui", "settings-ui", "ui"):
        from . import client

        return client.main(argv[1:])

    if head in ("enroll-speaker", "enroll_speaker", "enroll"):
        # 交互式动作：先挂回控制台，否则用户看不见「现在说一句」
        paths.attach_console()
        from . import enroll

        return enroll.main(argv[1:])

    paths.attach_console()
    print(f"不认识的参数：{argv[0]}\n", file=sys.stderr)
    print(USAGE, file=sys.stderr)
    return 2


def _boot() -> None:
    """装配：DPI、扩展工具、热词、声纹。必须抢在主循环之前。"""
    from . import display, ext, hotwords, voiceprint

    display.enable_dpi()
    ext.install()
    hotwords.install_wrap()   # 识别结果过一遍热词表（改表不用重启）
    hotwords.cloud_watch()    # 配了云同步就每 45 秒对一次云端热词，网页改完不必重启
    voiceprint.install()      # 声纹：网页开了「只认我」就拦下别人的声音（没开就等于不存在）


def _banner() -> None:
    """打包运行时把关键路径打一行，排障时不用猜用的是哪套目录。"""
    if not paths.is_frozen() and not paths.is_packaged():
        return
    print(f"[voxance] 日志文件：{_LOG or '（沿用控制台）'}", flush=True)
    for key, value in paths.describe().items():
        print(f"[voxance] {key} = {value}", flush=True)
    # 模型是懒加载的：没有也能启动，只是喊不应。商店版装完第一步应该是 --prepare。
    if not any(paths.data_dir().glob("sherpa-onnx-sense-voice*")):
        print("[voxance] 识别模型还没下载，先跑一次 voxance.exe --prepare（约 230MB）", flush=True)


def run(argv: list[str] | None = None) -> int:
    """命令行入口的完整流程：先看有没有一次性动作，没有才启动助手。"""
    args = list(sys.argv[1:] if argv is None else argv)
    code = _dispatch(args)
    if code is not None:
        return code
    _boot()
    from .app import main as _main

    _banner()
    return _main()


if __name__ == "__main__":
    sys.exit(run())
