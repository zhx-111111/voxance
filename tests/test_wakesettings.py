"""唤醒词设置（data/wake.json）：改得动、坏值不炸、环境变量仍然优先。

网页「唤醒词」页、客户端「声纹」页和助手热重载读的都是这一份，
所以这里把三条边界钉住：脏数据回落默认、列表去重限长、阈值夹在 0.10~0.60。
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from voxance import wakesettings


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "wake.json"
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for key in ("VOXANCE_WAKE_FILE", "VOXANCE_WAKE_PHRASE", "VOXANCE_WAKE_THRESHOLD"):
            os.environ.pop(key, None)

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()


class TestDefaults(_Base):
    def test_missing_file_gives_chinese_defaults(self):
        st = wakesettings.settings(self.path, lang="zh")
        self.assertEqual(st["phrases"], list(wakesettings.DEFAULT_PHRASES_ZH))
        self.assertAlmostEqual(st["threshold"], 0.25)

    def test_english_default_when_lang_en(self):
        self.assertEqual(wakesettings.settings(self.path, lang="en")["phrases"],
                         list(wakesettings.DEFAULT_PHRASES_ZH))
        # 英文界面也保留「希沃希沃」：出厂的唤醒词不随界面语言变
        self.assertIn("希沃希沃", wakesettings.settings(self.path, lang="en")["phrases"])

    def test_broken_json_falls_back(self):
        self.path.write_text("{这不是 JSON", encoding="utf-8")
        self.assertEqual(wakesettings.settings(self.path)["phrases"],
                         list(wakesettings.DEFAULT_PHRASES_ZH))


class TestCleaning(_Base):
    def test_split_and_dedupe(self):
        # 大小写不同也算同一个词，先说过的留下
        got = wakesettings.clean_phrases("希沃希沃，seewo seewo, 希沃希沃 ,, Seewo Seewo")
        self.assertEqual(got, ["希沃希沃", "seewo seewo"])

    def test_limit_count_and_length(self):
        got = wakesettings.clean_phrases([f"词{i}" for i in range(12)])
        self.assertEqual(len(got), wakesettings.MAX_PHRASES)
        long_one = wakesettings.clean_phrases(["啊" * 50])[0]
        self.assertEqual(len(long_one), wakesettings.MAX_PHRASE_LEN)

    def test_threshold_clamped(self):
        self.path.write_text(json.dumps({"phrases": ["小黑小黑"], "threshold": 0.99}), encoding="utf-8")
        self.assertAlmostEqual(wakesettings.settings(self.path)["threshold"], wakesettings.MAX_THRESHOLD)
        self.path.write_text(json.dumps({"threshold": 0.01}), encoding="utf-8")
        self.assertAlmostEqual(wakesettings.settings(self.path)["threshold"], wakesettings.MIN_THRESHOLD)
        self.path.write_text(json.dumps({"threshold": "不是数"}), encoding="utf-8")
        self.assertAlmostEqual(wakesettings.settings(self.path)["threshold"], wakesettings.DEFAULT_THRESHOLD)


class TestSave(_Base):
    def test_save_roundtrip_and_partial_update(self):
        first = wakesettings.save(phrases="小黑小黑，jarvis", threshold=0.33, path=self.path)
        self.assertEqual(first["phrases"], ["小黑小黑", "jarvis"])
        again = wakesettings.settings(self.path)
        self.assertEqual(again["phrases"], ["小黑小黑", "jarvis"])
        self.assertAlmostEqual(again["threshold"], 0.33)
        # 只改阈值时别把唤醒词弄丢
        only_thr = wakesettings.save(threshold=0.4, path=self.path)
        self.assertEqual(only_thr["phrases"], ["小黑小黑", "jarvis"])
        self.assertAlmostEqual(only_thr["threshold"], 0.4)

    def test_empty_phrase_list_keeps_previous(self):
        wakesettings.save(phrases=["小黑小黑"], path=self.path)
        kept = wakesettings.save(phrases=["  ", ""], path=self.path)
        self.assertEqual(kept["phrases"], ["小黑小黑"])

    def test_file_is_utf8_json(self):
        wakesettings.save(phrases=["希沃希沃"], path=self.path)
        raw = self.path.read_text(encoding="utf-8")
        self.assertIn("希沃希沃", raw)
        self.assertIsInstance(json.loads(raw), dict)


class TestConfigWiring(_Base):
    def test_env_wins_over_file(self):
        wakesettings.save(phrases=["小黑小黑"], threshold=0.5, path=self.path)
        os.environ["VOXANCE_WAKE_FILE"] = str(self.path)
        from voxance import config

        cfg = config.Config.from_env()
        self.assertEqual(cfg.wake_phrase, "小黑小黑")
        self.assertAlmostEqual(cfg.wake_threshold, 0.5)
        os.environ["VOXANCE_WAKE_PHRASE"] = "seewoseewo"
        os.environ["VOXANCE_WAKE_THRESHOLD"] = "0.18"
        cfg2 = config.Config.from_env()
        self.assertEqual(cfg2.wake_phrase, "seewoseewo")
        self.assertAlmostEqual(cfg2.wake_threshold, 0.18)
        self.assertEqual(cfg2.wake_phrase_list, ["seewoseewo"])

    def test_key_is_synced(self):
        from voxance import cloud

        self.assertIn("wake", cloud.KEYS)
        self.assertEqual(cloud.FILES["wake"], "wake.json")


if __name__ == "__main__":
    unittest.main()
