"""M0 接口冒烟测试：初始化 → 登录 → 书架/新建作品 → 存储设置 → 预置模型路由。"""
from __future__ import annotations

import sys

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MOCORE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("MOCORE_BOOKS_DIR", raising=False)
    monkeypatch.delenv("MOCORE_FRONTEND_DIR", raising=False)

    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client, tmp_path


def _setup(client: TestClient, books_dir: str | None = None):
    payload = {"username": "admin", "password": "mocore-pass-123"}
    if books_dir:
        payload["books_dir"] = books_dir
    return client.post("/api/auth/setup", json=payload)


def test_health(client):
    c, _ = client
    r = c.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["books_dir_writable"] is True


def test_setup_login_and_shelf_flow(client):
    c, tmp_path = client

    # 1. 未初始化
    status = c.get("/api/setup/status").json()
    assert status["initialized"] is False
    assert status["books_dir"].endswith("/data/novels")

    # 未登录不能访问书架
    assert c.get("/api/projects").status_code == 401

    # 2. 初始化管理员 → 自动登录
    r = _setup(c)
    assert r.status_code == 201
    assert r.json()["username"] == "admin"
    assert c.get("/api/auth/me").json()["username"] == "admin"
    assert c.get("/api/setup/status").json()["initialized"] is True

    # 重复初始化被拒
    assert _setup(c).status_code == 409

    # 3. 预置 DeepSeek 供应商与路由
    providers = c.get("/api/models/providers").json()["items"]
    assert len(providers) == 1
    assert providers[0]["id"] == "pv_deepseek" and providers[0]["default"] is True
    assert providers[0]["has_key"] is False
    assert providers[0]["thinking_mode"] == "deepseek"
    assert {m["id"] for m in providers[0]["models"]} == {"deepseek-flash", "deepseek-v4-pro"}
    routes = c.get("/api/models/routes").json()
    assert routes["routes"]["draft"] == {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"}
    assert routes["routes"]["concept"] == {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "high"}

    # 4. 新建作品（三线路校验）
    bad = c.post("/api/projects", json={"name": "x", "idea": "y", "genre_line": "duan-gu-shi"})
    assert bad.status_code == 422
    r = c.post(
        "/api/projects",
        json={"name": "我在副本里当幕后BOSS", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": "shuang-gan"},
    )
    assert r.status_code == 201
    project = r.json()
    project_id = project["id"]
    assert project_id.startswith("prj_") and len(project_id) == 10
    assert project["current_stage"] == "idea" and project["status"] == "ideating"
    assert project["stage_index"] == 0

    # project.yaml 落盘 + 骨架目录
    root = tmp_path / "data" / "novels" / project_id
    assert (root / "project.yaml").is_file()
    assert (root / "chapters").is_dir() and (root / "ledger").is_dir() and (root / ".mocore" / "locks").is_dir()

    # 书架列表
    shelf = c.get("/api/projects").json()
    assert shelf["total"] == 1 and shelf["items"][0]["name"] == "我在副本里当幕后BOSS"

    # 改名
    r = c.patch(f"/api/projects/{project_id}", json={"name": "副本幕后BOSS"})
    assert r.status_code == 200 and r.json()["name"] == "副本幕后BOSS"

    # 5. 存储设置：默认路径 + 改目录
    storage = c.get("/api/settings/storage").json()
    assert storage["books_dir"] == str(tmp_path / "data" / "novels")
    new_dir = str(tmp_path / "my-novels")
    r = c.put("/api/settings/storage", json={"books_dir": new_dir})
    assert r.status_code == 200 and r.json()["books_dir"] == new_dir
    assert (tmp_path / "my-novels").is_dir()

    # 相对路径被拒
    assert c.put("/api/settings/storage", json={"books_dir": "relative/path"}).status_code == 422

    # 新作品进新目录
    r = c.post("/api/projects", json={"name": "", "idea": "", "genre_line": "qing-gan"})
    assert r.status_code == 201
    new_id = r.json()["id"]
    assert r.json()["name"] == "未命名作品"
    assert (tmp_path / "my-novels" / new_id / "project.yaml").is_file()
    assert c.get("/api/projects").json()["total"] == 1  # 旧目录的那本不在书架里了

    # 6. 删除（需书名确认）
    assert c.delete(f"/api/projects/{new_id}", params={"confirm": "错的"}).status_code == 400
    assert c.delete(f"/api/projects/{new_id}", params={"confirm": "未命名作品"}).status_code == 204
    assert c.get("/api/projects").json()["total"] == 0

    # 7. 登出 / 登录
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    assert c.post("/api/auth/login", json={"username": "admin", "password": "wrong-password"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "admin", "password": "mocore-pass-123"}).status_code == 200
    assert c.get("/api/auth/me").status_code == 200


def test_setup_with_custom_books_dir(client):
    c, tmp_path = client
    custom = tmp_path / "custom-books"
    r = _setup(c, books_dir=str(custom))
    assert r.status_code == 201
    assert c.get("/api/setup/status").json()["books_dir"] == str(custom)
    assert custom.is_dir()
    # app.yaml 持久化
    assert "books_dir" in (tmp_path / "data" / "settings" / "app.yaml").read_text("utf-8")


def test_setup_rejects_relative_books_dir(client):
    c, _ = client
    assert _setup(c, books_dir="relative/dir").status_code == 422
    assert c.get("/api/setup/status").json()["initialized"] is False
