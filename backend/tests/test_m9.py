"""M9 冒烟测试：滚动分章（每批 30 章）——批次生成 / 门控 / 确认入库 / 待确认不阻塞已有章节 / 手动编辑 / 旧项目 legacy 兼容 / 一键推进批末接续。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m2 as T2  # noqa: E402
import test_m3 as T3  # noqa: E402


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


def _setup(c: TestClient) -> None:
    r = c.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"})
    assert r.status_code == 201, r.text
    assert c.patch("/api/models/providers/pv_deepseek", json={"api_key": "sk-test-1234567890abcd"}).status_code == 200


def _book(c: TestClient, line: str = "shuang-gan") -> dict:
    r = c.post("/api/projects", json={"name": "洗冤杂役", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": line})
    assert r.status_code == 201, r.text
    return r.json()


def _generate(c: TestClient, pid: str, stage: str, script: dict, text: str, action: str = "next", message: str = ""):
    script["text"] = text
    events = T2._read_sse(c, f"/api/projects/{pid}/stages/{stage}/generate", {"action": action, "message": message})
    assert events[-1][0] == "done", f"{stage} 未正常结束：{events[-1]}"
    return events


def _to_plan_chapters(c: TestClient, pid: str, script: dict) -> None:
    """推到「分卷架构已确认、分章规划尚未开始」。"""
    from app.services import llm

    script["text"] = T2.IDEA_TEXT
    _generate(c, pid, "idea", script, T2.IDEA_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/idea/confirm").status_code == 200
    _generate(c, pid, "concept", script, T2.CONCEPT_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/concept/confirm").status_code == 200
    _generate(c, pid, "character_seed", script, T2.SEED_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/character_seed/confirm").status_code == 200
    _generate(c, pid, "plan_volumes", script, T2.VOLUMES_FULL)
    r = c.post(f"/api/projects/{pid}/stages/plan_volumes/confirm")
    assert r.status_code == 200, r.text
    assert llm  # 仅确保模块已加载


def _batch2_text() -> str:
    named = {
        31: ("执法堂当差", "沈昼调入执法堂，第一次接触旧案卷宗", "悬念"),
        32: ("旧案编号", "卷宗编号被人改过的痕迹浮出水面", "反转"),
        33: ("林照的试探", "林照借查账试探沈昼的底牌", "悬置"),
        34: ("夜查档房", "沈昼夜入档房被执事撞见", "危机"),
        35: ("半张旧卷宗", "林照亮出半张旧卷宗", "反转"),
        36: ("赵衡的反击", "赵衡借调令把沈昼调去守库", "危机"),
        37: ("守库三日", "沈昼在库房发现第二份被改的卷宗", "期待"),
        38: ("会审前夜", "会审名单送到，林照的名字排在证人栏", "悬念"),
        39: ("当堂对质", "沈昼在会审上指出编号被改", "反转"),
        40: ("第一场小胜", "赵衡被迫交出档房钥匙，沈昼拿到原件", "情绪"),
    }
    hooks = ("悬念", "反转", "期待", "危机", "悬置", "情绪")
    lines = [
        "# 分章规划：第 31–60 章",
        "",
        "## 本批目标",
        "第二卷前三十章：沈昼进入执法堂，顺着旧卷宗编号查到赵衡的羽翼，第 60 章会审对质扳倒其中一人。",
        "",
        "## 分章规划",
        "### 第二卷 执法堂下",
    ]
    for no in range(31, 61):
        if no in named:
            title, point, hook = named[no]
        else:
            title = f"执法堂风波{no}"
            point = f"沈昼在第 {no} 章查出一条新证据并遭遇一次反扑"
            hook = hooks[(no + 2) % len(hooks)]
        lines.append(f"第 {no} 章 {title}｜{point}｜{hook}")
    lines += [
        "",
        "## 看点分布",
        "第 35、39、45、52、60 章为大兑现点，其中第 60 章会审对质为卷中高潮，林照态度开始松动。",
        "",
        "## 批次交接",
        "下一批从第 61 章开始：沈昼已拿到被改过的卷宗原件，赵衡的左膀右臂落网，林照仍有把柄在赵衡手里。",
    ]
    return "\n".join(lines)


def test_m9_rolling_batch_flow(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    pid = _book(c)["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import llm

    script: dict = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", T2._fake_stream_factory(script))
    _to_plan_chapters(c, pid, script)

    # 初始：滚动模式，还没有任何已规划章节，下一批 1–30
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["mode"] == "rolling" and lst["planned_total"] == 0 and lst["ready"] is False
    assert lst["batches"] == [] and lst["active_batch"] is None
    assert lst["next_range"] == {"batch_no": 1, "start": 1, "end": 30, "range_label": "第 1–30 章", "pending": False}
    plans = c.get(f"/api/projects/{pid}/chapter-plans").json()
    assert plans["mode"] == "rolling" and plans["next_range"]["start"] == 1

    # 生成第 1 批：请求带上本批范围与已确认的分卷架构
    events = _generate(c, pid, "plan_chapters", script, T2.CHAPTERS_FULL)
    meta = events[0][1]
    assert meta["stage"] == "plan_chapters" and meta["batch"]["no"] == 1 and meta["batch"]["range_label"] == "第 1–30 章"
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "第 1–30 章" in user_msg and "## 已确认的分卷架构（04-plan-volumes）" in user_msg
    assert "不要输出全书「卷级期待清单」" in user_msg
    done = events[-1][1]
    assert done["artifact"]["status"] == "awaiting_confirm"
    assert done["artifact"]["batch"] == {"no": 1, "start": 1, "end": 30, "range_label": "第 1–30 章"}
    assert done["batch"]["status"] == "awaiting_confirm"
    # 未确认批次不进章节目录
    assert c.get(f"/api/projects/{pid}/chapters").json()["planned_total"] == 0
    assert (book_dir / "stages" / "chapter-plans" / "batch-001_0001-0030.md").is_file()

    # 确认第 1 批 → 章节目录 1–30，进入章节写作；下一批 31–60
    r = c.post(f"/api/projects/{pid}/stages/plan_chapters/confirm")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["batch"]["status"] == "confirmed" and body["batch"]["no"] == 1
    assert body["project"]["current_stage"] == "chapter_frame"
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["ready"] is True and lst["total"] == 30 and [x["no"] for x in lst["items"]] == list(range(1, 31))
    assert all(x["batch_no"] == 1 and x["source"] == "batch" for x in lst["items"])
    assert lst["active_batch"] is None and lst["next_range"]["start"] == 31 and lst["next_range"]["end"] == 60
    assert lst["planned_total"] == 30

    # 排下一批（第 2 批）：上下文含上一批交接 / 上批末 5 章 / 已确认架构 / 四本账
    events = _generate(c, pid, "plan_chapters", script, _batch2_text(), action="next_batch")
    assert events[0][1]["batch"] == {"no": 2, "start": 31, "end": 60, "range_label": "第 31–60 章"}
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "## 上一批交接（第 1–30 章）" in user_msg and "下一批从第 31 章开始" in user_msg
    assert "## 上一批最后 5 章" in user_msg and "第 30 章 灶房风波30" in user_msg
    assert "第 26 章" in user_msg and "## 已确认的分卷架构（04-plan-volumes）" in user_msg
    assert "第 31–60 章" in user_msg
    done = events[-1][1]
    assert done["artifact"]["batch"] == {"no": 2, "start": 31, "end": 60, "range_label": "第 31–60 章"}
    assert (book_dir / "stages" / "chapter-plans" / "batch-002_0031-0060.md").is_file()

    # 第 2 批待确认：仍只有 1–30 在目录里，且不阻塞已有章节写章框架
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["total"] == 30 and lst["active_batch"]["no"] == 2 and lst["active_batch"]["start"] == 31
    # 待确认时不能排下一批
    r = c.post(f"/api/projects/{pid}/stages/plan_chapters/generate", json={"action": "next_batch"})
    assert r.status_code == 409 and "待确认" in r.json()["detail"]
    # 已有章节第 1 章可以正常写章框架
    script["text"] = T3.FRAME_OK
    ev1 = T2._read_sse(c, f"/api/projects/{pid}/chapters/1/stages/chapter_frame/generate", {"action": "next", "message": ""})
    assert ev1[-1][0] == "done" and ev1[-1][1]["artifact"]["status"] == "awaiting_confirm", ev1[-1]
    # 确认第 2 批 → 目录合并 31–60，current_stage 不倒退（保持 chapter_frame）
    r = c.post(f"/api/projects/{pid}/stages/plan_chapters/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["project"]["current_stage"] == "chapter_frame"
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["total"] == 60 and [x["no"] for x in lst["items"]] == list(range(1, 61))
    assert lst["items"][30]["no"] == 31 and lst["items"][30]["batch_no"] == 2 and lst["items"][30]["volume"] == 2
    assert lst["active_batch"] is None and lst["next_range"]["start"] == 61 and lst["next_range"]["end"] == 90

    # 单批存档预览
    b2 = c.get(f"/api/projects/{pid}/chapter-plans/2").json()
    assert b2["no"] == 2 and b2["start"] == 31 and b2["status"] == "confirmed" and "第 31 章 执法堂当差" in b2["content"]
    assert c.get(f"/api/projects/{pid}/chapter-plans/9").status_code == 404

    # 一键推进：全部已规划章节定稿后，下一步是排第 3 批 61–90
    from app.services import auto as auto_svc
    from app.services import pipeline as pipe

    state = pipe._load_state(pid)
    chapters_state = state.setdefault("chapters", {})
    for no in range(1, 61):
        cs = chapters_state.setdefault(str(no), {})
        for sid in ("chapter_frame", "draft", "review", "finalize"):
            cs[sid] = {"status": "confirmed", "rev": 1}
    pipe._save_state(pid, state)
    nxt = auto_svc.next_step(pid)
    assert nxt["kind"] == "stage" and nxt["stage"] == "plan_chapters" and nxt["action"] == "generate" and nxt["status"] == "pending"
    assert nxt["batch"] == {"no": 3, "start": 61, "end": 90, "range_label": "第 61–90 章"}


def test_m9_batch_gate_manual_edit_and_regen(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    pid = _book(c)["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import llm

    script: dict = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", T2._fake_stream_factory(script))
    _to_plan_chapters(c, pid, script)

    # 缺章 / 缺小节 → G02 拦截、停留在 blocked、不能确认
    events = _generate(c, pid, "plan_chapters", script, T2.CHAPTERS_BAD)
    gate = [d for n, d in events if n == "gate"][-1]
    assert gate["ok"] is False and any("缺" in m for m in gate["missing"]), gate
    assert events[-1][1]["artifact"]["status"] == "blocked"
    assert c.post(f"/api/projects/{pid}/stages/plan_chapters/confirm").status_code == 409
    plans = c.get(f"/api/projects/{pid}/chapter-plans").json()
    assert plans["active"]["status"] == "blocked" and plans["active"]["no"] == 1
    assert c.get(f"/api/projects/{pid}/chapters").json()["total"] == 0

    # 对 blocked 批次再点「重新生成」（action=next）：重做同一批，并带上上一版未通过原因
    events = _generate(c, pid, "plan_chapters", script, T2.CHAPTERS_FULL, action="next")
    assert events[0][1]["batch"] == {"no": 1, "start": 1, "end": 30, "range_label": "第 1–30 章"}
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "上一版缺少" in user_msg
    done = events[-1][1]
    assert done["artifact"]["status"] == "awaiting_confirm" and done["artifact"]["rev"] == 2

    # 手动编辑：rev 冲突 409；改坏 → blocked；改好 → awaiting_confirm
    bad_edit = T2.CHAPTERS_FULL.replace("第 30 章 灶房风波30｜沈昼在第 30 章化解一次小压迫并留一条新线索｜反转", "")
    assert c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": bad_edit, "rev": 99}).status_code == 409
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": bad_edit, "rev": 2})
    assert r.status_code == 200 and r.json()["status"] == "blocked" and r.json()["gate"]["ok"] is False
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": T2.CHAPTERS_FULL, "rev": 3})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_confirm" and r.json()["gate"]["ok"] is True
    assert r.json()["batch"]["no"] == 1

    r = c.post(f"/api/projects/{pid}/stages/plan_chapters/confirm")
    assert r.status_code == 200, r.text
    # 编辑同步到单批存档
    archive = (book_dir / "stages" / "chapter-plans" / "batch-001_0001-0030.md").read_text("utf-8")
    assert "start_chapter: 1" in archive and "第 30 章 灶房风波30" in archive

    # 人工编辑已确认批次：同步章节索引，保留 dir 等运行字段
    index_file = book_dir / ".mocore" / "chapters.json"
    data = json.loads(index_file.read_text("utf-8"))
    data["items"][0]["dir"] = "0001-碎玉牌"
    index_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    rev = c.get(f"/api/projects/{pid}/stages/plan_chapters").json()["rev"]
    edited = T2.CHAPTERS_FULL.replace("第 1 章 碎玉牌｜", "第 1 章 碎玉牌改名｜").replace("第 30 章 灶房风波30｜沈昼在第 30 章化解一次小压迫并留一条新线索｜", "第 30 章 卷末小高潮｜沈昼当众顶回赵衡并拿到外门令牌｜")
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": edited, "rev": rev})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "confirmed" and r.json()["rev"] == rev + 1
    items = json.loads(index_file.read_text("utf-8"))["items"]
    assert items[0]["title"] == "碎玉牌改名" and items[0]["dir"] == "0001-碎玉牌" and items[0]["batch_no"] == 1
    assert items[-1]["no"] == 30 and items[-1]["title"] == "卷末小高潮" and len(items) == 30
    # 已确认批次改坏 → 拒绝且不写盘
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": "# 空", "rev": rev + 1})
    assert r.status_code == 422
    assert c.get(f"/api/projects/{pid}/stages/plan_chapters").json()["rev"] == rev + 1

    # 滚动模式下手动新增章节：只进 chapters.json，不污染批次产物；已有计划章节仍可写
    r = c.post(f"/api/projects/{pid}/chapters", json={"title": "番外 灶房旧事", "point": "补一段过去", "hook": "悬念"})
    assert r.status_code == 201, r.text
    added = r.json()
    assert added["item"]["no"] == 31 and added["item"]["batch_no"] == 0 and added["item"]["source"] == "manual"
    assert added["chapters"]["total"] == 31 and added["chapters"]["mode"] == "rolling"
    # 手动新增的第 31 章占用章号 → 下一批自动从 32 开始，避免与手工章冲突
    nr = added["chapters"]["next_range"]
    assert nr["start"] == 32 and nr["end"] == 61
    # 当前批次产物没有被手动新增改写
    art = c.get(f"/api/projects/{pid}/stages/plan_chapters").json()
    assert "番外 灶房旧事" not in art["content"] and art["rev"] == rev + 1


def test_m9_legacy_import_project_unchanged(client):
    c, tmp_path = client
    _setup(c)

    import base64
    import test_m7 as T7

    raw = T7.TXT_BOOK.encode("utf-8")
    r = c.post(
        "/api/projects/import-txt",
        json={"filename": "旧稿测试.txt", "content_b64": base64.b64encode(raw).decode("ascii"), "name": "导入之书", "genre_line": "zhi-gan"},
    )
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]

    # 旧项目 / 导入项目：legacy 模式，没有滚动批次，也不提供下一批
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["mode"] == "legacy" and lst["total"] == 3
    assert lst["batches"] == [] and lst["active_batch"] is None and lst["next_range"] is None
    plans = c.get(f"/api/projects/{pid}/chapter-plans").json()
    assert plans["mode"] == "legacy" and plans["batches"] == [] and plans["next_range"] is None
    art = c.get(f"/api/projects/{pid}/stages/plan_chapters").json()
    assert "batch" not in art
    pipe = c.get(f"/api/projects/{pid}/pipeline").json()
    plan_stage = next(s for s in pipe["stages"] if s["id"] == "plan_chapters")
    assert "batch" not in plan_stage
    # legacy 项目不能走 next_batch
    assert c.post(f"/api/projects/{pid}/stages/plan_chapters/generate", json={"action": "next_batch"}).status_code == 409
    assert c.get(f"/api/projects/{pid}/chapter-plans/1").status_code == 404
    # 旧项目新增章节仍追加到 05 产物（原有行为不变）
    r = c.post(f"/api/projects/{pid}/chapters", json={"title": "第 4 章 续写｜新案", "point": "新案子送上门", "hook": "悬念"})
    assert r.status_code == 201, r.text
    assert r.json()["item"]["source"] == "legacy" and r.json()["chapters"]["total"] == 4
    art = c.get(f"/api/projects/{pid}/stages/plan_chapters").json()
    assert "第 4 章" in art["content"] and art["status"] == "confirmed"
