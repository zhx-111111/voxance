"""设备身份、Windows 用户环境变量与 API Key 的一次性加密投递。

长期同步密码只从 VOXANCE_SYNC_TOKEN 环境变量读取。网页发来的 API Key 是用
这台设备的 RSA-OAEP 公钥加密的；私钥只在本机 data/device.key，解密成功后写入
Windows 用户环境变量，云端密文随即确认删除。JSON 与日志里只保留环境变量名和掩码。
"""
from __future__ import annotations

import base64
import json
import logging
import os
import platform
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger("voxance.device")


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    public_key: str


def _paths(data_dir: Path) -> tuple[Path, Path]:
    return Path(data_dir) / "device.json", Path(data_dir) / "device.key"


def ensure_device(data_dir: Path, name: str | None = None) -> Device:
    """首次运行生成设备 ID 与 RSA 密钥；之后只读公钥，不在日志里打印私钥。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    meta_path, key_path = _paths(data_dir)
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("缺少 cryptography，无法接收网页加密下发的 API Key") from e

    meta: dict[str, Any] = {}
    try:
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    private = None
    if key_path.exists():
        try:
            private = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        except Exception:
            log.warning("设备私钥读不出来，重新生成")
    if private is None:
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key_path.write_bytes(private.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    device_id = str(meta.get("id") or uuid.uuid4())
    device_name = str(name or meta.get("name") or platform.node() or "Windows 电脑")
    meta_path.write_text(json.dumps({"id": device_id, "name": device_name}, ensure_ascii=False, indent=1), encoding="utf-8")
    return Device(device_id, device_name, base64.b64encode(public).decode("ascii"))


def set_user_env(name: str, value: str) -> None:
    """写入当前用户环境变量；Windows 用注册表，避免 setx 把 Key 放进命令行。"""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
        raise ValueError("环境变量名只能含字母、数字和下划线，且不能以数字开头")
    if os.name == "nt":  # pragma: no cover - 仅 Windows 真机走这里
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    os.environ[name] = value


def mask_key(value: str) -> str:
    """只用于当次界面的掩码；持久化时可留最后四位作人工辨认，永远不能还原 Key。"""
    return "••••••••" + (value[-4:] if len(value) >= 4 else "")


def decrypt_delivery(data_dir: Path, ciphertext: str) -> str:
    """解开一条网页投递；明文只存在这个调用的返回值里，不写文件、不打日志。"""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    _, key_path = _paths(Path(data_dir))
    private = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    raw = private.decrypt(base64.b64decode(ciphertext, validate=True), padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None,
    ))
    return raw.decode("utf-8")


def provider_env_name(provider_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_]", "_", provider_id)
    return "VOXANCE_LLM_KEY_" + safe.upper()


def receive_key_deliveries(data_dir: Path, deliveries: list[dict[str, Any]]) -> list[str]:
    """解出并写入环境变量，返回可以通知服务端删除的投递 ID。

    一个通道的失败不影响其他通道；只有真正写成功的才确认删除。
    """
    path = Path(data_dir) / "llm.json"
    try:
        llm = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        llm = {}
    providers = llm.get("providers") if isinstance(llm, dict) else []
    by_id = {str(p.get("id")): p for p in providers if isinstance(p, dict)} if isinstance(providers, list) else {}
    ack: list[str] = []
    for item in deliveries:
        delivery_id = str(item.get("id") or "")
        provider_id = str(item.get("provider_id") or "")
        provider = by_id.get(provider_id)
        if not delivery_id or provider is None:
            continue
        try:
            secret = decrypt_delivery(Path(data_dir), str(item.get("ciphertext") or ""))
            env_name = str(provider.get("api_key_env") or provider_env_name(provider_id))
            set_user_env(env_name, secret)
            provider["api_key_env"] = env_name
            provider["key_hint"] = mask_key(secret)
            del secret
            ack.append(delivery_id)
        except Exception as e:
            log.warning("API Key 投递 %s 未能写入环境变量：%s", delivery_id, e)
    if ack and isinstance(llm, dict):
        # 掩码变化会触动 llm.json 的 mtime，运行中的 LLM 随即从环境变量热加载新 Key。
        llm.pop("api_key", None)
        for provider in providers if isinstance(providers, list) else []:
            if isinstance(provider, dict):
                provider.pop("api_key", None)
        path.write_text(json.dumps(llm, ensure_ascii=False, indent=1), encoding="utf-8")
    return ack
