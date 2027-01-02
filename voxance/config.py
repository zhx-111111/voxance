"""配置：环境变量 / 根目录 .env / assets/cloud.json / data/llm.json。

优先级：环境变量 > .env > 网页里存的 JSON。
设计原则：任何一项缺失都不要直接崩，尽量降级运行——
没有 API Key 时本地命令层照常工作，只是不能走大模型。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import paths, ttssettings

# 安装根与可写目录的判定统一放在 paths 里：装进 MSIX 后程序目录只读，
# data/ 必须落到 %LOCALAPPDATA%\voxance\data，不能靠 __file__ 拼路径。
ROOT = paths.install_root()


def _read_env(path: Path) -> None:
    """极简 .env 载入：不覆盖已存在的环境变量。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, _, v = s.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_dotenv(path: Path | None = None) -> None:
    """读 .env。

    不传 path 时按顺序试三个位置，先读到的赢：
    资源目录（打包后在 _internal/ 里）、安装根、`%LOCALAPPDATA%\voxance`。
    商店版没有「仓库根」可改，所以用户级那一个必须认——否则他连 API Key
    都没地方填。
    """
    if path is not None:
        candidates = [Path(path)]
    else:
        candidates = [paths.resource_dir() / ".env", ROOT / ".env", paths.user_dir() / ".env"]
    for candidate in candidates:
        _read_env(candidate)


def _bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "on", "true", "yes", "y")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip())
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip())
    except (TypeError, ValueError):
        return default


def cloud_file() -> dict:
    """assets/cloud.json：仓库里预置的云同步地址与令牌，环境变量优先于它。

    放在仓库里是为了「装上就能用」——新机器不用手写 .env。
    想换成自己的后端就改这个文件，或者用 VOXANCE_SYNC_* 覆盖。
    """
    default = str(paths.resource_dir() / "assets" / "cloud.json")
    path = Path(_str("VOXANCE_SYNC_FILE", default)).expanduser()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _pick(value, cast, default):
    """网页里存的可能是有脏值的 JSON，转不动就用默认值，别让启动挂掉。"""
    try:
        return cast(value)
    except (TypeError, ValueError):
        return default


def llm_file(data_dir: Path) -> dict:
    """data/llm.json：网页管理站里改的模型配置（地址、模型名、API Key）。

    和 .env 是同一批字段，环境变量优先；没配网页也没配环境变量就是空，
    这时助手只跑本地命令层，不会因为缺 Key 崩掉。
    """
    path = Path(_str("VOXANCE_LLM_FILE", str(Path(data_dir) / "llm.json"))).expanduser()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"


@dataclass(frozen=True)
class LLMProfile:
    """一家服务商的一条通道。多配几条就按顺序用：前一条失联自动换下一条。"""
    base_url: str
    model: str
    api_key: str
    name: str = ""
    max_tokens: int = 1024
    temperature: float = 0.2
    vision: bool = True          # 能不能读图；不能就按纯文本发，别把截图丢过去白花 token

    @property
    def label(self) -> str:
        return self.name or self.base_url.replace("https://", "").split("/")[0] or "模型"

    @property
    def ready(self) -> bool:
        return bool(self.api_key and self.model)


