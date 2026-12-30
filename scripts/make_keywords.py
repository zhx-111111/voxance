"""把中文唤醒词转成 sherpa-onnx 需要的音素 token。

KWS 不靠文本比对，而是靠拼音音素序列匹配。所以「希沃希沃」必须先转成
keywords.txt 里的一行，形如：

    x ī w ò x ī w ò @希沃希沃

这里优先调 sherpa-onnx-cli text2token；本机没装命令行工具就提示手动命令。
仓库里的 assets/keywords.txt 已经预生成了希沃希沃和希沃，能直接用。

用法：
    python scripts/make_keywords.py --phrase 希沃希沃 --phrase 希沃
    python scripts/make_keywords.py --phrase 希沃希沃 --model-dir data/sherpa-onnx-kws-...
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = ROOT / "data" / "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"


def write_raw(phrases: list[str], model_dir: Path) -> Path:
    raw = model_dir / "keywords_raw.txt"
    raw.write_text("\n".join(f"{p} @{p}" for p in phrases) + "\n", encoding="utf-8")
    return raw


def with_cli(phrases: list[str], model_dir: Path) -> bool:
    exe = shutil.which("sherpa-onnx-cli")
    if not exe:
        return False
    tokens = model_dir / "tokens.txt"
    if not tokens.exists():
        print("缺少 " + str(tokens) + "，先把 KWS 模型解压到 " + str(model_dir))
        return False

    raw = write_raw(phrases, model_dir)
    out = model_dir / "keywords.txt"
    cmd = [exe, "text2token", "--tokens", str(tokens),
           "--tokens-type", "ppinyin", str(raw), str(out)]
    print("$ " + " ".join(cmd))
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print((res.stderr or res.stdout)[:800])
        return False
    print("已生成 " + str(out))
    print(out.read_text(encoding="utf-8")[:400])
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 KWS 唤醒词文件")
    ap.add_argument("--phrase", action="append", required=True, help="中文唤醒词，可多次")
    ap.add_argument("--model-dir", default=str(DEFAULT_MODEL), help="KWS 模型目录")
    ap.add_argument("--raw-only", action="store_true", help="只写 keywords_raw.txt 不转 token")
    args = ap.parse_args()

    model_dir = Path(args.model_dir).expanduser()
    if not model_dir.is_dir():
        print("目录不存在：" + str(model_dir))
        print("先下载：https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models")
        return 1

    raw = write_raw(args.phrase, model_dir)
    print("已写入 " + str(raw))
    if args.raw_only:
        return 0

    if with_cli(args.phrase, model_dir):
        return 0

    print("\nsherpa-onnx-cli 不可用。手动转 token 的命令：")
    print("  pip install sherpa-onnx")
    print("  sherpa-onnx-cli text2token --tokens " + str(model_dir / "tokens.txt") +
          " --tokens-type ppinyin " + str(raw) + " " + str(model_dir / "keywords.txt"))
    return 1


if __name__ == "__main__":
    sys.exit(main())
