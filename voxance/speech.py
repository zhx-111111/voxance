"""语音回话（TTS）。

Windows 上直接用 SAPI（同步调用，稳定），音色按 VOXANCE_TTS_VOICE 里给的
关键字挑，例如 Huihui / Xiaoxiao / Yaoyao。非 Windows 退到 pyttsx3。

对外暴露 on_speaking 回调：播放期间要把唤醒词静音，否则助手念出来的话
里若含唤醒词，会把自己又叫醒，形成死循环。
"""
from __future__ import annotations

import logging
import queue
import threading
from typing import Callable

log = logging.getLogger("voxance.speech")

LEAD_SILENCE_MS = 300
RECONFIG = "\x00reconfig"   # 队列里的重建标记：只有音色变了才塞  # 蓝牙/省电输出设备起播会吞掉第一个字


class Speaker:
    def __init__(
        self,
        enabled: bool = True,
        rate: int = 200,
        voice_hint: str = "Huihui",
        on_speaking: Callable[[bool], None] | None = None,
    ) -> None:
        self.enabled = enabled
        self._rate = rate
        self.voice_hint = voice_hint
        self.on_speaking = on_speaking
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._speaking = threading.Event()

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def start(self) -> None:
        if self._thread is not None or not self.enabled:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def say(self, text: str) -> None:
        if not self.enabled or not text.strip():
            return
        self.start()
        self._queue.put(text)

    def stop(self) -> None:
        if self._thread is not None:
            self._queue.put(None)

    def set_rate(self, rate: int) -> None:
        self._rate = rate

    def can_speak(self) -> bool:
        """这台机器上到底有没有能出声的引擎。窗口的「试听」先问它，别让人以为是静音。"""
        try:
            return self._make_speak_fn() is not None
        except Exception:
            return False

    def reconfigure(self, enabled: bool | None = None, rate: int | None = None,
                    voice: str | None = None) -> None:
        """网页/窗口改了朗读设置就调它：不重启待命，也不等下一句。

        音色变了必须让朗读线程重建引擎（SAPI 的 SpVoice 是绑死音色的），
        所以往队列塞一个重建标记；纯改语速/开关就不必重建。
        """
        rebuild = False
        if rate is not None:
            self._rate = int(rate)
        if voice is not None and str(voice) != self._voice_hint:
            self._voice_hint = str(voice)
            rebuild = True
        if enabled is not None:
            self.enabled = bool(enabled)
        if self.enabled:
            self.start()
        if rebuild and self._thread is not None:
            self._queue.put(RECONFIG)

    # ---------------- 内部 ----------------

    def _run(self) -> None:
        speak = self._make_speak_fn()
        if speak is None:
            self.enabled = False
            return
        while True:
            text = self._queue.get()
            if text is None:
                return
            if text == RECONFIG:
                again = self._make_speak_fn()
                if again is None:
                    self.enabled = False
                    return
                speak = again
                continue
            if not text.strip():
                continue
            self._speaking.set()
            if self.on_speaking:
                self.on_speaking(True)
            try:
                log.info("朗读：%s", text[:60])
                speak(text)
            except Exception:
                log.exception("TTS 失败")
            finally:
                self._speaking.clear()
                if self.on_speaking:
                    self.on_speaking(False)

    def _make_speak_fn(self):
        try:
            import pythoncom  # pywin32

            pythoncom.CoInitialize()
        except Exception:
            pythoncom = None

        # --- Windows SAPI ---
        try:
            import win32com.client
            from xml.sax.saxutils import escape

            voice = win32com.client.Dispatch("SAPI.SpVoice")
            voice.Rate = max(-10, min(10, round((self._rate - 200) / 20)))
            self._select_voice(voice)
            SVSFIsXML = 8

            def speak(text: str) -> None:
                voice.Speak(f'<silence msec="{LEAD_SILENCE_MS}"/>{escape(text)}', SVSFIsXML)

            log.info("TTS ready: Windows SAPI")
            return speak
        except Exception as e:
            log.info("SAPI 不可用（%s），尝试 pyttsx3", e)

        # --- pyttsx3 ---
        try:
            import pyttsx3

            def speak(text: str) -> None:
                engine = pyttsx3.init()  # 每次新建，避开 run-loop 卡死
                engine.setProperty("rate", self._rate)
                try:
                    for v in engine.getProperty("voices"):
                        if self.voice_hint.lower() in (v.name or "").lower():
                            engine.setProperty("voice", v.id)
                            break
                except Exception:
                    pass
                engine.say(text)
                engine.runAndWait()
                engine.stop()

            log.info("TTS ready: pyttsx3")
            return speak
        except Exception as e:
            log.warning("没有可用的 TTS 后端，已关闭：%s", e)
            return None

    def _select_voice(self, voice) -> None:  # noqa: ANN001
        try:
            tokens = voice.GetVoices()
            for i in range(tokens.Count):
                tok = tokens.Item(i)
                desc = tok.GetDescription() or ""
                if self.voice_hint.lower() in desc.lower():
                    voice.Voice = tok
                    log.info("TTS 音色：%s", desc)
                    return
            log.info("没找到含 %r 的音色，用系统默认", self.voice_hint)
        except Exception as e:
            log.debug("选音色失败：%s", e)
