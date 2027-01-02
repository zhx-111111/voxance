"""客户端窗口的纯逻辑：别名怎么起、apps.json 怎么读写、别名热重载。

Tk 一建窗口就要显示服务器，所以窗口本身只做冒烟（见 test_client_smoke 那段注释），
真正的判断都在这里测。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from voxance import apps, clientlogic as L


class TestAliasName(unittest.TestCase):
    def test_strips_version_and_edition(self) -> None:
        self.assertEqual(L.alias_from_label("希沃白板5"), "希沃白板")
        self.assertEqual(L.alias_from_label("剪映专业版"), "剪映")
        self.assertEqual(L.alias_from_label("钉钉 v7.6"), "钉钉")
        self.assertEqual(L.alias_from_label("QQ音乐 2024"), "QQ音乐")

    def test_keeps_plain_names(self) -> None:
        self.assertEqual(L.alias_from_label("记事本"), "记事本")
        self.assertEqual(L.alias_from_label("Microsoft Edge"), "Microsoft Edge")
        self.assertEqual(L.alias_from_label("Windows 记事本"), "Windows 记事本")

    def test_degenerate_input(self) -> None:
        self.assertEqual(L.alias_from_label(""), "")
        self.assertEqual(L.alias_from_label("   "), "")
        self.assertEqual(L.alias_from_label("5"), "5")  # 剪完是空就退回原名，不能给个空别名


class TestLaunchTarget(unittest.TestCase):
    def test_uwp_gets_shell_prefix(self) -> None:
        entry = {"label": "计算器", "kind": "uwp", "target": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"}
        self.assertEqual(
            L.launch_target(entry),
            "shell:AppsFolder\\Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
        )

    def test_uwp_prefix_not_doubled(self) -> None:
        entry = {"label": "计算器", "kind": "uwp", "target": "shell:AppsFolder\\X"}
        self.assertEqual(L.launch_target(entry), "shell:AppsFolder\\X")

    def test_plain_path_kept(self) -> None:
        entry = {"label": "白板", "kind": "lnk", "target": "C:\\ProgramData\\Start Menu\\希沃白板5.lnk"}
        self.assertEqual(L.launch_target(entry), "C:\\ProgramData\\Start Menu\\希沃白板5.lnk")

    def test_empty_target(self) -> None:
        self.assertEqual(L.launch_target({"label": "x", "kind": "uwp"}), "")
        self.assertEqual(L.launch_target({}), "")


class TestRows(unittest.TestCase):
    ENTRIES = [
        {"label": "希沃白板5", "kind": "lnk", "target": "C:\\a\\EasiNote5.lnk", "source": "startmenu"},
        {"label": "计算器", "kind": "uwp", "target": "Calc!App", "source": "startapps"},
        {"label": "剪映", "kind": "exe", "target": "C:\\b\\JianyingPro.exe", "source": "registry"},
        {"label": "", "kind": "exe", "target": "C:\\c\\x.exe"},
        "不是字典",
    ]

    def test_rows_skip_garbage(self) -> None:
        rows = L.index_rows(self.ENTRIES)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][0], "希沃白板5")
        self.assertEqual(rows[1][1], "商店应用")
        self.assertEqual(rows[2][3], "卸载注册表")

    def test_filter_by_name_and_path(self) -> None:
        rows = L.index_rows(self.ENTRIES)
        self.assertEqual(len(L.filter_rows(rows, "")), 3)
        self.assertEqual([r[0] for r in L.filter_rows(rows, "白板")], ["希沃白板5"])
        self.assertEqual([r[0] for r in L.filter_rows(rows, "jianyingpro")], ["剪映"])
        self.assertEqual(L.filter_rows(rows, "不存在的词"), [])


class TestAppsJson(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "apps.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_save_keeps_comment_keys(self) -> None:
        self.path.write_text(json.dumps({"_说明": "手写的注释", "白板": ["C:\\a.exe"]}),
                             encoding="utf-8")
        user = L.load_user_file(self.path)
        self.assertEqual(user, {"白板": ["C:\\a.exe"]})
        user = L.add_alias(user, "浏览器", ["microsoft-edge:"])
        L.save_user_file(self.path, user)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["_说明"], "手写的注释")
        self.assertEqual(data["浏览器"], ["microsoft-edge:"])
        self.assertTrue(self.path.read_text(encoding="utf-8").endswith("\n"))

    def test_missing_file_is_empty(self) -> None:
        self.assertEqual(L.load_user_file(self.path), {})

    def test_string_value_becomes_list(self) -> None:
        self.path.write_text(json.dumps({"我的工具": "C:\\tools\\a.exe"}), encoding="utf-8")
        self.assertEqual(L.load_user_file(self.path), {"我的工具": ["C:\\tools\\a.exe"]})

    def test_add_overwrites_and_validates(self) -> None:
        user = L.add_alias({}, "白板", ["C:\\a.exe"])
        user = L.add_alias(user, "白板", ["C:\\b.exe"])
        self.assertEqual(user["白板"], ["C:\\b.exe"])
        with self.assertRaises(ValueError):
            L.add_alias(user, "  ", ["C:\\a.exe"])
        with self.assertRaises(ValueError):
            L.add_alias(user, "空目标", [""])
        with self.assertRaises(ValueError):
            L.add_alias(user, "_说明", ["C:\\a.exe"])

    def test_remove_and_rows_keep_order(self) -> None:
        user = {"白板": ["C:\\a.exe"], "剪映": ["C:\\b.exe"]}
        self.assertEqual([r[0] for r in L.alias_rows(user)], ["白板", "剪映"])
        user = L.remove_alias(user, "白板")
        self.assertEqual(list(user), ["剪映"])
        self.assertEqual(L.remove_alias(user, "没有这个"), {"剪映": ["C:\\b.exe"]})


class TestHotReload(unittest.TestCase):
    """客户端改完 apps.json，待命进程下一句就该用上新别名。"""

    def test_user_table_reloads_on_mtime_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "apps.json"
            path.write_text(json.dumps({"白板": ["C:\\a.exe"]}), encoding="utf-8")
            self.assertEqual(apps.install_user(path)["白板"], ["C:\\a.exe"])

            path.write_text(json.dumps({"白板": ["C:\\a.exe"], "板中板": ["C:\\b.exe"]}),
                            encoding="utf-8")
            stamp = path.stat().st_mtime + 5
            os.utime(path, (stamp, stamp))

            table = apps.user_table()
            self.assertIn("板中板", table)
            self.assertEqual(apps.lookup("板中板")[1], ("C:\\b.exe",))


class TestShellTargets(unittest.TestCase):
    def test_looks_like_path_rejects_shell_and_urls(self) -> None:
        self.assertFalse(apps.looks_like_path("shell:AppsFolder\\Calc!App"))
        self.assertFalse(apps.looks_like_path("https://example.com/x"))
        self.assertTrue(apps.looks_like_path("C:\\a\\b.exe"))
        self.assertTrue(apps.looks_like_path("%ProgramFiles%\\a.exe"))

    def test_shell_target_goes_to_shell_not_path(self) -> None:
        from unittest import mock

        user = {"计算器": ["shell:AppsFolder\\Calc!App"]}
        # 别真去拉 explorer：Windows CI 上它存在，会把 started 变成 True；
        # 这里只验证「shell: 目标交给 explorer 而不是当路径 stat」
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            _msg, started = apps.launch("计算器", user, plat="Windows")
        self.assertTrue(started)
        self.assertTrue(popen.called)
        self.assertIn("shell:AppsFolder", popen.call_args[0][0][-1])
        with mock.patch.object(apps.subprocess, "Popen", side_effect=OSError("no explorer")):
            msg, started = apps.launch("计算器", user, plat="Windows")
        self.assertFalse(started)
        self.assertIn("计算器", msg)


class TestShortcutScript(unittest.TestCase):
    def test_script_contains_both_paths(self) -> None:
        script = L.shortcut_script(Path("C:\\app\\voxance.exe"), "--client",
                                    Path("C:\\Users\\a\\Desktop\\希沃语音 客户端.lnk"))
        self.assertIn("WScript.Shell", script)
        self.assertIn("C:\\app\\voxance.exe", script)
        self.assertIn('Arguments="--client"', script)
        self.assertIn(".lnk", script)

    def test_script_survives_single_quote(self) -> None:
        script = L.shortcut_script(Path("C:\\it's\\v.exe"), "", Path("C:\\d\\x.lnk"))
        self.assertIn("''s", script)   # PowerShell 里单引号要翻倍
        self.assertNotIn("Arguments=", script)


class TestShortcutTarget(unittest.TestCase):
    def test_frozen_points_at_exe(self) -> None:
        # 用 posix 路径测：Windows 反斜杠在 Linux 上不是分隔符，with_name 会走样
        target, args = L.shortcut_target(True, Path("/app/voxance.exe"), True)
        self.assertEqual(target, Path("/app/voxance.exe"))
        self.assertEqual(args, "--client")      # 打包版已经知道自己是谁，不用 -m

    def test_source_uses_pythonw(self) -> None:
        target, args = L.shortcut_target(False, Path("/py/python.exe"), True)
        self.assertEqual(target, Path("/py/pythonw.exe"))
        self.assertEqual(args, "-m voxance --client")

    def test_source_without_pythonw_falls_back(self) -> None:
        target, args = L.shortcut_target(False, Path("/py/python.exe"), False)
        self.assertEqual(target, Path("/py/python.exe"))
        self.assertIn("-m voxance", args)

    def test_lnk_name_is_chinese(self) -> None:
        self.assertEqual(L.DESKTOP_LNK_NAME, "希沃语音 客户端.lnk")


class TestShouldCreateShortcut(unittest.TestCase):
    def test_fresh_machine_yes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(L.should_create_shortcut(Path(tmp) / "a.lnk", Path(tmp) / "m"))

    def test_existing_lnk_no(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lnk = Path(tmp) / "a.lnk"
            lnk.write_text("x", encoding="utf-8")
            self.assertFalse(L.should_create_shortcut(lnk, Path(tmp) / "m"))

    def test_marker_means_already_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "m"
            marker.write_text("ok", encoding="utf-8")
            # 用户后来自己删了图标，也不再自动重建：不然删一次长一次
            self.assertFalse(L.should_create_shortcut(Path(tmp) / "a.lnk", marker))

    def test_env_switch_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(
                L.should_create_shortcut(Path(tmp) / "a.lnk", Path(tmp) / "m", disabled=True))


class TestVoiceprintState(unittest.TestCase):
    def test_state_reads_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "voiceprint.json"
            path.write_text(json.dumps({
                "enabled": True, "threshold": 0.7, "followup": 20,
                "enrolled_at": "2027-01-01 10:00",
                "template": [0.1] * 192,
            }), encoding="utf-8")
            st = L.voiceprint_state(path)
            self.assertTrue(st["enrolled"])
            self.assertTrue(st["enabled"])
            self.assertEqual(st["threshold"], 0.7)
            self.assertEqual(st["followup"], 20)
            self.assertEqual(st["enrolled_at"], "2027-01-01 10:00")

    def test_state_without_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "voiceprint.json"
            path.write_text(json.dumps({"enabled": False}), encoding="utf-8")
            st = L.voiceprint_state(path)
            self.assertFalse(st["enrolled"])
            self.assertFalse(st["enabled"])
            self.assertEqual(st["threshold"], 0.62)
            self.assertEqual(st["followup"], 30)


class TestDispatcher(unittest.TestCase):
    def test_client_flag_is_recognised(self) -> None:
        """__main__ 里 --client 要走到客户端，不能落到「不认识的参数」。"""
        from voxance import __main__ as entry

        text = Path(entry.__file__).read_text(encoding="utf-8")
        self.assertIn('"client"', text)
        self.assertIn("--client", text)

    def test_usage_mentions_client(self) -> None:
        from voxance import __main__ as entry

        self.assertIn("--client", entry.USAGE)


if __name__ == "__main__":
    unittest.main()
