"""纯逻辑单测：不碰麦克风、不碰屏幕、不碰网络。

跑法：python -m unittest discover -s tests -v
"""
from __future__ import annotations

import faulthandler
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# CI 上如果后面哪一项把线程卡住了，光看日志只会停在那里不动。挂一个看门狗：
# 每 5 分钟把所有线程的栈打到 stderr，日志里就能直接看出卡在哪个测试。
if os.environ.get("CI"):
    faulthandler.dump_traceback_later(300, repeat=True)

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

    def test_triple_click_aliases(self):
        for phrase in ("三击", "点三下", "点三次", "连点三下"):
            hit = commands.match(phrase)
            self.assertIsNotNone(hit, phrase)
            self.assertEqual(hit[0].value, "triple_click:")

    def test_long_press_default_and_seconds(self):
        hit = commands.match("长按")
        self.assertEqual((hit[0].value, hit[1]), ("long_press:", 1))
        self.assertEqual(commands.match("按住不放")[0].value, "long_press:")
        # 「长按两秒」里的数字是时长，不是重复次数
        self.assertEqual(commands.match("长按两秒")[1], 2)
        self.assertEqual(commands.match("长按3秒")[1], 3)

    def test_hover_is_not_a_fixed_command(self):
        # 悬停要靠「移到某个图标」这类带坐标的说法，交给大模型走 move_to，不占固定词
        self.assertIsNone(commands.match("悬停"))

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


class TestApps(unittest.TestCase):
    """默认不硬编码「浏览器=Edge」「白板=希沃白板」，全交给应用索引；用户表可自己钉死。"""

    def setUp(self):
        from voxance import apps

        self.apps = apps

    def test_norm(self):
        self.assertEqual(self.apps.norm(" Seewo-白板 "), "seewo白板")
        self.assertEqual(self.apps.norm("Microsoft Edge"), "microsoftedge")

    def test_expand_env_var(self):
        import os

        os.environ["VOX_TEST_DIR"] = r"C:\x"
        self.assertEqual(self.apps.expand(r"%VOX_TEST_DIR%\a.exe"), r"C:\x\a.exe")
        self.assertEqual(self.apps.expand(r"%NO_SUCH_VAR%\a.exe"), r"%NO_SUCH_VAR%\a.exe")

    def test_looks_like_path(self):
        self.assertTrue(self.apps.looks_like_path(r"C:\a\b.exe"))
        self.assertTrue(self.apps.looks_like_path("%ProgramFiles%\\x\\y.exe"))
        self.assertFalse(self.apps.looks_like_path("msedge"))
        self.assertFalse(self.apps.looks_like_path("microsoft-edge:"))

    def test_no_hardcoded_browser_or_whiteboard(self):
        # 内置别名表里不再有「浏览器 -> Edge」「白板 -> 希沃白板」
        table = self.apps.build_table()
        self.assertNotIn(self.apps.norm("浏览器"), table)
        self.assertNotIn(self.apps.norm("白板"), table)
        self.assertIsNone(self.apps.lookup("浏览器")[0])
        self.assertIsNone(self.apps.lookup("白板")[0])
        self.assertIsNone(self.apps.lookup("打开 浏览器")[0])  # 「打开」前缀由 router 去掉

    def test_user_can_pin_browser_and_whiteboard(self):
        # 想要固定指向就写 data/apps.json，同名说法盖住一切
        table = self.apps.build_table({
            "浏览器": ["microsoft-edge:"],
            "白板": [r"D:\Seewo\EasiNote5\EasiNote5.exe"],
        })
        self.assertEqual(table[self.apps.norm("浏览器")][1], ("microsoft-edge:",))
        self.assertTrue(any("EasiNote" in t for t in table[self.apps.norm("白板")][1]))

    def test_cn_bare_name_never_reaches_shell_start(self):
        # 「白板」这种中文裸名交给 cmd start 只会弹搜索框，必须直接放弃、走索引
        from unittest import mock

        with mock.patch.object(self.apps.subprocess, "run") as run:
            self.assertFalse(self.apps._start_bare("白板", "Windows"))
            run.assert_not_called()
        # 后半段以前直接真调 `cmd /c start notepad`：Windows CI 上会把记事本拉起来、
        # 管道句柄被 GUI 进程继承，communicate 等不到 EOF，整个测试步卡死（被看门狗抓到）。
        # 这里改成只走「shell start 失败」的分支，不再真启任何程序。
        fake = mock.Mock(returncode=1)
        with mock.patch.object(self.apps.subprocess, "run", return_value=fake):
            self.assertFalse(self.apps._start_bare("notepad", "Windows"))

    def test_user_override_wins(self):
        table = self.apps.build_table({"白板": [r"D:\Seewo\EasiNote5\EasiNote5.exe"]})
        label, targets = table[self.apps.norm("白板")]
        self.assertEqual(targets, (r"D:\Seewo\EasiNote5\EasiNote5.exe",))

    def test_launch_uses_first_available_path(self):
        import tempfile

        from unittest import mock

        with tempfile.NamedTemporaryFile(suffix=".exe") as f:
            with mock.patch.object(self.apps, "_start_path", return_value=True) as sp:
                msg, ok = self.apps.launch("白板", {"白板": [f.name]}, plat="Windows")
            self.assertTrue(ok)
            self.assertTrue(msg.startswith("开了"))
            sp.assert_called_once()

    def test_launch_bare_target(self):
        from unittest import mock

        with mock.patch.object(self.apps, "_start_bare", return_value=True):
            msg, ok = self.apps.launch("记事本", {}, plat="Windows")
        self.assertTrue(ok)
        self.assertIn("记事本", msg)

    def test_launch_missing(self):
        from unittest import mock

        with mock.patch.object(self.apps, "_start_bare", return_value=False):
            msg, ok = self.apps.launch("某个不存在的软件", {}, plat="Windows")
        self.assertFalse(ok)
        self.assertIn("apps.json", msg)

    def test_describe_lists_labels(self):
        text = self.apps.describe({})
        self.assertIn("记事本", text)
        # 浏览器 / 白板 不再出现在内置清单里，靠索引找
        self.assertNotIn("Edge", text)
        self.assertNotIn("希沃白板", text)
        self.assertIn("自动查找", text)


class TestHud(unittest.TestCase):
    def test_disabled_is_noop(self):
        from voxance.hud import Hud

        h = Hud(enabled=False)
        h.start()
        h.listen()
        h.think()
        h.done()
        h.error()
        h.hide()
        h.stop()
        self.assertIsNone(h._thread)


if __name__ == "__main__":
    unittest.main()
