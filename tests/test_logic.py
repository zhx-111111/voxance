"""纯逻辑单测：不碰麦克风、不碰屏幕、不碰网络。

跑法：python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import commands, dictation, targets  # noqa: E402
from voxance.router import Router, _cn_to_int  # noqa: E402


class TestCommands(unittest.TestCase):
    def test_zh_exact(self):
        hit = commands.match("关闭标签")
        self.assertIsNotNone(hit)
        cmd, times = hit
        self.assertEqual(cmd.value, "ctrl+w")
        self.assertEqual(times, 1)

    def test_repeat_suffix(self):
        hit = commands.match("向下滚 五下")
        self.assertIsNotNone(hit)
        cmd, times = hit
        self.assertEqual(cmd.value, "scroll:1")
        self.assertEqual(times, 5)

    def test_repeat_ignored_without_measure_word(self):
        hit = commands.match("点击 3")
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1], 1)

    def test_unknown(self):
        self.assertIsNone(commands.match("帮我把这个窗口弄好看一点"))

    def test_alias_english(self):
        self.assertIsNotNone(commands.match("close tab"))


class TestDictation(unittest.TestCase):
    def test_snake(self):
        self.assertEqual(dictation.postprocess("下划线 hello world"), "hello_world")

    def test_camel(self):
        self.assertEqual(dictation.postprocess("驼峰 user name"), "userName")

    def test_upper(self):
        self.assertEqual(dictation.postprocess("全大写 hello"), "HELLO")

    def test_toggle_off(self):
        out = dictation.postprocess("全大写 全大写 hello world")
        self.assertIn("world", out)

    def test_punctuation(self):
        self.assertEqual(dictation.postprocess("你好逗号世界"), "你好，世界")

    def test_stop(self):
        self.assertTrue(dictation.is_stop("结束。"))
        self.assertFalse(dictation.is_stop("结束了"))


class TestTargets(unittest.TestCase):
    def test_layout_square(self):
        cols, rows = targets.grid_layout(1920, 1080, 500)
        self.assertGreaterEqual(cols * rows, 500)

    def test_cell_center_first(self):
        x, y = targets.cell_center(1, 5, 4, 1000, 400)
        self.assertEqual(x, 100)
        self.assertEqual(y, 50)

    def test_parse_cn_index(self):
        self.assertEqual(targets.parse_index("一四三"), 143)
        self.assertEqual(targets.parse_index("第 89 格"), 89)


class TestRouter(unittest.TestCase):
    def setUp(self):
        self.r = Router(lambda: ["提交按钮"], "结束")

    def test_mark_hit(self):
        self.assertEqual(self.r.route("提交按钮").kind, "mark_click")

    def test_mark_add(self):
        it = self.r.route("标记 登录按钮")
        self.assertEqual(it.kind, "mark_add")
        self.assertEqual(it.data, "登录按钮")

    def test_command_layer(self):
        self.assertEqual(self.r.route("撤销").kind, "command")

    def test_regex_open(self):
        it = self.r.route("打开记事本")
        self.assertEqual(it.kind, "open")
        self.assertEqual(it.data, "记事本")

    def test_grid_pending(self):
        it = self.r.route("网格")
        self.assertEqual(it.kind, "grid_show")
        self.assertTrue(self.r.awaiting_grid)
        it2 = self.r.route("一四三")
        self.assertEqual(it2.kind, "grid")
        self.assertEqual(it2.data, 143)

    def test_falls_to_llm(self):
        self.assertEqual(self.r.route("把刚才那段整理成表").kind, "llm")

    def test_cn_number(self):
        self.assertEqual(_cn_to_int("十五"), 15)
        self.assertEqual(_cn_to_int("一四三"), 143)


if __name__ == "__main__":
    unittest.main()
