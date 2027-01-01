"""声纹单测：不碰麦克风、不下载模型，只验配置读写、判定分支、云端只带开关。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import cloud, voiceprint  # noqa: E402

KEYS = ("VOXANCE_SPEAKER_FILE", "VOXANCE_SPEAKER_MODEL", "VOXANCE_DATA_DIR")


def wav(seconds: float = 1.0, level: float = 0.05) -> np.ndarray:
    n = int(voiceprint.SAMPLE_RATE * seconds)
    rng = np.random.default_rng(7)
    return (rng.normal(0, level, n)).astype(np.float32)


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "voiceprint.json"
        os.environ["VOXANCE_SPEAKER_FILE"] = str(self.path)
        os.environ["VOXANCE_SPEAKER_MODEL"] = str(Path(self.tmp.name) / "nope.onnx")
        voiceprint._CACHE.update({"path": "", "mtime": 0.0, "data": {}})

    def tearDown(self):
        self.tmp.cleanup()
        for k in KEYS:
            os.environ.pop(k, None)
            if self.saved.get(k) is not None:
                os.environ[k] = self.saved[k]
        voiceprint._CACHE.update({"path": "", "mtime": 0.0, "data": {}})


class TestSettings(Base):
    def test_missing_file_defaults_off(self):
        st = voiceprint.settings()
        self.assertFalse(st["enabled"])
        self.assertAlmostEqual(st["threshold"], voiceprint.DEFAULT_THRESHOLD, places=3)

    def test_dirty_values_fall_back(self):
        self.path.write_text(json.dumps({"enabled": "yes", "threshold": "很松"}), encoding="utf-8")
        st = voiceprint.settings()
        self.assertTrue(st["enabled"])
        self.assertAlmostEqual(st["threshold"], voiceprint.DEFAULT_THRESHOLD, places=3)

    def test_out_of_range_threshold_falls_back(self):
        self.path.write_text(json.dumps({"threshold": 1.4}), encoding="utf-8")
        self.assertAlmostEqual(voiceprint.settings()["threshold"], voiceprint.DEFAULT_THRESHOLD, places=3)

    def test_switch_keeps_template(self):
        voiceprint.save(template=[0.1] * 192, enrolled_at="2027-01-01 10:00:00")
        voiceprint.set_switch(True, 0.7)
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(len(raw["template"]), 192)
        self.assertEqual(raw["threshold"], 0.7)
        self.assertTrue(raw["enabled"])

    def test_switch_clamps_threshold(self):
        voiceprint.set_switch(True, 0.05)
        self.assertAlmostEqual(voiceprint.settings()["threshold"], 0.30, places=3)
        voiceprint.set_switch(True, 3.0)
        self.assertAlmostEqual(voiceprint.settings()["threshold"], 0.90, places=3)


class TestTemplate(Base):
    def test_none_before_enroll(self):
        self.assertIsNone(voiceprint.template())

    def test_normalised(self):
        voiceprint.save(template=[3.0] * 192)
        tpl = voiceprint.template()
        self.assertAlmostEqual(float(np.linalg.norm(tpl)), 1.0, places=5)

    def test_junk_is_ignored(self):
        voiceprint.save(template=["x", "y", "z"])
        self.assertIsNone(voiceprint.template())
        voiceprint.save(template=[0.0] * 192)
        self.assertIsNone(voiceprint.template())

    def test_clear_keeps_switch(self):
        voiceprint.save(template=[1.0] * 192, enrolled_at="2027-01-01 10:00:00", enabled=True)
        voiceprint.clear()
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertNotIn("template", raw)
        self.assertTrue(raw["enabled"])


class TestCheck(Base):
    def test_off_lets_everything_through(self):
        ok, score = voiceprint.check(wav())
        self.assertTrue(ok)
        self.assertIsNone(score)

    def test_on_without_template_lets_through(self):
        voiceprint.set_switch(True)
        ok, score = voiceprint.check(wav())
        self.assertTrue(ok)
        self.assertIsNone(score)

    def test_on_with_template_but_no_model_lets_through(self):
        voiceprint.save(template=[0.5] * 192, enabled=True)
        ok, _ = voiceprint.check(wav())
        self.assertTrue(ok)

    def test_too_short_audio_has_no_embedding(self):
        self.assertIsNone(voiceprint.embedding(wav(0.2)))

    def test_silence_has_no_embedding(self):
        self.assertIsNone(voiceprint.embedding(np.zeros(voiceprint.SAMPLE_RATE, dtype=np.float32)))


class TestEnroll(Base):
    def setUp(self):
        super().setUp()
        self._orig = voiceprint.embedding
        self.vecs = [
            np.array([1.0, 0, 0] + [0] * 189, dtype=np.float32),
            np.array([0.98, 0.1, 0] + [0] * 189, dtype=np.float32),
            np.array([0.97, 0.15, 0] + [0] * 189, dtype=np.float32),
        ]
        voiceprint.embedding = lambda w: self.vecs.pop(0)  # type: ignore[assignment]

    def tearDown(self):
        voiceprint.embedding = self._orig  # type: ignore[assignment]
        super().tearDown()

    def test_enroll_three_sentences(self):
        out = voiceprint.enroll([wav(), wav(), wav()])
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 3)
        self.assertEqual(len(out["pairs"]), 3)
        self.assertTrue(voiceprint.settings()["enabled"])   # 注册完自动开
        self.assertEqual(len(voiceprint.template()), 192)

    def test_enroll_all_bad(self):
        voiceprint.embedding = lambda w: None  # type: ignore[assignment]
        out = voiceprint.enroll([wav()])
        self.assertFalse(out["ok"])


class TestCloudSplit(Base):
    def test_template_never_uploaded(self):
        voiceprint.save(template=[0.2] * 192, enabled=True, threshold=0.66,
                     enrolled_at="2027-01-01 10:00:00")
        items = {k: cloud._strip_local(k, cloud.Cloud("", "", Path(self.tmp.name))._read_local(k))
                 for k in cloud.KEYS}
        self.assertNotIn("template", items["voiceprint"])
        self.assertTrue(items["voiceprint"]["enabled"])
        self.assertEqual(items["voiceprint"]["threshold"], 0.66)
        self.assertIn("enrolled_at", items["voiceprint"])   # 注册时间要能跨设备看见

    def test_pull_keeps_own_template(self):
        voiceprint.save(template=[0.2] * 192, enabled=False)
        local = {"enabled": True, "threshold": 0.7, "enrolled_at": "2027-01-01 12:00:00"}
        merged = cloud._merge_local("voiceprint", local, cloud.Cloud("", "", Path(self.tmp.name))
                                    ._read_local("voiceprint"))
        self.assertEqual(len(merged["template"]), 192)   # 本机模板没被远处的覆盖
        self.assertTrue(merged["enabled"])
        self.assertEqual(merged["threshold"], 0.7)

    def test_other_keys_untouched(self):
        self.assertEqual(cloud._strip_local("macros", {"a": 1}), {"a": 1})
        self.assertEqual(cloud._merge_local("macros", {"b": 2}, {"a": 1}), {"b": 2})

    def test_voiceprint_in_keys(self):
        self.assertIn("voiceprint", cloud.KEYS)
        self.assertEqual(cloud.FILES["voiceprint"], "voiceprint.json")


if __name__ == "__main__":
    unittest.main()
