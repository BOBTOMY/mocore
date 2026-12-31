"""FastAPI 公共依赖：数据库连接与当前登录用户。"""
from __future__ import annotations

import time

from fastapi import Cookie, Depends, HTTPException

from . import db
from .core.config import COOKIE_NAME
from .core.security import hash_token


def get_db():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def get_current_user(
    conn=Depends(get_db),
    mc_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> dict:
    if not mc_session:
        raise HTTPException(status_code=401, detail="未登录")
    row = conn.execute(
        """
        SELECT u.id AS id, u.username AS username, u.role AS role, s.expires_at AS expires_at
        FROM sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ?
        """,
        (hash_token(mc_session),),
    ).fetchone()
    if row is None or row["expires_at"] < time.time():
        raise HTTPException(status_code=401, detail="登录已过期，请重新登录")
    return {"id": row["id"], "username": row["username"], "role": row["role"]}
