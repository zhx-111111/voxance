import tempfile
import unittest
from pathlib import Path

from voxance import paths, wakecheck


class OperationsTests(unittest.TestCase):
    def test_log_rotation_is_bounded(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "voxance.log"
            stream = paths._RotatingTextStream(target, max_bytes=256, backups=2)
            for i in range(80):
                stream.write(f"line-{i:03d}-" + "x" * 30 + "\n")
            stream.close()
            self.assertTrue(target.exists())
            self.assertTrue((Path(td) / "voxance.log.1").exists())
            self.assertFalse((Path(td) / "voxance.log.3").exists())
            self.assertLessEqual(target.stat().st_size, 256)

    def test_threshold_recommendation(self):
        threshold, _ = wakecheck.suggest_threshold({0.10: 1, 0.20: 3, 0.30: 3})
        self.assertEqual(threshold, 0.25)
        threshold, message = wakecheck.suggest_threshold({0.10: 2, 0.20: 2})
        self.assertEqual(threshold, 0.25)
        self.assertIn("重录", message)


if __name__ == "__main__":
    unittest.main()
