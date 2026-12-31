"""唤醒词文件的约束：只放两条四音节词，音素前缀要区分中英文。

为什么单独一个文件：test_logic.py 刻意不 import voxance.wake（一 import 就会拉
sounddevice，没声卡的机器上直接报错）。这里只读文本，谁都能跑。
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYWORDS = ROOT / "assets" / "keywords.txt"


def lines() -> list[str]:
    if not KEYWORDS.exists():
        return []
    return [ln.strip() for ln in KEYWORDS.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


class TestBundledKeywords(unittest.TestCase):
    def test_exactly_two(self):
        self.assertEqual(len(lines()), 2, "只保留「希沃希沃」「seewoseewo」，别再放单音节词")

    def test_tags(self):
        self.assertEqual([ln.rsplit("@", 1)[-1] for ln in lines()],
                         ["希沃希沃", "seewoseewo"])

    def test_phonemes_distinguish_cn_en(self):
        ph = {ln.rsplit("@", 1)[-1]: ln.rsplit("@", 1)[0].split() for ln in lines()}
        self.assertEqual(ph["希沃希沃"][0], "x")     # 中文「希」声母 /ɕ/
        self.assertEqual(ph["seewoseewo"][0], "s")   # 英文 see 读 /s/
        # 四个音节 = 八个音素（x ī w ò x ī w ò），两条长度必须一样
        self.assertEqual(len(ph["希沃希沃"]), 8)
        self.assertEqual(len(ph["seewoseewo"]), 8)
        self.assertEqual(ph["希沃希沃"], "x ī w ò x ī w ò".split())
        self.assertEqual(ph["seewoseewo"], "s ī w ò s ī w ò".split())


if __name__ == "__main__":
    unittest.main()
