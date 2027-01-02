"""装完三步自检的逻辑测试：设置页 URI、模型状态、麦克风探测。

这一层不碰真窗口、不碰真声卡：把 sounddevice 与系统调用换成桩，验证
「状态判定」和「跳转命令」这两件会把用户卡住的事。真机上能不能弹出设置页
只有 Windows 能验。
"""
from __future__ import annotations

import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from voxance import envcheck, models, voiceprint


class TestSettingsPages(unittest.TestCase):
    def test_uri_mapping(self) -> None:
        self.assertEqual(envcheck.settings_uri("startup"), "ms-settings:startupapps")
        self.assertEqual(envcheck.settings_uri("microphone"), "ms-settings:privacy-microphone")
        self.assertEqual(envcheck.settings_label("microphone"), "麦克风")

    def test_unknown_kind_is_loud(self) -> None:
        with self.assertRaises(ValueError):
            envcheck.settings_uri("camera")

    def test_command_keeps_empty_start_title(self) -> None:
        """`start "" <uri>` 里那个空标题不能丢，否则 start 会把 URI 当窗口标题。"""
        cmd = envcheck.settings_command("startup")
        self.assertEqual(cmd[:3], ["cmd", "/c", "start"])
        self.assertEqual(cmd[3], "")
        self.assertEqual(cmd[4], "ms-settings:startupapps")

    def test_non_windows_refuses(self) -> None:
        with mock.patch.object(envcheck, "is_windows", return_value=False):
            ok, detail = envcheck.open_settings("startup")
        self.assertFalse(ok)
        self.assertIn("Windows", detail)

    def test_startfile_is_used_first(self) -> None:
        calls: list[str] = []
        with mock.patch.object(envcheck, "is_windows", return_value=True), \
                mock.patch.object(envcheck.os, "startfile", create=True,
                                  side_effect=lambda u: calls.append(u)), \
                mock.patch.object(envcheck.subprocess, "run") as run:
            ok, detail = envcheck.open_settings("microphone")
        self.assertTrue(ok)
        self.assertEqual(detail, "ms-settings:privacy-microphone")
        self.assertEqual(calls, ["ms-settings:privacy-microphone"])
        run.assert_not_called()

    def test_falls_back_to_cmd_start(self) -> None:
        done = types.SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(envcheck, "is_windows", return_value=True), \
                mock.patch.object(envcheck.os, "startfile", create=True,
                                  side_effect=OSError("no association")), \
                mock.patch.object(envcheck.subprocess, "run", return_value=done) as run:
            ok, _ = envcheck.open_settings("startup")
        self.assertTrue(ok)
        self.assertIn("startupapps", run.call_args[0][0][-1])

    def test_cmd_failure_reports_detail(self) -> None:
        done = types.SimpleNamespace(returncode=1, stdout="", stderr="拒绝访问")
        with mock.patch.object(envcheck, "is_windows", return_value=True), \
                mock.patch.object(envcheck.os, "startfile", create=True,
                                  side_effect=OSError("nope")), \
                mock.patch.object(envcheck.subprocess, "run", return_value=done):
            ok, detail = envcheck.open_settings("startup")
        self.assertFalse(ok)
        self.assertIn("拒绝访问", detail)


class TestStartupHint(unittest.TestCase):
    def test_hint_names_the_task(self) -> None:
        self.assertIn("希沃语音待命", envcheck.startup_hint())


