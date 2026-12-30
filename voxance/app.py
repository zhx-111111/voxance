"""主程序：把麦克风、唤醒词、路由、大模型、TTS 串成一个循环。

状态机：
  idle ──热键/唤醒──▶ listening ──识别──▶ executing ──▶ speaking ──▶ idle

三个必须处理的真实问题：
  1. 双引擎抢麦：唤醒监听和录音不能同时开，开录前先让唤醒释放设备。
  2. TTS 自激：念话时把唤醒词静音，否则自己把自己叫醒。
  3. 断句：按环境噪声基线自适应，不写死能量阈值。
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

from . import apps, tools
from .audio import Recorder, Transcriber, log_audio_devices, resolve_input_device
from .config import Config
from .dictation import AliasTable, is_stop, postprocess
from .hud import Hud
from .llm import LLM
from .router import Router
from .speech import Speaker
from .targets import MarkStore

log = logging.getLogger("voxance")

MAX_UTTERANCE = 20.0    # 单句最长录音，防卡死
TAIL_SILENCE = 0.9      # 说话后至少静这么久才断句


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname).1s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


class VoxanceApp:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.marks = MarkStore(cfg.marks_file)
        self.aliases = AliasTable()
        self._load_aliases()

        dev, dev_name = resolve_input_device(cfg.asr_device)
        self.recorder = Recorder(dev)
        self.transcriber = Transcriber(cfg.asr_engine, cfg.asr_model, cfg.language, cfg.data_dir)
        self.speaker = Speaker(cfg.tts_enabled, cfg.voice_rate, cfg.tts_voice, self._on_speaking)
        self.llm = LLM(cfg)
        self.router = Router(lambda: self.marks.names(), cfg.stop_phrase)

        self.wake = None
        if cfg.wake_enabled:
            from .wake import WakeListener

            self.wake = WakeListener(
                cfg.wake_phrase, self.on_wake,
                model_dir=cfg.resolve_wake_dir(), device=dev,
                threshold=cfg.wake_threshold, score=cfg.wake_score,
            )

        apps.install_user(cfg.apps_file)
        self.hud = Hud(cfg.hud_enabled, level_fn=self._mic_level)

        self._busy = threading.Lock()
        self._dictating = False
        self._running = True
        self._last_reply = ""
        log.info("输入：%s（%s）", dev_name, dev)

    # ================================================================ 生命周期

    def _mic_level(self) -> float:
        """给动画条用的音量，0~1。"""
        try:
            return min(1.0, max(0.0, float(self.recorder.level)) * 8.0)
        except Exception:
            return 0.0

    def run(self) -> None:
        log_audio_devices()
        log.info("模型：%s", self.cfg.model)
        threading.Thread(target=self.transcriber.warmup, daemon=True).start()

        if self.wake:
            self.wake.start()
            log.info("唤醒词已开：%s", self.cfg.wake_phrase)
        else:
            log.info("唤醒词关闭，用热键 %s", self.cfg.hotkey)

        self._start_hotkeys()
        self.hud.start()
        if self.cfg.startup_say:
            self.speaker.say("我在。" if self.cfg.language == "zh" else "Ready.")
        else:
            log.info("待命：喊唤醒词或按热键，屏幕底部会出提示条（不出声）")

        try:
            while self._running:
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        self._running = False
        try:
            if self.wake:
                self.wake.stop()
        except Exception:
            pass
        for fn in (self.hud.stop, self.speaker.stop, self.recorder.stop):
            try:
                fn()
            except Exception:
                pass
        log.info("再见。")

    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard
        except Exception as e:
            log.warning("pynput 不可用，热键关闭：%s", e)
            return

        mapping = {
            self.cfg.hotkey: self.on_hotkey,
            self.cfg.dictate_hotkey: self.on_dictate_hotkey,
        }
        try:
            self._hotkeys = keyboard.GlobalHotKeys(mapping)
            self._hotkeys.start()
            log.info("热键就绪：%s / %s", self.cfg.hotkey, self.cfg.dictate_hotkey)
        except Exception as e:
            log.warning("热键注册失败：%s", e)

    # ================================================================ 触发

    def on_wake(self) -> None:
        log.info("唤醒")
        self.on_hotkey()

    def on_hotkey(self) -> None:
        if self._dictating:
            self._end_dictation()
            return
        threading.Thread(target=self._listen_and_handle, daemon=True).start()

    def on_dictate_hotkey(self) -> None:
        if self._dictating:
            self._end_dictation()
        else:
            self._start_dictation()

    def _on_speaking(self, speaking: bool) -> None:
        """TTS 播放期间静音唤醒，否则会自己被自己叫醒。"""
        if self.wake:
            self.wake.mute(speaking)

    # ================================================================ 录音

    def _capture(self, label: str = "") -> np.ndarray | None:
        """录一句话，按噪声基线自适应断句。"""
        if self._busy.locked():
            log.info("正在处理上一句，忽略")
            return None
        with self._busy:
            if self.wake and not self.wake.pause():
                log.warning("唤醒监听未能释放麦克风")
            try:
                self.recorder.start()
                t0 = time.time()
                spoke_at = 0.0
                quiet_since = 0.0
                while time.time() - t0 < MAX_UTTERANCE:
                    time.sleep(0.05)
                    lvl = self.recorder.level
                    now = time.time()
                    if lvl >= self.recorder.speech_threshold:
                        if not spoke_at:
                            log.info("听到声音%s", label)
                        spoke_at = now
                        quiet_since = 0.0
                    elif spoke_at:
                        quiet_since = quiet_since or now
                        if self.cfg.auto_send and now - quiet_since >= max(
                            TAIL_SILENCE, self.cfg.silence_hold
                        ):
                            break
                audio = self.recorder.stop()
            finally:
                if self.wake:
                    self.wake.resume()

        if audio is None or audio.size < 8000:
            log.info("太短，忽略")
            return None
        return audio

    def _listen_and_handle(self) -> None:
        self.hud.listen()
        audio = self._capture()
        if audio is None:
            self.hud.hide()
            return
        self.hud.think()
        text = self.transcriber.transcribe(audio)
        if not text:
            self.hud.error()
            self._say("没听清。")
            return
        log.info("识别：%s", text)
        self.handle_text(self.aliases.apply(text))
        self.hud.done()

    def handle_text(self, text: str) -> None:
        intent = self.router.route(text)
        log.info("路由：%s %r", intent.kind, intent.data)

        try:
            if intent.kind == "llm":
                reply = self.llm.handle(intent.data)
                self._last_reply = reply
                self._say(reply)
                return

            if intent.kind == "command":
                self._run_command(*intent.data)
                return

            handler = getattr(self, "_do_" + intent.kind, None)
            if handler is None:
                self._say(intent.say or "这个我还不会。")
                return
            handler(intent.data)
            if intent.say:
                self._say(intent.say)

        except Exception:
            log.exception("执行 %s 失败", intent.kind)
            self._say("出错了，看日志。")

    def _say(self, text: str) -> None:
        if text:
            self.speaker.say(text)

    # ================================================================ 动作

    def _run_command(self, cmd, times: int) -> None:
        if cmd.action == "key":
            tools.call("press_keys", {"combo": cmd.value, "times": times})
        elif cmd.action == "text":
            tools.call("type_text", {"text": cmd.value})
        elif cmd.action == "func":
            self._run_func(cmd.value, times)

    def _run_func(self, value: str, times: int = 1) -> None:
        import pyautogui

        if value.startswith("scroll:"):
            tools.call("scroll", {"amount": int(value.split(":")[1]) * times})
        elif value.startswith("click:"):
            pyautogui.click(clicks=times)
        elif value.startswith("right_click:"):
            pyautogui.click(button="right", clicks=times)
        elif value.startswith("double_click:"):
            pyautogui.doubleClick()
        elif value == "screenshot":
            self._save_screenshot()

    def _save_screenshot(self) -> None:
        shot = tools.grab_screen()
        if shot is None:
            self._say("截图失败。")
            return
        from PIL import Image

        out = self.cfg.data_dir / "shots"
        out.mkdir(parents=True, exist_ok=True)
        path = out / time.strftime("shot-%Y%m%d-%H%M%S.png")
        Image.fromarray(shot).save(path)
        self._say("截好了，" + path.name)

    def _do_grid(self, index) -> None:
        tools.call("click_cell", {"index": int(index)})

    def _do_grid_move(self, index) -> None:
        from .targets import cell_center, grid_layout

        w, h = tools.screen_size()
        cols, rows = grid_layout(w, h)
        x, y = cell_center(int(index), cols, rows, w, h)
        tools.call("move_to", {"x": x, "y": y})

    def _do_grid_show(self, _data=None) -> None:
        self._show_grid()

    def _do_mark_add(self, name: str) -> None:
        tools.call("save_mark", {"name": name})

    def _do_mark_del(self, name: str) -> None:
        self.marks.remove(name)

    def _do_mark_click(self, name: str) -> None:
        tools.call("click_mark", {"name": name})

    def _do_mark_list(self, _data=None) -> None:
        names = self.marks.names()
        self._say(("标记有：" + "、".join(names[:8])) if names else "还没有标记。")

    def _do_open(self, name: str) -> None:
        """「打开浏览器」-> Edge，「打开白板」-> 希沃白板，映射见 apps.py。"""
        msg, ok = apps.launch(name)
        if ok:
            log.info(msg)
            self.hud.done()
        else:
            log.warning(msg)
            self.hud.error()
            self._say(msg)

    def _do_search(self, q: str) -> None:
        import urllib.parse
        import webbrowser

        webbrowser.open("https://www.bing.com/search?q=" + urllib.parse.quote(q))
        self._say("搜了。")

    def _do_type(self, text: str) -> None:
        tools.call("type_text", {"text": text})

    def _do_scroll(self, data) -> None:
        direction, n = data
        sign = 1 if direction in ("向下", "下") else -1
        tools.call("scroll", {"amount": sign * n})

    def _do_stop(self, _data=None) -> None:
        self.router.reset()

    def _do_dictation_start(self, _data=None) -> None:
        self._start_dictation()

    def _do_none(self, _data=None) -> None:
        pass

    # ================================================================ 网格界面

    def _show_grid(self) -> None:
        """全屏半透明网格 + 编号。点屏幕或 8 秒后关闭。"""
        try:
            import tkinter as tk
            from PIL import Image, ImageTk
        except Exception as e:
            log.warning("没有 tkinter，网格不可用：%s", e)
            self.router.reset()
            return

        shot = tools.grab_screen()
        w, h = tools.screen_size()
        from .targets import cell_center, grid_layout

        cols, rows = grid_layout(w, h, self.cfg.grid_cells)

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(str(w) + "x" + str(h) + "+0+0")
        root.attributes("-alpha", 0.55)
        canvas = tk.Canvas(root, width=w, height=h, highlightthickness=0)
        canvas.pack()

        if shot is not None:
            img = Image.fromarray(shot)
            img.thumbnail((w, h))
            photo = ImageTk.PhotoImage(img)
            canvas.create_image(w // 2, h // 2, image=photo)
            root._photo = photo

        for r in range(rows):
            for c in range(cols):
                idx = r * cols + c + 1
                x, y = cell_center(idx, cols, rows, w, h)
                cw, ch = w / cols, h / rows
                canvas.create_rectangle(x - cw / 2, y - ch / 2, x + cw / 2, y + ch / 2,
                                        outline="#39d0ff", width=1)
                if cw > 30 and ch > 22:
                    canvas.create_text(x, y, text=str(idx), fill="#f2fbff",
                                       font=("Consolas", max(7, int(min(cw, ch) / 3))))

        def close(_e=None):
            root.destroy()

        canvas.bind_all("<Escape>", close)
        canvas.bind_all("<Button-1>", close)
        root.after(0, root.focus_force)
        root.after(8000, close)
        root.mainloop()

    # ================================================================ 听写

    def _start_dictation(self) -> None:
        self._dictating = True
        self._say("开始听写，说结束就停。")
        self._dictation_loop()

    def _dictation_loop(self) -> None:
        while self._dictating and self._running:
            self.hud.listen()
            audio = self._capture("[dictation]")
            if audio is None:
                continue
            raw = self.transcriber.transcribe(audio)
            if not raw:
                continue
            if is_stop(raw):
                self._end_dictation()
                return
            text = postprocess(self.aliases.apply(raw))
            if not text:
                continue
            self.hud.done()
            log.info("上屏：%s", text)
            suffix = "" if _ends_cjk(text) else " "
            tools.call("type_text", {"text": text + suffix})

    def _end_dictation(self) -> None:
        self._dictating = False
        self.router.reset()
        self._say("听写结束。")

    # ================================================================ 其它

    def _load_aliases(self) -> None:
        import json

        try:
            if self.cfg.aliases_file.exists():
                data = json.loads(self.cfg.aliases_file.read_text(encoding="utf-8"))
                for k, v in data.items():
                    self.aliases.add(k, v)
                log.info("载入别名 %d 条", len(data))
        except Exception as e:
            log.warning("读别名失败：%s", e)


def _ends_cjk(text: str) -> bool:
    return bool(text) and "\u4e00" <= text[-1] <= "\u9fff"


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser("voxance", description="Windows 语音助手")
    ap.add_argument("--debug", action="store_true", help="输出调试日志")
    ap.add_argument("--no-wake", action="store_true", help="本次关闭唤醒词")
    ap.add_argument("--say", help="不启动麦克风，直接把一句话交给它（除错用）")
    args = ap.parse_args()

    setup_logging(args.debug)
    cfg = Config.from_env()
    if args.no_wake:
        object.__setattr__(cfg, "wake_enabled", False)

    app = VoxanceApp(cfg)
    if args.say:
        app.handle_text(args.say)
        time.sleep(2.0)
        app.shutdown()
        return 0
    app.run()
    return 0
