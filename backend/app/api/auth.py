"""认证：首次初始化管理员、登录、登出、当前用户。"""
from __future__ import annotations

import time
from pathlib import Path

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from .. import db
from ..core.config import APP_NAME, APP_VERSION, COOKIE_NAME, settings
from ..core.security import (
    SESSION_TTL_SECONDS,
    cookie_secure,
    hash_password,
    hash_token,
    new_session_token,
    session_expiry,
    verify_password,
)
from ..deps import get_current_user, get_db
from ..services.bootstrap import seed_default_models
from ..services.storage import ensure_writable_dir

router = APIRouter(tags=["auth"])


class SetupPayload(BaseModel):
    username: str = Field(min_length=2, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    books_dir: str | None = None


class LoginPayload(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


def _set_session_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=cookie_secure(),
        path="/",
    )


def _create_session(conn, user_id: int) -> str:
    token, token_hash = new_session_token()
    conn.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash, user_id, int(time.time()), session_expiry()),
    )
    conn.commit()
    return token


def _has_users(conn) -> bool:
    return conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] > 0


@router.get("/setup/status")
def setup_status(conn=Depends(get_db)) -> dict:
    return {
        "initialized": True if settings.desktop else _has_users(conn),
        "desktop": settings.desktop,
        "app": APP_NAME,
        "version": APP_VERSION,
        "data_dir": str(settings.data_dir),
        "books_dir": str(settings.books_dir),
        "default_books_dir": str(settings.default_books_dir),
    }


@router.post("/auth/setup", status_code=201)
def setup(payload: SetupPayload, response: Response, conn=Depends(get_db)) -> dict:
    if _has_users(conn):
        raise HTTPException(status_code=409, detail="已完成初始化，请直接登录")

    username = payload.username.strip()
    if len(username) < 2:
        raise HTTPException(status_code=422, detail="用户名至少 2 个字符")

    if payload.books_dir:
        target = Path(payload.books_dir).expanduser()
        if not target.is_absolute():
            raise HTTPException(status_code=422, detail="书稿目录请填写绝对路径，例如 /data/novels")
        ok, err = ensure_writable_dir(target)
        if not ok:
            raise HTTPException(status_code=400, detail=f"书稿目录不可写：{err or target}")
        settings.set_books_dir(target)
    else:
        ok, err = ensure_writable_dir(settings.books_dir)
        if not ok:
            raise HTTPException(status_code=500, detail=f"默认书稿目录不可写：{err or settings.books_dir}")

    cur = conn.execute(
        "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, 'admin', ?)",
        (username, hash_password(payload.password), db.now_iso()),
    )
    conn.commit()
    user_id = int(cur.lastrowid)
    _set_session_cookie(response, _create_session(conn, user_id))

    # 预置 DeepSeek 供应商模板与默认路由（仅在文件不存在时写入）
    seed_default_models()

    return {"id": user_id, "username": username, "role": "admin"}


@router.post("/auth/login")
def login(payload: LoginPayload, response: Response, conn=Depends(get_db)) -> dict:
    row = conn.execute(
        "SELECT id, username, role, password_hash FROM users WHERE username = ?",
        (payload.username.strip(),),
    ).fetchone()
    if row is None or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (db.now_iso(), row["id"]))
    conn.commit()
    _set_session_cookie(response, _create_session(conn, int(row["id"])))
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


@router.post("/auth/logout")
def logout(
    response: Response,
    conn=Depends(get_db),
    mc_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> dict:
    if settings.desktop:
        return {"ok": True, "desktop": True}
    if mc_session:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(mc_session),))
        conn.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(user: dict = Depends(get_current_user)) -> dict:
    return user
