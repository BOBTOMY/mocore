"""M7 冒烟测试：一键推进（单步 / 自动确认连续推进 / 门控拦截暂停）、手动新增章节、TXT 旧稿导入。"""
from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m2 as T2  # noqa: E402
import test_m3 as T3  # noqa: E402

STAGE_KEYS = ("idea", "concept", "character_seed", "plan_volumes", "plan_chapters", "chapter_frame", "draft", "review", "finalize")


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
    assert c.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"}).status_code == 201
    assert c.patch("/api/models/providers/pv_deepseek", json={"api_key": "sk-test-1234567890abcd"}).status_code == 200


def _new_book(c: TestClient, name: str = "洗冤杂役") -> str:
    r = c.post("/api/projects", json={"name": name, "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": "shuang-gan"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _read_sse(c: TestClient, url: str, payload: dict | None = None) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    with c.stream("POST", url, json=payload or {}) as resp:
        assert resp.status_code == 200, resp.read().decode("utf-8", "replace")
        event = ""
        for line in resp.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                events.append((event, json.loads(line[5:].strip())))
    return events


def _stage_text(stage: str, no: int, title: str) -> str:
    if stage == "idea":
        return T2.IDEA_TEXT
    if stage == "concept":
        return T2.CONCEPT_TEXT
    if stage == "character_seed":
        return T2.SEED_TEXT
    if stage == "plan_volumes":
        return T2.VOLUMES_FULL
    if stage == "plan_chapters":
        return T2.CHAPTERS_FULL
    if stage == "chapter_frame":
        return T3.FRAME_OK.replace("第 1 章 碎玉牌", f"第 {no} 章 {title}").replace("第 1 章《碎玉牌》", f"第 {no} 章《{title}》")
    if stage == "draft":
        return T3.DRAFT_OK.replace("# 第 1 章 碎玉牌", f"# 第 {no} 章 {title}")
    if stage == "review":
        return T3.REVIEW_OK.replace("第 1 章 碎玉牌", f"第 {no} 章 {title}")
    if stage == "finalize":
        base = T3.FINAL_OK.replace("# 第 1 章 碎玉牌", f"# 第 {no} 章 {title}")
        return base + f"\n\n沈昼把那半块玉牌翻过来，指腹按住断口，低声说：第 {no} 回的账，记下了。"
    return ""


def _auto_factory(script: dict):
    """按系统提示词里的「（stage）」把请求路由到对应环节的假文本；结构废片判定返回 pass。"""

    async def fake_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        system = messages[0]["content"] if messages else ""
        user = messages[1]["content"] if len(messages) > 1 else ""
        stage = ""
        for key in STAGE_KEYS:
            if f"（{key}）" in system:
                stage = key
                break
        script["calls"].append({"stage": stage, "system": system[:60]})
        if "（g07_judge）" in system:
            text = '{"pass": true, "reasons": []}'
        elif stage:
            m = re.search(r"章节：第\s*(\d+)\s*章《(.*?)》", user)
            no, title = (int(m.group(1)), m.group(2)) if m else (1, "碎玉牌")
            text = script.get("override", {}).get(stage) or _stage_text(stage, no, title)
        else:
            text = script.get("fallback", "")
        for i in range(0, len(text), 64):
            yield {"type": "delta", "text": text[i : i + 64]}
        yield {"type": "done", "finish_reason": "stop", "usage": {"prompt_tokens": 300, "completion_tokens": 500}}

    return fake_stream


def test_m7_auto_single_step_and_guards(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    pid = _new_book(c)
    from app.services import auto as auto_svc
    from app.services import llm

    script: dict = {"calls": []}
    monkeypatch.setattr(llm, "stream_chat", _auto_factory(script))

    # 初始：下一步是构思 · 待生成
    r = c.get(f"/api/projects/{pid}/auto/next")
    assert r.status_code == 200
    st = r.json()
    assert st["all_done"] is False and st["running"] is False
    nxt = st["next"]
    assert nxt == {"kind": "stage", "stage": "idea", "name": "构思", "chapter": None, "chapter_title": None, "status": "pending", "action": "generate"}

    # 参数校验
    assert c.post(f"/api/projects/{pid}/auto/advance", json={"max_chapters": 0}).status_code == 422
    assert c.post(f"/api/projects/{pid}/auto/advance", json={"max_chapters": 21}).status_code == 422
    assert c.get("/api/projects/prj_ffffff/auto/next").status_code == 404
    assert c.post("/api/projects/prj_ffffff/auto/advance", json={}).status_code == 404

    # 单步推进（auto_confirm=false）：只生成构思，停在待确认
    events = _read_sse(c, f"/api/projects/{pid}/auto/advance", {"auto_confirm": False})
    names = [e for e, _ in events]
    assert names[0] == "meta" and names[-1] == "stop"
    assert "step_start" in names and "delta" in names and "step_done" in names and "confirmed" not in names
    sd = next(d for e, d in events if e == "step_start")
    assert sd == {"index": 1, "kind": "stage", "stage": "idea", "name": "构思", "chapter": None, "chapter_title": None}
    done = next(d for e, d in events if e == "step_done")
    assert done["status"] == "awaiting_confirm" and done["word_count"] > 0
    stop = events[-1][1]
    assert stop["reason"] == "awaiting_confirm" and stop["steps"] == 1 and stop["finalized_this_run"] == 0
    assert stop["next"]["stage"] == "idea" and stop["next"]["action"] == "await_confirm"
    assert stop["project"]["id"] == pid

    # 未确认再点：立即停在 awaiting_confirm，不调用模型
    calls_before = len(script["calls"])
    events = _read_sse(c, f"/api/projects/{pid}/auto/advance", {"auto_confirm": False})
    stop = events[-1][1]
    assert stop["reason"] == "awaiting_confirm" and stop["steps"] == 0
    assert len(script["calls"]) == calls_before

    # 并发保护：同一作品正在推进 → 409
    auto_svc._running.add(pid)
    r = c.post(f"/api/projects/{pid}/auto/advance", json={"auto_confirm": False})
    assert r.status_code == 409 and "正在一键推进" in r.json()["detail"]
    auto_svc._running.discard(pid)

    # 手动确认「构思」后，下一步是深化构思
    assert c.post(f"/api/projects/{pid}/stages/idea/confirm").status_code == 200
    nxt = c.get(f"/api/projects/{pid}/auto/next").json()["next"]
    assert nxt["stage"] == "concept" and nxt["action"] == "generate"

    # auto_confirm=true：从深化构思一路自动确认，写完并定稿第 1 章，达到上限后停
    events = _read_sse(c, f"/api/projects/{pid}/auto/advance", {"auto_confirm": True, "max_chapters": 1})
    confirms = [d for e, d in events if e == "confirmed"]
    assert [(x["stage"], x["chapter"]) for x in confirms] == [
        ("concept", None),
        ("character_seed", None),
        ("plan_volumes", None),
        ("plan_chapters", None),
        ("chapter_frame", 1),
        ("draft", 1),
        ("review", 1),
        ("finalize", 1),
    ]
    stop = events[-1][1]
    assert stop["reason"] == "chapters_done" and stop["steps"] == 8 and stop["finalized_this_run"] == 1
    assert stop["next"]["stage"] == "chapter_frame" and stop["next"]["chapter"] == 2


def test_m7_auto_confirm_full_chapters(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    pid = _new_book(c)
    book_dir = tmp_path / "data" / "novels" / pid
    from app.services import auto as auto_svc
    from app.services import chapters as ch_svc
    from app.services import llm

    script: dict = {"calls": []}
    monkeypatch.setattr(llm, "stream_chat", _auto_factory(script))

    # 自动确认 + 最多完成 1 章：从零一路写完并确认第 1 章，停在准备写第 2 章之前
    events = _read_sse(c, f"/api/projects/{pid}/auto/advance", {"auto_confirm": True, "max_chapters": 1})
    names = [e for e, _ in events]
    assert names[0] == "meta" and names[-1] == "stop"
    starts = [d for e, d in events if e == "step_start"]
    assert [(s["kind"], s["stage"], s["chapter"]) for s in starts] == [
        ("stage", "idea", None),
        ("stage", "concept", None),
        ("stage", "character_seed", None),
        ("stage", "plan_volumes", None),
        ("stage", "plan_chapters", None),
        ("chapter", "chapter_frame", 1),
        ("chapter", "draft", 1),
        ("chapter", "review", 1),
        ("chapter", "finalize", 1),
    ]
    confirms = [d for e, d in events if e == "confirmed"]
    assert len(confirms) == 9 and confirms[-1]["stage"] == "finalize" and confirms[-1]["chapter"] == 1
    cd = [d for e, d in events if e == "chapter_done"]
    assert len(cd) == 1 and cd[0]["no"] == 1 and cd[0]["finalized_this_run"] == 1 and cd[0]["finalized_total"] == 1 and cd[0]["word_count"] > 1800
    stop = events[-1][1]
    assert stop["reason"] == "chapters_done", stop
    assert stop["steps"] == 9 and stop["finalized_this_run"] == 1
    assert stop["next"] == {"kind": "chapter", "stage": "chapter_frame", "name": "章框架", "chapter": 2, "chapter_title": "水房旧纸", "status": "pending", "action": "generate"}
    assert stop["project"]["chapter_count"] == 1 and stop["project"]["word_count"] > 0 and stop["project"]["status"] == "writing"

    # 产物与状态落盘
    assert (book_dir / "anchors" / "style.md").is_file() and (book_dir / "anchors" / "characters.md").is_file()
    proj = c.get(f"/api/projects/{pid}").json()
    assert proj["chapter_count"] == 1 and proj["current_stage"] == "chapter_frame"
    ch1 = c.get(f"/api/projects/{pid}/chapters/1").json()
    assert ch1["current_stage"] == "done" and all(s["status"] == "confirmed" for s in ch1["stages"])
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["total"] == 19 and lst["finalized"] == 1
    usage = [json.loads(x) for x in (book_dir / ".mocore" / "usage.jsonl").read_text("utf-8").strip().splitlines()]
    assert len([u for u in usage if u.get("stage") == "draft"]) == 1
    assert (book_dir / "chapters" / "0001-碎玉牌" / "final.md").is_file()
    # 没有残留的 _running 锁
    assert pid not in auto_svc._running

    # 再来一次，最多完成 2 章：连续写完第 2、3 章
    events = _read_sse(c, f"/api/projects/{pid}/auto/advance", {"auto_confirm": True, "max_chapters": 2})
    starts = [d for e, d in events if e == "step_start"]
    assert [(s["stage"], s["chapter"]) for s in starts] == [
        ("chapter_frame", 2),
        ("draft", 2),
        ("review", 2),
        ("finalize", 2),
        ("chapter_frame", 3),
        ("draft", 3),
        ("review", 3),
        ("finalize", 3),
    ]
    cd = [d for e, d in events if e == "chapter_done"]
    assert [x["no"] for x in cd] == [2, 3] and cd[-1]["finalized_total"] == 3 and cd[-1]["finalized_this_run"] == 2
    stop = events[-1][1]
    assert stop["reason"] == "chapters_done" and stop["next"]["chapter"] == 4 and stop["next"]["stage"] == "chapter_frame"
    assert c.get(f"/api/projects/{pid}").json()["chapter_count"] == 3
    assert ch_svc.finalized_chapters(pid)[-1]["title"] == "小考作废"


def test_m7_auto_stops_on_blocked_gate(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    pid = _new_book(c)
    from app.services import llm

    script: dict = {"calls": []}
    monkeypatch.setattr(llm, "stream_chat", _auto_factory(script))
    # 深化构思返回缺项文本（G01 拦截）：构思自动确认通过，深化构思被拦截后停下
    script["override"] = {"concept": "# 深化构思：洗冤杂役\n\n## 一句话卖点\n只有一句话，缺所有必填小节。"}

    events = _read_sse(c, f"/api/projects/{pid}/auto/advance", {"auto_confirm": True, "max_chapters": 1})
    assert [d["stage"] for e, d in events if e == "confirmed"] == ["idea"]
    sds = [d for e, d in events if e == "step_done"]
    assert sds[0]["status"] == "awaiting_confirm" and sds[1]["status"] == "blocked" and sds[1]["gate"]["id"] == "G01"
    stop = events[-1][1]
    assert stop["reason"] == "blocked" and stop["steps"] == 2 and "必填小节" in stop["message"]
    assert stop["next"]["action"] == "blocked" and stop["next"]["stage"] == "concept"
    assert c.get(f"/api/projects/{pid}/stages/concept").json()["status"] == "blocked"

    # 下一处被拦截时：查询可见、推进被拒绝
    st = c.get(f"/api/projects/{pid}/auto/next").json()
    assert st["next"]["action"] == "blocked"
    r = c.post(f"/api/projects/{pid}/auto/advance", json={"auto_confirm": False})
    assert r.status_code == 409 and "未通过门控" in r.json()["detail"]

    # 手动编辑补齐并确认后，又能推进
    r = c.put(f"/api/projects/{pid}/stages/concept", json={"content": T2.CONCEPT_TEXT})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_confirm"
    assert c.post(f"/api/projects/{pid}/stages/concept/confirm").status_code == 200
    assert c.get(f"/api/projects/{pid}/auto/next").json()["next"]["stage"] == "character_seed"


TXT_BOOK = """书名：旧稿测试
作者：某人

第1章 初遇
雨下了一整夜，青石板的缝隙里积满了水。
顾川提着一盏旧灯，站在药铺门口等门开。

第二章：再遇
第二天清晨，药铺的门开了。
掌柜看了顾川一眼，把一包药材推到他面前。

第 3 章
顾川把药材收进袖子里，转身走进了雾里。
"""


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def test_m7_import_txt(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    from app.services import importer as imp_svc
    from app.services import llm

    raw = TXT_BOOK.encode("utf-8")

    # 预览：识别 3 章，开头书名作者信息忽略
    r = c.post("/api/projects/import-txt/preview", json={"filename": "旧稿测试.txt", "content_b64": _b64(raw)})
    assert r.status_code == 200, r.text
    pv = r.json()
    assert pv["suggest_name"] == "旧稿测试" and pv["encoding"] == "utf-8" and pv["chapter_count"] == 3
    assert [x["title"] for x in pv["chapters"]] == ["初遇", "再遇", "无题"]
    assert [x["no"] for x in pv["chapters"]] == [1, 2, 3]
    assert pv["word_count"] == sum(x["word_count"] for x in pv["chapters"]) and pv["more_chapters"] == 0
    assert all(x["word_count"] > 10 for x in pv["chapters"])
    assert any("忽略" in w for w in pv["warnings"])

    # 编码兼容：GB18030 / UTF-16
    r = c.post("/api/projects/import-txt/preview", json={"filename": "gbk.txt", "content_b64": _b64(TXT_BOOK.encode("gb18030"))})
    assert r.status_code == 200 and r.json()["encoding"] == "gb18030" and r.json()["chapter_count"] == 3
    r = c.post("/api/projects/import-txt/preview", json={"filename": "u16.txt", "content_b64": _b64(TXT_BOOK.encode("utf-16"))})
    assert r.status_code == 200 and r.json()["encoding"] == "utf-16" and r.json()["chapter_count"] == 3

    # 错误：空内容 / 非法 base64 / 没有章节标题 / 非法线路
    assert c.post("/api/projects/import-txt/preview", json={"filename": "x.txt", "content_b64": ""}).status_code == 422
    assert c.post("/api/projects/import-txt/preview", json={"filename": "x.txt", "content_b64": "@@not-base64@@"}).status_code == 422
    r = c.post("/api/projects/import-txt/preview", json={"filename": "x.txt", "content_b64": _b64("一段没有任何章节标题的文字。".encode("utf-8"))})
    assert r.status_code == 422 and "章节标题" in r.json()["detail"]
    r = c.post("/api/projects/import-txt", json={"filename": "旧稿.txt", "content_b64": _b64(raw), "name": "书", "genre_line": "bad-line"})
    assert r.status_code == 422

    # 切分细节（单元）：缺号重排、序章保留、只有标题的空章跳过、中文数字章
    parsed = imp_svc.split_chapters("开篇有五十个字以上的说明文字。\n" * 6 + "\n第一章 起\n正文一。\n\n第 5 章 空章\n\n第9章：收\n正文二。\n\n番外一 后来\n正文三。\n")
    titles = [x["title"] for x in parsed["chapters"]]
    assert titles == ["序章", "起", "收", "番外一 后来"]
    assert [x["no"] for x in parsed["chapters"]] == [1, 2, 3, 4]
    assert any("空章" in w for w in parsed["warnings"]) and any("序章" in w for w in parsed["warnings"])

    # 正式导入
    r = c.post("/api/projects/import-txt", json={"filename": "旧稿测试.txt", "content_b64": _b64(raw), "name": "导入之书", "genre_line": "zhi-gan", "idea": ""})
    assert r.status_code == 200, r.text
    res = r.json()
    pid = res["project"]["id"]
    assert res["project"]["name"] == "导入之书" and res["project"]["genre_line"] == "zhi-gan"
    assert res["project"]["status"] == "writing" and res["project"]["current_stage"] == "chapter_frame"
    assert res["project"]["chapter_count"] == 3 and res["project"]["word_count"] == pv["word_count"]
    assert res["project"]["imported_from"]["filename"] == "旧稿测试.txt" and res["project"]["imported_from"]["chapters"] == 3
    assert res["imported"]["chapters"] == 3 and len(res["imported"]["chapter_titles"]) == 3
    assert c.get(f"/api/projects/{pid}").json()["imported_from"]["chapters"] == 3

    # 章节列表：3 章全部定稿
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["ready"] is True and lst["plan_confirmed"] is True and lst["total"] == 3 and lst["finalized"] == 3
    assert [x["title"] for x in lst["items"]] == ["初遇", "再遇", "无题"]
    assert all(x["done"] and all(v == "confirmed" for v in x["statuses"].values()) for x in lst["items"])

    # 单章详情与正文
    d2 = c.get(f"/api/projects/{pid}/chapters/2").json()
    assert d2["chapter"]["title"] == "再遇" and d2["current_stage"] == "done"
    fin = next(s for s in d2["stages"] if s["stage"] == "finalize")
    assert fin["exists"] and fin["status"] == "confirmed" and fin["content"].startswith("# 第 2 章 再遇") and "掌柜看了顾川一眼" in fin["content"]
    assert d2["word_count"] == fin["word_count"] and fin["word_count"] > 10
    assert all(not s["exists"] and s["status"] == "confirmed" for s in d2["stages"] if s["stage"] != "finalize")

    # 流水线五环节均为已确认（导入跳过），章目录产物记录了导入的章节
    pipe = c.get(f"/api/projects/{pid}/pipeline").json()
    assert all(s["status"] == "confirmed" for s in pipe["stages"][:5])
    art = c.get(f"/api/projects/{pid}/stages/plan_chapters").json()
    assert art["exists"] and "导入自旧稿" in art["content"] and "第 3 章 无题" in art["content"]

    # 导出全书 TXT 可用
    r = c.get(f"/api/projects/{pid}/export/txt")
    assert r.status_code == 200 and "全书 3 章" in r.text and "第 2 章 再遇" in r.text and "顾川把药材收进袖子里" in r.text and "# 第" not in r.text

    # 全部已定稿 → 一键推进：没有可推进的步骤
    st = c.get(f"/api/projects/{pid}/auto/next").json()
    assert st["all_done"] is True and st["next"] is None
    r = c.post(f"/api/projects/{pid}/auto/advance", json={"auto_confirm": False})
    assert r.status_code == 409 and "都已定稿" in r.json()["detail"]

    # 新增章节 → 作为「下一章」继续写
    r = c.post(f"/api/projects/{pid}/chapters", json={"title": "第 4 章 续写｜新案", "point": "新案子送上门", "hook": "悬念"})
    assert r.status_code == 201, r.text
    added = r.json()
    assert added["item"]["no"] == 4 and "｜" not in added["item"]["title"] and added["item"]["point"] == "新案子送上门"
    assert added["chapters"]["total"] == 4 and added["chapters"]["finalized"] == 3
    art = c.get(f"/api/projects/{pid}/stages/plan_chapters").json()
    assert "第 4 章" in art["content"] and "新案子送上门" in art["content"] and art["status"] == "confirmed"
    st = c.get(f"/api/projects/{pid}/auto/next").json()
    assert st["next"] == {"kind": "chapter", "stage": "chapter_frame", "name": "章框架", "chapter": 4, "chapter_title": "第 4 章 续写 新案", "status": "pending", "action": "generate"}

    # 一键推进生成第 4 章章框架（单步）
    script: dict = {"calls": []}
    monkeypatch.setattr(llm, "stream_chat", _auto_factory(script))
    events = _read_sse(c, f"/api/projects/{pid}/auto/advance", {"auto_confirm": False})
    starts = [d for e, d in events if e == "step_start"]
    assert [(s["stage"], s["chapter"]) for s in starts] == [("chapter_frame", 4)]
    stop = events[-1][1]
    assert stop["reason"] == "awaiting_confirm" and stop["finalized_this_run"] == 0
    d4 = c.get(f"/api/projects/{pid}/chapters/4").json()
    frame = next(s for s in d4["stages"] if s["stage"] == "chapter_frame")
    assert frame["exists"] and frame["status"] == "awaiting_confirm" and "第 4 章" in frame["content"]

    # 新增章节校验：空标题 422、超长 422、章目录未确认 409
    assert c.post(f"/api/projects/{pid}/chapters", json={"title": "   "}).status_code == 422
    assert c.post(f"/api/projects/{pid}/chapters", json={"title": "长" * 61}).status_code == 422
    other = _new_book(c, "新书")
    r = c.post(f"/api/projects/{other}/chapters", json={"title": "第 1 章 开头"})
    assert r.status_code == 409 and "章目录" in r.json()["detail"]

    # 索引与章目录产物保持一致：重新同步索引仍为 4 章，导入章节的目录不被清掉
    from app.services import chapters as ch_svc

    synced = ch_svc.sync_index(pid)
    assert [x["no"] for x in synced] == [1, 2, 3, 4]
    assert synced[0]["dir"] == "0001-初遇" and (synced[3]["dir"] or "").startswith("0004-")
