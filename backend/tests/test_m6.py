"""M6 冒烟测试：规则包可编辑（自定义覆盖 + 恢复内置）、快照备份（创建 / 列表 / 恢复 / 删除）、PWA 资源。"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m3 as T3  # noqa: E402

FRONTEND_PUBLIC = Path(__file__).resolve().parents[2] / "frontend" / "public"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MOCORE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("MOCORE_BOOKS_DIR", raising=False)
    monkeypatch.delenv("MOCORE_FRONTEND_DIR", raising=False)
    monkeypatch.delenv("MOCORE_MASTER_KEY", raising=False)

    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client, tmp_path


def _fake_factory(script: dict):
    async def fake_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        script["calls"].append({"provider": provider["id"], "model": model["id"]})
        text = script["text"]
        for i in range(0, len(text), 64):
            yield {"type": "delta", "text": text[i : i + 64]}
        yield {"type": "done", "finish_reason": "stop", "usage": {"prompt_tokens": 200, "completion_tokens": 300}}

    return fake_stream


def _setup(c: TestClient):
    assert c.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"}).status_code == 201
    assert c.patch("/api/models/providers/pv_deepseek", json={"api_key": "sk-test-1234567890abcd"}).status_code == 200


def _book_with_ch1_finalized(c: TestClient, pid: str, script: dict) -> None:
    from app.services import llm

    T3._prepare_book_to_chapters(c, pid, script)
    T3._ch_generate(c, pid, 1, "chapter_frame", script, T3.FRAME_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/chapter_frame/confirm").status_code == 200
    T3._ch_generate(c, pid, 1, "draft", script, T3.DRAFT_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/draft/confirm").status_code == 200
    T3._ch_generate(c, pid, 1, "review", script, T3.REVIEW_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/review/confirm").status_code == 200
    T3._ch_generate(c, pid, 1, "finalize", script, T3.FINAL_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/finalize/confirm").status_code == 200
    assert llm is not None


def test_m6_rules_override(client):
    c, tmp_path = client
    _setup(c)

    r = c.get("/api/rules")
    assert r.status_code == 200
    data = r.json()
    names = [x["name"] for x in data["items"]]
    assert len(names) == 36 and "draft_shuang-gan.md" in names and "style_card.md" in names and "g07_judge_common.md" in names
    assert data["edited_count"] == 0 and not any(x["edited"] for x in data["items"])
    item = next(x for x in data["items"] if x["name"] == "draft_shuang-gan.md")
    assert item["stage"] == "draft" and item["stage_label"] == "初稿" and item["line"] == "shuang-gan" and item["line_label"] == "爽感线"
    # 排序：构思在前，初稿在章框架之后
    assert names.index("idea_common.md") < names.index("draft_common.md") < names.index("g07_judge_common.md")
    custom_dir = tmp_path / "data" / "rules"

    # 查看
    r = c.get("/api/rules/draft_shuang-gan.md")
    assert r.status_code == 200
    detail = r.json()
    assert detail["edited"] is False and detail["content"] == detail["builtin_content"] and detail["content"].startswith("# ")
    builtin_content = detail["builtin_content"]

    # 非法 / 未知名称
    assert c.get("/api/rules/nope.md").status_code == 404
    assert c.put("/api/rules/nope.md", json={"content": "# x\n正文"}).status_code == 404
    assert c.delete("/api/rules/nope.md").status_code == 404
    from fastapi import HTTPException

    from app.api import rules as rules_api

    for bad in ("../evil.md", "draft_shuang-gan.md/../../x", "draft_shuang-gan.md\\x"):
        with pytest.raises(HTTPException) as ei:
            rules_api._get_name(bad)
        assert ei.value.status_code == 404

    # 校验：空、无标题、超长
    assert c.put("/api/rules/draft_shuang-gan.md", json={"content": "   "}).status_code == 422
    assert c.put("/api/rules/draft_shuang-gan.md", json={"content": "没有一级标题"}).status_code == 422
    assert c.put("/api/rules/draft_shuang-gan.md", json={"content": "# 标题\n" + "字" * 30001}).status_code == 422
    assert not (custom_dir / "draft_shuang-gan.md").exists()

    # 保存自定义 → 生效 + 标记已改 + load_rules 读到自定义
    custom_content = "# 爽感初稿 · 自定义\n\n- 每章必须有 1 个打脸反转。\n"
    r = c.put("/api/rules/draft_shuang-gan.md", json={"content": custom_content})
    assert r.status_code == 200
    put = r.json()
    assert put["edited"] is True and put["title"] == "爽感初稿 · 自定义" and put["content"].strip() == custom_content.strip()
    assert put["builtin_content"] == builtin_content
    assert (custom_dir / "draft_shuang-gan.md").is_file()
    assert c.get("/api/rules").json()["edited_count"] == 1

    from app.services import rules as rules_svc

    text, loaded = rules_svc.load_rules("draft", "shuang-gan")
    assert loaded == ["draft_common.md", "draft_shuang-gan.md"]
    assert "爽感初稿 · 自定义" in text and "每章必须有 1 个打脸反转" in text
    other_text, _ = rules_svc.load_rules("draft", "zhi-gan")
    assert "爽感初稿 · 自定义" not in other_text  # 只覆盖同名文件

    # PUT 与内置相同 → 视为恢复内置（自定义文件被移除）
    r = c.put("/api/rules/draft_shuang-gan.md", json={"content": builtin_content})
    assert r.status_code == 200 and r.json()["edited"] is False
    assert not (custom_dir / "draft_shuang-gan.md").exists()
    assert rules_svc.load_rules("draft", "shuang-gan")[0] == rules_svc.RULES_DIR.joinpath("draft_common.md").read_text("utf-8").strip() + "\n\n---\n\n" + builtin_content.strip()

    # 再覆盖后 DELETE 恢复内置
    assert c.put("/api/rules/draft_shuang-gan.md", json={"content": custom_content}).json()["edited"] is True
    r = c.delete("/api/rules/draft_shuang-gan.md")
    assert r.status_code == 200 and r.json()["edited"] is False and r.json()["content"] == builtin_content
    assert not (custom_dir / "draft_shuang-gan.md").exists()
    # 重复 DELETE 幂等
    assert c.delete("/api/rules/draft_shuang-gan.md").status_code == 200
    # 未登录拦截
    c.cookies.clear()
    assert c.get("/api/rules").status_code == 401


def test_m6_snapshots(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    r = c.post("/api/projects", json={"name": "洗冤杂役", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": "shuang-gan"})
    assert r.status_code == 201
    pid = r.json()["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import llm

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _fake_factory(script))
    _book_with_ch1_finalized(c, pid, script)
    from app.services import ledger as ledger_svc

    char_items = ledger_svc._load(pid, "characters")
    char_items.append({"id": "ch_test", "name": "沈昼", "aliases": [], "role": "杂役", "faction": "", "immutable_traits": [], "mutable_traits": [], "current_state": "外门杂役", "relations": [], "first_chapter": 1, "last_seen_chapter": 1, "status": "active", "confirm": "confirmed", "origin": "manual", "source_chapter": 1, "created_at": ledger_svc._now(), "updated_at": ledger_svc._now(), "confirmed_at": ledger_svc._now(), "supersedes": None, "superseded_by": None})
    ledger_svc._save(pid, "characters", char_items)

    # 初始空列表
    r = c.get(f"/api/projects/{pid}/snapshots")
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["max"] == 30
    # 不存在的作品
    assert c.get("/api/projects/prj_nope/snapshots").status_code == 404

    # 创建两份（第二份带备注）
    r = c.post(f"/api/projects/{pid}/snapshots")
    assert r.status_code == 201
    s1 = r.json()
    assert s1["id"].startswith("snap-") and s1["file"] == f"{s1['id']}.zip"
    assert s1["note"] == "" and s1["size"] > 0 and s1["chapter_count"] == 1 and s1["word_count"] > 0 and s1["files"] >= 5
    szip = book_dir / "snapshots" / s1["file"]
    assert szip.is_file()
    with zipfile.ZipFile(szip) as zf:
        top = set(zf.namelist())
    assert {"project.yaml", ".mocore/pipeline.json", ".mocore/chapters.json"} <= top
    assert any(n.startswith("anchors/") for n in top)
    assert any(n.startswith("chapters/") for n in top) and any(n.startswith("stages/") for n in top)
    # 四本账目录存在时必须进快照
    assert (book_dir / "ledger").is_dir() == any(n.startswith("ledger/") for n in top)
    assert not any(n.startswith("snapshots/") or n.startswith("exports/") for n in top)

    r = c.post(f"/api/projects/{pid}/snapshots", json={"note": "  定稿第 1 章后  "})
    assert r.status_code == 201
    s2 = r.json()
    assert s2["id"] != s1["id"] and s2["note"] == "定稿第 1 章后"

    r = c.get(f"/api/projects/{pid}/snapshots")
    items = r.json()["items"]
    assert [x["id"] for x in items] == [s2["id"], s1["id"]]  # 新的在前
    assert all(x["exists"] is True for x in items)

    # 修改作品名 + 破坏第 1 章定稿 + 删除账本文件 → 恢复到 s1
    assert c.patch(f"/api/projects/{pid}", json={"name": "改坏了"}).status_code == 200
    final_md = next((book_dir / "chapters").rglob("*final*"))
    original_final = final_md.read_text("utf-8")
    final_md.write_text("被写坏了", encoding="utf-8")
    ledgers = sorted((book_dir / "ledger").glob("*.jsonl"))
    assert ledgers
    ledgers[0].write_text("", encoding="utf-8")
    extra = book_dir / "chapters" / "junk.txt"
    extra.write_text("多余文件", encoding="utf-8")

    r = c.post(f"/api/projects/{pid}/snapshots/{s1['id']}/restore")
    assert r.status_code == 200
    body = r.json()
    assert body["snapshot"]["id"] == s1["id"] and body["project"]["name"] == "洗冤杂役"
    assert c.get(f"/api/projects/{pid}").json()["name"] == "洗冤杂役"
    assert final_md.read_text("utf-8") == original_final
    assert ledgers[0].read_text("utf-8") != ""  # 账本恢复
    assert not extra.exists()  # 快照外的新增文件被清掉
    assert c.get(f"/api/projects/{pid}").json()["chapter_count"] == 1

    # 恢复后快照目录与索引仍保留
    after = c.get(f"/api/projects/{pid}/snapshots").json()["items"]
    assert [x["id"] for x in after] == [s2["id"], s1["id"]] and all(x["exists"] for x in after)
    assert (book_dir / "snapshots" / s1["file"]).is_file() and (book_dir / "snapshots" / s2["file"]).is_file()

    # 删除
    r = c.delete(f"/api/projects/{pid}/snapshots/{s1['id']}")
    assert r.status_code == 200 and r.json()["deleted"] == s1["id"]
    assert not szip.exists()
    assert [x["id"] for x in c.get(f"/api/projects/{pid}/snapshots").json()["items"]] == [s2["id"]]
    assert c.delete(f"/api/projects/{pid}/snapshots/{s1['id']}").status_code == 404

    # 不存在的快照 / 非法 id
    assert c.post(f"/api/projects/{pid}/snapshots/snap-19700101-000000/restore").status_code == 404
    from app.services import snapshots as snap_svc

    with pytest.raises(snap_svc.SnapshotError) as ei:
        snap_svc.restore_snapshot(pid, "../../etc/passwd")
    assert ei.value.status_code == 404
    with pytest.raises(snap_svc.SnapshotError) as ei:
        snap_svc.restore_snapshot(pid, "evil.zip")
    assert ei.value.status_code == 404

    # 损坏的快照文件 → 422
    (book_dir / "snapshots" / s2["file"]).write_bytes(b"not a zip")
    r = c.post(f"/api/projects/{pid}/snapshots/{s2['id']}/restore")
    assert r.status_code == 422 and "损坏" in r.json()["detail"]

    # 保留上限：塞 30 份索引后新建，最旧的一份（及文件）被淘汰
    idx_path = book_dir / ".mocore" / "snapshots.json"
    idx = json.loads(idx_path.read_text("utf-8"))
    idx["items"] = idx["items"] + [
        {"id": f"snap-20200101-0000{i:02d}", "file": f"snap-20200101-0000{i:02d}.zip", "created_at": "2020-01-01T00:00:00", "note": "", "size": 1, "files": 1, "chapter_count": 0, "word_count": 0}
        for i in range(30)
    ]
    idx_path.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
    dropped_file = book_dir / "snapshots" / "snap-20200101-000029.zip"
    dropped_file.write_bytes(b"x")
    r = c.post(f"/api/projects/{pid}/snapshots", json={"note": "第 31 份"})
    assert r.status_code == 201
    items = c.get(f"/api/projects/{pid}/snapshots").json()["items"]
    assert len(items) == 30 and items[0]["note"] == "第 31 份" and not dropped_file.exists()
    assert all(x["id"] != "snap-20200101-000029" for x in items)


def test_m6_pwa_assets():
    manifest_path = FRONTEND_PUBLIC / "manifest.webmanifest"
    sw_path = FRONTEND_PUBLIC / "sw.js"
    assert manifest_path.is_file() and sw_path.is_file()
    manifest = json.loads(manifest_path.read_text("utf-8"))
    assert manifest["name"] == "墨核 MoCore" and manifest["short_name"] == "墨核"
    assert manifest["start_url"] == "/" and manifest["scope"] == "/" and manifest["display"] == "standalone"
    assert manifest["background_color"].lower() == "#f3eee3"
    sizes = set()
    for icon in manifest["icons"]:
        assert icon["src"].startswith("/icons/") and icon["type"] == "image/png"
        sizes.add(icon["sizes"])
        p = FRONTEND_PUBLIC / icon["src"].lstrip("/")
        assert p.is_file() and p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and p.stat().st_size > 1000
    assert {"192x192", "512x512"} <= sizes
    assert any("maskable" in (i.get("purpose") or "") for i in manifest["icons"])
    assert (FRONTEND_PUBLIC / "icons" / "apple-touch-icon.png").is_file()
    sw = sw_path.read_text("utf-8")
    assert "/api/" in sw and "caches" in sw and "fetch" in sw and "manifest.webmanifest" in sw
    index_html = (FRONTEND_PUBLIC.parent / "index.html").read_text("utf-8")
    assert 'rel="manifest"' in index_html and 'name="theme-color"' in index_html and "apple-touch-icon" in index_html
    main_ts = (FRONTEND_PUBLIC.parent / "src" / "main.ts").read_text("utf-8")
    assert "serviceWorker" in main_ts and "/sw.js" in main_ts
