import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from voxance import device


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "llm.json").write_text(json.dumps({"providers": [{"id": "p1", "model": "m"}]}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_identity_is_stable_and_private_key_is_not_in_metadata(self):
        first = device.ensure_device(self.root, "测试电脑")
        second = device.ensure_device(self.root)
        self.assertEqual(first.id, second.id)
        self.assertEqual(first.public_key, second.public_key)
        self.assertEqual(json.loads((self.root / "device.json").read_text(encoding="utf-8"))["name"], "测试电脑")
        self.assertNotIn("PRIVATE KEY", (self.root / "device.json").read_text(encoding="utf-8"))
        self.assertIn("PRIVATE KEY", (self.root / "device.key").read_text(encoding="utf-8"))

    def test_encrypted_delivery_is_written_to_env_and_acknowledged(self):
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding

        info = device.ensure_device(self.root)
        public = serialization.load_der_public_key(base64.b64decode(info.public_key))
        ciphertext = base64.b64encode(public.encrypt(b"super-secret", padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None,
        ))).decode("ascii")
        env_name = device.provider_env_name("p1")
        with mock.patch.dict(os.environ, {}, clear=True):
            ack = device.receive_key_deliveries(self.root, [{"id": "d1", "provider_id": "p1", "ciphertext": ciphertext}])
            self.assertEqual(ack, ["d1"])
            self.assertEqual(os.environ[env_name], "super-secret")
        saved = (self.root / "llm.json").read_text(encoding="utf-8")
        self.assertNotIn("super-secret", saved)
        self.assertEqual(json.loads(saved)["providers"][0]["key_hint"], "••••••••cret")

    def test_bad_delivery_is_not_acknowledged(self):
        device.ensure_device(self.root)
        self.assertEqual(device.receive_key_deliveries(self.root, [{"id": "bad", "provider_id": "p1", "ciphertext": "not-base64"}]), [])

    def test_env_name_and_mask(self):
        self.assertEqual(device.provider_env_name("a-b"), "VOXANCE_LLM_KEY_A_B")
        self.assertEqual(device.mask_key("12345678"), "••••••••5678")
        with self.assertRaises(ValueError):
            device.set_user_env("1BAD", "x")


if __name__ == "__main__":
    unittest.main()
