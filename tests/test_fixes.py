"""第一批真机 bug 的回归测试（不碰麦克风、不点鼠标、不联网）。

覆盖：
  * 句末标点（SenseVoice 必带「。」）不再让「打开 / 搜索 / 标记」失效
  * 模型层的 save_mark 与语音层的 mark_click 共用同一个 MarkStore
  * 网格窗没有显示环境时快速降级，而不是卡住 8 秒
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import tools  # noqa: E402
from voxance.grid import GridOverlay  # noqa: E402
from voxance.router import Router, strip_tail  # noqa: E402
from voxance.targets import MarkStore  # noqa: E402


class TestRouterPunctuation(unittest.TestCase):
    def setUp(self):
        self.r = Router(lambda: ["提交按钮"])

    def test_strip_tail_basic(self):
        self.assertEqual(strip_tail("打开浏览器。"), "打开浏览器")
        self.assertEqual(strip_tail("  搜一下 天气 ？ "), "搜一下 天气")
        self.assertEqual(strip_tail("向下滚三下…"), "向下滚三下")
        self.assertEqual(strip_tail("「标记」"), "「标记")

    def test_open_with_period(self):
        it = self.r.route("打开浏览器。")
        self.assertEqual(it.kind, "open")
        self.assertEqual(it.data, "浏览器")      # 不能是「浏览器。」

    def test_search_with_period(self):
        it = self.r.route("搜索 苏州天气。")
        self.assertEqual((it.kind, it.data), ("search", "苏州天气"))

    def test_mark_add_with_period(self):
        it = self.r.route("标记 提交按钮。")
        self.assertEqual((it.kind, it.data), ("mark_add", "提交按钮"))

    def test_mark_click_with_period(self):
        it = self.r.route("提交按钮。")
        self.assertEqual((it.kind, it.data), ("mark_click", "提交按钮"))

    def test_grid_index_with_period(self):
        self.r.route("网格")
        it = self.r.route("一四三。")
        self.assertEqual((it.kind, it.data), ("grid", 143))


class TestMarkStoreInjection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = MarkStore(Path(self.tmp.name) / "marks.json")
        tools.set_mark_store(self.store)

    def tearDown(self):
        tools.set_mark_store(None)
        self.tmp.cleanup()

    def test_same_instance(self):
        self.assertIs(tools.mark_store(), self.store)

    def test_saved_mark_visible_to_router(self):
        self.store.add("提交按钮", 11, 22)
        names = tools.call("list_marks", {})[0]
        self.assertIn("提交按钮", names)
        r = Router(lambda: self.store.names())
        self.assertEqual(r.route("提交按钮").kind, "mark_click")

    def test_missing_mark_is_explicit(self):
        text, ok = tools.call("click_mark", {"name": "不存在的"})
        self.assertFalse(ok)
        self.assertIn("没有叫", text)


class TestGridDegrade(unittest.TestCase):
    def test_show_returns_fast_without_display(self):
        g = GridOverlay(cells=100)
        t0 = time.time()
        ok = g.show()
        spent = time.time() - t0
        if ok:
            g.close()
            self.skipTest("这台机器有图形环境，跳过降级用例")
        self.assertLess(spent, 2.0, "没显示环境时不该卡着等窗口")
        self.assertTrue(g.close())

    def test_close_is_idempotent(self):
        g = GridOverlay()
        self.assertTrue(g.close())
        self.assertTrue(g.close())


if __name__ == "__main__":
    unittest.main()
