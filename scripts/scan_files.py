#!/usr/bin/env python
"""手动初始化文件索引：扫桌面 / 文档 / 下载，落盘 data/files-index.json。

    python scripts/scan_files.py            # 扫一遍并保存
    python scripts/scan_files.py --show 20  # 只看前 20 条，不写盘
    python scripts/scan_files.py --days 30  # 只看最近 30 天改过的
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import fileindex  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="建立文件索引")
    ap.add_argument("--show", type=int, default=0, help="只显示 N 条，不写盘")
    ap.add_argument("--days", type=int, default=0, help="只要最近 N 天修改过的")
    args = ap.parse_args()

    dirs = fileindex.default_dirs()
    if not dirs:
        print("桌面/文档/下载都不存在（不是 Windows？）。索引未改动。")
        return 1
    print("扫这些目录：" + "、".join(str(d) for d in dirs))
    t0 = time.time()
    entries = fileindex.scan(dirs)
    if args.days > 0:
        edge = time.time() - args.days * 86400
        entries = [e for e in entries if e.get("mtime", 0) >= edge]
    if not entries:
        print("没扫到文档。索引未改动。")
        return 1
    cost = time.time() - t0
    if args.show:
        for e in sorted(entries, key=lambda r: r.get("mtime", 0), reverse=True)[: args.show]:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(e["mtime"]))
            print(f"{when}  {e['name']}  ->  {e['path']}")
        print(f"共 {len(entries)} 条，耗时 {cost:.1f}s（未写盘）")
        return 0
    path = fileindex.save(entries)
    print(f"共 {len(entries)} 条，耗时 {cost:.1f}s，已写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
