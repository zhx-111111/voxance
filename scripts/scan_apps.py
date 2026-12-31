#!/usr/bin/env python
"""扫一遍这台机器的已安装应用，生成 data/apps-index.json。

通常不用手动跑——第一次说到没登记过的应用名时会自动扫一次。
想提前初始化、或者刚装完新软件想刷新，就跑：

    python scripts/scan_apps.py
    python scripts/scan_apps.py --show 30      # 顺便列出前 30 条
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import index  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="扫描已安装应用（开始菜单 + 商店应用 + 卸载注册表）")
    ap.add_argument("--show", type=int, default=0, help="打印前 N 条结果")
    ap.add_argument("--path", default=str(index.INDEX_PATH), help="索引文件位置")
    args = ap.parse_args()

    entries = index.scan()
    if not entries:
        print("没扫到东西（不是 Windows？）。索引文件未改动。")
        return 1

    out = index.save(entries, Path(args.path))
    print(f"扫到 {len(entries)} 个应用，已写入 {out}")
    if args.show:
        for e in entries[: args.show]:
            print(f"  {e['label']}  [{e['kind']}]  {e['target']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
