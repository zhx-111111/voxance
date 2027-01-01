"""模型文件逻辑：不碰音频设备也要能跑。

`--prepare` 与排障命令要在「没装声卡 / 没装 sounddevice」的机器上可用，
所以 models.py 只能是纯文件操作。这条约束用测试钉住，避免以后顺手在里面
加一句 `import sounddevice` 又把服务器上的自检弄挂。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from voxance import models


class TestModelsModule(unittest.TestCase):
    def test_has_no_audio_dependency(self) -> None:
        """看真实 import，不看注释里的字样。"""
        import ast

        tree = ast.parse(Path(models.__file__).read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for banned in ("sounddevice", "numpy", "sherpa_onnx"):
            self.assertNotIn(banned, imported, f"models.py 不该 import {banned}")

    def test_constants(self) -> None:
        self.assertIn("sense-voice", models.SENSEVOICE_DIR)
        self.assertIn("paraformer", models.PARAFORMER_DIR)
        self.assertIn("kws", models.KWS_DIR)
        self.assertTrue(models.ASR_URLS["sensevoice"][0].startswith("https://"))
        self.assertTrue(models.KWS_URLS[0].startswith("https://"))


class TestAlreadyPresent(unittest.TestCase):
    def test_asr_short_circuits_when_present(self) -> None:
        """目录已在就不该走网络（离线启动是常态）。"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / models.SENSEVOICE_DIR
            target.mkdir()
            (target / "model.int8.onnx").write_bytes(b"")
            self.assertEqual(models.ensure_sherpa_model("sensevoice", Path(tmp)), target)

    def test_paraformer_dir_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / models.PARAFORMER_DIR
            target.mkdir()
            self.assertEqual(models.ensure_sherpa_model("paraformer", Path(tmp)), target)

    def test_kws_needs_tokens_file(self) -> None:
        """光有目录不算就绪，得看到 tokens.txt 才认。"""
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / models.KWS_DIR
            empty.mkdir()
            # 把候选地址清空：只验证「目录里没有 tokens.txt 不算就绪」，不碰网络
            saved = models.KWS_URLS
            models.KWS_URLS = []
            try:
                self.assertIsNone(models.ensure_kws_model(empty))
            finally:
                models.KWS_URLS = saved

            ready = Path(tmp) / "ok" / models.KWS_DIR
            ready.mkdir(parents=True)
            (ready / "tokens.txt").write_text("x", encoding="utf-8")
            self.assertEqual(models.ensure_kws_model(ready), ready)

    def test_unknown_kind_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(models.ensure_sherpa_model("nope", Path(tmp)))


class TestDownloadHelper(unittest.TestCase):
    def test_download_is_public(self) -> None:
        self.assertTrue(callable(models.download))


if __name__ == "__main__":
    unittest.main()