class TestModelStatus(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.vp = self.data / "speaker.onnx"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _status(self) -> dict:
        with mock.patch.object(voiceprint, "model_path", return_value=self.vp):
            return envcheck.model_status(self.data)

    def test_nothing_downloaded(self) -> None:
        st = self._status()
        self.assertFalse(st["ready"])
        self.assertEqual(len(st["rows"]), 3)
        self.assertEqual(len(st["missing"]), 3)

    def test_all_ready(self) -> None:
        (self.data / models.SENSEVOICE_DIR).mkdir(parents=True)
        (self.data / models.KWS_DIR).mkdir(parents=True)
        self.vp.write_bytes(b"x")
        st = self._status()
        self.assertTrue(st["ready"])
        self.assertEqual(st["missing"], [])

    def test_rows_carry_labels_and_sizes(self) -> None:
        st = self._status()
        labels = [r["label"] for r in st["rows"]]
        self.assertIn("识别模型 SenseVoice", labels)
        self.assertTrue(all(r["size"] for r in st["rows"]))


class TestDownloadModels(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.vp = self.data / "speaker.onnx"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_nothing_missing_is_noop(self) -> None:
        (self.data / models.SENSEVOICE_DIR).mkdir(parents=True)
        (self.data / models.KWS_DIR).mkdir(parents=True)
        self.vp.write_bytes(b"x")
        with mock.patch.object(voiceprint, "model_path", return_value=self.vp), \
                mock.patch.object(models, "ensure_sherpa_model") as asr:
            res = envcheck.download_models(self.data)
        self.assertTrue(res["ok"])
        asr.assert_not_called()

    def test_partial_failure_is_reported(self) -> None:
        said: list[str] = []

        def fake_asr(kind, data_dir):
            (self.data / models.SENSEVOICE_DIR).mkdir(parents=True, exist_ok=True)
            return self.data / models.SENSEVOICE_DIR

        with mock.patch.object(voiceprint, "model_path", return_value=self.vp), \
                mock.patch.object(models, "ensure_sherpa_model", side_effect=fake_asr), \
                mock.patch.object(models, "ensure_kws_model", return_value=None), \
                mock.patch.object(voiceprint, "ensure_model", return_value=None):
            res = envcheck.download_models(self.data, said.append)
        self.assertFalse(res["ok"])
        self.assertEqual(res["done"], ["识别模型 SenseVoice"])
        self.assertEqual(len(res["failed"]), 2)
        self.assertTrue(any("正在下载" in s for s in said))

    def test_asr_only_skips_voiceprint(self) -> None:
        with mock.patch.object(voiceprint, "model_path", return_value=self.vp), \
                mock.patch.object(models, "ensure_sherpa_model",
                                  return_value=self.data), \
                mock.patch.object(models, "ensure_kws_model", return_value=self.data), \
                mock.patch.object(voiceprint, "ensure_model") as vp_fetch:
            envcheck.download_models(self.data, include_voiceprint=False)
        vp_fetch.assert_not_called()


class TestMicStatus(unittest.TestCase):
    def _fake_sd(self, devices, stream=None, error=None):
        sd = types.SimpleNamespace()
        sd.query_devices = lambda *a, **k: devices

        class _Stream:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n):
                return b"\x00\x00" * n, False

        def make_stream(**kw):
            if error is not None:
                raise error
            return stream or _Stream()

        sd.InputStream = make_stream
        return sd

    def test_no_input_device(self) -> None:
        sd = self._fake_sd([{"max_input_channels": 0, "name": "扬声器"}])
        with mock.patch.dict("sys.modules", {"sounddevice": sd}):
            res = envcheck.mic_status()
        self.assertEqual(res["state"], "no_device")

    def test_ok_when_stream_opens(self) -> None:
        sd = self._fake_sd([{"max_input_channels": 2, "name": "麦克风"}])
        with mock.patch.dict("sys.modules", {"sounddevice": sd}):
            res = envcheck.mic_status()
        self.assertEqual(res["state"], "ok")
        self.assertEqual(res["devices"], 1)

    def test_permission_denied_is_blocked(self) -> None:
        sd = self._fake_sd([{"max_input_channels": 2}],
                           error=RuntimeError("Error opening InputStream: Access denied"))
        with mock.patch.dict("sys.modules", {"sounddevice": sd}):
            res = envcheck.mic_status()
        self.assertEqual(res["state"], "blocked")
        self.assertIn("隐私", res["detail"])

    def test_other_error_is_error(self) -> None:
        sd = self._fake_sd([{"max_input_channels": 2}],
                           error=RuntimeError("device unavailable"))
        with mock.patch.dict("sys.modules", {"sounddevice": sd}):
            res = envcheck.mic_status()
        self.assertEqual(res["state"], "error")

    def test_probe_off_skips_stream(self) -> None:
        sd = self._fake_sd([{"max_input_channels": 1}])
        opened: list[int] = []

        def boom(**kw):
            opened.append(1)
            raise AssertionError("不该开流")

        sd.InputStream = boom
        with mock.patch.dict("sys.modules", {"sounddevice": sd}):
            res = envcheck.mic_status(probe=False)
        self.assertEqual(res["state"], "ok")
        self.assertEqual(opened, [])

    def test_missing_library_is_unknown(self) -> None:
        with mock.patch.dict("sys.modules", {"sounddevice": None}):
            res = envcheck.mic_status()
        self.assertEqual(res["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
