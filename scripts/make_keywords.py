"""把唤醒词转成 sherpa-onnx 需要的音素 token。

KWS 不靠文本比对，而是靠拼音音素序列匹配。中文词交给 sherpa-onnx-cli 官方转：

    希沃希沃  ->  x ī w ò x ī w ò @希沃希沃

英文拼写（比如 seewoseewo）官方工具转不了——它会当成拼音去切，然后报
「Can't find token eewoseewo」。所以英文走本脚本自带的读音映射：

    seewoseewo -> s ī w ò s ī w ò @seewoseewo
    seewo      -> s ī w ò          @seewo

为什么是 s 而不是 x：中文「希」的声母是 x（/ɕ/），英文 see 读 /s/。模型按拼音
训练，两边各给一条，说中文和说英文都能命中。表里没登记的英文词退化成逐字母念，
那就得真去拼读了。

用法：
    python scripts/make_keywords.py --phrase 希沃希沃 --phrase seewoseewo
    python scripts/make_keywords.py --phrase 希沃希沃 --model-dir data/sherpa-onnx-kws-...
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = ROOT / "data" / "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"

# 英文拼写 -> 最接近的拼音音素（按中式读法）
LATIN_PRONUNCIATION = {
    "seewo": "s ī w ò",
    "seewoseewo": "s ī w ò s ī w ò",
    "xiwo": "x ī w ò",
    "xiwoxiwo": "x ī w ò x ī w ò",
}

_LATIN_RE = re.compile(r"[A-Za-z0-9 _-]+")


def norm_tag(phrase: str) -> str:
    """英文拼写归一化：去空格/连字符并小写，seewo seewo 与 seewoseewo 视为同一个词。"""
    p = phrase.strip()
    if _LATIN_RE.fullmatch(p):
        return re.sub(r"[\s_-]+", "", p).lower()
    return p


def is_latin(phrase: str) -> bool:
    return bool(_LATIN_RE.fullmatch(phrase.strip()))


def load_vocab(model_dir: Path) -> set[str]:
    tokens = model_dir / "tokens.txt"
    if not tokens.exists():
        return set()
    vocab: set[str] = set()
    for line in tokens.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts:
            vocab.add(parts[0])
    return vocab


def latin_line(phrase: str, vocab: set[str]) -> str | None:
    tag = norm_tag(phrase)
    phones = LATIN_PRONUNCIATION.get(tag)
    toks = phones.split() if phones else list(tag)  # 没登记的词退化成逐字母
    bad = [t for t in toks if vocab and t not in vocab]
    if bad:
        print(f"  ! {phrase}: tokens.txt 里没有 {bad}，跳过")
        return None
    return " ".join(toks) + f" @{tag}"


def run_cli(cn_phrases: list[str], model_dir: Path) -> list[str]:
    """中文部分交给官方 text2token，返回生成的每一行。"""
    exe = shutil.which("sherpa-onnx-cli")
    if not exe:
        print("sherpa-onnx-cli 不可用。先 pip install sherpa-onnx")
        return []
    raw = model_dir / "keywords_raw.txt"
    out = model_dir / "keywords_cn.txt"
    raw.write_text("\n".join(f"{p} @{p}" for p in cn_phrases) + "\n", encoding="utf-8")
    cmd = [exe, "text2token", "--tokens", str(model_dir / "tokens.txt"),
           "--tokens-type", "ppinyin", str(raw), str(out)]
    print("$ " + " ".join(cmd))
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print((res.stderr or res.stdout)[:800])
        return []
    lines = [ln.strip() for ln in out.read_text(encoding="utf-8").splitlines() if ln.strip()]
    out.unlink(missing_ok=True)
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 KWS 唤醒词文件（中文 + 英文拼写）")
    ap.add_argument("--phrase", action="append", required=True, help="唤醒词，可多次")
    ap.add_argument("--model-dir", default=str(DEFAULT_MODEL), help="KWS 模型目录")
    ap.add_argument("--raw-only", action="store_true", help="只写 keywords_raw.txt，不转 token")
    args = ap.parse_args()

    model_dir = Path(args.model_dir).expanduser()
    if not model_dir.is_dir():
        print("目录不存在：" + str(model_dir))
        print("先下载：https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models")
        return 1

    (model_dir / "keywords_raw.txt").write_text(
        "\n".join(f"{p} @{norm_tag(p)}" for p in args.phrase) + "\n", encoding="utf-8")
    if args.raw_only:
        print("已写入 " + str(model_dir / "keywords_raw.txt"))
        return 0

    vocab = load_vocab(model_dir)
    cn = [p for p in args.phrase if not is_latin(p)]
    latin = [p for p in args.phrase if is_latin(p)]

    lines: list[str] = []
    if cn:
        lines += run_cli(cn, model_dir)
    for p in latin:
        ln = latin_line(p, vocab)
        if ln:
            lines.append(ln)

    if not lines:
        print("一条也没生成。")
        return 1

    out = model_dir / "keywords.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("已生成 " + str(out))
    print(out.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
