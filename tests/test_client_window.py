"""客户端窗口的装配测试：用迷你 tkinter 桩把 Client 真跑一遍。

为什么不上真窗口：本沙箱的 Tk 与 libxcb 有已知冲突（最小 `tk.Tk()` 也会
`Assertion !xcb_xlib_unknown_seq_number failed` 直接 abort），与代码无关。
所以这里把 tk / ttk / messagebox 换成桩，验证「建窗口 -> 填表 -> 改别名 ->
存声纹」这条链路上的逻辑真的能走通，像素渲染留给 Windows 上人工看。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from voxance import client


# ---------------------------------------------------------------- tkinter 桩

class _FakeTkCore:
    def call(self, *args, **kwargs):
        if args[:2] == ("font", "families"):
            return ("Microsoft YaHei", "TkDefaultFont")
        return ""


class _W:
    def __init__(self, master=None, **kw):
        self.master = master
        self.kw = dict(kw)
        self._v = str(kw.get("text", ""))
        self.children = []
        if master is not None and hasattr(master, "children"):
            master.children.append(self)

    def pack(self, *a, **k):
        return self

    grid = place = pack

    def configure(self, **kw):
        self.kw.update(kw)
        if "text" in kw:
            self._v = str(kw["text"])
        return self

    config = configure

    def cget(self, key):
        return self.kw.get(key, "")

    def bind(self, *a, **k):
        return self

    def focus_set(self):
        pass

    def select_range(self, *a):
        pass

    def destroy(self):
        pass

    def after(self, ms, func=None, *a):
        return "after-1"

    def mainloop(self, n=0):
        return None

    def title(self, *a):
        pass

    def geometry(self, *a):
        pass

    def minsize(self, *a):
        pass

    def transient(self, *a):
        pass

    def grab_set(self):
        pass

    def wait_window(self, *a):
        pass

    def get(self):
        return self._v

    def set(self, *a):
        pass

    def delete(self, *a):
        self._v = ""

    def insert(self, index, value=None):
        self._v = str(value if value is not None else "")

    def tk(self):
        return self._tkcore


class _Tree(_W):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self._rows: dict = {}
        self._order: list = []
        self.sel: tuple = ()

    def heading(self, *a, **k):
        pass

    def column(self, *a, **k):
        pass

    def insert(self, parent, index, iid=None, values=()):
        self._rows[iid] = values
        self._order.append(iid)
        return iid

    def delete(self, *items):
        for iid in items:
            self._rows.pop(iid, None)
            if iid in self._order:
                self._order.remove(iid)

    def get_children(self):
        return tuple(self._order)

    def selection(self):
        return self.sel

    def item(self, iid, key=None, **kw):
        return self._rows.get(iid)

    def tag_configure(self, *a, **k):
        pass

    def yview(self, *a):
        return 0.0

    def xview(self, *a):
        return 0.0


class _Canvas(_W):
    def create_window(self, *a, **k):
        return 1

    def create_polygon(self, *a, **k):
        return 1

    def create_oval(self, *a, **k):
        return 1

    def create_rectangle(self, *a, **k):
        return 1

    def create_text(self, *a, **k):
        return 1

    def itemconfigure(self, *a, **k):
        pass

    def tag_lower(self, *a, **k):
        pass

    def addtag_withtag(self, *a, **k):
        pass

    def delete(self, *a, **k):
        pass


class _Notebook(_W):
    def add(self, child, text="", **kw):
        child.tab_text = text

    def select(self, which):
        self.kw["selected"] = which


class _Style:
    def __init__(self, root=None):
        pass

    def theme_use(self, *a):
        pass

    def configure(self, *a, **k):
        pass

    def map(self, *a, **k):
        pass


class _StringVar(_W):
    def __init__(self, master=None, value=None, **kw):
        super().__init__(master, **kw)
        self._val = "" if value is None else value

    def get(self):
        return self._val

    def set(self, v):
        self._val = v

    def trace_add(self, *a, **k):
        return "trace-1"

    def delete(self, *a):
        self._val = ""

    def insert(self, index, value=None):
        self._val = str(value if value is not None else "")


class _NumberVar(_StringVar):
    pass


def _make_fake_tk():
    tk = mock.MagicMock(name="fake_tk")
    tk.Tk = lambda *a, **k: _make_root()
    tk.Frame = _W
    tk.Label = _W
    tk.Button = _W
    tk.Entry = _W
    tk.Checkbutton = _W
    tk.Scale = _W
    tk.Spinbox = _W
    tk.Toplevel = _W
    tk.Canvas = _Canvas
    tk.StringVar = _StringVar
    tk.BooleanVar = _StringVar
    tk.DoubleVar = _NumberVar
    tk.IntVar = _NumberVar
    return tk


class _Root(_W):
    def __init__(self, *a, **k):
        self._tkcore = _FakeTkCore()
        super().__init__(None, **k)


def _make_root():
    return _Root()


def _make_fake_ttk():
    ttk = mock.MagicMock(name="fake_ttk")
    ttk.Style = _Style
    ttk.Notebook = _Notebook
    ttk.Treeview = _Tree
    ttk.Scrollbar = _W
    return ttk


# ---------------------------------------------------------------- 测试

INDEX = {
    "scanned_at": "2027-01-01 12:00:00",
    "platform": "Windows",
    "count": 3,
    "apps": [
        {"label": "希沃白板5", "kind": "lnk",
         "target": "C:\\ProgramData\\Microsoft\\Windows\\Start Menu\\Programs\\希沃白板5.lnk",
         "source": "startmenu"},
        {"label": "计算器", "kind": "uwp",
         "target": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", "source": "startapps"},
        {"label": "剪映专业版", "kind": "exe",
         "target": "C:\\Program Files\\JianyingPro\\JianyingPro.exe", "source": "registry"},
    ],
}


class TestClientWindow(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name) / "data"
        data.mkdir(parents=True)
        (data / "apps-index.json").write_text(json.dumps(INDEX, ensure_ascii=False),
                                               encoding="utf-8")
        (data / "apps.json").write_text(json.dumps(
            {"_说明": "手动映射", "白板": ["C:\\Seewo\\EasiNote5.exe"]}, ensure_ascii=False),
            encoding="utf-8")
        (data / "tts.json").write_text(json.dumps(
            {"enabled": False, "rate": 250, "voice": "Xiaoxiao"}, ensure_ascii=False),
            encoding="utf-8")
        (data / "voiceprint.json").write_text(json.dumps(
            {"enabled": True, "threshold": 0.66, "followup": 45,
             "enrolled_at": "2027-01-01 09:30", "template": [0.1] * 32}), encoding="utf-8")

        self.data = data
        self._env = mock.patch.dict(os.environ, {
            "VOXANCE_DATA_DIR": str(data),
            "VOXANCE_SYNC_URL": "",
            "VOXANCE_SYNC_TOKEN": "",
            "VOXANCE_SYNC_GATE": "",
        })
        self._env.start()
        self.mb = mock.MagicMock(name="messagebox")
        self.mb.askyesno.return_value = True
        self._patches = [
            mock.patch.object(client.runtime, "tk", _make_fake_tk()),
            mock.patch.object(client.runtime, "ttk", _make_fake_ttk()),
            mock.patch.object(client.runtime, "messagebox", self.mb),
            mock.patch.object(client.runtime, "TK_OK", True),
        ]
        for p in self._patches:
            p.start()
        self.root = _make_root()
        self.win = client.Client(self.root)

    def tearDown(self) -> None:
        for p in self._patches:
            p.stop()
        self._env.stop()
        self.tmp.cleanup()

    def test_index_and_alias_trees_are_filled(self) -> None:
        self.assertEqual(len(self.win.tree.get_children()), 3)
        self.assertEqual(self.win.tree.item("0")[0], "希沃白板5")
        self.assertEqual(len(self.win.alias_tree.get_children()), 1)
        self.assertEqual(self.win.alias_tree.item("0")[0], "白板")

    def test_voice_state_is_shown(self) -> None:
        text = self.win.voice_state.cget("text")
        self.assertIn("已注册", text)
        self.assertIn("0.66", text)
        self.assertIn("45", text)

    def test_filter_narrows_rows(self) -> None:
        # 桩里的 StringVar.trace_add 不会真的回调，所以这里手动调 _filter
        self.win.q_var.set("白板")
        self.win._filter()
        self.assertEqual(len(self.win.tree.get_children()), 1)
        self.win.q_var.set("")
        self.win._filter()
        self.assertEqual(len(self.win.tree.get_children()), 3)

    def test_commit_alias_writes_file_and_keeps_comment(self) -> None:
        self.win._commit_alias("计算器", ["shell:AppsFolder\\Calc!App"])
        saved = json.loads((self.data / "apps.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["计算器"], ["shell:AppsFolder\\Calc!App"])
        self.assertEqual(saved["_说明"], "手动映射")
        self.assertIn("计算器", [self.win.alias_tree.item(i)[0]
                                 for i in self.win.alias_tree.get_children()])

    def test_delete_alias(self) -> None:
        self.win.alias_tree.sel = ("0",)
        self.win._delete_alias()
        self.assertEqual(self.win.user, {})
        saved = json.loads((self.data / "apps.json").read_text(encoding="utf-8"))
        self.assertNotIn("白板", saved)
        self.assertEqual(saved["_说明"], "手动映射")

    def test_save_voice_writes_settings(self) -> None:
        self.win.v_enabled.set(False)
        self.win.v_threshold.set(0.55)
        self.win.v_followup.delete(0, "end")
        self.win.v_followup.insert(0, "20")
        self.win._save_voice()
        saved = json.loads((self.data / "voiceprint.json").read_text(encoding="utf-8"))
        self.assertFalse(saved["enabled"])
        self.assertAlmostEqual(saved["threshold"], 0.55, places=3)
        self.assertEqual(saved["followup"], 20)

    def test_pump_handles_messages(self) -> None:
        self.win._q.put(("status", "扫描完成"))
        self.win._q.put(("synced", "已同步"))
        self.win._pump()
        self.assertEqual(self.win.status.cget("text"), "扫描完成")
        self.assertEqual(self.win.sync_lbl.cget("text"), "已同步")

    def test_error_message_pops_warning(self) -> None:
        self.win._q.put(("error", "模型没下下来"))
        self.win._pump()
        self.mb.showwarning.assert_called_once()


    def test_tts_tab_shows_file_values(self) -> None:
        """窗口上显示的数必须是文件里那份，不能是默认 200/Huihui。"""
        self.assertIn("Xiaoxiao", self.win.tts_state.cget("text"))
        self.assertIn("250", self.win.tts_state.cget("text"))
        self.assertIn("关", self.win.tts_state.cget("text"))
        self.assertEqual(self.win.t_voice.get(), "Xiaoxiao")
        self.assertEqual(self.win.t_rate.get(), 250)
        self.assertFalse(self.win.t_enabled.get())

    def test_save_tts_writes_file_and_syncs(self) -> None:
        self.win.t_enabled.set(True)
        self.win.t_rate.set(9999)          # 超范围要夹回上限，不能原样写进去
        self.win.t_voice.set(" Yaoyao ")
        with mock.patch.object(self.win, "_sync_async") as sync:
            self.win._save_tts()
        saved = json.loads((self.data / "tts.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["enabled"])
        self.assertEqual(saved["rate"], 320)
        self.assertEqual(saved["voice"], "Yaoyao")
        sync.assert_called_once()

    def test_tts_preview_message_lands_in_status(self) -> None:
        self.win._q.put(("tts", (False, "这台机器没有可用的语音引擎（Windows 上需要 SAPI）")))
        self.win._pump()
        self.assertIn("SAPI", self.win.status.cget("text"))

    def test_tabs_are_seven_and_health_is_last(self) -> None:
        """固定七页：开始使用 / 本机应用 / 应用别名 / 声纹 / 朗读 / 指令 / 体检。"""
        self.assertEqual(len(self.win.book.children), 7)
        self.assertEqual(self.win.book.children[-1].tab_text.strip(), "体检")


    def test_setup_tab_reports_missing_models(self) -> None:
        """新装的机器上模型还没下，这一步必须自己说出来，不能一片空白。"""
        text = self.win.model_lbl.cget("text")
        self.assertTrue("缺" in text or "已就绪" in text, text)

    def test_startup_button_opens_system_settings(self) -> None:
        with mock.patch.object(client.envcheck, "open_settings",
                              return_value=(True, "ms-settings:startupapps")) as op:
            self.win._open_startup()
        op.assert_called_once_with("startup")
        self.assertIn("已打开", self.win.startup_lbl.cget("text"))

    def test_mic_button_failure_names_manual_path(self) -> None:
        with mock.patch.object(client.envcheck, "open_settings",
                              return_value=(False, "只能在 Windows 上跳到系统设置")):
            self.win._open_mic()
        self.assertIn("设置", self.win.mic_lbl.cget("text"))

    def test_mic_probe_result_lands_in_label(self) -> None:
        self.win._q.put(("mic", {"state": "blocked", "detail": "被 Windows 隐私设置挡住"}))
        self.win._pump()
        self.assertIn("隐私", self.win.mic_lbl.cget("text"))

    def test_modelbusy_reenables_download_button(self) -> None:
        self.win._downloading = True
        self.win._q.put(("modelbusy", None))
        self.win._pump()
        self.assertFalse(self.win._downloading)


class TestModuleSafety(unittest.TestCase):
    def test_client_module_imports_without_tk(self) -> None:
        """没有 tkinter 的机器上 import 不能炸（只是窗口起不来）。"""
        self.assertTrue(hasattr(client, "Client"))
        self.assertTrue(hasattr(client, "main"))


if __name__ == "__main__":
    unittest.main()
