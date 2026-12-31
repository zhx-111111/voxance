"""文件索引的单测：不碰真硬盘，用手造的表验证匹配与时间偏好。"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import fileindex  # noqa: E402

now = int(time.time())
FAKE = [
    {"name": "第三章 三角函数 课件.pptx", "path": r"C:\Users\a\Desktop\第三章 三角函数 课件.pptx",
     "mtime": now - 30 * 86400, "size": 100, "root": "Desktop"},
    {"name": "三角函数 练习.docx", "path": r"C:\Users\a\Documents\三角函数 练习.docx",
     "mtime": now - 86400, "size": 200, "root": "Documents"},
    {"name": "三角函数 课件（新版）.pptx", "path": r"C:\Users\a\Documents\三角函数 课件（新版）.pptx",
     "mtime": now - 3600, "size": 300, "root": "Documents"},
    {"name": "实验报告.pdf", "path": r"C:\Users\a\Downloads\实验报告.pdf",
     "mtime": now - 600, "size": 400, "root": "Downloads"},
]


class TestNormalize(unittest.TestCase):
    def test_strip_ext_and_space(self):
        self.assertEqual(fileindex.norm("三角函数 练习.docx"), "三角函数练习")
        self.assertEqual(fileindex.norm("课件(1).PPTX"), "课件1")

    def test_clean_query(self):
        self.assertEqual(fileindex.clean_query("最新的课件"), "课件")
        self.assertEqual(fileindex.clean_query("那个报告").strip(), "报告")


class TestSearch(unittest.TestCase):
    def test_partial_name(self):
        hits = fileindex.search("三角函数", FAKE)
        self.assertTrue(hits)
        self.assertGreaterEqual(len(hits), 2)
        self.assertTrue(all("三角函数" in h["name"] for h in hits))

    def test_recent_first(self):
        hits = fileindex.search("最新的三角函数课件", FAKE)
        self.assertTrue(hits)
        # 最新的课件（1 小时前）应该排在 30 天前的前面
        self.assertIn("新版", hits[0]["name"])

    def test_recent_report(self):
        hit = fileindex.find_best("最新的报告", FAKE)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["name"], "实验报告.pdf")

    def test_unique_best(self):
        hit = fileindex.find_best("实验报告", FAKE)
        self.assertEqual(hit["name"], "实验报告.pdf")

    def test_ambiguous_returns_none(self):
        # 两份「三角函数 课件」都很像，不该瞎挑
        self.assertIsNone(fileindex.find_best("三角函数课件", FAKE))

    def test_nothing(self):
        self.assertEqual(fileindex.search("线性代数期末", FAKE), [])
        self.assertIsNone(fileindex.find_best("线性代数期末", FAKE))

    def test_subsequence(self):
        hits = fileindex.search("三函课", FAKE)
        self.assertTrue(hits)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "files-index.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_load(self):
        fileindex.save(FAKE, self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["count"], len(FAKE))
        self.assertEqual(len(fileindex.load(self.path)), len(FAKE))
        # 存的时候按 mtime 倒序
        self.assertEqual(fileindex.load(self.path)[0]["name"], "实验报告.pdf")

    def test_ensure_prefers_cache(self):
        fileindex.save(FAKE, self.path)
        with mock.patch.object(fileindex, "scan", side_effect=AssertionError("不该重扫")):
            self.assertEqual(len(fileindex.ensure(self.path)), len(FAKE))

    def test_open_missing_file(self):
        msg, ok = fileindex.open_path(str(self.path / "不存在.pdf"))
        self.assertFalse(ok)
        self.assertIn("不在了", msg)


if __name__ == "__main__":
    unittest.main()
