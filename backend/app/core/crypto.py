"""密钥加密：AES-256-GCM（主密钥来自环境变量 MOCORE_MASTER_KEY，或 <data>/settings/.master_key）。

密文格式：``enc:v1:`` + urlsafe_base64( nonce(12) || ciphertext || tag(16) )，
AAD 固定为 ``provider:{provider_id}``，把密文和具体服务商绑定，挪到别家会解不开。
"""
from __future__ import annotations

import base64
import os
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import settings

_PREFIX = "enc:v1:"
_cached_key: bytes | None = None


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def reset_key_cache() -> None:
    """测试或切换数据目录后清掉内存里的主密钥。"""
    global _cached_key
    _cached_key = None


def master_key() -> bytes:
    """读取或首次生成 32 字节主密钥（文件权限 0600）。"""
    global _cached_key
    env = os.getenv("MOCORE_MASTER_KEY")
    if env:
        raw = _b64d(env.strip())
        if len(raw) != 32:
            raise RuntimeError("MOCORE_MASTER_KEY 必须是 32 字节密钥的 base64")
        return raw

    if _cached_key is not None:
        return _cached_key

    path = settings.settings_dir / ".master_key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        raw = path.read_bytes()
        if len(raw) == 32:
            _cached_key = raw
            return raw
        # 兼容手工写入的 base64 文本
        try:
            raw = _b64d(raw.decode("ascii").strip())
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"主密钥文件损坏：{path}") from exc
        if len(raw) != 32:
            raise RuntimeError(f"主密钥长度不对：{path}")
        _cached_key = raw
        return raw

    key = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, key)
    finally:
        os.close(fd)
    _cached_key = key
    return key


def encrypt_secret(plaintext: str, aad: str) -> str:
    nonce = secrets.token_bytes(12)
    ct = AESGCM(master_key()).encrypt(nonce, plaintext.encode("utf-8"), aad.encode("utf-8"))
    return _PREFIX + _b64e(nonce + ct)


def decrypt_secret(token: str, aad: str) -> str:
    if not token:
        return ""
    if not token.startswith(_PREFIX):
        raise ValueError("不支持的密文格式")
    raw = _b64d(token[len(_PREFIX) :])
    if len(raw) < 12 + 16:
        raise ValueError("密文长度不对")
    return AESGCM(master_key()).decrypt(raw[:12], raw[12:], aad.encode("utf-8")).decode("utf-8")


def mask_secret(secret: str | None) -> str | None:
    if not secret:
        return None
    if len(secret) <= 8:
        return "****" + secret[-2:] if len(secret) > 2 else "****"
    return f"{secret[:3]}****{secret[-4:]}"
