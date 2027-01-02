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
import os
import threading
import time

import numpy as np

from . import apps, cloud, crash, fileindex, macros, ttssettings, wakesettings, tools
from .audio import Recorder, Transcriber, log_audio_devices, resolve_input_device
from .config import Config
from .dictation import AliasTable, is_stop, postprocess
from .grid import GridOverlay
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
        self.macros = macros.MacroStore(cfg.macros_file)
        self._recording: list[dict] | None = None    # 录制中的步骤
        self._naming = ""                            # 录完等名字阶段："await" 表示等名字
        self._pending_steps: list[dict] = []
        self.aliases = AliasTable()
        self._load_aliases()

        dev, dev_name = resolve_input_device(cfg.asr_device)
        self.recorder = Recorder(dev)
        self.transcriber = Transcriber(cfg.asr_engine, cfg.asr_model, cfg.language, cfg.data_dir)
        self.speaker = Speaker(cfg.tts_enabled, cfg.voice_rate, cfg.tts_voice, self._on_speaking)
        self.llm = LLM(cfg)
        self.router = Router(lambda: self.marks.names(), cfg.stop_phrase,
                             macro_names=lambda: self.macros.names())

        # 标记只留一份：模型层 save_mark 和语音层 mark_click 必须看到同一批点
        tools.set_mark_store(self.marks)
        self.grid = GridOverlay(cfg.grid_cells, grab=tools.grab_screen)
        tools.set_grid_overlay(self._grid_for_llm)
        tools.set_macro_store(self.macros)
        tools.set_macro_runner(self._run_macro)

        self.wake = None
        if cfg.wake_enabled:
            from .wake import WakeListener

            self.wake = WakeListener(
                cfg.wake_phrase, self.on_wake,
                model_dir=cfg.resolve_wake_dir(), device=dev,
                threshold=cfg.wake_threshold, score=cfg.wake_score,
            )

        apps.install_user(cfg.apps_file)

        # 云端同步：没配地址就是个哑对象，所有调用都自短路，不影响本机运行
        self.cloud = cloud.Cloud(cfg.sync_url, cfg.sync_token, cfg.data_dir, gate=cfg.sync_gate)
        self.hud = Hud(cfg.hud_enabled, level_fn=self._mic_level)
        self._tts_mtime = -1.0   # 朗读设置的 mtime 基线，主循环里用来热重载
        self._wake_mtime = -1.0  # 唤醒词设置的 mtime 基线，改了就地重建唤醒监听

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

    def _startup_sync(self) -> None:
        """开机拉一次：云端比本机新就覆盖本地，然后重新载入三份内存表。"""
        result = self.cloud.sync()
        log.info("云端同步：%s", result)
        if result.startswith("拉了"):
            self._reload_local()

    def _cloud_loop(self) -> None:
        """同步、接收加密 Key、处理网页明确发起的单步试跑；失败只记日志。"""
        self._startup_sync()
        while self._running:
            try:
                changed = self.cloud.pull()
                if changed:
                    self._reload_local()
                    log.info("网页配置已同步到本机：%s", "、".join(changed))
                for item in self.cloud.poll_macro_runs():
                    try:
                        _msg, ok = self._run_macro(str(item.get("name") or ""), only_step=int(item.get("step_index", -1)))
                        self.cloud.ack_macro_run(int(item["id"]), ok)
                    except Exception as e:
                        log.warning("网页单步试跑失败：%s", e)
                        self.cloud.ack_macro_run(int(item["id"]), False)
            except Exception as e:
                log.info("云端后台轮询：%s", e)
            for _ in range(25):
                if not self._running:
                    return
                time.sleep(0.2)

    def _reload_local(self) -> None:
        self.marks.load()
        self.macros.load()
        self._load_aliases()
        try:
            apps.install_user(self.cfg.apps_file)
        except Exception as e:
            log.warning("重载应用别名失败：%s", e)
        self._apply_cfg()

    @staticmethod
    def _wake_sig(cfg: Config) -> tuple:
        """唤醒相关的全部可调项；有一个变了就得换监听器。"""
        return (
            bool(cfg.wake_enabled),
            cfg.wake_phrase,
            str(cfg.resolve_wake_dir()),
            float(cfg.wake_threshold),
            float(cfg.wake_score),
        )

    def _rebuild_wake(self, cfg: Config) -> None:
        """唤醒词/阈值换了就整个换掉监听器。

        sherpa 的 keyword threshold 是在建流时传进去的，改属性对已经在跑的流无效，
        所以只能停掉旧的、按新参数建一个新的；原来在跑就自动接着跑。
        """
        old = self.wake
        was_running = bool(old is not None and old.running)
        if old is not None:
            try:
                old.stop()
            except Exception as e:
                log.warning("停旧唤醒监听失败：%s", e)
        self.wake = None
        if cfg.wake_enabled:
            from .wake import WakeListener

            dev, _name = resolve_input_device(cfg.asr_device)
            self.wake = WakeListener(
                cfg.wake_phrase, self.on_wake,
                model_dir=cfg.resolve_wake_dir(), device=dev,
                threshold=cfg.wake_threshold, score=cfg.wake_score,
            )
            if was_running:
                self.wake.start()
            log.info("唤醒监听已按新配置重建：%s，阈值 %.2f", cfg.wake_phrase, cfg.wake_threshold)
        else:
            log.info("唤醒监听已按新配置关闭")

    def _apply_cfg(self) -> None:
        """主配置热替换：网页推下来的模型/朗读/停止口令/唤醒参数当场生效。

        识别引擎和麦克风是进程启动时绑死的（sherpa 模型、sounddevice 流），
        这两项照旧要重启，所以只记一条日志，不假装换好了。
        """
        try:
            new = Config.from_env()
        except Exception as e:
            log.warning("重读主配置失败，继续用旧的：%s", e)
            return
        old = self.cfg
        if self._wake_sig(new) != self._wake_sig(old):
            self._rebuild_wake(new)
        if new.stop_phrase != old.stop_phrase:
            self.router = Router(lambda: self.marks.names(), new.stop_phrase,
                                 macro_names=lambda: self.macros.names())
            log.info("停止口令已换成：%s", new.stop_phrase)
        if (new.asr_engine, new.asr_model, new.asr_device) != (
                old.asr_engine, old.asr_model, old.asr_device):
            log.info("识别引擎/模型/麦克风变了，需要重启 voxance 才生效")
        self.cfg = new
        # 模型层自己也盯着 llm.json，但这里顺手把指针换掉，免得它多读一次旧配置
        if getattr(self, "llm", None) is not None and hasattr(self.llm, "cfg"):
            self.llm.cfg = new

    def _push_cloud(self) -> None:
        """本机改了东西就整包推上去，后台线程做，不挡下一步操作。"""
        if not self.cloud.enabled:
            return

        def job() -> None:
            try:
                self.cloud.push()
                log.info("已把本机配置推上云")
            except Exception as e:
                log.warning("推云端失败：%s", e)

        threading.Thread(target=job, daemon=True).start()

    def run(self) -> None:
        log_audio_devices()
        log.info("模型：%s", self.cfg.model)
        threading.Thread(target=self.transcriber.warmup, daemon=True).start()
        if self.cloud.enabled:
            threading.Thread(target=self._cloud_loop, daemon=True).start()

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
                self._tts_watch()
                self._wake_watch()
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def _wake_watch(self) -> None:
        """唤醒词热重载：窗口或网页改了 data/wake.json，主循环下一拍就换监听器。

        和朗读设置一样只看 mtime：没改就不解析，改了才走整条重读配置的路。
        """
        path = wakesettings.file_path()
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime == self._wake_mtime:
            return
        self._wake_mtime = mtime
        self._apply_cfg()
        log.info("唤醒词设置已重新载入：%s", self.cfg.wake_phrase)

    def _tts_watch(self) -> None:
        """朗读设置的热重载：网页或窗口改了 tts.json，2 秒内跟上，不用重启待命。

        只看 mtime，不解析就别解析 —— 每 2 秒解析一遍 JSON 换来的好处不值当。
        """
        path = ttssettings.file_path()
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime == self._tts_mtime:
            return
        self._tts_mtime = mtime
        st = ttssettings.settings(path, lang=self.cfg.language)
        # 环境变量优先：显式设过就别让文件把人覆盖了
        self.speaker.reconfigure(
            enabled=None if "VOXANCE_TTS" in os.environ else bool(st["enabled"]),
            rate=None if "VOXANCE_VOICE_RATE" in os.environ else int(st["rate"]),
            voice=None if "VOXANCE_TTS_VOICE" in os.environ else str(st["voice"]),
        )
        log.info("朗读设置已重载：%s，音色 %s，语速 %s",
                 "开" if st["enabled"] else "关", st["voice"], st["rate"])

    def shutdown(self) -> None:
        self._running = False
        try:
            if self.wake:
                self.wake.stop()
        except Exception:
            pass
        for fn in (self.grid.stop, self.hud.stop, self.speaker.stop, self.recorder.stop):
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
        """入口：跑完一句话后，只要标记或快捷多步操作的数量变了就推一次云端。"""
        before = (len(self.marks), len(self.macros))
        try:
            self._handle_text(text)
        finally:
            if (len(self.marks), len(self.macros)) != before:
                self._push_cloud()

    def _handle_text(self, text: str) -> None:
        # 录完在等名字：这一句整句当宏名，不再走路由
        if self._naming == "await":
            name = (text or "").strip().rstrip("。．.，,、；;：:！!？?”’\"")
            self._naming = ""
            steps, self._pending_steps = self._pending_steps, []
            if not name:
                self._say("没听清名字，宏先不存了。")
                return
            self.macros.add(name, steps, self.cfg.macro_pause)
            gap = "0.1" if self.cfg.macro_pause < 0.2 else "0.25"
            self._say(f"存好了，以后说「{name}」就执行这 {len(steps)} 步，每步隔 {gap} 秒。")
            return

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
        elif value.startswith("triple_click:"):
            pyautogui.click(clicks=3)
        elif value.startswith("long_press:"):
            # times 在这里是秒数（「长按两秒」），默认按住 0.8 秒
            self._long_press(0.8 if times <= 1 else float(times))
        elif value == "screenshot":
            self._save_screenshot()

    @staticmethod
    def _long_press(seconds: float = 0.8) -> None:
        """在鼠标当前位置按住不放：按下、等、松开。"""
        import pyautogui

        pyautogui.mouseDown()
        try:
            time.sleep(max(0.2, min(float(seconds), 10.0)))
        finally:
            pyautogui.mouseUp()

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
        # 先关掉遮罩再点，否则模拟点击会落在网格窗自己身上
        self.grid.close()
        time.sleep(0.12)
        tools.call("click_cell", {"index": int(index)})
        self._record_step("cell", int(index))

    def _do_grid_move(self, index) -> None:
        from .targets import cell_center, grid_layout

        self.grid.close()
        time.sleep(0.12)

        w, h = tools.screen_size()
        cols, rows = grid_layout(w, h)
        x, y = cell_center(int(index), cols, rows, w, h)
        tools.call("move_to", {"x": x, "y": y})
        self._record_step("move", int(index))

    def _do_grid_show(self, _data=None) -> None:
        self._show_grid()

    def _do_mark_add(self, name: str) -> None:
        tools.call("save_mark", {"name": name})

    def _do_mark_del(self, name: str) -> None:
        self.marks.remove(name)

    def _do_mark_click(self, name: str) -> None:
        tools.call("click_mark", {"name": name})
        self._record_step("mark", name)

    def _do_mark_list(self, _data=None) -> None:
        names = self.marks.names()
        macros = self.macros.names()
        bits = []
        bits.append(("标记有：" + "、".join(names[:8])) if names else "还没有标记。")
        if macros:
            bits.append("快捷多步操作有：" + "、".join(macros[:8]))
        self._say("；".join(bits))

    # ---------------- 宏 ----------------

    def _record_step(self, kind: str, value) -> None:
        """录制中就把这一步追加进去；没录制时什么都不做。"""
        if self._recording is None:
            return
        self._recording.append({"kind": kind, "value": value})
        log.info("录制第 %d 步：%s %s", len(self._recording), kind, value)

    def _do_macro_record_start(self, _data=None) -> None:
        self._recording = []
        self._naming = ""
        self._say("开始记，做完说结束录制。")

    def _do_macro_record_stop(self, _data=None) -> None:
        steps = self._recording or []
        self._recording = None
        if not steps:
            self._say("没记到动作。")
            return
        self._pending_steps = steps
        self._naming = "await"
        self._say(f"记了 {len(steps)} 步，这组动作叫什么？")

    def _do_macro(self, name: str) -> None:
        msg, ok = self._run_macro(name)
        log.info(msg)
        if ok:
            self.hud.done()
        else:
            self.hud.error()
            self._say(msg)

    def _run_macro(self, name: str, only_step: int | None = None) -> tuple[str, bool]:
        """回放快捷多步操作：格子先关遮罩再点，步骤间距取本条设置或配置默认。"""
        macro = self.macros.get(name)
        if not macro:
            names = "、".join(self.macros.names()[:8]) or "空"
            return f"没有叫「{name}」的快捷多步操作。现有：{names}", False

        def do_cell(idx: int) -> None:
            self._do_grid(idx)

        def do_mark(m: str) -> None:
            tools.call("click_mark", {"name": m})

        def do_move(idx: int) -> None:
            self._do_grid_move(idx)

        # 每条可以有自己的间隔，没写就用配置默认值
        pause = macros.clean_pause(macro.get("pause"), self.cfg.macro_pause)
        steps = macro["steps"]
        if only_step is not None:
            if only_step < 0 or only_step >= len(steps):
                return f"{name} 没有第 {only_step + 1} 步。", False
            steps = [steps[only_step]]
        done = macros.replay(steps, do_cell, do_mark, do_move, pause=pause)
        total = len(steps)
        if done == total:
            label = f"第 {only_step + 1} 步" if only_step is not None else f"{total} 步"
            return f"{name}，{label}都做完了。", True
        return f"{name} 做到第 {done} 步就断了，后面的看日志。", False

    def _do_file_find(self, query: str) -> None:
        """「找文件 三角函数课件」：唯一命中就打开，多份就报候选。"""
        hits = fileindex.search(query, limit=3)
        if not hits:
            self.hud.error()
            self._say(f"没找到和「{query}」有关的文件。")
            return
        best = fileindex.find_best(query)
        if best:
            msg, ok = fileindex.open_path(best["path"])
            log.info(msg)
            if ok:
                self.hud.done()
                self._say(f"开了{best['name']}。")
            else:
                self.hud.error()
                self._say(msg)
            return
        self._say("有这几份，说清楚是哪份：" + "、".join(h["name"] for h in hits))

    def _do_open(self, name: str) -> None:
        """「打开浏览器」-> Edge，「打开白板」-> 希沃白板，映射见 apps.py。"""
        msg, ok = apps.launch(name)
        if ok:
            log.info(msg)
            self.hud.done()
            return
        # 应用没命中，再看是不是一份文档（「打开三角函数课件」）
        best = fileindex.find_best(name)
        if best:
            fmsg, fok = fileindex.open_path(best["path"])
            log.info(fmsg)
            self.hud.done() if fok else self.hud.error()
            if not fok:
                self._say(fmsg)
            return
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
        self.grid.close()
        self.router.reset()

    def _do_dictation_start(self, _data=None) -> None:
        self._start_dictation()

    def _do_none(self, _data=None) -> None:
        pass

    # ================================================================ 网格界面

    def _show_grid(self) -> None:
        """显示编号网格。非阻塞：窗口在自己线程里，主线程继续听。"""
        if not self.grid.show():
            self.router.reset()
            self._say("网格打不开，直接说「点一下 编号」吧。")

    def _grid_for_llm(self) -> str:
        """模型调 show_grid 工具时走这里：真的把网格画出来。"""
        if self.grid.show():
            return "网格已经显示在屏幕上，请让用户报编号，然后用 click_cell 点那个格子。"
        return "网格界面没起来（没有图形环境），请改用坐标点击或 click_mark。"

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
    crash.install(lambda: app.cloud)
    if args.say:
        app.handle_text(args.say)
        time.sleep(2.0)
        app.shutdown()
        return 0
    app.run()
    return 0
