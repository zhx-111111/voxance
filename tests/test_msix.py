"""MSIX 打包工程的静态校验：清单合法、图标齐全、尺寸对得上。

这些错误在 Windows 上要跑完 PyInstaller（几分钟）才知道，而且 MakeAppx 的
报错很含糊（"指定的图像无效"不告诉你哪一张）。所以在这里先用纯 Python 卡一遍：
上传 Partner Center 被拒的常见原因（标识占位没替换、图标尺寸不对、清单结构不合法）
全部提前暴露。
"""
from __future__ import annotations

import re
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
PACKAGING = PROJECT / "packaging"
MANIFEST = PACKAGING / "AppxManifest.xml"
ASSETS = PACKAGING / "msix" / "Assets"

from scripts import verify_bundle

NS = {
    "": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "uap5": "http://schemas.microsoft.com/appx/manifest/uap/windows10/5",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
}

# 清单里引用的每个图，按文件名推它该有的像素尺寸
EXPECTED_SIZE = {
    "StoreLogo.png": (50, 50),
    "Square44x44Logo.png": (44, 44),
    "Square150x150Logo.png": (150, 150),
    "Wide310x150Logo.png": (310, 150),
    "LargeTile.png": (310, 310),
    "SplashScreen.png": (620, 300),
}

PLACEHOLDERS = ("__IDENTITY_NAME__", "__PUBLISHER__", "__PUBLISHER_DISPLAY_NAME__", "__VERSION__")


def setUpModule() -> None:
    """图标是生成物、不入库，所以先把它们现出来。

    `make_assets.py` 用纯 Pillow 画图（源图可选），跑一次 0.3 秒，
    顺手也验证了脚本本身没坏 —— clone 下来没跑过脚本的人也不会看到一片红。
    """
    if (ASSETS / "voxance.ico").is_file() and (ASSETS / "LargeTile.png").is_file():
        return
    subprocess.run(
        [sys.executable, str(PACKAGING / "make_assets.py")],
        check=True,
        cwd=str(PROJECT),
        stdout=subprocess.DEVNULL,
    )


class TestBundleModuleInventory(unittest.TestCase):
    def test_recursive_client_tabs_are_required(self):
        modules = verify_bundle.source_modules()
        self.assertIn("voxance.client.core", modules)
        self.assertIn("voxance.client.tabs.health", modules)
        self.assertIn("voxance.device", modules)


class TestManifest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = MANIFEST.read_text(encoding="utf-8")

    def test_is_valid_xml(self) -> None:
        ET.fromstring(self.text)  # 解析失败就抛

    def test_placeholders_present(self) -> None:
        for name in PLACEHOLDERS:
            self.assertIn(name, self.text, f"清单缺占位符 {name}，打包脚本替换不了")

    def test_full_trust_entry_point(self) -> None:
        self.assertIn('EntryPoint="Windows.FullTrustApplication"', self.text)
        self.assertIn('Name="runFullTrust"', self.text)

    def test_identity_architecture_matches_build(self) -> None:
        self.assertIn('ProcessorArchitecture="x64"', self.text)

    def test_min_version_is_win10_2004(self) -> None:
        # 19041 是 Store 目前对 MSIX 的最低要求之一；写低了商店直接拒
        root = ET.fromstring(self.text)
        family = root.find(".//{http://schemas.microsoft.com/appx/manifest/foundation/windows10}TargetDeviceFamily")
        self.assertIsNotNone(family)
        self.assertEqual(family.get("Name"), "Windows.Desktop")
        self.assertEqual(family.get("MinVersion"), "10.0.19041.0")

    def test_startup_task_is_off_by_default(self) -> None:
        """商店不允许装完就静默自启，Enabled 必须是 false。"""
        root = ET.fromstring(self.text)
        task = root.find(".//uap5:StartupTask", NS)
        self.assertIsNotNone(task, "清单里应该有 startupTask 扩展")
        self.assertEqual(task.get("Enabled"), "false")
        self.assertTrue(task.get("TaskId"))
        self.assertTrue(task.get("DisplayName"))

    def test_execution_alias_declared(self) -> None:
        """商店版没有控制台：装完要跑 prepare 下模型，所以必须有命令行别名。"""
        root = ET.fromstring(self.text)
        alias = root.find(".//uap5:ExecutionAlias", NS)
        self.assertIsNotNone(alias, "清单里应该声明 appExecutionAlias")
        self.assertEqual(alias.get("Alias"), "voxance.exe")

    def test_tile_text_lengths(self) -> None:
        root = ET.fromstring(self.text)
        for node in root.iter():
            for attr in ("ShortName", "DisplayName"):
                value = node.get(attr)
                if value:
                    self.assertLessEqual(len(value), 40, f"{attr} 超过 40 字符：{value}")

    def test_manifest_executable_is_relative_subdir(self) -> None:
        """exe 放在包内 voxance\\ 子目录，打包脚本的复制目标要和它一致。"""
        root = ET.fromstring(self.text)
        apps = root.findall(".//{http://schemas.microsoft.com/appx/manifest/foundation/windows10}Application")
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0].get("Executable"), "voxance\\voxance.exe")


