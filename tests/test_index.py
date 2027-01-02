"""应用索引的单元测试：不扫真机器，用手造的表验证匹配规则。

关键行为：
  * 非全称能命中（「白板」→「希沃白板5」，「剪映」→「剪映专业版」）
  * 多家并列时不乱猜，返回候选让上层问
  * 缓存优先：已有 apps-index.json 时不重复扫描
  * 别名表没命中时，apps.launch 真的会落到索引上
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import apps, index  # noqa: E402

FAKE = [
    {"label": "希沃白板5", "kind": "lnk", "target": r"C:\Seewo\EasiNote5.lnk", "source": "startmenu"},
    {"label": "剪映专业版", "kind": "exe", "target": r"C:\Apps\JianyingPro.exe", "source": "registry"},
    {"label": "Google Chrome", "kind": "lnk", "target": r"C:\Chrome.lnk", "source": "startmenu"},
    {"label": "记事本", "kind": "uwp", "target": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App", "source": "startapps"},
    {"label": "Windows 记事本", "kind": "uwp", "target": "Microsoft.WindowsNotepad_x!App", "source": "startapps"},
]


class TestNormalize(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(index.norm("Google Chrome"), "googlechrome")
        self.assertEqual(index.norm("希沃白板（5）"), "希沃白板5")
        self.assertEqual(index.norm("剪映专业版 (64 位)"), "剪映专业版")

    def test_score(self):
        self.assertEqual(index._score("剪映", "剪映专业版") > 0, True)
        self.assertEqual(index._score("希沃白板5", "希沃白板5"), 100)
        self.assertEqual(index._score("白板", "希沃白板5") > 0, True)
        self.assertEqual(index._score("白板", "Google Chrome"), 0)


class TestResolve(unittest.TestCase):
    def test_partial_name_hits(self):
        hit, _ = index.resolve("白板", FAKE)
        self.assertEqual(hit["label"], "希沃白板5")

    def test_partial_english(self):
        hit, _ = index.resolve("chrome", FAKE)
        self.assertEqual(hit["label"], "Google Chrome")

    def test_ambiguous_returns_candidates(self):
        hit, cands = index.resolve("记事本", FAKE)
        labels = [c["label"] for c in cands]
        self.assertIn("记事本", labels)
        # 两个都是「记事本」，应该并列而不是瞎挑一个
        if hit is not None:
            self.assertIn(hit["label"], ("记事本", "Windows 记事本"))

    def test_subsequence(self):
        hit, _ = index.resolve("希白", FAKE)
        self.assertEqual(hit["label"], "希沃白板5")

    def test_unknown(self):
        hit, cands = index.resolve("完全不存在的软件", FAKE)
        self.assertIsNone(hit)
        self.assertEqual(cands, [])


class TestCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "apps-index.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_and_load(self):
        index.save(FAKE, self.path)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["count"], len(FAKE))
        self.assertEqual(len(index.load(self.path)), len(FAKE))

    def test_ensure_prefers_cache(self):
        index.save(FAKE, self.path)
        with mock.patch.object(index, "scan", side_effect=AssertionError("不该重新扫")):
            entries = index.ensure(self.path)
        self.assertEqual(len(entries), len(FAKE))


class TestLaunchFallsBackToIndex(unittest.TestCase):
    def test_unknown_name_uses_index(self):
        started = []
        with mock.patch.object(index, "ensure", return_value=FAKE), \
             mock.patch.object(index, "start", lambda e, plat=None: (started.append(e["label"]) or ("开了X", True))):
            _msg, ok = apps.launch("剪映", user={}, plat="Linux")
        self.assertTrue(ok)
        self.assertEqual(started, ["剪映专业版"])

    def test_ambiguous_tells_user_candidates(self):
        # 必须把「直接启动」也钉死成失败：Windows 上真去起「记事本」会成功，
        # 于是永远走不到索引回退，还会留一个 notepad 进程拖住 CI。
        with mock.patch.object(index, "ensure", return_value=FAKE), \
             mock.patch.object(index, "start", return_value=("没启动", False)), \
             mock.patch.object(apps, "_start_bare", return_value=False), \
             mock.patch.object(apps, "_start_shell", return_value=False), \
             mock.patch.object(apps, "_start_path", return_value=False):
            msg, ok = apps.launch("记事本", user={}, plat="Linux")
        self.assertIn("机器上装的有", msg)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
