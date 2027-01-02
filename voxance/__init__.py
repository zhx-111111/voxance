"""voxance — 语音控制桌面的合体版。

融合自两个上游项目：
  * Vocalance (GPL-3.0)  —— 网格点选、屏幕标记、听写修饰词、确定性命令层
  * voxie     (MIT)      —— 大模型工具调用、桌面自动化工具集、浮动指示器

与上游的主要差异：LLM 后端改为任意 OpenAI 兼容接口，唤醒词用
sherpa-onnx KWS（中文免训练），识别默认 SenseVoice（中文强）。
"""

__version__ = "0.1.5"
__app_name__ = "voxance"
