"""热词表单测：解析、纠正、按 mtime 热更新、出口套壳。不碰麦克风。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import hotwords  # noqa: E402


class TestParse(unittest.TestCase):
    def test_keeps_good_pairs(self):
        t = hotwords.parse({"板中班": "板中板", "希沃白版": "希沃白板"})
        self.assertEqual(t["板中班"], "板中板")
        self.assertEqual(len(t), 2)

    def test_skips_comments_and_junk(self):
        t = hotwords.parse({
            "_说明": "注释不是规则",
            "板中班": "板中板",
            "短": "短键不要",
            "空值": "",
            "不是字符串": 3,
            "一样": "一样",
        })
        self.assertEqual(list(t), ["板中班"])

    def test_caps_rule_count(self):
        raw = {f"错字{i:04d}": f"对字{i:04d}" for i in range(hotwords.MAX_RULES + 20)}
        self.assertEqual(len(hotwords.parse(raw)), hotwords.MAX_RULES)

    def test_non_dict(self):
        self.assertEqual(hotwords.parse([{"a": "b"}]), {})


class TestCorrect(unittest.TestCase):
    RULES = {"板中班": "板中板", "板中版": "板中板", "希沃白版": "希沃白板"}

    def test_hit(self):
        out, hits = hotwords.correct("打开板中班", self.RULES)
        self.assertEqual(out, "打开板中板")
        self.assertTrue(hits)

    def test_miss_returns_original(self):
        out, hits = hotwords.correct("打开剪映", self.RULES)
        self.assertEqual(out, "打开剪映")
        self.assertEqual(hits, [])

    def test_case_insensitive_for_latin(self):
        out, _ = hotwords.correct("open eastnote", {"eastnote": "EasiNote"})
        self.assertEqual(out, "open EasiNote")

    def test_empty(self):
        self.assertEqual(hotwords.correct("", self.RULES), ("", []))
        self.assertEqual(hotwords.correct("随便", {}), ("随便", []))

    def test_long_key_first(self):
        # 长键先替换：不该出现「半截」结果
        rules = {"希沃": "希沃", "希沃白版": "希沃白板"}
        out, _ = hotwords.correct("希沃白版", rules)
        self.assertEqual(out, "希沃白板")


class TestTableCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "hotwords.json"
        self.path.write_text(json.dumps({"板中班": "板中板"}, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_file(self):
        self.assertEqual(hotwords.table(self.path)["板中班"], "板中板")

    def test_reloads_when_mtime_changes(self):
        hotwords.table(self.path)
        time.sleep(0.02)
        self.path.write_text(json.dumps({"板中班": "板中办改了"}, ensure_ascii=False), encoding="utf-8")
        os.utime(self.path, (time.time() + 5, time.time() + 5))
        self.assertEqual(hotwords.table(self.path)["板中班"], "板中办改了")

    def test_missing_file_is_empty(self):
        self.assertEqual(hotwords.table(Path(self.tmp.name) / "nope.json"), {})

    def test_broken_json_does_not_raise(self):
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text("{ not json", encoding="utf-8")
        self.assertIsInstance(hotwords.table(bad), dict)

    def test_apply_uses_env_path(self):
        old = os.environ.get("VOXANCE_HOTWORDS_FILE")
        os.environ["VOXANCE_HOTWORDS_FILE"] = str(self.path)
        hotwords._CACHE.update({"path": "", "mtime": 0.0, "data": {}})
        try:
            self.assertEqual(hotwords.apply("打开板中班"), "打开板中板")
        finally:
            if old is None:
                os.environ.pop("VOXANCE_HOTWORDS_FILE", None)
            else:
                os.environ["VOXANCE_HOTWORDS_FILE"] = old
            hotwords._CACHE.update({"path": "", "mtime": 0.0, "data": {}})


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_ensure_file_writes_defaults_once(self):
        p = Path(self.tmp.name) / "hotwords.json"
        hotwords.ensure_file(p)
        self.assertTrue(p.exists())
        p.write_text(json.dumps({"自定义": "值值"}, ensure_ascii=False), encoding="utf-8")
        hotwords.ensure_file(p)          # 已存在就不覆盖
        self.assertIn("自定义", p.read_text(encoding="utf-8"))

    def test_save_roundtrip(self):
        p = Path(self.tmp.name) / "hotwords.json"
        hotwords.save({"板中班": "板中板", "短": "x"}, p)
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(data, {"板中班": "板中板"})   # 单字键写盘前就被丢掉


class TestWrap(unittest.TestCase):
    def test_install_wrap_is_idempotent(self):
        hotwords.install_wrap()
        hotwords.install_wrap()          # 第二次直接返回，不该重复套壳
        try:
            from voxance import audio
        except Exception:
            self.skipTest("这台机器没装 sounddevice，跳过套壳断言")
        self.assertTrue(getattr(audio.Transcriber.transcribe, "_vx_wrapped", False))


if __name__ == "__main__":
    unittest.main()
