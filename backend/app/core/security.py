"""密码哈希、会话令牌与 Cookie 安全属性。"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from .config import settings

PBKDF2_ITERATIONS = 240_000
SESSION_TTL_SECONDS = 30 * 24 * 3600  # 30 天


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_session_token() -> tuple[str, str]:
    """返回 (明文令牌, 入库哈希)；明文只进 Cookie。"""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def session_expiry() -> int:
    return int(time.time()) + SESSION_TTL_SECONDS


def cookie_secure() -> bool:
    return bool(settings.public_url and settings.public_url.startswith("https://"))
