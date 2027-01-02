"""冻结产物体检：确认 PyInstaller 包里真的收进了 voxance 的每个模块。

为什么需要这一步：PyInstaller 分析到有语法错误的模块时会跳过它、只留一条警告，
构建照样「成功」，出出来的 exe 一启动就是 ModuleNotFoundError。2027-01 的
0.1.0–0.1.5 五个商店包全部漏掉了 app / llm / wake / grid / hud / macros / router，
就是这个原因。这里在打包后直接读 exe 里的 PYZ 目录，和源码模块清单逐一比对。

用法：
    python scripts/verify_bundle.py build/dist/voxance/voxance.exe
返回码：全部齐全 0；缺任何一个 1（并打印缺哪个）。
"""
from __future__ import annotations

import marshal
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "voxance"


def pyz_modules(exe: Path) -> set[str]:
    """读出 PyInstaller 归档（PYZ）里的模块名集合。"""
    data = exe.read_bytes()
    idx = data.find(b"PYZ\x00")
    if idx < 0:
        raise SystemExit(f"{exe} 里找不到 PYZ 归档，可能不是 PyInstaller 产物")
    blob = data[idx:]
    toc_offset = struct.unpack("!i", blob[8:12])[0]
    toc = marshal.loads(blob[toc_offset:])
    return {entry[0] for entry in toc if isinstance(entry, tuple)}


def source_modules() -> set[str]:
    """源码里应该有、而且必须被冻结进去的模块（跳过 __init__/__main__）。"""
    names = set()
    for path in PKG.rglob("*.py"):
        if path.stem in {"__init__", "__main__"}:
            continue
        relative = path.relative_to(ROOT).with_suffix("")
        names.add(".".join(relative.parts))
    return names


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    exe = Path(argv[1])
    if not exe.exists():
        print(f"找不到 {exe}")
        return 2

    have = pyz_modules(exe)
    want = source_modules()
    missing = sorted(want - have)
    print(f"包内 voxance 模块 {len(have & want)}/{len(want)}")
    if missing:
        print("缺这些模块（打包分析时被跳过了，exe 启动会崩）：")
        for name in missing:
            print("  - " + name)
        print("\n常见原因：该模块或它导入的模块有语法错误。先跑 python -m compileall voxance")
        return 1
    print("模块齐全，冻结产物包含全部业务代码")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
