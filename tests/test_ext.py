"""扩展层单测：撤销栈、控件名评分、多屏选屏、装配幂等。不碰屏幕也不碰 UIA。

跑法：python -m unittest tests.test_ext -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import display, ext, uia, undo  # noqa: E402


class TestUndoStack(unittest.TestCase):
    def test_keeps_only_recent(self):
        s = undo.UndoStack(limit=2)
        s.push("a", lambda: None)
        s.push("b", lambda: None)
        s.push("c", lambda: None)
        self.assertEqual(len(s), 2)
        self.assertEqual(s.pop()[0], "c")
        self.assertEqual(s.pop()[0], "b")
        self.assertIsNone(s.pop())

    def test_empty_message_is_honest(self):
        undo.STACK.clear()
        msg, ok = undo.undo_last()
        self.assertFalse(ok)
        self.assertIn("撤不回来", msg)

    def test_undo_runs_reverse(self):
        undo.STACK.clear()
        hits: list[int] = []
        undo.record("移回原位", lambda: hits.append(1))
        msg, ok = undo.undo_last()
        self.assertTrue(ok)
        self.assertEqual(hits, [1])
        self.assertIn("已撤销", msg)

    def test_failure_is_reported(self):
        undo.STACK.clear()

        def boom() -> None:
            raise RuntimeError("nope")

        undo.record("坏动作", boom)
        msg, ok = undo.undo_last()
        self.assertFalse(ok)
        self.assertIn("出错", msg)


class TestUiaScore(unittest.TestCase):
    def test_exact_name(self):
        self.assertEqual(uia.score("开始授课", "开始授课"), 100)

    def test_prefix_beats_contains(self):
        self.assertGreater(uia.score("开始", "开始授课"), uia.score("开始", "重新开始授课"))

    def test_automation_id_weight(self):
        self.assertEqual(uia.score("btnOk", "", "btnOk"), 80)

    def test_unrelated_is_zero(self):
        self.assertEqual(uia.score("开始授课", "结束放映"), 0)

    def test_norm_strips_spaces_and_punct(self):
        self.assertEqual(uia.norm(" 开始-授课。"), "开始授课")

    def test_kind_table_has_both_languages(self):
        self.assertEqual(uia.KINDS["按钮"], "ButtonControl")
        self.assertEqual(uia.KINDS["button"], "ButtonControl")


class TestDisplayPick(unittest.TestCase):
    RECTS = [
        {"left": 0, "top": 0, "width": 3840, "height": 1080},      # mss 的合并区
        {"left": 0, "top": 0, "width": 1920, "height": 1080},
        {"left": 1920, "top": 0, "width": 1920, "height": 1080},
    ]

    def test_left_screen(self):
        self.assertEqual(display.pick(self.RECTS, 100, 100)["left"], 0)

    def test_right_screen(self):
        self.assertEqual(display.pick(self.RECTS, 2000, 500)["left"], 1920)

    def test_unknown_point_falls_back_to_first(self):
        self.assertEqual(display.pick(self.RECTS, 9999, 9999)["left"], 0)

    def test_negative_coords(self):
        rects = [
            {"left": -1920, "top": 0, "width": 3840, "height": 1080},
            {"left": -1920, "top": 0, "width": 1920, "height": 1080},
            {"left": 0, "top": 0, "width": 1920, "height": 1080},
        ]
        self.assertEqual(display.pick(rects, -10, 10)["left"], -1920)

    def test_no_monitors(self):
        m = display.pick([], 0, 0)
        self.assertEqual((m["width"], m["height"]), (1920, 1080))


class TestExtInstall(unittest.TestCase):
    def test_install_is_idempotent(self):
        from voxance import tools

        ext.install()
        ext.install()
        names = [t["function"]["name"] for t in tools.OPENAI_TOOLS]
        self.assertEqual(names.count("click_element"), 1)
        self.assertIn("list_elements", names)
        self.assertIn("undo_last", names)

    def test_dispatch_reaches_extension(self):
        from voxance import tools

        ext.install()
        ext._HANDLERS["_probe"] = lambda args: ("ok", True)
        try:
            self.assertEqual(tools.call("_probe", {}), ("ok", True))
        finally:
            ext._HANDLERS.pop("_probe", None)

    def test_original_tools_still_route(self):
        from voxance import tools

        ext.install()
        text, ok = tools.call("get_clipboard", {})   # Linux 上会失败，但不应抛异常
        self.assertIsInstance(text, str)

    def test_screen_impl_swapped(self):
        from voxance import tools

        ext.install()
        w, h = tools.screen_size()
        self.assertGreater(w, 0)
        self.assertGreater(h, 0)

    def test_open_app_desc_no_longer_hardcoded(self):
        from voxance import tools

        ext.install()
        desc = next(t["function"]["description"]
                    for t in tools.OPENAI_TOOLS if t["function"]["name"] == "open_app")
        self.assertNotIn("浏览器=Edge", desc)
        self.assertIn("不必全称", desc)


if __name__ == "__main__":
    unittest.main()