def _truthy(value, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("0", "false", "no", "off", "")


def _profile_of(item: dict, fallback_name: str = "") -> LLMProfile | None:
    """把一条 providers 项（或旧的扁平配置）变成 LLMProfile；缺 key 或 model 就当没填。"""
    if not isinstance(item, dict):
        return None
    model = str(item.get("model") or "").strip()
    base = str(item.get("base_url") or "").strip() or DEFAULT_BASE_URL
    key = str(item.get("api_key") or "").strip()
    if not model and not key:
        return None
    return LLMProfile(
        base_url=base,
        model=model or DEFAULT_MODEL,
        api_key=key,
        name=str(item.get("name") or "").strip() or fallback_name,
        max_tokens=_pick(item.get("max_tokens"), int, 1024),
        temperature=_pick(item.get("temperature"), float, 0.2),
        vision=_truthy(item.get("vision"), True),
    )


def llm_profiles(lf: dict) -> tuple[LLMProfile, ...]:
    """data/llm.json -> 通道列表。

    新格式是 {"providers": [ {...}, {...} ]}；旧格式是单个扁平对象，
    读出来当成唯一一条，老配置不用改也能继续用。
    """
    raw = lf.get("providers")
    items: list[dict] = []
    if isinstance(raw, list) and raw:
        items = [it for it in raw if isinstance(it, dict)]
    elif isinstance(lf, dict) and lf:
        items = [lf]
    out: list[LLMProfile] = []
    seen: set[tuple[str, str]] = set()
    for i, it in enumerate(items):
        prof = _profile_of(it, f"通道{i + 1}")
        if prof is None:
            continue
        sig = (prof.base_url, prof.model)
        if sig in seen:
            continue
        seen.add(sig)
        out.append(prof)
    return tuple(out)


def _pause(name: str) -> float:
    """步骤间隔只认两档：0.1 和 0.25（0.25 是默认，白板切换动画够用）。"""
    return 0.1 if abs(_float(name, 0.25) - 0.1) < 1e-6 else 0.25


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


@dataclass(frozen=True)
class Config:
    # ---- LLM：OpenAI 兼容接口 ----
    api_key: str
    base_url: str
    model: str
    max_tokens: int
    temperature: float

    # ---- 语言 ----
    language: str          # zh / en，影响系统提示词与语音
    tts_voice: str         # SAPI 音色关键字，如 "Huihui"/"Xiaoxiao"

    # ---- 识别 ----
    asr_engine: str        # sensevoice / paraformer / whisper
    asr_model: str         # whisper 尺寸，或 sherpa 模型目录名
    asr_device: str | None

    # ---- 唤醒 ----
    wake_enabled: bool
    wake_phrase: str
    wake_dir: str          # KWS 模型目录（相对 data/ 或绝对路径）
    wake_threshold: float
    wake_score: float

    # ---- 交互 ----
    hotkey: str
    dictate_hotkey: str
    auto_send: bool
    silence_hold: float
    tts_enabled: bool
    voice_rate: int
    stop_phrase: str

    # ---- 网格 / 标记 ----
    grid_cells: int
    data_dir: Path
    marks_file: Path
    aliases_file: Path
    macros_file: Path        # 录好的连续点击（快捷多步操作）
    macro_pause: float       # 多步操作里两步之间停多久，只给 0.1 或 0.25

    # ---- 云端同步（可空：没配就纯本机跑）----
    sync_url: str            # 同步服务地址，填到 /state 或只填域名都行
    sync_gate: str           # 网关准入：后端实例的 Function Token
    sync_token: str          # 业务层：服务端 SYNC_TOKEN 云密钥对应的值

    # ---- 屏幕提示 / 应用别名 ----
    hud_enabled: bool        # 屏幕底部动画条（不出声）
    startup_say: bool        # 启动时是否用 TTS 应一声，默认关
    apps_file: Path          # 自定义「打开 X」映射

    # ---- 多通道轮转：按顺序试，前一条失联自动换下一条 ----
    llm_providers: tuple[LLMProfile, ...] = ()

    @property
    def llm_enabled(self) -> bool:
        return any(p.ready for p in self.llm_providers)

    @property
    def usable_providers(self) -> tuple[LLMProfile, ...]:
        return tuple(p for p in self.llm_providers if p.ready)

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        data_dir = paths.ensure_data_dir()
        lang = _str("VOXANCE_LANGUAGE", "zh").lower()
        cf = cloud_file()
        lf = llm_file(data_dir)
        # 朗读设置：环境变量优先，没配就用 data/tts.json（窗口和网页改的都是它）
        ts = ttssettings.settings(ttssettings.file_path(), lang=lang)
        providers = llm_profiles(lf)

        # 环境变量还是老大：给了 Key 就排到第一位，其余照旧当备用
        env_key = _str("OPENAI_API_KEY") or _str("VOXANCE_API_KEY")
        env_base = _str("OPENAI_BASE_URL") or _str("VOXANCE_BASE_URL")
        env_model = _str("VOXANCE_MODEL")
        if env_key or env_model or env_base:
            head = LLMProfile(
                base_url=env_base or (providers[0].base_url if providers else DEFAULT_BASE_URL),
                model=env_model or (providers[0].model if providers else DEFAULT_MODEL),
                api_key=env_key or (providers[0].api_key if providers else ""),
                name="环境变量",
                max_tokens=_int("VOXANCE_MAX_TOKENS",
                                providers[0].max_tokens if providers else 1024),
                temperature=_float("VOXANCE_TEMPERATURE",
                                    providers[0].temperature if providers else 0.2),
                vision=True,
            )
            rest = tuple(p for p in providers if (p.base_url, p.model) != (head.base_url, head.model))
            providers = (head,) + rest
        first = providers[0] if providers else None

        return cls(
            api_key=first.api_key if first else "",
            base_url=first.base_url if first else (env_base or DEFAULT_BASE_URL),
            model=first.model if first else (env_model or DEFAULT_MODEL),
            max_tokens=first.max_tokens if first else _int("VOXANCE_MAX_TOKENS", 1024),
            temperature=first.temperature if first else _float("VOXANCE_TEMPERATURE", 0.2),
            llm_providers=providers,
            language=lang,
            tts_voice=_str("VOXANCE_TTS_VOICE", ts["voice"] or ("Huihui" if lang == "zh" else "Zira")),
            asr_engine=_str("VOXANCE_ASR", "sensevoice").lower(),
            asr_model=_str("VOXANCE_ASR_MODEL", "medium"),
            asr_device=os.environ.get("VOXANCE_INPUT_DEVICE", "").strip() or None,
            wake_enabled=_bool("VOXANCE_WAKE", False),
            # 中文写法和英文拼写各给一条，谁命中都算唤醒
            wake_phrase=_str("VOXANCE_WAKE_PHRASE", "希沃希沃,seewoseewo" if lang == "zh" else "seewoseewo"),
            wake_dir=_str("VOXANCE_WAKE_DIR", "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"),
            wake_threshold=_float("VOXANCE_WAKE_THRESHOLD", 0.25),
            wake_score=_float("VOXANCE_WAKE_SCORE", 1.0),
            hotkey=_str("VOXANCE_HOTKEY", "<ctrl>+<alt>+<space>"),
            dictate_hotkey=_str("VOXANCE_DICTATE_HOTKEY", "<ctrl>+<alt>+d"),
            auto_send=_bool("VOXANCE_AUTO_SEND", True),
            silence_hold=_float("VOXANCE_SILENCE_HOLD", 1.3),
            tts_enabled=_bool("VOXANCE_TTS", ts["enabled"]),
            voice_rate=_int("VOXANCE_VOICE_RATE", ts["rate"]),
            stop_phrase=_str("VOXANCE_STOP_PHRASE", "结束" if lang == "zh" else "amber"),
            grid_cells=_int("VOXANCE_GRID_CELLS", 500),
            data_dir=data_dir,
            marks_file=data_dir / "marks.json",
            aliases_file=data_dir / "aliases.json",
            macros_file=data_dir / "macros.json",
            macro_pause=_pause("VOXANCE_MACRO_PAUSE"),
            sync_url=_str("VOXANCE_SYNC_URL", "") or str(cf.get("url") or ""),
            sync_gate=_str("VOXANCE_SYNC_GATE", "") or str(cf.get("gate") or ""),
            sync_token=_str("VOXANCE_SYNC_TOKEN", "") or str(cf.get("token") or ""),
            hud_enabled=_bool("VOXANCE_HUD", True),
            startup_say=_bool("VOXANCE_START_SAY", False),
            apps_file=data_dir / "apps.json",
        )

    @property
    def wake_phrase_list(self) -> list[str]:
        """VOXANCE_WAKE_PHRASE 可以用逗号/分号/竖线分隔多个唤醒词。"""
        parts = re.split(r"[，,;；|、]+", self.wake_phrase)
        out = [p.strip() for p in parts if p.strip()]
        return out or [self.wake_phrase.strip()]

    def resolve_wake_dir(self) -> Path:
        p = Path(self.wake_dir).expanduser()
        return p if p.is_absolute() else self.data_dir / p
