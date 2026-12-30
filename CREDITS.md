# 出处与致谢

本项目是把两个开源项目的能力合成一个 Windows 语音助手，代码层面有直接移植。
下面标清每一块来自哪里，方便追溯、也尊重原作者。

## Vocalance（GPL-3.0）

- 仓库：<https://github.com/rick12000/vocalance>
- 作者：Riccardo Doyle
- 移植的部分：
  - `voxance/commands.py` 的内置命令表（原 `vocalance/app/config/automation_command_registry.py` 的 `DEFAULT_COMMANDS`），并加了中文说法映射
  - `voxance/targets.py` 的数字网格（编号、格子数、click/hover/move 三种模式）与命名标记（marks）设计
  - `voxance/dictation.py` 的修饰词（upper / capitals / camel / snake / kebab / spelling / strip / diminish）、别名替换、停止词思路
- 因其为 GPL-3.0，**本项目整体也以 GPL-3.0 发布**。

## voxie（MIT）

- 仓库：<https://github.com/afraidsoul76/voxie>
- 作者：afraidsoul76
- 移植的部分：
  - `voxance/tools.py`：应用/窗口、鼠标键盘、文件读写、截屏与坐标缩放、剪贴板、shell 危险命令拦截、多步流程（routines）
  - `voxance/llm.py`：工具调用循环的整体结构、截图回传与点击后复查的思路（实现改写为 OpenAI function calling）
  - `voxance/app.py`：状态机、自适应断句（噪声基线）、TTS 与唤醒的麦克风互斥
- MIT 与 GPL-3.0 兼容：MIT 代码可以并入 GPL 项目。

## 本项目新增

- 用 OpenAI 兼容接口替换 Anthropic SDK：`llm.py` 全量重写，支持 `base_url`/`model` 任意切换，图片以 `image_url` data URI 传递
- 唤醒词改为 sherpa-onnx KWS（`wake.py`），中文免训练、按音素匹配
- 识别默认 SenseVoice（`audio.py`），带模型自动下载与 Whisper 兜底
- 中文命令/正则/听写修饰词、四层漏斗路由（`router.py`）
- `scripts/make_keywords.py`：中文唤醒词生成拼音 token
