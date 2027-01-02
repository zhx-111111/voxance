"""后台同步后的主配置热替换：网页改了东西，本机助手得真的换过来。

历史上这套循环只重载了标记/宏/别名/应用，`Assistant.cfg` 和启动时建好的
WakeListener 一直持旧值 —— 网页同步完等于没生效。这里把几条行为钉住：
唤醒参数变了要换监听器、原来在跑就接着跑、没变就不要乱动、停止口令变了要换路由。
"""

import unittest
from types import SimpleNamespace
from unittest import mock

try:                      # 云主机上没有 sounddevice/numpy 时整组跳过，CI 的 Windows 任务会真跑
    from voxance import app as app_mod
except Exception:         # noqa: BLE001 - 缺音频依赖只跳过，不掩盖别的错误
    app_mod = None


def _cfg(threshold=0.25, phrase="希沃希沃", stop="结束", enabled=True):
    return SimpleNamespace(
        wake_enabled=enabled,
        wake_phrase=phrase,
        resolve_wake_dir=lambda: "/tmp/kws",
        wake_threshold=threshold,
        wake_score=1.0,
        stop_phrase=stop,
        asr_engine="sensevoice",
        asr_model="medium",
        asr_device=None,
    )


class _FakeWake:
    made: list = []

    def __init__(self, phrases, on_wake, model_dir=None, device=None,
                 threshold=0.25, score=1.0):
        self.phrases = phrases
        self.threshold = threshold
        self.model_dir = model_dir
        self._thread = None
        self.stopped = False
        self.started = False
        _FakeWake.made.append(self)

    @property
    def running(self):
        return self._thread is not None

    def start(self):
        self._thread = object()
        self.started = True

    def stop(self):
        self.stopped = True


def _subject(cfg, wake=None):
    # 真类实例但不跑 __init__：麦克风、tkinter 这些装配在测试里不需要
    obj = object.__new__(app_mod.VoxanceApp)
    obj.cfg = cfg
    obj.wake = wake
    obj.marks = SimpleNamespace()
    obj.macros = SimpleNamespace(names=lambda: [], load=lambda: None)
    obj.router = SimpleNamespace()
    obj.llm = SimpleNamespace(cfg=cfg)
    return obj


def _apply(subject, new_cfg):
    with mock.patch.object(app_mod, "resolve_input_device", return_value=(None, "默认")), \
            mock.patch("voxance.wake.WakeListener", _FakeWake), \
            mock.patch.object(app_mod.Config, "from_env", return_value=new_cfg):
        app_mod.VoxanceApp._apply_cfg(subject)


@unittest.skipIf(app_mod is None, "缺 sounddevice/numpy，音频相关测试跳过")
class HotReloadTests(unittest.TestCase):
    def setUp(self):
        _FakeWake.made = []

    @staticmethod
    def _old(threshold=0.25, started=False):
        w = _FakeWake("希沃希沃", None, threshold=threshold)
        if started:
            w.start()
        _FakeWake.made.clear()   # 只统计被测代码新建的那些
        return w

    def test_wake_threshold_change_rebuilds_listener(self):
        old = self._old()
        subject = _subject(_cfg(threshold=0.25), wake=old)

        _apply(subject, _cfg(threshold=0.4))

        self.assertTrue(old.stopped, "旧监听器必须停掉，否则两个麦克风流抢设备")
        self.assertEqual(len(_FakeWake.made), 1)
        new = _FakeWake.made[0]
        self.assertAlmostEqual(new.threshold, 0.4)
        self.assertIs(subject.wake, new)
        self.assertFalse(new.started, "旧监听器本来没跑，新监听器也不该自己开起来")
        self.assertIs(subject.cfg.wake_threshold, 0.4)

    def test_running_wake_is_resumed_after_rebuild(self):
        old = self._old(started=True)
        subject = _subject(_cfg(threshold=0.25), wake=old)

        _apply(subject, _cfg(threshold=0.5))

        newest = _FakeWake.made[-1]
        self.assertTrue(newest.started, "原来在跑的监听器换参数后要接着跑")
        self.assertAlmostEqual(newest.threshold, 0.5)

    def test_unchanged_wake_is_left_alone(self):
        old = self._old(started=True)
        subject = _subject(_cfg(), wake=old)

        _apply(subject, _cfg())

        self.assertFalse(old.stopped)
        self.assertEqual(_FakeWake.made, [])
        self.assertIs(subject.wake, old)

    def test_stop_phrase_change_rebuilds_router(self):
        subject = _subject(_cfg(stop="结束"), wake=None)
        before = subject.router

        _apply(subject, _cfg(stop="停一下"))

        self.assertIsNot(subject.router, before)
        self.assertEqual(subject.cfg.stop_phrase, "停一下")

    def test_wake_disabled_in_new_config_closes_listener(self):
        old = self._old(started=True)
        subject = _subject(_cfg(), wake=old)

        _apply(subject, _cfg(enabled=False))

        self.assertTrue(old.stopped)
        self.assertIsNone(subject.wake)

    def test_broken_config_keeps_old_one(self):
        cfg = _cfg()
        subject = _subject(cfg, wake=None)
        with mock.patch.object(app_mod.Config, "from_env", side_effect=RuntimeError("坏配置")):
            app_mod.VoxanceApp._apply_cfg(subject)
        self.assertIs(subject.cfg, cfg, "读新配置失败时不能把旧的丢掉")


if __name__ == "__main__":
    unittest.main()
