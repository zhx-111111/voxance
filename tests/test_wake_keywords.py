"""唤醒词 keywords.txt 的解析：_read_lines / _tag_of / _norm_tag。

这三个助手函数曾经整段丢失，wake.py 一构造 WakeListener 就 NameError，
而当时打包流程把这种错误吞掉了（见 scripts/verify_bundle.py 的注释）。
"""
from __future__ import annotations

import unittest
from pathlib import Path

try:  # 需要 numpy + sounddevice，本地缺依赖就跳过
    from voxance import wake

    HAVE_WAKE = True
except Exception:  # pragma: no cover - 仅在缺依赖的环境里走这里
    wake = None  # type: ignore[assignment]
    HAVE_WAKE = False


class NormTagTest(unittest.TestCase):
    def test_写法归一(self) -> None:
        if not HAVE_WAKE:
            self.skipTest("缺 numpy / sounddevice")
        cases = {
            "seewo seewo": "seewoseewo",
            "seewo-seewo": "seewoseewo",
            "seewo_seewo": "seewoseewo",
            "seewo.seewo": "seewoseewo",
            " SeeWo ": "seewo",          # 单个词带空格归一成一个，不该被当成重复
        }
        for raw, want in cases.items():
            self.assertEqual(wake._norm_tag(raw), want, raw)

    def test_中文原样(self) -> None:
        if not HAVE_WAKE:
            self.skipTest("缺 numpy / sounddevice")
        self.assertEqual(wake._norm_tag("希沃希沃"), "希沃希沃")

    def test_空值(self) -> None:
        if not HAVE_WAKE:
            self.skipTest("缺 numpy / sounddevice")
        self.assertEqual(wake._norm_tag(""), "")
        self.assertEqual(wake._norm_tag(None), "")


class TagOfTest(unittest.TestCase):
    def test_取最后一段(self) -> None:
        if not HAVE_WAKE:
            self.skipTest("缺 numpy / sounddevice")
        self.assertEqual(wake._tag_of("x ī w ò x ī w ò @希沃希沃"), "希沃希沃")
        self.assertEqual(wake._tag_of("s ī w ò @a@b"), "b")
        self.assertEqual(wake._tag_of("没有 at 的行"), "没有 at 的行")


class ReadLinesTest(unittest.TestCase):
    def test_跳过空行与注释(self) -> None:
        if not HAVE_WAKE:
            self.skipTest("缺 numpy / sounddevice")
        tmp = Path(self._tmpdir())
        f = tmp / "keywords.txt"
        f.write_text("# 注释\n\n x i1 @希沃希沃 \n\n", encoding="utf-8")
        self.assertEqual(wake._read_lines(f), ["x i1 @希沃希沃"])

    def test_文件不存在返回空(self) -> None:
        if not HAVE_WAKE:
            self.skipTest("缺 numpy / sounddevice")
        self.assertEqual(wake._read_lines(Path("/nonexistent/keywords.txt")), [])

    def _tmpdir(self) -> str:
        import tempfile

        d = tempfile.mkdtemp(prefix="voxance-kw-")
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d


class BundledKeywordsTest(unittest.TestCase):
    def test_自带关键词能解析出两个tag(self) -> None:
        if not HAVE_WAKE:
            self.skipTest("缺 numpy / sounddevice")
        lines = wake._read_lines(wake.BUNDLED)
        tags = {wake._norm_tag(wake._tag_of(ln)) for ln in lines if wake._tag_of(ln)}
        self.assertIn("希沃希沃", tags)
        self.assertIn("seewoseewo", tags)


if __name__ == "__main__":
    unittest.main()
