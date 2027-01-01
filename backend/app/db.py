"""SQLite（WAL）：用户、会话。书稿本身是纯文本真源，这里只放索引与运行态。"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from .core.config import DESKTOP_USERNAME, settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'admin',
    created_at    TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    settings.settings_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def ensure_desktop_user(conn: sqlite3.Connection) -> dict:
    """桌面单机模式：确保本地管理员存在并返回它（不参与密码登录）。"""
    row = conn.execute(
        "SELECT id, username, role FROM users WHERE username = ?", (DESKTOP_USERNAME,)
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, role, created_at) VALUES (?, ?, 'admin', ?)",
            (DESKTOP_USERNAME, "!desktop-no-password!", now_iso()),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, username, role FROM users WHERE username = ?", (DESKTOP_USERNAME,)
        ).fetchone()
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def checkpoint_wal() -> None:
    """退出前把 WAL 合并回主库（失败不影响退出）。"""
    try:
        conn = connect()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
    except sqlite3.Error:
        pass
