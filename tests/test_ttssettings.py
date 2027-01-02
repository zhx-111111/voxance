"""ttssettings 的纯逻辑：默认值、脏值回落、局部保存、环境变量路径。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from voxance import ttssettings


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.file = self.dir / "tts.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, data: object) -> None:
        self.file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class TestSettings(Base):
    def test_missing_file_is_defaults(self) -> None:
        st = ttssettings.settings(self.file)
        self.assertTrue(st["enabled"])
        self.assertEqual(st["rate"], ttssettings.DEFAULT_RATE)
        self.assertEqual(st["voice"], ttssettings.DEFAULT_VOICE_ZH)
        self.assertTrue(st["voice_is_default"])

    def test_english_default_voice(self) -> None:
        self.assertEqual(ttssettings.settings(self.file, lang="en")["voice"],
                         ttssettings.DEFAULT_VOICE_EN)

    def test_file_values_win_over_defaults(self) -> None:
        self.write({"enabled": False, "rate": 260, "voice": "Xiaoxiao"})
        st = ttssettings.settings(self.file)
        self.assertFalse(st["enabled"])
        self.assertEqual(st["rate"], 260)
        self.assertEqual(st["voice"], "Xiaoxiao")
        self.assertFalse(st["voice_is_default"])

    def test_rate_is_clamped(self) -> None:
        self.write({"rate": 9999})
        self.assertEqual(ttssettings.settings(self.file)["rate"], ttssettings.MAX_RATE)
        self.write({"rate": 1})
        self.assertEqual(ttssettings.settings(self.file)["rate"], ttssettings.MIN_RATE)

    def test_dirty_json_falls_back(self) -> None:
        self.file.write_text("{不是 json", encoding="utf-8")
        st = ttssettings.settings(self.file)
        self.assertTrue(st["enabled"])
        self.assertEqual(st["rate"], ttssettings.DEFAULT_RATE)

    def test_string_bools(self) -> None:
        for raw, want in (("true", True), ("off", False), ("yes", True), ("0", False)):
            self.write({"enabled": raw})
            self.assertEqual(ttssettings.settings(self.file)["enabled"], want, raw)

    def test_list_payload_is_ignored(self) -> None:
        self.write([1, 2, 3])
        self.assertTrue(ttssettings.settings(self.file)["enabled"])


class TestSave(Base):
    def test_partial_save_keeps_others(self) -> None:
        self.write({"enabled": True, "voice": "Yaoyao", "rate": 180})
        ttssettings.set_all(rate=240, path=self.file)
        st = ttssettings.settings(self.file)
        self.assertEqual(st["voice"], "Yaoyao")
        self.assertEqual(st["rate"], 240)

    def test_save_creates_parent_dir(self) -> None:
        deep = self.dir / "a" / "b" / "tts.json"
        ttssettings.save(deep, enabled=False)
        self.assertTrue(deep.exists())

    def test_set_all_clamps_and_trims(self) -> None:
        st = ttssettings.set_all(enabled=False, rate=9999, voice="  Huihui  ", path=self.file)
        self.assertFalse(st["enabled"])
        self.assertEqual(st["rate"], ttssettings.MAX_RATE)
        self.assertEqual(st["voice"], "Huihui")

    def test_set_all_without_fields_does_not_write(self) -> None:
        ttssettings.set_all(path=self.file)
        self.assertFalse(self.file.exists())

    def test_written_file_is_json_with_chinese(self) -> None:
        ttssettings.set_all(voice="晓晓", path=self.file)
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("晓晓", text)


class TestFileLocation(unittest.TestCase):
    def test_env_override(self) -> None:
        with mock.patch.dict(os.environ, {"VOXANCE_TTS_FILE": "/tmp/xxx-tts.json"}):
            self.assertEqual(ttssettings.file_path(), Path("/tmp/xxx-tts.json"))

    def test_default_is_data_dir(self) -> None:
        with mock.patch.dict(os.environ, {"VOXANCE_TTS_FILE": ""}, clear=False):
            os.environ.pop("VOXANCE_TTS_FILE", None)
            self.assertEqual(ttssettings.file_path().name, ttssettings.FILE)


class TestVoicesAndPreview(Base):
    def test_voices_never_raises(self) -> None:
        """这台机器没有 SAPI 时必须是空表，不是异常。"""
        got = ttssettings.voices()
        self.assertIsInstance(got, list)

    def test_preview_reports_failure_without_engine(self) -> None:
        with mock.patch("voxance.speech.Speaker.can_speak", return_value=False):
            ok, msg = ttssettings.preview("你好", path=self.file)
        self.assertFalse(ok)
        self.assertIn("SAPI", msg)

    def test_preview_speaks_when_engine_exists(self) -> None:
        with mock.patch("voxance.speech.Speaker.can_speak", return_value=True), \
                mock.patch("voxance.speech.Speaker.say") as say:
            ok, _msg = ttssettings.preview("你好", path=self.file)
        self.assertTrue(ok)
        say.assert_called_once_with("你好")

    def test_config_reads_the_file(self) -> None:
        """config 那边也得认这个文件，否则窗口保存了但待命还是老音色。"""
        from voxance import config

        self.write({"enabled": False, "rate": 250, "voice": "Xiaoxiao"})
        with mock.patch.dict(os.environ, {"VOXANCE_DATA_DIR": str(self.dir)}, clear=False):
            for key in ("VOXANCE_TTS", "VOXANCE_VOICE_RATE", "VOXANCE_TTS_VOICE"):
                os.environ.pop(key, None)
            cfg = config.Config.from_env()
        self.assertFalse(cfg.tts_enabled)
        self.assertEqual(cfg.voice_rate, 250)
        self.assertEqual(cfg.tts_voice, "Xiaoxiao")

    def test_env_still_wins_over_file(self) -> None:
        from voxance import config

        self.write({"enabled": False, "rate": 250, "voice": "Xiaoxiao"})
        env = {"VOXANCE_DATA_DIR": str(self.dir), "VOXANCE_TTS_VOICE": "Yaoyao"}
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = config.Config.from_env()
        self.assertEqual(cfg.tts_voice, "Yaoyao")


if __name__ == "__main__":
    unittest.main()
