"""云端新协议单测：会话票、多设备、冲突与秘密不落 JSON；不访问真实网络。"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from voxance import cloud  # noqa: E402
from voxance.config import Config  # noqa: E402


class FakeResp:
    def __init__(self, payload: dict) -> None:
        self._body = json.dumps(payload).encode("utf-8")
    def read(self) -> bytes: return self._body
    def __enter__(self): return self
    def __exit__(self, *a): return False


class FakeNet:
    def __init__(self, state_responses: list[dict]) -> None:
        self.responses = list(state_responses)
        self.calls: list[tuple[str, str, dict, dict]] = []
    def __call__(self, req, timeout=None):  # noqa: ARG002
        method, url = req.get_method(), req.full_url
        body = json.loads(req.data or b"{}")
        headers = dict(req.headers)
        self.calls.append((method, url, body, headers))
        if url.endswith("/session"):
            return FakeResp({"ok": True, "session": "short-session", "device_id": "pc-1"})
        if url.endswith("/key-deliveries"):
            return FakeResp({"ok": True, "deliveries": []})
        if url.endswith("/state"):
            if not self.responses:
                raise AssertionError("没有预制的 /state 响应")
            return FakeResp(self.responses.pop(0))
        return FakeResp({"ok": True})
    def state_calls(self):
        return [c for c in self.calls if c[1].endswith("/state")]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._orig = cloud.urlopen
        self.c = cloud.Cloud("https://example.test/fn", "tok", self.dir)
        self.c._device = SimpleNamespace(id="pc-1", name="Test PC", public_key="A" * 100)
    def tearDown(self):
        cloud.urlopen = self._orig
        self.tmp.cleanup()
    def net(self, responses):
        fake = FakeNet(responses)
        cloud.urlopen = fake
        return fake


class TestPull(Base):
    def test_writes_files_and_state(self):
        fake = self.net([{"items": {"macros": {"打开板中板": {"steps": []}}, "marks": {"提交": {"x": 1, "y": 2}}}, "updated_at": "v1"}])
        self.assertEqual(sorted(self.c.pull()), ["macros", "marks"])
        self.assertEqual(json.loads((self.dir / "marks.json").read_text())["提交"]["y"], 2)
        self.assertEqual(json.loads(self.c.state_file.read_text())["remote_updated_at"], "v1")
        call = fake.state_calls()[0]
        self.assertEqual(call[0], "GET")
        self.assertEqual(call[3].get("X-voxance-session"), "short-session")
        self.assertNotIn("X-voxance-token", call[3])

    def test_skips_same_version(self):
        self.net([{"items": {"macros": {"x": {}}}, "updated_at": "v1"}])
        self.c.pull()
        (self.dir / "macros.json").unlink()
        fake = self.net([{"items": {"macros": {"y": {}}}, "updated_at": "v1"}])
        self.assertEqual(self.c.pull(), [])
        self.assertFalse((self.dir / "macros.json").exists())
        self.assertEqual(len(fake.state_calls()), 1)

    def test_force_ignores_version(self):
        self.net([{"items": {"macros": {"x": {}}}, "updated_at": "v1"}])
        self.c.pull()
        self.net([{"items": {"macros": {"y": {}}}, "updated_at": "v1"}])
        self.assertEqual(self.c.pull(force=True), ["macros"])

    def test_pull_strips_legacy_plaintext_key(self):
        self.net([{"items": {"llm": {"api_key": "sk-x", "model": "glm-4v"}}, "updated_at": "v1"}])
        self.assertEqual(self.c.pull(), ["llm"])
        saved = json.loads((self.dir / "llm.json").read_text())
        self.assertEqual(saved["model"], "glm-4v")
        self.assertNotIn("api_key", saved)

    def test_ignores_unknown_keys(self):
        self.net([{"items": {"something": [1], "hotwords": {"板中班": "板中板"}}, "updated_at": "v1"}])
        self.assertEqual(self.c.pull(), ["hotwords"])
        self.assertFalse((self.dir / "something.json").exists())
    def test_remote_delete_removes_clean_local_file(self):
        self.net([{"items": {"macros": {"a": {}}, "marks": {"b": {}}}, "updated_at": "v1"}])
        self.c.pull()
        self.net([{"items": {"macros": {"a": {}}}, "updated_at": "v2"}])
        self.assertEqual(self.c.pull(), ["marks"])
        self.assertFalse((self.dir / "marks.json").exists())

    def test_remote_change_and_local_edit_conflict_without_overwrite(self):
        self.net([{"items": {"macros": {"a": {"version": "old"}}}, "updated_at": "v1"}])
        self.c.pull()
        (self.dir / "macros.json").write_text(json.dumps({"a": {"version": "local"}}), encoding="utf-8")
        self.net([{"items": {"macros": {"a": {"version": "remote"}}}, "updated_at": "v2"}])
        with self.assertRaises(cloud.SyncConflict):
            self.c.pull()
        saved = json.loads((self.dir / "macros.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["a"]["version"], "local")

    def test_remote_delete_and_local_edit_also_conflicts(self):
        self.net([{"items": {"macros": {"a": {"version": "old"}}}, "updated_at": "v1"}])
        self.c.pull()
        (self.dir / "macros.json").write_text(json.dumps({"a": {"version": "local"}}), encoding="utf-8")
        self.net([{"items": {}, "updated_at": "v2"}])
        with self.assertRaises(cloud.SyncConflict):
            self.c.pull()
        self.assertTrue((self.dir / "macros.json").exists())

    def test_first_sync_does_not_silently_overwrite_existing_local_edit(self):
        (self.dir / "macros.json").write_text(json.dumps({"a": {"version": "local"}}), encoding="utf-8")
        self.net([{"items": {"macros": {"a": {"version": "remote"}}}, "updated_at": "v1"}])
        with self.assertRaises(cloud.SyncConflict):
            self.c.pull()
        self.assertEqual(json.loads((self.dir / "macros.json").read_text())["a"]["version"], "local")

    def test_force_pull_explicitly_adopts_remote_and_deletions(self):
        self.net([{"items": {"macros": {"a": {}}}, "updated_at": "v1"}])
        self.c.pull()
        (self.dir / "macros.json").write_text(json.dumps({"local": {}}), encoding="utf-8")
        self.net([{"items": {}, "updated_at": "v2"}])
        self.c.pull(force=True)
        self.assertFalse((self.dir / "macros.json").exists())


class TestSessionAndGate(Base):
    def test_gate_and_password_only_on_session(self):
        c = cloud.Cloud("https://example.test/fn", "biz", self.dir, gate="tia_gate")
        c._device = SimpleNamespace(id="pc-1", name="Test PC", public_key="A" * 100)
        fake = self.net([{"items": {}, "updated_at": ""}])
        c.fetch()
        login = next(x for x in fake.calls if x[1].endswith("/session"))
        state = fake.state_calls()[0]
        self.assertEqual(login[3].get("Authorization"), "Bearer tia_gate")
        self.assertEqual(login[3].get("X-voxance-token"), "biz")
        self.assertEqual(login[2]["client"], "windows")
        self.assertEqual(state[3].get("X-voxance-session"), "short-session")
        self.assertNotIn("X-voxance-token", state[3])

    def test_missing_gate_still_works(self):
        self.net([{"items": {}, "updated_at": ""}])
        self.assertEqual(self.c.fetch()["items"], {})


class TestPush(Base):
    def test_sends_all_keys_without_plaintext_api_key(self):
        (self.dir / "macros.json").write_text(json.dumps({"a": {"steps": []}}), encoding="utf-8")
        (self.dir / "llm.json").write_text(json.dumps({"model": "deepseek-chat", "api_key": "sk-old", "providers": [{"model": "m", "api_key": "sk-old", "api_key_env": "MODEL_KEY"}]}), encoding="utf-8")
        (self.dir / "voiceprint.json").write_text(json.dumps({"enabled": True, "threshold": 0.66, "template": [0.1] * 192}), encoding="utf-8")
        fake = self.net([{"ok": True, "saved": list(cloud.KEYS), "updated_at": "v2"}])
        out = self.c.push()
        self.assertEqual(out["updated_at"], "v2")
        body = fake.state_calls()[0][2]
        self.assertEqual(sorted(body["items"]), sorted(cloud.KEYS))
        self.assertNotIn("api_key", body["items"]["llm"])
        self.assertNotIn("api_key", body["items"]["llm"]["providers"][0])
        # 用户明确取消 LOCAL_ONLY：声纹按设备隔离同步，不再特殊剔除。
        self.assertIn("template", body["items"]["voiceprint"])
        self.assertEqual(json.loads(self.c.state_file.read_text())["remote_updated_at"], "v2")

    def test_missing_local_file_is_explicit_remote_delete(self):
        fake = self.net([{"ok": True, "updated_at": "v2"}])
        self.c.push()
        body = fake.state_calls()[0][2]
        for key in cloud.KEYS:
            self.assertIsNone(body["items"][key])

    def test_conflict_is_not_silent(self):
        def conflict(req, timeout=None):  # noqa: ARG002
            if req.full_url.endswith("/session"):
                return FakeResp({"session": "s"})
            if req.full_url.endswith("/state"):
                data = json.dumps({"error": "conflict", "current_updated_at": "v9", "items": {"macros": {}}}).encode()
                raise HTTPError(req.full_url, 409, "conflict", {}, io.BytesIO(data))
            return FakeResp({"deliveries": []})
        cloud.urlopen = conflict
        with self.assertRaises(cloud.SyncConflict) as caught:
            self.c.push()
        self.assertEqual(caught.exception.current, "v9")


class TestKeyDelivery(Base):
    def test_ack_updates_only_masked_metadata(self):
        (self.dir / "llm.json").write_text(json.dumps({"providers": [{"id": "p", "model": "m", "api_key_env": "K", "key_hint": "••••abcd"}]}), encoding="utf-8")
        self.c._session = "s"
        self.c._save_state(remote_updated_at="v1")
        calls = []
        def network(req, timeout=None):
            body = json.loads(req.data or b"{}")
            calls.append((req.get_method(), req.full_url, body))
            if req.full_url.endswith("/key-deliveries"):
                return FakeResp({"deliveries": [{"id": "d1"}]})
            if req.full_url.endswith("/key-deliveries/ack"):
                return FakeResp({"ok": True})
            if req.full_url.endswith("/state"):
                return FakeResp({"ok": True, "updated_at": "v2"})
            return FakeResp({"ok": True})
        cloud.urlopen = network
        original = cloud.device_mod.receive_key_deliveries
        cloud.device_mod.receive_key_deliveries = lambda directory, deliveries: ["d1"]
        try:
            self.assertEqual(self.c.receive_keys(), 1)
        finally:
            cloud.device_mod.receive_key_deliveries = original
        state = next(call for call in calls if call[1].endswith("/state"))
        self.assertEqual(state[2]["base_updated_at"], "v1")
        self.assertEqual(state[2]["items"]["llm"]["providers"][0]["key_hint"], "••••abcd")
        self.assertNotIn("api_key", state[2]["items"]["llm"]["providers"][0])


class TestSync(Base):
    def test_pull_then_push_on_first_run(self):
        (self.dir / "marks.json").write_text('{"a": {"x": 1, "y": 2}}', encoding="utf-8")
        self.net([{"items": {}, "updated_at": ""}, {"ok": True, "saved": ["macros"], "updated_at": "v2"}])
        self.assertEqual(self.c.sync(), "已对齐")
    def test_offline_does_not_raise(self):
        cloud.urlopen = lambda req, timeout=None: (_ for _ in ()).throw(OSError("no net"))
        self.assertTrue(self.c.sync().startswith("同步失败"))
    def test_disabled_is_silent(self):
        c = cloud.Cloud("", "", self.dir)
        self.assertFalse(c.enabled)
        self.assertEqual(c.sync(), "未启用")


class TestLLMConfig(unittest.TestCase):
    KEYS = ("OPENAI_API_KEY", "OPENAI_BASE_URL", "VOXANCE_MODEL", "VOXANCE_API_KEY", "VOXANCE_MAX_TOKENS", "VOXANCE_TEMPERATURE", "VOXANCE_LLM_FILE", "MODEL_KEY")
    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in self.KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["VOXANCE_DATA_DIR"] = self.tmp.name
        os.environ["MODEL_KEY"] = "sk-from-env"
        (Path(self.tmp.name) / "llm.json").write_text(json.dumps({"providers": [{"id": "main", "api_key": "sk-old", "api_key_env": "MODEL_KEY", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "max_tokens": "2048", "temperature": "0.3"}]}), encoding="utf-8")
    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("VOXANCE_DATA_DIR", None)
        for k in self.KEYS:
            os.environ.pop(k, None)
            if self.saved.get(k) is not None: os.environ[k] = self.saved[k]
    def test_model_from_file_key_only_from_env(self):
        cfg = Config.from_env()
        self.assertEqual((cfg.api_key, cfg.model), ("sk-from-env", "deepseek-chat"))
        self.assertEqual(cfg.base_url, "https://api.deepseek.com/v1")
        self.assertEqual((cfg.max_tokens, cfg.temperature), (2048, 0.3))
        self.assertTrue(cfg.llm_enabled)
    def test_env_over_model_file(self):
        os.environ["VOXANCE_MODEL"] = "gpt-4o-mini"
        self.assertEqual(Config.from_env().model, "gpt-4o-mini")
    def test_plaintext_key_is_ignored(self):
        os.environ.pop("MODEL_KEY")
        self.assertFalse(Config.from_env().llm_enabled)


class TestLLMWatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = {k: os.environ.pop(k, None) for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "VOXANCE_MODEL", "VOXANCE_DATA_DIR", "MODEL_KEY")}
        os.environ["VOXANCE_DATA_DIR"] = self.tmp.name
    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("VOXANCE_DATA_DIR", None)
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v
    def test_picks_up_new_model_with_env_key(self):
        from voxance.llm import LLM
        llm = LLM(Config.from_env())
        self.assertFalse(llm.cfg.llm_enabled)
        os.environ["MODEL_KEY"] = "sk-x"
        (Path(self.tmp.name) / "llm.json").write_text(json.dumps({"providers": [{"api_key_env": "MODEL_KEY", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"}]}), encoding="utf-8")
        llm._watch_config()
        self.assertEqual((llm.cfg.model, llm.cfg.llm_enabled), ("deepseek-chat", True))


class TestConfigEnvironmentOnly(unittest.TestCase):
    KEYS = ("VOXANCE_SYNC_URL", "VOXANCE_SYNC_GATE", "VOXANCE_SYNC_TOKEN", "VOXANCE_SYNC_FILE")
    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in self.KEYS}
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "cloud.json"
        self.file.write_text(json.dumps({"url": "https://u.test", "gate": "g", "token": "t"}), encoding="utf-8")
        os.environ["VOXANCE_SYNC_FILE"] = str(self.file)
    def tearDown(self):
        self.tmp.cleanup()
        for k in self.KEYS:
            os.environ.pop(k, None)
            if self.saved.get(k) is not None: os.environ[k] = self.saved[k]
    def test_file_secrets_are_not_read(self):
        cfg = Config.from_env()
        self.assertEqual((cfg.sync_url, cfg.sync_gate, cfg.sync_token), ("", "", ""))
    def test_env_wins(self):
        os.environ.update({"VOXANCE_SYNC_URL": "https://env.test", "VOXANCE_SYNC_GATE": "g2", "VOXANCE_SYNC_TOKEN": "t2"})
        cfg = Config.from_env()
        self.assertEqual((cfg.sync_url, cfg.sync_gate, cfg.sync_token), ("https://env.test", "g2", "t2"))


if __name__ == "__main__":
    unittest.main()
