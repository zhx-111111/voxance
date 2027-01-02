"""多通道轮转：一条挂了自动换下一条，看不了图的通道不发截图。"""
import dataclasses
import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from voxance.config import Config, LLMProfile, llm_profiles
from voxance.llm import LLM, _strip_images


def _cfg(**kw) -> Config:
    return dataclasses.replace(Config.from_env(), **kw)


def _prof(model="glm-4.6v-flash", vision=True, key="k1", base="https://open.bigmodel.cn/api/paas/v4"):
    return LLMProfile(base_url=base, model=model, api_key=key, name=model, vision=vision)


class _Msg:
    def __init__(self, content="好了", calls=None):
        self.content = content
        self.tool_calls = calls


class _Resp:
    def __init__(self, content="好了"):
        self.choices = [type("C", (), {"message": _Msg(content)})()]


class _FakeClient:
    def __init__(self, fail=None, content="好了"):
        self.fail = fail
        self.content = content
        self.calls = []
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError(self.fail)
        return _Resp(self.content)


class TestParse(unittest.TestCase):
    def test_new_format(self):
        lf = {"providers": [
            {"name": "智谱", "base_url": "https://a/v4", "model": "glm-4.6v-flash", "api_key_env": "K1"},
            {"name": "Agnes", "base_url": "https://b/v1", "model": "agnes-2.5-flash", "api_key_env": "K2",
             "vision": False},
            {"name": "空", "model": "", "api_key": "sk-legacy"},
        ]}
        with mock.patch.dict(os.environ, {"K1": "k1", "K2": "k2", "OPENAI_API_KEY": "", "VOXANCE_API_KEY": "", "VOXANCE_MODEL": ""}, clear=True):
            profs = llm_profiles(lf)
        self.assertEqual([p.model for p in profs], ["glm-4.6v-flash", "agnes-2.5-flash"])
        self.assertEqual([p.name for p in profs], ["智谱", "Agnes"])
        self.assertFalse(profs[1].vision)

    def test_old_flat_format_still_works(self):
        profs = llm_profiles({"api_key": "sk", "base_url": "https://x/v1", "model": "deepseek-chat"})
        self.assertEqual(len(profs), 1)
        self.assertEqual(profs[0].model, "deepseek-chat")

    def test_duplicate_same_base_and_model_dropped(self):
        same = {"base_url": "https://x/v1", "model": "m", "api_key_env": "K"}
        with mock.patch.dict(os.environ, {"K": "k"}):
            self.assertEqual(len(llm_profiles({"providers": [same, dict(same)]})), 1)

    def test_bad_numbers_fall_back(self):
        profs = llm_profiles({"providers": [
            {"base_url": "https://x/v1", "model": "m", "api_key": "legacy",
             "max_tokens": "很多", "temperature": "唔"}]})
        self.assertEqual((profs[0].max_tokens, profs[0].temperature), (1024, 0.2))


class TestRotation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["VOXANCE_DATA_DIR"] = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("VOXANCE_DATA_DIR", None)
        for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "VOXANCE_MODEL", "K1", "K2", "M1"):
            os.environ.pop(k, None)

    def _llm(self, *profs):
        cfg = _cfg(llm_providers=tuple(profs))
        llm = LLM(cfg)
        llm._watch_config = lambda: None   # 测试里手动控制，别去读 data 目录
        return llm

    def test_falls_back_to_second(self):
        llm = self._llm(_prof("glm-4.6v-flash"), _prof("agnes-2.5-flash", base="https://b/v1"))
        bad, good = _FakeClient(fail="500 server error"), _FakeClient(content="白板开了")
        mapping = {"glm-4.6v-flash": bad, "agnes-2.5-flash": good}
        llm._client_for = lambda p: mapping[p.model]      # type: ignore[assignment]

        self.assertEqual(llm.handle("打开白板"), "白板开了")
        self.assertTrue(bad.calls and good.calls)
        self.assertEqual(llm._active.model, "agnes-2.5-flash")
        self.assertEqual(llm._prefer, 1)

    def test_sticky_prefer_goes_first(self):
        llm = self._llm(_prof("a", base="https://a/v1"), _prof("b", base="https://b/v1"))
        ca, cb = _FakeClient(content="A"), _FakeClient(content="B")
        llm._client_for = lambda p: {"a": ca, "b": cb}[p.model]   # type: ignore[assignment]
        llm.handle("说话")
        llm._prefer = 1                                   # 上次用的是 b
        llm.handle("再说")
        self.assertEqual(cb.calls[0]["model"], "b")       # 上次成功的是 b，先试它
        self.assertEqual(len(ca.calls), 1)                # a 这次完全没被碰

    def test_all_fail_gives_advice(self):
        llm = self._llm(_prof("a", base="https://a/v1"), _prof("b", base="https://b/v1"))
        llm._client_for = lambda p: _FakeClient(fail="429 rate limit")  # type: ignore[assignment]
        out = llm.handle("打开知乎")
        self.assertIn("通道", out)

    def test_no_vision_channel_gets_no_image(self):
        llm = self._llm(_prof("text-only", vision=False))
        c = _FakeClient()
        llm._client_for = lambda p: c    # type: ignore[assignment]
        llm.handle("打开浏览器")
        sent = c.calls[0]["messages"]
        blob = json.dumps(sent, ensure_ascii=False)
        self.assertNotIn("image_url", blob)

    def test_strip_images_keeps_text(self):
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": "看这里"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAA"}},
        ]}]
        out = _strip_images(msgs)
        self.assertEqual(out[0]["content"], [{"type": "text", "text": "看这里"}])
        self.assertIn("image_url", json.dumps(msgs))   # 原对象没被改


class TestConfigView(unittest.TestCase):
    """api_key/model/base_url 这些老字段仍取第一条，别的模块不用改。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["VOXANCE_DATA_DIR"] = self.tmp.name
        for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "VOXANCE_MODEL", "K1", "K2", "M1"):
            os.environ.pop(k, None)

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("VOXANCE_DATA_DIR", None)

    def test_first_provider_wins(self):
        Path(self.tmp.name, "llm.json").write_text(json.dumps({"providers": [
            {"base_url": "https://a/v1", "model": "m1", "api_key_env": "K1"},
            {"base_url": "https://b/v1", "model": "m2", "api_key_env": "K2"},
        ]}), encoding="utf-8")
        os.environ.update({"K1": "k1", "K2": "k2"})
        cfg = Config.from_env()
        self.assertEqual((cfg.model, cfg.api_key), ("m1", "k1"))
        self.assertEqual(len(cfg.usable_providers), 2)

    def test_env_key_goes_first(self):
        Path(self.tmp.name, "llm.json").write_text(json.dumps({"providers": [
            {"base_url": "https://a/v1", "model": "m1", "api_key_env": "M1"}]}), encoding="utf-8")
        os.environ["M1"] = "k1"
        os.environ["OPENAI_API_KEY"] = "sk-env"
        os.environ["VOXANCE_MODEL"] = "gpt-4o-mini"
        cfg = Config.from_env()
        self.assertEqual((cfg.api_key, cfg.model), ("sk-env", "gpt-4o-mini"))
        self.assertEqual([p.model for p in cfg.usable_providers], ["gpt-4o-mini", "m1"])


if __name__ == "__main__":
    unittest.main()
