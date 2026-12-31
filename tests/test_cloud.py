"""云端同步（voxance/cloud.py）的单测：不碰网络，把 urlopen 换成假响应。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voxance import cloud  # noqa: E402
from voxance.config import Config  # noqa: E402


class FakeResp:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeNet:
    """记下每次请求，并按顺序吐预制响应。"""

    def __init__(self, responses: list[dict]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str, dict, dict]] = []

    def __call__(self, req, timeout=None):  # noqa: ARG002
        self.calls.append((req.get_method(), req.full_url, json.loads(req.data or b"{}"),
                           dict(req.headers)))
        return FakeResp(self.responses.pop(0))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._orig = cloud.urlopen
        self.c = cloud.Cloud("https://example.test/fn", "tok", self.dir)

    def tearDown(self):
        cloud.urlopen = self._orig
        self.tmp.cleanup()

    def net(self, responses):
        fake = FakeNet(responses)
        cloud.urlopen = fake
        return fake


class TestPull(Base):
    def test_writes_files_and_state(self):
        fake = self.net([{"items": {"macros": {"打开板中板": {"steps": []}},
                                    "marks": {"提交": {"x": 1, "y": 2}}},
                          "updated_at": "2026-12-31T10:00:00Z"}])
        changed = self.c.pull()
        self.assertEqual(sorted(changed), ["macros", "marks"])
        self.assertEqual(json.loads((self.dir / "marks.json").read_text())["提交"]["y"], 2)
        state = json.loads(self.c.state_file.read_text())
        self.assertEqual(state["remote_updated_at"], "2026-12-31T10:00:00Z")
        self.assertTrue(fake.calls[0][1].endswith("/state"))
        self.assertEqual(fake.calls[0][0], "GET")

    def test_skips_when_cloud_not_newer(self):
        self.net([{"items": {"macros": {"x": {}}}, "updated_at": "2026-12-31T10:00:00Z"}])
        self.c.pull()
        (self.dir / "macros.json").unlink()
        fake = self.net([{"items": {"macros": {"y": {}}}, "updated_at": "2026-12-31T09:00:00Z"}])
        self.assertEqual(self.c.pull(), [])
        self.assertFalse((self.dir / "macros.json").exists())
        self.assertEqual(len(fake.calls), 1)

    def test_force_ignores_time(self):
        self.net([{"items": {"macros": {"x": {}}}, "updated_at": "2026-12-31T10:00:00Z"}])
        self.c.pull()
        self.net([{"items": {"macros": {"y": {}}}, "updated_at": "2026-12-31T09:00:00Z"}])
        self.assertEqual(self.c.pull(force=True), ["macros"])

    def test_ignores_unknown_keys(self):
        self.net([{"items": {"something": [1], "macros": {}}, "updated_at": "2026-12-31T10:00:00Z"}])
        self.assertEqual(self.c.pull(), ["macros"])
        self.assertFalse((self.dir / "something.json").exists())


class TestGate(Base):
    def test_gate_token_goes_to_authorization(self):
        c = cloud.Cloud("https://example.test/fn", "biz", self.dir, gate="tia_gate")
        fake = self.net([{"items": {}, "updated_at": ""}])
        c.fetch()
        method, _url, _body, headers = fake.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(headers.get("Authorization"), "Bearer tia_gate")
        self.assertEqual(headers.get("X-voxance-token"), "biz")

    def test_missing_gate_still_works(self):
        self.net([{"items": {}, "updated_at": ""}])
        self.assertEqual(self.c.fetch()["items"], {})


class TestPush(Base):
    def test_sends_all_four_keys(self):
        (self.dir / "macros.json").write_text(json.dumps({"a": {"steps": []}}), encoding="utf-8")
        fake = self.net([{"ok": True, "saved": ["macros", "marks", "apps", "aliases"],
                          "updated_at": "2026-12-31T11:00:00Z"}])
        out = self.c.push()
        self.assertEqual(out["updated_at"], "2026-12-31T11:00:00Z")
        method, url, body, _headers = fake.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(sorted(body["items"]), ["aliases", "apps", "macros", "marks"])
        self.assertEqual(body["items"]["macros"], {"a": {"steps": []}})
        self.assertEqual(json.loads(self.c.state_file.read_text())["remote_updated_at"],
                         "2026-12-31T11:00:00Z")


class TestSync(Base):
    def test_pull_then_push_on_first_run(self):
        (self.dir / "marks.json").write_text('{"a": {"x": 1, "y": 2}}', encoding="utf-8")
        self.net([{"items": {}, "updated_at": ""},
                  {"ok": True, "saved": ["macros"], "updated_at": "2026-12-31T11:00:00Z"}])
        self.assertEqual(self.c.sync(), "已对齐")

    def test_offline_does_not_raise(self):
        def boom(req, timeout=None):
            raise OSError("no net")
        cloud.urlopen = boom
        self.assertTrue(self.c.sync().startswith("同步失败"))

    def test_disabled_is_silent(self):
        c = cloud.Cloud("", "", self.dir)
        self.assertFalse(c.enabled)
        self.assertEqual(c.sync(), "未启用")
        self.assertEqual(c.pull(), [])

    def test_bad_error_payload_raises(self):
        self.net([{"ok": False, "error": "token 不对"}])
        with self.assertRaises(RuntimeError):
            self.c.fetch()


class TestConfigFallback(unittest.TestCase):
    """仓库里 assets/cloud.json 兜底：新机器不用手写 .env 也能通。"""

    KEYS = ("VOXANCE_SYNC_URL", "VOXANCE_SYNC_GATE", "VOXANCE_SYNC_TOKEN",
            "VOXANCE_SYNC_FILE")

    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in self.KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "cloud.json"
        self.file.write_text(json.dumps({"url": "https://u.test", "gate": "g", "token": "t"}),
                             encoding="utf-8")
        os.environ["VOXANCE_SYNC_FILE"] = str(self.file)

    def tearDown(self):
        self.tmp.cleanup()
        for k in self.KEYS:
            os.environ.pop(k, None)
            if self.saved.get(k) is not None:
                os.environ[k] = self.saved[k]

    def test_reads_file(self):
        cfg = Config.from_env()
        self.assertEqual(cfg.sync_url, "https://u.test")
        self.assertEqual(cfg.sync_gate, "g")
        self.assertEqual(cfg.sync_token, "t")
        self.assertTrue(cloud.Cloud(cfg.sync_url, cfg.sync_token, self.tmp.name, cfg.sync_gate).enabled)

    def test_env_wins(self):
        os.environ["VOXANCE_SYNC_URL"] = "https://env.test"
        self.assertEqual(Config.from_env().sync_url, "https://env.test")

    def test_missing_file_is_silent(self):
        os.environ["VOXANCE_SYNC_FILE"] = str(Path(self.tmp.name) / "nope.json")
        cfg = Config.from_env()
        self.assertEqual(cfg.sync_url, "")
        self.assertFalse(cloud.Cloud(cfg.sync_url, cfg.sync_token, self.tmp.name).enabled)


if __name__ == "__main__":
    unittest.main()
