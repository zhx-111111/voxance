// 这个文件由 scripts/gen_command_ts.py 从 voxance/cmdhelp.py 生成，别手改。
// 真正的指令表在 Python 侧 commands.py，客户端「指令」页读的是同一份。

export type Cmd = {
  key: string;
  action: string;
  value: string;
  group: string;
  label: string;
  zh: string[];
  en: string;
  desc: string;
  repeatable: boolean;
  note: string;
};

export type CmdGroup = { group: string; name: string; use: string; items: Cmd[] };

export const COMMAND_GROUPS: CmdGroup[] = [
  {
    "group": "browser",
    "name": "浏览器与标签",
    "use": "管标签页、地址栏、页内查找和缩放",
    "items": [
      {
        "key": "new tab",
        "group": "browser",
        "label": "新建标签",
        "zh": [
          "新建标签",
          "新标签",
          "新开标签"
        ],
        "en": "new tab",
        "action": "key",
        "value": "ctrl+t",
        "desc": "按下 Ctrl + T",
        "repeatable": false,
        "note": "比手按快，而且不用先切到浏览器窗口——助手会把焦点带过去。"
      },
      {
        "key": "close tab",
        "group": "browser",
        "label": "关闭标签",
        "zh": [
          "关闭标签",
          "关标签",
          "关掉标签"
        ],
        "en": "close tab",
        "action": "key",
        "value": "ctrl+w",
        "desc": "按下 Ctrl + W",
        "repeatable": false,
        "note": "关掉的是当前标签，误关就用「恢复标签」找回来。"
      },
      {
        "key": "reopen tab",
        "group": "browser",
        "label": "恢复标签",
        "zh": [
          "恢复标签",
          "撤回标签",
          "重开标签"
        ],
        "en": "reopen tab",
        "action": "key",
        "value": "ctrl+shift+t",
        "desc": "按下 Ctrl + Shift + T",
        "repeatable": false,
        "note": "只认得刚关掉的那一个，关了好几个就多说几次。"
      },
      {
        "key": "next tab",
        "group": "browser",
        "label": "下一个标签",
        "zh": [
          "下一个标签",
          "下个标签"
        ],
        "en": "next tab",
        "action": "key",
        "value": "ctrl+tab",
        "desc": "按下 Ctrl + Tab",
        "repeatable": true,
        "note": "一次一个标签，标签多的时候说「下一个标签三下」。"
      },
      {
        "key": "previous tab",
        "group": "browser",
        "label": "上一个标签",
        "zh": [
          "上一个标签",
          "上个标签",
          "前一个标签"
        ],
        "en": "previous tab",
        "action": "key",
        "value": "ctrl+shift+tab",
        "desc": "按下 Ctrl + Shift + Tab",
        "repeatable": true,
        "note": "和「下一个标签」方向相反，来回翻两个标签很好用。"
      },
      {
        "key": "address bar",
        "group": "browser",
        "label": "地址栏",
        "zh": [
          "地址栏",
          "地址兰",
          "地址"
        ],
        "en": "address bar",
        "action": "key",
        "value": "ctrl+l",
        "desc": "按下 Ctrl + L",
        "repeatable": false,
        "note": "说完这句接着念网址或搜索词即可，省一次 Ctrl+L。"
      },
      {
        "key": "refresh",
        "group": "browser",
        "label": "刷新",
        "zh": [
          "刷新",
          "重新加载"
        ],
        "en": "refresh",
        "action": "key",
        "value": "f5",
        "desc": "按下 F5",
        "repeatable": true,
        "note": "网页没加载全、或者要重试时用。"
      },
      {
        "key": "back",
        "group": "browser",
        "label": "返回",
        "zh": [
          "返回",
          "后退"
        ],
        "en": "back",
        "action": "key",
        "value": "alt+left",
        "desc": "按下 Alt + ←",
        "repeatable": true,
        "note": "浏览器后退；在资源管理器里是上一级目录。"
      },
      {
        "key": "forward",
        "group": "browser",
        "label": "前进",
        "zh": [
          "前进"
        ],
        "en": "forward",
        "action": "key",
        "value": "alt+right",
        "desc": "按下 Alt + →",
        "repeatable": true,
        "note": "和「返回」配对。"
      },
      {
        "key": "find",
        "group": "browser",
        "label": "查找",
        "zh": [
          "查找",
          "搜索页内",
          "页内查找"
        ],
        "en": "find",
        "action": "key",
        "value": "ctrl+f",
        "desc": "按下 Ctrl + F",
        "repeatable": false,
        "note": "打开页内查找框，接着念要找的字。"
      },
      {
        "key": "zoom in",
        "group": "browser",
        "label": "放大",
        "zh": [
          "放大"
        ],
        "en": "zoom in",
        "action": "key",
        "value": "ctrl+plus",
        "desc": "按下 Ctrl + =",
        "repeatable": true,
        "note": "放大网页，可以说「放大两下」。"
      },
      {
        "key": "zoom out",
        "group": "browser",
        "label": "缩小",
        "zh": [
          "缩小"
        ],
        "en": "zoom out",
        "action": "key",
        "value": "ctrl+minus",
        "desc": "按下 Ctrl + -",
        "repeatable": true,
        "note": "缩小网页。"
      },
      {
        "key": "zoom reset",
        "group": "browser",
        "label": "原始大小",
        "zh": [
          "原始大小",
          "重置缩放"
        ],
        "en": "zoom reset",
        "action": "key",
        "value": "ctrl+0",
        "desc": "按下 Ctrl + 0",
        "repeatable": false,
        "note": "回到 100%，缩放乱了的时候一句就正过来。"
      }
    ]
  },
  {
    "group": "edit",
    "name": "编辑与剪贴板",
    "use": "复制粘贴、撤销重做、回车退格这类高频键",
    "items": [
      {
        "key": "copy",
        "group": "edit",
        "label": "复制",
        "zh": [
          "复制"
        ],
        "en": "copy",
        "action": "key",
        "value": "ctrl+c",
        "desc": "按下 Ctrl + C",
        "repeatable": false,
        "note": "先把文字选中再说，否则复制的是空。"
      },
      {
        "key": "paste",
        "group": "edit",
        "label": "粘贴",
        "zh": [
          "粘贴"
        ],
        "en": "paste",
        "action": "key",
        "value": "ctrl+v",
        "desc": "按下 Ctrl + V",
        "repeatable": false,
        "note": "粘到光标处；剪贴板是系统级的，跨程序也通。"
      },
      {
        "key": "cut",
        "group": "edit",
        "label": "剪切",
        "zh": [
          "剪切"
        ],
        "en": "cut",
        "action": "key",
        "value": "ctrl+x",
        "desc": "按下 Ctrl + X",
        "repeatable": false,
        "note": "剪切选中内容。"
      },
      {
        "key": "undo",
        "group": "edit",
        "label": "撤销",
        "zh": [
          "撤销"
        ],
        "en": "undo",
        "action": "key",
        "value": "ctrl+z",
        "desc": "按下 Ctrl + Z",
        "repeatable": true,
        "note": "撤销上一步；可以连说「撤销三下」。"
      },
      {
        "key": "redo",
        "group": "edit",
        "label": "重做",
        "zh": [
          "重做",
          "取消撤销"
        ],
        "en": "redo",
        "action": "key",
        "value": "ctrl+y",
        "desc": "按下 Ctrl + Y",
        "repeatable": true,
        "note": "把刚撤销的再做回来。"
      },
      {
        "key": "select all",
        "group": "edit",
        "label": "全选",
        "zh": [
          "全选",
          "全部选中"
        ],
        "en": "select all",
        "action": "key",
        "value": "ctrl+a",
        "desc": "按下 Ctrl + A",
        "repeatable": false,
        "note": "全选当前输入框或页面内容。"
      },
      {
        "key": "save",
        "group": "edit",
        "label": "保存",
        "zh": [
          "保存"
        ],
        "en": "save",
        "action": "key",
        "value": "ctrl+s",
        "desc": "按下 Ctrl + S",
        "repeatable": false,
        "note": "保存当前文档，弹不弹另存为看软件自己。"
      },
      {
        "key": "save as",
        "group": "edit",
        "label": "另存为",
        "zh": [
          "另存为"
        ],
        "en": "save as",
        "action": "key",
        "value": "ctrl+shift+s",
        "desc": "按下 Ctrl + Shift + S",
        "repeatable": false,
        "note": "另存为，课件改版本时常用。"
      },
      {
        "key": "enter",
        "group": "edit",
        "label": "回车",
        "zh": [
          "回车",
          "确认",
          "确定"
        ],
        "en": "enter",
        "action": "key",
        "value": "enter",
        "desc": "按下 回车",
        "repeatable": true,
        "note": "等同按回车，表单里是提交。"
      },
      {
        "key": "escape",
        "group": "edit",
        "label": "退出",
        "zh": [
          "退出",
          "取消"
        ],
        "en": "escape",
        "action": "key",
        "value": "escape",
        "desc": "按下 Esc",
        "repeatable": false,
        "note": "关弹窗、退出全屏、取消当前操作。"
      },
      {
        "key": "tab key",
        "group": "edit",
        "label": "制表符",
        "zh": [
          "制表符",
          "下一项"
        ],
        "en": "tab key",
        "action": "key",
        "value": "tab",
        "desc": "按下 Tab",
        "repeatable": true,
        "note": "在表单里跳到下一个输入项。"
      },
      {
        "key": "backspace",
        "group": "edit",
        "label": "退格",
        "zh": [
          "退格",
          "删除一个字"
        ],
        "en": "backspace",
        "action": "key",
        "value": "backspace",
        "desc": "按下 退格",
        "repeatable": true,
        "note": "删一个字，可以说「退格五个字」。"
      },
      {
        "key": "delete",
        "group": "edit",
        "label": "删除",
        "zh": [
          "删除"
        ],
        "en": "delete",
        "action": "key",
        "value": "delete",
        "desc": "按下 Delete",
        "repeatable": true,
        "note": "删掉选中的内容（往后删）。"
      },
      {
        "key": "space",
        "group": "edit",
        "label": "空格",
        "zh": [
          "空格"
        ],
        "en": "space",
        "action": "key",
        "value": "space",
        "desc": "按下 空格",
        "repeatable": true,
        "note": "播放器里是暂停/播放，翻页器里是下一页。"
      }
    ]
  },
  {
    "group": "mouse",
    "name": "滚动与鼠标",
    "use": "整屏滚动、原地点击、截图",
    "items": [
      {
        "key": "scroll up",
        "group": "mouse",
        "label": "向上滚",
        "zh": [
          "向上滚",
          "上滚",
          "向上滚动"
        ],
        "en": "scroll up",
        "action": "func",
        "value": "scroll:-1",
        "desc": "鼠标滚轮向上滚一屏（3 格）",
        "repeatable": true,
        "note": "滚轮往上，一屏 3 格；说「向上滚五下」就是 5 屏。"
      },
      {
        "key": "scroll down",
        "group": "mouse",
        "label": "向下滚",
        "zh": [
          "向下滚",
          "下滚",
          "向下滚动"
        ],
        "en": "scroll down",
        "action": "func",
        "value": "scroll:1",
        "desc": "鼠标滚轮向下滚一屏（3 格）",
        "repeatable": true,
        "note": "翻课件、看长网页最常用的一条。"
      },
      {
        "key": "scroll top",
        "group": "mouse",
        "label": "回到顶部",
        "zh": [
          "回到顶部",
          "到顶部"
        ],
        "en": "scroll top",
        "action": "key",
        "value": "ctrl+home",
        "desc": "按下 Ctrl + Home",
        "repeatable": false,
        "note": "一下回到页面最上面。"
      },
      {
        "key": "scroll bottom",
        "group": "mouse",
        "label": "回到底部",
        "zh": [
          "回到底部",
          "到底部"
        ],
        "en": "scroll bottom",
        "action": "key",
        "value": "ctrl+end",
        "desc": "按下 Ctrl + End",
        "repeatable": false,
        "note": "一下到最下面。"
      },
      {
        "key": "click",
        "group": "mouse",
        "label": "点击",
        "zh": [
          "点击",
          "点一下"
        ],
        "en": "click",
        "action": "func",
        "value": "click:",
        "desc": "在鼠标当前位置左键点一下",
        "repeatable": true,
        "note": "点的是鼠标现在停的地方，不是屏幕中央——先把鼠标挪过去。"
      },
      {
        "key": "right click",
        "group": "mouse",
        "label": "右键",
        "zh": [
          "右键",
          "右键点击"
        ],
        "en": "right click",
        "action": "func",
        "value": "right_click:",
        "desc": "在鼠标当前位置右键",
        "repeatable": true,
        "note": "右键菜单，配合「下一个」挑菜单项。"
      },
      {
        "key": "double click",
        "group": "mouse",
        "label": "双击",
        "zh": [
          "双击"
        ],
        "en": "double click",
        "action": "func",
        "value": "double_click:",
        "desc": "在鼠标当前位置双击",
        "repeatable": true,
        "note": "双击打开文件或进入编辑。"
      },
      {
        "key": "triple click",
        "group": "mouse",
        "label": "三击",
        "zh": [
          "三击",
          "点三下",
          "点三次",
          "连点三下",
          "点它三下"
        ],
        "en": "triple click",
        "action": "func",
        "value": "triple_click:",
        "desc": "在鼠标当前位置连点三下",
        "repeatable": false,
        "note": "有些界面要连点三下才展开，比如折叠的列表、画板图层。"
      },
      {
        "key": "long press",
        "group": "mouse",
        "label": "长按",
        "zh": [
          "长按",
          "按住",
          "一直按住",
          "按住不放"
        ],
        "en": "long press",
        "action": "func",
        "value": "long_press:",
        "desc": "在鼠标当前位置按住不放，默认 0.8 秒（可说「长按两秒」）",
        "repeatable": false,
        "note": "触屏式长按：按住 0.8 秒再松开，右键菜单、拖动把手都靠它；「长按三秒」会按三秒。"
      }
    ]
  },
  {
    "group": "window",
    "name": "窗口",
    "use": "切窗口、最大化、贴边、任务视图",
    "items": [
      {
        "key": "alt tab",
        "group": "window",
        "label": "切换窗口",
        "zh": [
          "切换窗口"
        ],
        "en": "alt tab",
        "action": "key",
        "value": "alt+tab",
        "desc": "按下 Alt + Tab",
        "repeatable": true,
        "note": "在最近用过的窗口之间切，说「切换窗口两下」连切。"
      },
      {
        "key": "close window",
        "group": "window",
        "label": "关闭窗口",
        "zh": [
          "关闭窗口",
          "关窗口"
        ],
        "en": "close window",
        "action": "key",
        "value": "alt+f4",
        "desc": "按下 Alt + F4",
        "repeatable": false,
        "note": "直接关当前窗口，没保存的会弹保存框。"
      },
      {
        "key": "maximize",
        "group": "window",
        "label": "最大化",
        "zh": [
          "最大化"
        ],
        "en": "maximize",
        "action": "key",
        "value": "win+up",
        "desc": "按下 Win + ↑",
        "repeatable": false,
        "note": "窗口铺满屏幕。"
      },
      {
        "key": "minimize",
        "group": "window",
        "label": "最小化",
        "zh": [
          "最小化"
        ],
        "en": "minimize",
        "action": "key",
        "value": "win+down",
        "desc": "按下 Win + ↓",
        "repeatable": false,
        "note": "缩到任务栏。"
      },
      {
        "key": "snap left",
        "group": "window",
        "label": "靠左",
        "zh": [
          "靠左",
          "贴左"
        ],
        "en": "snap left",
        "action": "key",
        "value": "win+left",
        "desc": "按下 Win + ←",
        "repeatable": false,
        "note": "左半屏，配合「靠右」就是分屏。"
      },
      {
        "key": "snap right",
        "group": "window",
        "label": "靠右",
        "zh": [
          "靠右",
          "贴右"
        ],
        "en": "snap right",
        "action": "key",
        "value": "win+right",
        "desc": "按下 Win + →",
        "repeatable": false,
        "note": "右半屏。"
      },
      {
        "key": "task view",
        "group": "window",
        "label": "任务视图",
        "zh": [
          "任务视图",
          "所有窗口"
        ],
        "en": "task view",
        "action": "key",
        "value": "win+tab",
        "desc": "按下 Win + Tab",
        "repeatable": false,
        "note": "看所有打开的窗口。"
      },
      {
        "key": "show desktop",
        "group": "window",
        "label": "显示桌面",
        "zh": [
          "显示桌面",
          "回桌面"
        ],
        "en": "show desktop",
        "action": "key",
        "value": "win+d",
        "desc": "按下 Win + D",
        "repeatable": false,
        "note": "一下收走所有窗口，找桌面文件时用。"
      }
    ]
  },
  {
    "group": "system",
    "name": "系统与音量",
    "use": "锁屏、音量、播放控制",
    "items": [
      {
        "key": "screenshot",
        "group": "system",
        "label": "截图",
        "zh": [
          "截图",
          "截个图"
        ],
        "en": "screenshot",
        "action": "func",
        "value": "screenshot",
        "desc": "截一张全屏图，存到数据目录的 shots 里",
        "repeatable": false,
        "note": "截完会有提示，图存在数据目录里，不会自动进剪贴板。"
      },
      {
        "key": "lock screen",
        "group": "system",
        "label": "锁屏",
        "zh": [
          "锁屏",
          "锁定"
        ],
        "en": "lock screen",
        "action": "key",
        "value": "win+l",
        "desc": "按下 Win + L",
        "repeatable": false,
        "note": "离开座位前一句就走。"
      },
      {
        "key": "volume up",
        "group": "system",
        "label": "音量加",
        "zh": [
          "音量加",
          "大声点"
        ],
        "en": "volume up",
        "action": "key",
        "value": "volumeup",
        "desc": "按下 音量 +",
        "repeatable": true,
        "note": "音量 +2；说「音量加五下」加十格。"
      },
      {
        "key": "volume down",
        "group": "system",
        "label": "音量减",
        "zh": [
          "音量减",
          "小声点"
        ],
        "en": "volume down",
        "action": "key",
        "value": "volumedown",
        "desc": "按下 音量 -",
        "repeatable": true,
        "note": "音量 -2。"
      },
      {
        "key": "mute",
        "group": "system",
        "label": "静音",
        "zh": [
          "静音",
          "关声音"
        ],
        "en": "mute",
        "action": "key",
        "value": "volumemute",
        "desc": "按下 静音开关",
        "repeatable": false,
        "note": "一键静音，再喊一次恢复。"
      },
      {
        "key": "media play",
        "group": "system",
        "label": "播放",
        "zh": [
          "播放",
          "暂停",
          "继续"
        ],
        "en": "media play",
        "action": "key",
        "value": "mediaplaypause",
        "desc": "按下 播放 / 暂停",
        "repeatable": false,
        "note": "播放器在后台也能控。"
      },
      {
        "key": "media next",
        "group": "system",
        "label": "下一首",
        "zh": [
          "下一首",
          "切歌"
        ],
        "en": "media next",
        "action": "key",
        "value": "medianexttrack",
        "desc": "按下 下一首",
        "repeatable": false,
        "note": "下一首。"
      },
      {
        "key": "media previous",
        "group": "system",
        "label": "上一首",
        "zh": [
          "上一首"
        ],
        "en": "media previous",
        "action": "key",
        "value": "mediaprevtrack",
        "desc": "按下 上一首",
        "repeatable": false,
        "note": "上一首。"
      }
    ]
  },
  {
    "group": "file",
    "name": "文件",
    "use": "打开、新建、打印",
    "items": [
      {
        "key": "open file",
        "group": "file",
        "label": "打开文件",
        "zh": [
          "打开文件"
        ],
        "en": "open file",
        "action": "key",
        "value": "ctrl+o",
        "desc": "按下 Ctrl + O",
        "repeatable": false,
        "note": "打开文件对话框。"
      },
      {
        "key": "new file",
        "group": "file",
        "label": "新建文件",
        "zh": [
          "新建文件"
        ],
        "en": "new file",
        "action": "key",
        "value": "ctrl+n",
        "desc": "按下 Ctrl + N",
        "repeatable": false,
        "note": "新建一个文档/文件。"
      },
      {
        "key": "print",
        "group": "file",
        "label": "打印",
        "zh": [
          "打印"
        ],
        "en": "print",
        "action": "key",
        "value": "ctrl+p",
        "desc": "按下 Ctrl + P",
        "repeatable": false,
        "note": "直接调打印，课前印讲义用。"
      }
    ]
  },
  {
    "group": "voice",
    "name": "语音自身",
    "use": "听写、停止、网格、标记",
    "items": [
      {
        "key": "start dictation",
        "group": "voice",
        "label": "开始听写",
        "zh": [
          "开始听写",
          "听写模式",
          "听写"
        ],
        "en": "start dictation",
        "action": "func",
        "value": "dictation",
        "desc": "切到听写模式：听到什么就原样打出来，不执行",
        "repeatable": false,
        "note": "说完这句，后面听到的话原样打出来，不再当命令执行；再喊「停止监听」退出。"
      },
      {
        "key": "stop listening",
        "group": "voice",
        "label": "停止监听",
        "zh": [
          "停止监听",
          "别听了",
          "停止录"
        ],
        "en": "stop listening",
        "action": "func",
        "value": "stop",
        "desc": "停下当前这一轮，收起网格、退出听写",
        "repeatable": false,
        "note": "不管在听写还是网格等待，一句就收。"
      },
      {
        "key": "list marks",
        "group": "voice",
        "label": "列出标记",
        "zh": [
          "列出标记",
          "有哪些标记",
          "看标记"
        ],
        "en": "list marks",
        "action": "func",
        "value": "marks",
        "desc": "把存过的标记念一遍（名字 + 坐标）",
        "repeatable": false,
        "note": "把标记念出来，确认名字对不对。"
      },
      {
        "key": "show grid",
        "group": "voice",
        "label": "网格",
        "zh": [
          "网格",
          "显示网格",
          "开网格"
        ],
        "en": "show grid",
        "action": "func",
        "value": "grid",
        "desc": "屏幕铺一层九宫格编号，等你说编号",
        "repeatable": false,
        "note": "铺编号后直接报数字，比如「三」；比移动鼠标精准。"
      },
      {
        "key": "hide grid",
        "group": "voice",
        "label": "关网格",
        "zh": [
          "关网格",
          "收起网格"
        ],
        "en": "hide grid",
        "action": "func",
        "value": "hide_grid",
        "desc": "收起九宫格",
        "repeatable": false,
        "note": "网格挡住内容时说一句就收起。"
      }
    ]
  }
];

export const COMMAND_COUNT = 60;
