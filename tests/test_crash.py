import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from voxance import crash, paths


class CrashTests(unittest.TestCase):
    def test_redact_covers_common_secrets_and_limits_size(self):
        text = crash.redact("api_key=sk-abcdefgh token=tia_abcdefghi password=hello " + "x" * 70000)
        self.assertNotIn("sk-abcdefgh", text)
        self.assertNotIn("tia_abcdefghi", text)
        self.assertNotIn("password=hello", text)
        self.assertLessEqual(len(text), 60000)

    def test_upload_requires_consent_and_cleans_pending_after_success(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(paths, "user_dir", return_value=Path(td)):
            cloud = mock.Mock(enabled=True)
            with mock.patch.object(crash, "_ask", return_value=True):
                self.assertTrue(crash.offer(cloud, "0.2.0", "token=secret", "stack"))
            cloud.report_crash.assert_called_once()
            self.assertFalse((Path(td) / "pending-crash.json").exists())

    def test_no_window_or_no_consent_does_not_upload(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(paths, "user_dir", return_value=Path(td)):
            cloud = mock.Mock(enabled=True)
            with mock.patch.object(crash, "_ask", return_value=False):
                self.assertFalse(crash.offer(cloud, "0.2.0", "message", "stack"))
            cloud.report_crash.assert_not_called()
            saved = json.loads((Path(td) / "pending-crash.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["version"], "0.2.0")


if __name__ == "__main__":
    unittest.main()
