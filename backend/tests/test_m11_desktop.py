"""M11 桌面打包适配：桌面模式免登录、默认目录、健康检查与数据落盘。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def _clear_app_modules() -> None:
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture()
def desktop_client(tmp_path, monkeypatch):
    monkeypatch.setenv("MOCORE_DESKTOP", "1")
    monkeypatch.setenv("MOCORE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.delenv("MOCORE_BOOKS_DIR", raising=False)
    monkeypatch.delenv("MOCORE_FRONTEND_DIR", raising=False)
    monkeypatch.delenv("MOCORE_VERSION", raising=False)
    _clear_app_modules()

    from app.main import app

    with TestClient(app) as client:
        yield client, tmp_path


def test_desktop_default_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("MOCORE_DESKTOP", "1")
    monkeypatch.delenv("MOCORE_DATA_DIR", raising=False)
    monkeypatch.delenv("MOCORE_BOOKS_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    _clear_app_modules()

    from app.core.config import APP_VERSION, Settings

    s = Settings()
    assert s.desktop is True
    assert s.host == "127.0.0.1"
    assert APP_VERSION == "1.0.0"
    if sys.platform == "win32":
        assert s.data_dir == tmp_path / "Roaming" / "MoCore"
    elif sys.platform == "darwin":
        assert s.data_dir == tmp_path / "home" / "Library" / "Application Support" / "MoCore"
    else:
        assert s.data_dir == tmp_path / "home" / ".local" / "share" / "mocore"
    assert s.books_dir.name == "novels"
    assert s.books_dir.parent.name == "MoCore"
    if sys.platform != "win32":  # Windows「文档」目录可能被重定向，路径以实际系统为准
        assert s.books_dir == tmp_path / "home" / "Documents" / "MoCore" / "novels"


def test_desktop_auto_login_and_bootstrap(desktop_client):
    c, tmp_path = desktop_client

    status = c.get("/api/setup/status")
    assert status.status_code == 200
    body = status.json()
    assert body["desktop"] is True
    assert body["initialized"] is True
    books_dir = Path(body["books_dir"])
    assert books_dir.name == "novels"
    assert books_dir.parent.name == "MoCore"
    if sys.platform != "win32":
        assert books_dir == tmp_path / "home" / "Documents" / "MoCore" / "novels"

    # 不带 Cookie 也直接是本机管理员
    me = c.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "local"
    assert me.json()["role"] == "admin"

    assert c.get("/api/projects").status_code == 200
    created = c.post("/api/projects", json={"name": "桌面测试", "idea": "本地写作", "genre_line": "shuang-gan"})
    assert created.status_code == 201
    project = created.json()
    assert books_dir.is_dir()
    assert (tmp_path / "data" / "settings" / "mocore.db").is_file()

    storage = c.get("/api/settings/storage")
    assert storage.status_code == 200
    assert storage.json()["writable"] is True

    # 桌面版不提供账号初始化；退出无效，避免误入登录页
    assert c.post("/api/auth/setup", json={"username": "admin", "password": "12345678"}).status_code == 409
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 200

    health = c.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["desktop"] is True
    assert health["books_dir_writable"] is True

    # 作品目录确实落在书稿目录下
    assert any(books_dir.iterdir())
    assert project["genre_line"] == "shuang-gan"
