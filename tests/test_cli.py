"""命令行入口的一次性动作：--version / --paths / --help / 未知参数。

打包成 exe 之后没有 scripts\\ 目录，注册声纹、预取模型这些只能从 exe 进；
这段分发如果坏了，商店版用户就「只能启动、别的都做不了」。所以单独测。
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "voxance", *args],
        cwd=str(PROJECT),
        capture_output=True,
        text=True,
        timeout=120,
    )


class TestCli(unittest.TestCase):
    def test_version(self) -> None:
        out = run_cli("--version")
        self.assertEqual(out.returncode, 0)
        self.assertIn("voxance", out.stdout)
        self.assertRegex(out.stdout, r"\d+\.\d+")

    def test_paths_reports_dirs(self) -> None:
        out = run_cli("--paths")
        self.assertEqual(out.returncode, 0)
        for key in ("data_dir", "log_dir", "install_root", "packaged"):
            self.assertIn(key, out.stdout)

    def test_help_lists_actions(self) -> None:
        out = run_cli("--help")
        self.assertEqual(out.returncode, 0)
        for token in ("--enroll-speaker", "--prepare", "--paths"):
            self.assertIn(token, out.stdout)

    def test_unknown_argument_exits_2_with_usage(self) -> None:
        out = run_cli("--definitely-not-a-flag")
        self.assertEqual(out.returncode, 2)
        self.assertIn("不认识的参数", out.stderr)
        self.assertIn("--enroll-speaker", out.stderr)

    def test_prepare_check_does_not_need_audio_device(self) -> None:
        """--prepare --check 在没装声卡的机器上（比如 CI）也要能跑。"""
        out = run_cli("--prepare", "--check")
        self.assertIn(out.returncode, (0, 1))
        self.assertIn("识别 SenseVoice", out.stdout)
        self.assertNotIn("sounddevice", out.stdout + out.stderr)


class TestEntryPoint(unittest.TestCase):
    def test_entry_script_matches_module(self) -> None:
        """PyInstaller 用的是 packaging/entry.py，必须和 python -m voxance 走同一套逻辑。"""
        text = (PROJECT / "packaging" / "entry.py").read_text(encoding="utf-8")
        self.assertIn("from voxance.__main__ import run", text)
        self.assertIn("run(sys.argv[1:])", text)


if __name__ == "__main__":
    unittest.main()