class TestAssets(unittest.TestCase):
    def test_all_referenced_images_exist(self) -> None:
        text = MANIFEST.read_text(encoding="utf-8")
        names = set(re.findall(r"Assets\\([A-Za-z0-9.\-]+\.png)", text))
        self.assertGreaterEqual(len(names), 6, f"清单引用的图太少：{names}")
        for name in names:
            self.assertTrue((ASSETS / name).is_file(), f"缺图 {name}（先跑 packaging/make_assets.py）")

    def test_referenced_image_sizes(self) -> None:
        from PIL import Image

        for name, size in EXPECTED_SIZE.items():
            path = ASSETS / name
            if not path.is_file():
                self.fail(f"缺图 {name}")
            with Image.open(path) as im:
                self.assertEqual(im.size, size, f"{name} 尺寸应为 {size}，实际 {im.size}")

    def test_scale_variants(self) -> None:
        from PIL import Image

        pairs = [
            ("Square44x44Logo.scale-200.png", (88, 88)),
            ("Square150x150Logo.scale-200.png", (300, 300)),
            ("Wide310x150Logo.scale-200.png", (620, 300)),
            ("StoreLogo.scale-200.png", (100, 100)),
        ]
        for name, size in pairs:
            path = ASSETS / name
            self.assertTrue(path.is_file(), f"缺 scale-200 变体 {name}")
            with Image.open(path) as im:
                self.assertEqual(im.size, size)

    def test_targetsize_variants(self) -> None:
        """开始菜单在不同 DPI / 不同位置取的是 targetsize 那一套。"""
        for t in (16, 24, 32, 48, 256):
            self.assertTrue((ASSETS / f"Square44x44Logo.targetsize-{t}.png").is_file(), f"缺 targetsize-{t}")

    def test_icon_is_multi_size(self) -> None:
        from PIL import Image

        ico = ASSETS / "voxance.ico"
        self.assertTrue(ico.is_file())
        with Image.open(ico) as im:
            sizes = sorted(im.ico.sizes()) if hasattr(im, "ico") else []
        self.assertGreaterEqual(len(sizes), 5, f"ico 里只有 {len(sizes)} 个尺寸")

    def test_icon_corners_are_transparent(self) -> None:
        """四角必须透明：不透明的话开始菜单里会顶着一块白方块。"""
        from PIL import Image

        with Image.open(ASSETS / "LargeTile.png") as im:
            im = im.convert("RGBA")
            for xy in ((1, 1), (im.width - 2, 1), (1, im.height - 2), (im.width - 2, im.height - 2)):
                self.assertEqual(im.getpixel(xy)[3], 0, f"{xy} 应该是透明的")

    def test_master_icon_is_square(self) -> None:
        """生成母图是正方形，否则各尺寸会被拉变形。"""
        sys.path.insert(0, str(PACKAGING))
        import make_assets  # noqa: E402  只在测试里用

        master = make_assets.load_master()
        self.assertEqual(master.width, master.height)

    def test_generator_needs_no_binary_assets(self) -> None:
        """仓库不放二进制：源图可选，缺失时纯代码画。"""
        text = (PACKAGING / "make_assets.py").read_text(encoding="utf-8")
        self.assertIn("def draw_icon", text)
        self.assertIn("if SRC.exists()", text)


