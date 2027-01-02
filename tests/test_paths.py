"""paths 的判定逻辑：源码运行、环境变量覆盖、MSIX 打包三种情形。

这层如果错了，症状会很隐蔽——商店版能启动，但标记存不下来、声纹注册报
PermissionError，或者数据悄悄写进了 VirtualStore 里找不着。所以每条分支都测。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from voxance import paths

PROJECT = Path(__file__).resolve().parent.parent


class PathsTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {k: os.environ.get(k) for k in (
            "VOXANCE_DATA_DIR", "VOXANCE_LOG_DIR", "VOXANCE_HOME", "VOXANCE_PACKAGED",
            "APPX_PACKAGE_FAMILY_NAME", "LOCALAPPDATA",
        )}
        for key in self._saved:
            os.environ.pop(key, None)
        self._frozen = getattr(sys, "frozen", None)
        if hasattr(sys, "frozen"):
            del sys.frozen

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if self._frozen is not None:
            sys.frozen = self._frozen


class TestSourceRun(PathsTestBase):
    def test_install_root_is_repo(self) -> None:
        self.assertEqual(paths.install_root(), PROJECT)

    def test_data_dir_defaults_to_repo_data(self) -> None:
        self.assertEqual(paths.data_dir(), PROJECT / "data")

    def test_not_packaged(self) -> None:
        self.assertFalse(paths.is_packaged())
        self.assertFalse(paths.is_frozen())

    def test_data_dir_env_wins(self) -> None:
        os.environ["VOXANCE_DATA_DIR"] = "/tmp/voxance-test-data"
        self.assertEqual(paths.data_dir(), Path("/tmp/voxance-test-data"))

    def test_env_is_expanded(self) -> None:
        os.environ["VOXANCE_DATA_DIR"] = "~/voxance-data"
        self.assertEqual(paths.data_dir(), Path(os.path.expanduser("~/voxance-data")))


class TestPackaged(PathsTestBase):
    def test_appx_env_marks_packaged(self) -> None:
        os.environ["APPX_PACKAGE_FAMILY_NAME"] = "Voxance.Local_abc123"
        self.assertTrue(paths.is_packaged())

    def test_manual_switch(self) -> None:
        os.environ["VOXANCE_PACKAGED"] = "1"
        self.assertTrue(paths.is_packaged())

    def test_manual_switch_off(self) -> None:
        os.environ["VOXANCE_PACKAGED"] = "0"
        self.assertFalse(paths.is_packaged())

    def test_data_dir_goes_to_local_appdata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["LOCALAPPDATA"] = tmp
            os.environ["VOXANCE_PACKAGED"] = "1"
            expected = Path(tmp) / "voxance" / "data"
            self.assertEqual(paths.data_dir(), expected)
            # 包内只读，绝不应该是安装目录下的 data
            self.assertNotEqual(paths.data_dir(), paths.install_root() / "data")

    def test_log_dir_beside_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["LOCALAPPDATA"] = tmp
            os.environ["VOXANCE_PACKAGED"] = "1"
            self.assertEqual(paths.log_dir(), Path(tmp) / "voxance" / "logs")

    def test_env_still_wins_over_packaged(self) -> None:
        os.environ["VOXANCE_PACKAGED"] = "1"
        os.environ["VOXANCE_DATA_DIR"] = "/opt/voxance"
        self.assertEqual(paths.data_dir(), Path("/opt/voxance"))

    def test_home_override(self) -> None:
        os.environ["VOXANCE_PACKAGED"] = "1"
        os.environ["VOXANCE_HOME"] = "/tmp/custom-home"
        self.assertEqual(paths.user_dir(), Path("/tmp/custom-home"))


class TestFrozen(PathsTestBase):
    def test_install_root_follows_exe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "voxance.exe"
            fake_exe.write_bytes(b"")
            sys.frozen = True
            sys.executable = str(fake_exe)
            self.assertTrue(paths.is_frozen())
            # Windows 上临时目录可能是 8.3 短名（RUNNER~1），install_root() 会 resolve()，
            # 所以两边都按真实路径比，别拿原始字符串对着比
            self.assertEqual(paths.install_root(), Path(tmp).resolve())

    def test_resource_dir_prefers_meipass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = getattr(sys, "_MEIPASS", None)
            sys._MEIPASS = tmp
            try:
                self.assertEqual(paths.resource_dir(), Path(tmp))
            finally:
                if old is None:
                    del sys._MEIPASS
                else:
                    sys._MEIPASS = old


class TestHelpers(PathsTestBase):
    def test_ensure_data_dir_creates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["VOXANCE_DATA_DIR"] = str(Path(tmp) / "a" / "b")
            created = paths.ensure_data_dir()
            self.assertTrue(created.is_dir())
            self.assertEqual(created, Path(tmp) / "a" / "b")

    def test_ensure_data_dir_survives_readonly_parent(self) -> None:
        os.environ["VOXANCE_DATA_DIR"] = "/proc/definitely/not/writable"
        # 建不出来也不该抛——后面每个写文件的地方自己兜
        self.assertEqual(paths.ensure_data_dir(), Path("/proc/definitely/not/writable"))

    def test_describe_has_all_keys(self) -> None:
        info = paths.describe()
        for key in ("frozen", "packaged", "install_root", "resource_dir", "data_dir", "log_dir"):
            self.assertIn(key, info)

    def test_redirect_output_noop_with_console(self) -> None:
        # 测试进程有 stdout/stderr，不该被动过
        if sys.stdout is not None and sys.stderr is not None:
            self.assertIsNone(paths.redirect_output())


class TestDownstreamFollowsPaths(PathsTestBase):
    """hotwords / voiceprint / 标记默认路径都要跟着 data_dir 走。"""

    def test_hotwords_and_voiceprint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["VOXANCE_DATA_DIR"] = tmp
            from voxance import hotwords, voiceprint

            self.assertEqual(hotwords.file_path(), Path(tmp) / "hotwords.json")
            self.assertEqual(voiceprint.file_path(), Path(tmp) / "voiceprint.json")

    def test_marks_default_is_absolute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["VOXANCE_DATA_DIR"] = tmp
            from voxance.targets import MarkStore

            self.assertEqual(MarkStore().path, Path(tmp) / "marks.json")
            self.assertTrue(MarkStore().path.is_absolute())

    def test_explicit_path_still_respected(self) -> None:
        from voxance.targets import MarkStore

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "custom-marks.json"
            self.assertEqual(MarkStore(target).path, target)


if __name__ == "__main__":
    unittest.main()
