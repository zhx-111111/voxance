"""热词在线更新的单测：只验开关与幂等，不发真实请求。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import hotwords  # noqa: E402

KEYS = ("VOXANCE_SYNC_URL", "VOXANCE_SYNC_GATE", "VOXANCE_SYNC_TOKEN", "VOXANCE_SYNC_FILE",
        "VOXANCE_HOTWORDS_FILE")


class TestCloudWatch(unittest.TestCase):
    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["VOXANCE_HOTWORDS_FILE"] = str(Path(self.tmp.name) / "hotwords.json")
        hotwords._WATCHING = False

    def tearDown(self):
        hotwords._WATCHING = False
        self.tmp.cleanup()
        for k in KEYS:
            os.environ.pop(k, None)
            if self.saved.get(k) is not None:
                os.environ[k] = self.saved[k]

    def test_no_sync_config_is_false(self):
        # 仓库里有 assets/cloud.json 兜底，所以要显式把它指到不存在的文件，才算"真没配"
        os.environ["VOXANCE_SYNC_FILE"] = str(Path(self.tmp.name) / "nope.json")
        self.assertFalse(hotwords.cloud_watch(3600))

    def test_half_config_is_false(self):
        os.environ["VOXANCE_SYNC_FILE"] = str(Path(self.tmp.name) / "nope.json")
        os.environ["VOXANCE_SYNC_URL"] = "https://u.test"     # 只有地址没有令牌，不算配好
        self.assertFalse(hotwords.cloud_watch(3600))

    def test_starts_once(self):
        os.environ["VOXANCE_SYNC_URL"] = "https://u.test"
        os.environ["VOXANCE_SYNC_TOKEN"] = "t"
        self.assertTrue(hotwords.cloud_watch(3600))   # 间隔给得很大，不会真发请求
        self.assertTrue(hotwords.cloud_watch(3600))   # 第二次直接返回真，不重复起线程

    def test_save_replaces_table(self):
        p = Path(self.tmp.name) / "hotwords.json"
        hotwords.save({"板中斑": "板中板"}, p)
        self.assertEqual(hotwords.table(p), {"板中斑": "板中板"})


if __name__ == "__main__":
    unittest.main()