class TestBuildScript(unittest.TestCase):
    def test_script_exists_with_bom(self) -> None:
        """PowerShell 5.1 读无 BOM 的 UTF-8 会把中文当 ANSI，报一堆乱码错误。"""
        path = PACKAGING / "build-msix.ps1"
        self.assertTrue(path.is_file())
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"), "脚本要保存为 UTF-8 with BOM")

    def test_script_wires_sdk_tools_and_params(self) -> None:
        text = (PACKAGING / "build-msix.ps1").read_text(encoding="utf-8-sig")
        for token in ("makeappx", "signtool", "SelfSign", "NoStartupTask", "SkipBuild",
                      "AppxManifest.xml", "AppxPackage", "MakeAppx"):
            self.assertIn(token.lower(), text.lower(), f"打包脚本缺 {token}")

    def test_spec_has_frozen_imports(self) -> None:
        text = (PACKAGING / "voxance.spec").read_text(encoding="utf-8")
        for token in ("sherpa_onnx", "sounddevice", "tkinter", "pyttsx3.drivers.sapi5", "assets"):
            self.assertIn(token, text, f"spec 缺 {token}，冻结后运行会 ImportError")
        self.assertIn("VOXANCE_CONSOLE", text, "spec 要能用 VOXANCE_CONSOLE 切回控制台版")

    def test_identity_file_supported(self) -> None:
        """身份三件套能写进 JSON 只抄一次，免得手打出「标识不匹配」。"""
        text = (PACKAGING / "build-msix.ps1").read_text(encoding="utf-8-sig")
        for token in ("IdentityFile", "identity.json", "identity_name", "publisher_display_name"):
            self.assertIn(token, text, f"打包脚本缺 {token}")

    def test_identity_example_is_valid(self) -> None:
        import json

        data = json.loads((PACKAGING / "identity.example.json").read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"identity_name", "publisher", "publisher_display_name"})
        self.assertTrue(data["publisher"].startswith("CN="))

    def test_spec_uses_onedir(self) -> None:
        """onedir：exe 不带自身依赖，依赖靠 COLLECT 摊在目录里（onefile 每次启动要解压）。"""
        text = (PACKAGING / "voxance.spec").read_text(encoding="utf-8")
        self.assertIn("COLLECT(", text)
        self.assertIn("exclude_binaries=True", text)


class TestRepoHygiene(unittest.TestCase):
    def test_gitignore_skips_build_output(self) -> None:
        """build/ 里是几十 MB 的冻结产物，绝不能入库。"""
        text = (PROJECT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("build/", text)
        self.assertIn("dist/", text)

    def test_gitignore_skips_identity_and_screenshots(self) -> None:
        """真值身份文件与商店截图都是本机的东西，不该进仓库。"""
        text = (PROJECT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("packaging/identity.json", text)
        self.assertIn("assets/store/screenshots/", text)

    def test_gitignore_skips_generated_icons(self) -> None:
        """图标是生成物，入库只会让仓库里多一堆二进制。"""
        text = (PROJECT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("packaging/msix/Assets/", text)
        self.assertIn("assets/store/icon-1024.png", text)


if __name__ == "__main__":
    unittest.main()
