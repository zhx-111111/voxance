"""安装目录与可写数据目录的判定：源码运行、PyInstaller 冻结、MSIX 打包三种情形。

为什么需要单独一个模块：装进 MSIX 之后**程序目录是只读的**——`data/` 下的
`marks.json`、`macros.json`、声纹模板、模型缓存全都写不进去（Windows 要么把
写入静默重定向到 VirtualStore，要么直接 PermissionError）。所以「往哪儿写」
必须集中一处判断，不能每个模块各自拼 `Path("data/...")` 或
`Path(__file__).parent.parent / "data"`。

优先级（高到低）：

1. `VOXANCE_DATA_DIR`：用户显式指定，永远最优先
2. 打成 MSIX 运行时：`%LOCALAPPDATA%\\voxance\\data`
3. 其他（源码 / 普通 exe）：`<安装根>/data`

安装根（`install_root`）：PyInstaller 冻结时是 exe 所在目录，源码运行时是仓库根。
只读资源（`assets/cloud.json`、`assets/keywords.txt`）走 `resource_dir()`，
它在 onedir 打包后指向 PyInstaller 的 `_internal/`。
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
import sys
from pathlib import Path

APP_DIR_NAME = "voxance"


def is_frozen() -> bool:
    """PyInstaller 打过包：`__file__` 指向临时解包目录，不能用来定位资源。"""
    return bool(getattr(sys, "frozen", False))


def is_packaged() -> bool:
    """是否在 MSIX（应用包）里运行。

    FullTrust 桌面应用被打进 MSIX 后，系统会注入 `APPX_PACKAGE_FAMILY_NAME`、
    `APPX_PACKAGE_IDENTIFIER` 这类环境变量；源码运行和普通 exe 都没有。
    `VOXANCE_PACKAGED=1` 是给测试和手工排障用的开关。
    """
    if os.environ.get("VOXANCE_PACKAGED", "").strip() not in ("", "0"):
        return True
    return bool(os.environ.get("APPX_PACKAGE_FAMILY_NAME"))


def install_root() -> Path:
    """程序所在目录：冻结后在 exe 旁边，源码运行时在仓库根。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    """只读资源目录（`assets/` 就在这里）。

    PyInstaller onedir 会把 datas 放进 `_internal/`，运行时 `sys._MEIPASS` 指着它。
    """
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    return install_root()


def local_app_data() -> Path:
    """`%LOCALAPPDATA%`；非 Windows 或变量缺失时退到 `~/AppData/Local`。"""
    raw = os.environ.get("LOCALAPPDATA", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path(os.path.expanduser("~")) / "AppData" / "Local"


def user_dir() -> Path:
    """这台机器上属于当前用户的可写根目录。"""
    env = os.environ.get("VOXANCE_HOME", "").strip()
    if env:
        return Path(env).expanduser()
    return local_app_data() / APP_DIR_NAME


def data_dir() -> Path:
    """所有可变 JSON、模型缓存、截图的落地目录。"""
    env = os.environ.get("VOXANCE_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    if is_packaged():
        return user_dir() / "data"
    return install_root() / "data"


def log_dir() -> Path:
    env = os.environ.get("VOXANCE_LOG_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    if is_packaged():
        return user_dir() / "logs"
    return data_dir() / "logs"


def _mkdir(path: Path) -> Path:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return path


def ensure_data_dir() -> Path:
    """启动时就建好，省得后面每个写文件的地方各写一次 mkdir。"""
    return _mkdir(data_dir())


def attach_console() -> bool:
    """windowed exe 从命令行启动时，把自己挂回父进程的控制台，让 print 可见。

    打包成无控制台的 exe 之后，`voxance.exe --enroll-speaker` 的提示本来没人看得见
    （stdout 是 None，被 redirect_output 接到了日志文件里）。注册声纹是交互式动作，
    必须能在命令行里看到「请在 3 秒内说一句话」。挂不上就返回 False，退回日志文件。
    """
    if os.name != "nt":
        return False
    try:
        import ctypes

        ATTACH_PARENT_PROCESS = -1
        if not ctypes.windll.kernel32.AttachConsole(ATTACH_PARENT_PROCESS):
            return False
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        return True
    except Exception:
        return False


def redirect_output() -> Path | None:
    """没有控制台时把 stdout/stderr 落到日志文件。

    打包成 windowed exe（或被商店启动）后 `sys.stdout` 是 None，`print` 与
    `logging` 的最后一路输出直接消失——商店版一崩就是「什么都没发生」。
    已经有控制台就什么都不改，返回 None。
    """
    if sys.stdout is not None and sys.stderr is not None:
        return None
    path = _mkdir(log_dir()) / "voxance.log"
    try:
        stream = _RotatingTextStream(path)
    except OSError:
        return None
    if sys.stdout is None:
        sys.stdout = stream  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = stream  # type: ignore[assignment]
    return path



class _RotatingTextStream:
    """把 print 的文本交给 RotatingFileHandler：2 MiB × 5 份，不无限增长。"""

    def __init__(self, path: Path, max_bytes: int = 2 * 1024 * 1024, backups: int = 5) -> None:
        self.handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(message)s"))
        self._pending = ""
        self.encoding = "utf-8"

    def write(self, text: str) -> int:
        self._pending += str(text)
        if "\n" in self._pending:
            self.flush()
        return len(text)

    def flush(self) -> None:
        lines = self._pending.splitlines(keepends=True)
        self._pending = ""
        for line in lines:
            if line.endswith(("\n", "\r")):
                self._emit(line.rstrip("\r\n"))
            else:
                self._pending += line
        self.handler.flush()

    def _emit(self, message: str) -> None:
        record = logging.LogRecord("voxance.stdout", logging.INFO, "", 0, message, (), None)
        self.handler.emit(record)

    def close(self) -> None:
        self.flush()
        if self._pending:
            self._emit(self._pending)
            self._pending = ""
        self.handler.close()

    def writable(self) -> bool:
        return True

def describe() -> dict[str, str]:
    """排障用：启动时打一行，出问题一眼看出用的是哪套目录。"""
    return {
        "frozen": str(is_frozen()),
        "packaged": str(is_packaged()),
        "install_root": str(install_root()),
        "resource_dir": str(resource_dir()),
        "data_dir": str(data_dir()),
        "log_dir": str(log_dir()),
    }
