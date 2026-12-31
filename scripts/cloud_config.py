#!/usr/bin/env python
"""把本机的宏 / 标记 / 应用别名和云端「voxance 管理站」对上。

    管理站：https://odnq0enxzm7d.tianacloud.site/web/odnq0enxzm7d/
    数据在：Tiana SQLite 实例 sqlite-l2EjqTMXfMFfCdSnSlaem7Dp 的 kv 表里

用法：

    python scripts/cloud_config.py show              # 云端有哪些键、多少条
    python scripts/cloud_config.py pull              # 云端 -> 本机 data/*.json（先备份）
    python scripts/cloud_config.py push              # 本机 data/*.json -> 云端
    python scripts/cloud_config.py pull --only macros,marks

依赖本机的 Tiana CLI（`npm i -g @tianacloud/cli`）已经登录。CLI 走的是 SQLite
原生连接，遇到 `CONNECT_TLS` 时要按部署 CA 处理，不是网络不通 —— 详见
docs/console.md。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTANCE = "sqlite-l2EjqTMXfMFfCdSnSlaem7Dp"

# kv 键 -> 本机文件（结构完全一致，不需要转换）
FILES = {
    "macros": "macros.json",
    "marks": "marks.json",
    "apps": "apps.json",
    "aliases": "aliases.json",
}


def sql(sql_text: str, instance: str) -> list[dict]:
    """跑一条 SQL，返回行列表（CLI --format json 直接给数组）。"""
    exe = "tiana.exe" if sys.platform.startswith("win") else "tiana"
    cmd = [exe, "sqlite", "shell", instance, "-e", sql_text, "--format", "json"]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (res.stdout or "").strip()
    if res.returncode != 0 or not out.startswith("["):
        tail = (res.stderr or out)[-600:]
        raise SystemExit(f"CLI 执行失败：\n{tail}\n\n"
                         f"如果是 CONNECT_TLS：那是本机不信任数据库 endpoint 的证书，"
                         f"先按 docs/console.md 的 CA 说明处理。")
    try:
        rows = json.loads(out)
    except Exception as e:
        raise SystemExit(f"CLI 输出不是 JSON：{e}\n{out[:300]}")
    return rows if isinstance(rows, list) else []


def sql_single(instance: str, key: str) -> str:
    rows = sql(f"SELECT value FROM kv WHERE key = '{key}'", instance)
    return rows[0]["value"] if rows else "{}"


def cmd_show(instance: str) -> int:
    rows = sql("SELECT key, updated_at FROM kv ORDER BY key", instance)
    if not rows:
        print("云端 kv 表还是空的。")
        return 0
    for r in rows:
        key = r["key"]
        try:
            parsed = json.loads(sql_single(instance, key))
            n = len(parsed) if isinstance(parsed, dict) else "?"
        except Exception:
            n = "?"
        print(f"{key:<10} {str(n):>4} 条  {r.get('updated_at', '')}")
    return 0


def cmd_pull(instance: str, data_dir: Path, only: list[str]) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    for key in only:
        value = sql_single(instance, key)
        try:
            parsed = json.loads(value)
        except Exception:
            print(f"{key}: 云端内容不是合法 JSON，跳过")
            continue
        target = data_dir / FILES[key]
        if target.exists():
            backup = target.with_suffix(f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
            shutil.copy2(target, backup)
            print(f"{key}: 原文件备份到 {backup.name}")
        target.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{key}: 写入 {target.name}（{len(parsed)} 条）")
    print("拉取完成。voxance 要重启才会重新读这些文件。")
    return 0


def cmd_push(instance: str, data_dir: Path, only: list[str]) -> int:
    statements: list[str] = []
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for key in only:
        path = data_dir / FILES[key]
        if not path.exists():
            print(f"{key}: 本机没有 {path.name}，跳过")
            continue
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"{key}: {path.name} 不是合法 JSON（{e}），跳过")
            continue
        value = json.dumps(parsed, ensure_ascii=False).replace("'", "''")
        statements.append(
            "INSERT INTO kv (key, value, updated_at) VALUES "
            f"('{key}', '{value}', '{now}') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;"
        )
        print(f"{key}: 准备上传 {len(parsed)} 条")
    if not statements:
        print("没有可上传的内容。")
        return 1
    tmp = data_dir / f".cloud-push-{int(time.time())}.sql"
    tmp.write_text("\n".join(statements) + "\n", encoding="utf-8")
    try:
        exe = "tiana.exe" if sys.platform.startswith("win") else "tiana"
        res = subprocess.run([exe, "sqlite", "shell", instance, "-f", str(tmp), "--format", "json"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = (res.stdout or "").strip()
        print(out[:400] or "(无输出)")
        if res.returncode != 0:
            print((res.stderr or "")[-600:])
            raise SystemExit("推送失败，看上面的错误。写入结果不明时先在管理站刷新核对，不要直接重推")
    finally:
        tmp.unlink(missing_ok=True)
    print("推送完成。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="和云端 voxance 管理站同步配置")
    ap.add_argument("action", choices=["show", "pull", "push"])
    ap.add_argument("--instance", default=INSTANCE, help="SQLite 实例 ID")
    ap.add_argument("--data-dir", default=str(ROOT / "data"), help="本机 data 目录")
    ap.add_argument("--only", default="", help="只处理这些键，逗号分隔：macros,marks,apps,aliases")
    args = ap.parse_args()

    only = [k.strip() for k in args.only.split(",") if k.strip()] or list(FILES)
    bad = [k for k in only if k not in FILES]
    if bad:
        raise SystemExit(f"不认识的键：{'、'.join(bad)}")

    if args.action == "show":
        return cmd_show(args.instance)
    if args.action == "pull":
        return cmd_pull(args.instance, Path(args.data_dir), only)
    return cmd_push(args.instance, Path(args.data_dir), only)


if __name__ == "__main__":
    raise SystemExit(main())
