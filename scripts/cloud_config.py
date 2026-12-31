#!/usr/bin/env python
"""在命令行和云端配置对一次账（网页管理站是同一个后端，两边永远同一份）。

    管理站：https://odnq0enxzm7d.tianacloud.site/web/odnq0enxzm7d/
    后端  ：https://ep-4qjbr7x7szn9mr0tmt79wnpsbs.ep.tianacloud.com
    数据  ：Tiana SQLite 实例 sqlite-l2EjqTMXfMFfCdSnSlaem7Dp 的 kv 表

用法：

    python scripts/cloud_config.py show              # 云端有哪些键、多少条
    python scripts/cloud_config.py pull              # 云端 -> 本机 data/*.json（先备份）
    python scripts/cloud_config.py push              # 本机 data/*.json -> 云端
    python scripts/cloud_config.py pull --force      # 不看时间，一律覆盖
    python scripts/cloud_config.py pull --only macros,marks

地址和令牌从 .env 读（不存在就拿环境变量）：

    VOXANCE_SYNC_URL=https://ep-4qjbr7x7szn9mr0tmt79wnpsbs.ep.tianacloud.com
    VOXANCE_SYNC_GATE=<后端实例的 Function Token，网关准入用>
    VOXANCE_SYNC_TOKEN=<云端 SYNC_TOKEN 里那个值，业务层用>

voxance 主程序用的是同一套逻辑（voxance/cloud.py），本脚本只是手工对账的入口。
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from voxance import cloud as cloudmod  # noqa: E402
from voxance.config import Config  # noqa: E402


def build(cfg: Config) -> cloudmod.Cloud:
    c = cloudmod.Cloud(cfg.sync_url, cfg.sync_token, cfg.data_dir, gate=cfg.sync_gate)
    if not c.enabled:
        sys.exit("还没配 VOXANCE_SYNC_URL / VOXANCE_SYNC_TOKEN，见 .env.example")
    return c


def cmd_show(c: cloudmod.Cloud) -> None:
    data = c.fetch()
    items = data.get("items") or {}
    print(f"云端 updated_at：{data.get('updated_at') or '（空）'}")
    for key in cloudmod.KEYS:
        v = items.get(key)
        print(f"  {key:8} {'缺' if v is None else str(len(v)) + ' 条'}")
    state = c._state()  # noqa: SLF001 只是看一眼上次对齐时间
    print(f"上次同步：{state.get('last_sync') or '从未'}")


def cmd_pull(c: cloudmod.Cloud, only: list[str], force: bool) -> None:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = c.data_dir / f"backup-{stamp}"
    backup.mkdir(parents=True, exist_ok=True)
    for key in cloudmod.KEYS:
        path = c.data_dir / cloudmod.FILES[key]
        if path.exists():
            shutil.copy2(path, backup / path.name)
    if c.state_file.exists():
        shutil.copy2(c.state_file, backup / c.state_file.name)

    if only:
        # 只想拉某几个键：直接取一次，手工挑着落盘
        data = c.fetch()
        items = data.get("items") or {}
        for key in only:
            if key in items and isinstance(items[key], (dict, list)):
                c._write_local(key, items[key])  # noqa: SLF001
        c._save_state(remote_updated_at=str(data.get("updated_at") or ""))  # noqa: SLF001
        changed = [k for k in only if k in items]
    else:
        changed = c.pull(force=force)
    print("备份在" + str(backup))
    print("覆盖：" + ("、".join(changed) if changed else "没有（云端不比本机新）"))


def cmd_push(c: cloudmod.Cloud) -> None:
    data = c.push()
    print("已上传：" + "、".join(data.get("saved") or []))
    print("云端 updated_at：" + str(data.get("updated_at")))


def main() -> None:
    ap = argparse.ArgumentParser(description="voxance 配置云同步")
    ap.add_argument("action", choices=["show", "pull", "push"])
    ap.add_argument("--only", default="", help="只处理这些键，逗号分隔：macros,marks,apps,aliases")
    ap.add_argument("--force", action="store_true", help="拉取时不比较时间，直接覆盖")
    args = ap.parse_args()

    cfg = Config.from_env()
    c = build(cfg)
    only = [k.strip() for k in args.only.split(",") if k.strip()]
    bad = [k for k in only if k not in cloudmod.KEYS]
    if bad:
        sys.exit("不认识的键：" + "、".join(bad))

    if args.action == "show":
        cmd_show(c)
    elif args.action == "pull":
        cmd_pull(c, only, args.force)
    else:
        cmd_push(c)


if __name__ == "__main__":
    main()
