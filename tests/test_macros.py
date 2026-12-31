"""快捷多步操作（录制 / 回放 / 间隔档位）的单测 + 路由层对其名字的识别。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import macros  # noqa: E402
from voxance.router import Router  # noqa: E402

STEPS = [{"kind": "cell", "value": 143}, {"kind": "cell", "value": 154}]


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "macros.json"
        self.store = macros.MacroStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_get(self):
        self.store.add("打开板中板", STEPS)
        self.assertEqual(self.store.names(), ["打开板中板"])
        self.assertEqual(self.store.get("打开板中板")["steps"], STEPS)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIn("created", data["打开板中板"])

    def test_space_insensitive(self):
        self.store.add("打开板中板", STEPS)
        self.assertIsNotNone(self.store.get("打开 板中板"))
        self.assertTrue(self.store.remove("打开 板中板"))
        self.assertEqual(self.store.names(), [])

    def test_reload_from_disk(self):
        self.store.add("打开板中板", STEPS)
        again = macros.MacroStore(self.path)
        self.assertEqual(again.get("打开板中板")["steps"], STEPS)

    def test_empty_steps_rejected(self):
        self.store.add("空的", [])
        self.assertEqual(self.store.names(), [])

    def test_bad_kind_filtered(self):
        self.store.add("怪步骤", [{"kind": "cell", "value": 1}, {"kind": "??", "value": 2}])
        self.assertEqual(len(self.store.get("怪步骤")["steps"]), 1)


class TestReplay(unittest.TestCase):
    def test_order_and_count(self):
        calls = []
        sleeps = []
        done = macros.replay(
            STEPS,
            cell=lambda i: calls.append(("cell", i)),
            mark=lambda n: calls.append(("mark", n)),
            move=lambda i: calls.append(("move", i)),
            pause=0.25,
            sleep=lambda s: sleeps.append(s),
        )
        self.assertEqual(done, 2)
        self.assertEqual(calls, [("cell", 143), ("cell", 154)])
        # 只在两步之间等一次
        self.assertEqual(sleeps, [0.25])

    def test_mark_step(self):
        calls = []
        macros.replay([{"kind": "mark", "value": "提交"}],
                      cell=lambda i: calls.append(("cell", i)),
                      mark=lambda n: calls.append(("mark", n)),
                      move=lambda i: calls.append(("move", i)), sleep=lambda s: None)
        self.assertEqual(calls, [("mark", "提交")])

    def test_stops_on_error(self):
        calls = []

        def cell(i):
            if i == 999:
                raise RuntimeError("点空了")
            calls.append(i)

        done = macros.replay(
            [{"kind": "cell", "value": 143}, {"kind": "cell", "value": 999},
             {"kind": "cell", "value": 200}],
            cell=cell, mark=lambda n: None, move=lambda i: None, sleep=lambda s: None,
        )
        self.assertEqual(done, 1)
        self.assertEqual(calls, [143])


class TestRouterMacros(unittest.TestCase):
    def setUp(self):
        self.r = Router(mark_names=lambda: ["提交"], macro_names=lambda: ["打开板中板"])

    def test_macro_name_wins(self):
        intent = self.r.route("打开板中板。")
        self.assertEqual(intent.kind, "macro")
        self.assertEqual(intent.data, "打开板中板")

    def test_macro_before_grid_number(self):
        self.r.route("网格")          # 进入等编号状态
        intent = self.r.route("打开板中板")
        self.assertEqual(intent.kind, "macro")

    def test_record_phrases(self):
        self.assertEqual(self.r.route("开始录制。").kind, "macro_record_start")
        self.assertEqual(self.r.route("结束录制").kind, "macro_record_stop")

    def test_unknown_name_still_llm(self):
        self.assertEqual(self.r.route("把这两个步骤存成宏").kind, "llm")


class TestRecordingBuffer(unittest.TestCase):
    """录制动作的最小语义：只追加，未在录制时不动。"""

    class Fake:
        def __init__(self):
            self._recording = None
            self.steps = []

        def record(self, kind, value):
            if self._recording is None:
                return
            self._recording.append({"kind": kind, "value": value})

    def test_no_record_noop(self):
        f = self.Fake()
        f.record("cell", 143)
        self.assertEqual(f.steps, [])

    def test_record_collects(self):
        f = self.Fake()
        f._recording = []
        f.record("cell", 143)
        f.record("cell", 154)
        self.assertEqual([s["value"] for s in f._recording], [143, 154])


class TestPause(unittest.TestCase):
    """间隔只认 0.1 / 0.25 两档，别的值一律回到 0.25。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = macros.MacroStore(Path(self.tmp.name) / "macros.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_is_quarter(self):
        self.store.add("两步", STEPS)
        self.assertEqual(self.store.get("两步")["pause"], 0.25)

    def test_fast_tier_roundtrip(self):
        self.store.add("快两步", STEPS, 0.1)
        self.assertEqual(self.store.pause_of("快两步"), 0.1)
        data = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertEqual(data["快两步"]["pause"], 0.1)

    def test_stray_value_falls_back(self):
        self.assertEqual(macros.clean_pause(0.15), 0.25)
        self.assertEqual(macros.clean_pause("abc"), 0.25)
        self.assertEqual(macros.clean_pause(None, 0.1), 0.1)

    def test_set_pause(self):
        self.store.add("改档", STEPS)
        self.assertTrue(self.store.set_pause("改 档", 0.1))
        self.assertEqual(self.store.pause_of("改档"), 0.1)
        self.assertFalse(self.store.set_pause("没这条", 0.1))

    def test_replay_uses_given_pause(self):
        slept = []
        macros.replay(STEPS, lambda i: None, lambda n: None, lambda i: None,
                      pause=0.1, sleep=slept.append)
        self.assertEqual(slept, [0.1])

    def test_replay_without_pause_does_not_sleep(self):
        slept = []
        macros.replay(STEPS, lambda i: None, lambda n: None, lambda i: None,
                      pause=0.0, sleep=slept.append)
        self.assertEqual(slept, [])


if __name__ == "__main__":
    unittest.main()
