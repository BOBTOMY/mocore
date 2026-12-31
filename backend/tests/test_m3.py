"""M3 冒烟测试：章节四环节（章框架 → 初稿 → 审查 → 定稿），G03–G06 / G09 / G11 门控与 G08 熔断。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_m2 as T2  # noqa: E402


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


def _read_sse(client: TestClient, url: str, payload: dict) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    with client.stream("POST", url, json=payload) as resp:
        assert resp.status_code == 200, resp.read().decode("utf-8", "replace")
        event = ""
        for line in resp.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                events.append((event, json.loads(line[5:].strip())))
    return events


def _fake_stream_factory(script: dict):
    async def fake_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        script["calls"].append({"provider": provider["id"], "model": model["id"], "messages": messages, "temperature": temperature})
        text = script["text"]
        for i in range(0, len(text), 64):
            yield {"type": "delta", "text": text[i : i + 64]}
        yield {"type": "done", "finish_reason": "stop", "usage": {"prompt_tokens": 400, "completion_tokens": 900}}

    return fake_stream


def _generate(c: TestClient, pid: str, stage: str, script: dict, text: str, action: str = "next", message: str = ""):
    script["text"] = text
    events = _read_sse(c, f"/api/projects/{pid}/stages/{stage}/generate", {"action": action, "message": message})
    assert events[-1][0] == "done", f"{stage} 未正常结束：{events[-1]}"
    return events


def _ch_generate(c: TestClient, pid: str, no: int, stage: str, script: dict, text: str, action: str = "next", message: str = ""):
    script["text"] = text
    events = _read_sse(c, f"/api/projects/{pid}/chapters/{no}/stages/{stage}/generate", {"action": action, "message": message})
    assert events[-1][0] == "done", f"第 {no} 章 {stage} 未正常结束：{events[-1]}"
    return events


def _long(text: str, n: int) -> str:
    out = text.strip()
    while len("".join(out.split())) < n:
        out += "\n\n" + text.strip()
    return out


FRAME_OK = """# 第 1 章 碎玉牌 · 章框架
本章对应规划：第 1 章《碎玉牌》

## 本章目标
灶房杂役沈昼被管事栽赃摔碎考核玉牌，他当众用条文逼执事重验考卷，拿到第一口反杀，并让林照记住他。

## 承接上章
开篇：沈昼被逐出师门第三十天，在灶房劈柴，管事带着两名外门弟子进门。

## 场景节拍
1. 灶房：管事踢翻柴堆，把碎成两半的考核玉牌踢到沈昼脚边，当众说他自己摔的，沈昼弯腰捡牌，指腹摸到断口旧痕。
2. 灶房门口：沈昼不辩驳，只问管事要今天的考核名册，被外门弟子围住哄笑。
3. 外门放榜处：沈昼当众念出宗门考核条文第七条，要求重验头名考卷，围观弟子越聚越多。
4. 放榜处：执事被迫重验，考卷编号对不上，头名被当场作废，管事脸色发白。

## 冲突与阻碍
沈昼想洗掉「损坏玉牌」的罪名并拿到重验机会；阻碍是管事与执事串通、他身为杂役没有说话资格；代价是用掉玉符一角，寿元被削。

## 转折与兑现
转折落在第 3 拍：沈昼用条文把「杂役无权翻卷」顶回去；兑现落在第 4 拍，当众验卷打脸管事，全场哗然。

## 章末钩子
执事低头认错时，林照在人群外合上名册转身离开，留一句「明天到执法堂来」。（钩子类型：悬念）

## 伏笔与回收
埋：玉符断口的旧痕（第三卷回收）；林照为什么记住沈昼（第二卷回收）。本章不回收伏笔。

## 出场人物
沈昼（主角，被栽赃后反杀）；管事（挡路的人，栽赃者）；执事（看戏的人，被条文逼退）；林照（递刀的人，旁观后出手）；外门弟子若干（看戏的人）。
"""

FRAME_WRONG_NO = FRAME_OK.replace("本章对应规划：第 1 章《碎玉牌》", "本章对应规划：第 2 章《碎玉牌》")
FRAME_THIN = """# 第 2 章 木牌 · 章框架
本章对应规划：第 2 章《木牌》

## 本章目标
混过去。
"""
FRAME_THIN_1 = """# 第 1 章 碎玉牌 · 章框架
本章对应规划：第 1 章《碎玉牌》

## 本章目标
混过去。
"""
FRAME_OK_2 = FRAME_OK.replace("第 1 章 碎玉牌", "第 2 章 木牌").replace("第 1 章《碎玉牌》", "第 2 章《木牌》")

DRAFT_PARA = "灶膛里的火塌了半截，炭灰浮起来，落在沈昼手背上。他没抖，只把碎成两半的玉牌捡起来，指腹先摸到断口上一道旧痕。管事把柴刀往灶台上一磕，说这块牌子是他自己摔的，今天不赔，晚饭也别吃了。沈昼抬眼看了看围在门口的两个外门弟子，把玉牌揣进怀里，问管事要今天外门考核的名册。管事愣了一下，随即笑出声来。"
DRAFT_OK = _long("# 第 1 章 碎玉牌\n\n" + DRAFT_PARA, 1950)
DRAFT_THIN = "# 第 2 章 木牌\n\n" + DRAFT_PARA

FINAL_PARA = "灶膛里的火塌了半截，炭灰浮起来，落在沈昼手背上。他没有抖，只把碎成两半的考核玉牌捡起来，指腹先摸到断口上那道旧痕——不是今天摔的。管事把柴刀往灶台上一磕，说牌子是他自己摔的，不赔，今晚也别吃饭了。沈昼抬起眼，把玉牌揣进怀里，问管事要今天的考核名册。"
FINAL_OK = _long("# 第 1 章 碎玉牌\n\n" + FINAL_PARA, 2150)
FINAL_SHORT = "# 第 1 章 碎玉牌\n\n" + FINAL_PARA

REVIEW_OK = """# 第 1 章 碎玉牌 · 审查报告

## 锚点核对
通过。叙述为冷静的第三人称限知，短句为主，动作先于心理；沈昼「不隔夜报仇、先立规矩再掀桌」的不变特征在放榜处念条文的段落里站住了；未泄露玉符来历。

## 框架兑现
通过。第 3 拍的转折与第 4 拍的当众验卷都已落地，章末停在林照那句「明天到执法堂来」，钩子成立。

## 节奏与看点
有风险。第 2 拍灶房门口的哄笑略长，压抑写够了，但第 4 拍重验之后旁观弟子的反应太少，打脸的痛快感被削弱。

## 连贯性
通过。开篇紧接着被逐出师门第三十天，管事与林照的出场顺序与人物种子一致。

## 文字问题
- 「管事脸色发白」→ 直接贴标签，改为动作：管事手里的茶碗磕在桌沿，洒了一半 → 更具体。
- 第 3 拍条文原文略拗口 → 精简为一句读者能秒懂的条文。

## 定稿建议
1. 第 4 拍补两段旁观弟子的哗然与管事破防的具体动作。
2. 把「脸色发白」改成动作细节。
3. 精简条文原文，保留关键信息。
"""


def _prepare_book_to_chapters(c: TestClient, pid: str, script: dict) -> None:
    """把书推到「章目录已确认」，返回时章节索引已生成。"""
    _generate(c, pid, "idea", script, T2.IDEA_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/idea/confirm").status_code == 200
    _generate(c, pid, "concept", script, T2.CONCEPT_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/concept/confirm").status_code == 200
    _generate(c, pid, "character_seed", script, T2.SEED_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/character_seed/confirm").status_code == 200
    _generate(c, pid, "plan_volumes", script, T2.VOLUMES_FULL)
    assert c.post(f"/api/projects/{pid}/stages/plan_volumes/confirm").status_code == 200
    _generate(c, pid, "plan_chapters", script, T2.CHAPTERS_FULL)
    assert c.post(f"/api/projects/{pid}/stages/plan_chapters/confirm").status_code == 200


def test_m3_chapter_pipeline(client, monkeypatch):
    c, tmp_path = client
    r = c.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"})
    assert r.status_code == 201
    assert c.patch("/api/models/providers/pv_deepseek", json={"api_key": "sk-test-1234567890abcd"}).status_code == 200
    r = c.post("/api/projects", json={"name": "洗冤杂役", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": "shuang-gan"})
    assert r.status_code == 201
    pid = r.json()["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import llm

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _fake_stream_factory(script))

    # 章目录确认之前，章节列表为空且不能写章框架
    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["ready"] is False and lst["items"] == []
    r = c.post(f"/api/projects/{pid}/chapters/1/stages/chapter_frame/generate", json={"action": "next"})
    assert r.status_code == 404

    _prepare_book_to_chapters(c, pid, script)

    # 确认第 1 批分章规划时解析出章节索引（滚动分章：第 1 批 = 第 1–30 章）
    index_file = book_dir / ".mocore" / "chapters.json"
    assert index_file.is_file()
    saved = json.loads(index_file.read_text("utf-8"))
    assert saved["version"] == 2
    index = saved["items"]
    assert len(index) == 30
    first = index[0]
    assert first["no"] == 1 and first["title"] == "碎玉牌" and first["volume"] == 1
    assert first["point"] == "管事摔碎考核玉牌却栽赃沈昼" and first["hook"] == "反转"
    assert first["batch_no"] == 1 and first["source"] == "batch"
    assert index[10]["no"] == 11 and index[10]["volume"] == 1
    assert index[-1]["no"] == 30

    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["ready"] is True and lst["total"] == 30 and lst["finalized"] == 0
    assert lst["mode"] == "rolling" and lst["active_batch"] is None and lst["next_range"]["start"] == 31 and lst["next_range"]["end"] == 60
    assert lst["items"][0]["stage"] == "chapter_frame" and lst["items"][0]["done"] is False

    detail = c.get(f"/api/projects/{pid}/chapters/1").json()
    assert detail["chapter"] == {"no": 1, "title": "碎玉牌", "volume": 1, "point": "管事摔碎考核玉牌却栽赃沈昼", "hook": "反转"}
    assert [s["id"] for s in detail["stages"]] == ["chapter_frame", "draft", "review", "finalize"]
    assert detail["current_stage"] == "chapter_frame" and detail["prev"] is None
    assert detail["next"] == {"no": 2, "title": "水房旧纸"}

    # 前置：没确认框架不能写初稿
    r = c.post(f"/api/projects/{pid}/chapters/1/stages/draft/generate", json={"action": "next"})
    assert r.status_code == 409 and "章框架" in r.json()["detail"]
    # 不在章目录里的章节 → 404
    r = c.get(f"/api/projects/{pid}/chapters/999")
    assert r.status_code == 404

    # 1) 章框架：G04 错章 → G05 空壳 → 修改意见重做通过
    events = _ch_generate(c, pid, 1, "chapter_frame", script, FRAME_WRONG_NO)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G04" and gate_ev["name"] == "框架错章" and gate_ev["ok"] is False
    assert events[-1][1]["artifact"]["status"] == "blocked"
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/chapter_frame/confirm").status_code == 409

    events = _ch_generate(c, pid, 1, "chapter_frame", script, FRAME_THIN_1, action="revise", message="按格式写全")
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G05" and gate_ev["ok"] is False
    missing = "、".join(gate_ev["missing"])
    assert "出场人物" in missing and "章末钩子" in missing and "内容过短（不足 300 字）" in missing
    assert events[-1][1]["artifact"]["status"] == "blocked"
    assert events[-1][1]["artifact"]["rev"] == 2

    events = _ch_generate(c, pid, 1, "chapter_frame", script, FRAME_OK, action="revise", message="重写")
    meta = events[0][1]
    assert meta["stage"] == "chapter_frame" and meta["no"] == 1 and meta["title"] == "章框架" and meta["rev"] == 3
    assert meta["rules"] == ["chapter_frame_common.md", "chapter_frame_shuang-gan.md"]
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "章节：第 1 章《碎玉牌》" in user_msg and "规划钩子：反转" in user_msg
    assert "## 文风锚定卡（不可违反）" in user_msg and "## 人物基准（不可违反）" in user_msg and "## 伏笔边界" in user_msg
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G05" and gate_ev["ok"] is True
    assert events[-1][1]["artifact"]["status"] == "awaiting_confirm"
    assert script["calls"][-1]["temperature"] == pytest.approx(0.7)

    r = c.post(f"/api/projects/{pid}/chapters/1/stages/chapter_frame/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["project"]["status"] == "writing"
    assert r.json()["chapter"]["current_stage"] == "draft"
    ch1_dir = book_dir / "chapters" / "0001-碎玉牌"
    assert (ch1_dir / "frame.md").is_file() and (ch1_dir / "meta.yaml").is_file()
    frame_md = (ch1_dir / "frame.md").read_text("utf-8")
    assert "stage: chapter_frame" in frame_md and "status: confirmed" in frame_md and "chapter_no: 1" in frame_md

    # 2) 初稿：G06 薄章拦截 → 手动编辑补齐？这里改用修改意见重做 → 通过
    events = _ch_generate(c, pid, 1, "draft", script, DRAFT_THIN)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G06" and gate_ev["name"] == "薄章" and gate_ev["ok"] is False
    assert "下限 1800 字" in gate_ev["message"]
    assert events[-1][1]["artifact"]["status"] == "blocked"
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/draft/confirm").status_code == 409

    events = _ch_generate(c, pid, 1, "draft", script, DRAFT_OK, action="revise", message="补足到两千字")
    meta = events[0][1]
    assert meta["rules"] == ["draft_common.md", "draft_shuang-gan.md"]
    assert script["calls"][-1]["temperature"] == pytest.approx(0.95)
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "## 已确认的本章框架（frame）" in user_msg and "## 本章初稿" not in user_msg
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G06" and gate_ev["ok"] is True
    draft_art = events[-1][1]["artifact"]
    assert draft_art["status"] == "awaiting_confirm" and draft_art["word_count"] >= 1800
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/draft/confirm").status_code == 200

    # 3) 审查
    events = _ch_generate(c, pid, 1, "review", script, REVIEW_OK)
    meta = events[0][1]
    assert meta["title"] == "审查" and meta["rules"] == ["review_common.md", "review_shuang-gan.md"]
    assert script["calls"][-1]["temperature"] == pytest.approx(0.3)
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "## 本章初稿（待审查）" in user_msg and "## 已确认的本章框架" in user_msg
    assert events[-1][1]["artifact"]["status"] == "awaiting_confirm" and events[-1][1]["artifact"]["gate"] is None
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/review/confirm").status_code == 200

    # 4) 定稿：G11 字数达标拦截 → 修改意见重做 → 通过 → 确认
    events = _ch_generate(c, pid, 1, "finalize", script, FINAL_SHORT)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G11" and gate_ev["name"] == "字数达标" and gate_ev["ok"] is False
    assert events[-1][1]["artifact"]["status"] == "blocked"
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/finalize/confirm").status_code == 409

    events = _ch_generate(c, pid, 1, "finalize", script, FINAL_OK, action="revise", message="按审查建议补写")
    meta = events[0][1]
    assert meta["rules"] == ["finalize_common.md"]  # 定稿只有通用规则
    assert script["calls"][-1]["temperature"] == pytest.approx(0.6)
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "## 审查报告（按定稿建议修订）" in user_msg and "定稿建议" in user_msg
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G11" and gate_ev["ok"] is True
    final_art = events[-1][1]["artifact"]
    assert final_art["status"] == "awaiting_confirm" and final_art["word_count"] >= draft_art["word_count"]

    r = c.post(f"/api/projects/{pid}/chapters/1/stages/finalize/confirm")
    assert r.status_code == 200, r.text
    detail = r.json()["chapter"]
    assert detail["current_stage"] == "done" and detail["word_count"] == final_art["word_count"]
    for name in ("frame.md", "draft.md", "review.md", "final.md", "meta.yaml"):
        assert (ch1_dir / name).is_file(), name
    final_md = (ch1_dir / "final.md").read_text("utf-8")
    assert "stage: finalize" in final_md and "status: confirmed" in final_md

    lst = c.get(f"/api/projects/{pid}/chapters").json()
    assert lst["finalized"] == 1
    item1 = next(x for x in lst["items"] if x["no"] == 1)
    assert item1["done"] is True and item1["stage"] == "done" and item1["final_word_count"] == final_art["word_count"]
    assert item1["statuses"] == {"chapter_frame": "confirmed", "draft": "confirmed", "review": "confirmed", "finalize": "confirmed"}

    # 4.1 已确认产物也允许直接改：保持 confirmed，门控只提示不回退；撤销再改回同样产生新 rev
    r = c.put(
        f"/api/projects/{pid}/chapters/1/stages/finalize",
        json={"content": "# 第 1 章 碎玉牌\n\n定稿改成一小段。", "rev": final_art["rev"]},
    )
    assert r.status_code == 200, r.text
    edited = r.json()
    assert edited["status"] == "confirmed" and edited["rev"] == final_art["rev"] + 1
    assert edited["gate"]["id"] == "G11" and edited["gate"]["ok"] is False
    r = c.put(
        f"/api/projects/{pid}/chapters/1/stages/finalize",
        json={"content": final_art["content"], "rev": edited["rev"]},
    )
    assert r.status_code == 200, r.text
    restored = r.json()
    assert restored["status"] == "confirmed" and restored["rev"] == edited["rev"] + 1
    assert restored["gate"]["ok"] is True

    # 5) 第 2 章：G08 熔断 —— 同章同闸连续 3 次失败 → needs_human，第 4 次直接 409
    for i in (1, 2, 3):
        events = _ch_generate(c, pid, 2, "chapter_frame", script, FRAME_THIN)
        gate_ev = [d for n, d in events if n == "gate"][-1]
        assert gate_ev["id"] == "G05" and gate_ev["fail_count"] == i
        status = events[-1][1]["artifact"]["status"]
        if i < 3:
            assert status == "blocked" and not gate_ev.get("fused")
        else:
            assert status == "needs_human" and gate_ev.get("fused") is True and "熔断" in gate_ev["message"]
    r = c.post(f"/api/projects/{pid}/chapters/2/stages/chapter_frame/generate", json={"action": "next"})
    assert r.status_code == 409 and "熔断" in r.json()["detail"]
    # 手动编辑补齐：解除熔断 → 待确认
    r = c.put(f"/api/projects/{pid}/chapters/2/stages/chapter_frame", json={"content": FRAME_OK_2, "rev": 3})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "awaiting_confirm" and r.json()["gate"]["ok"] is True and r.json()["rev"] == 4
    assert c.put(f"/api/projects/{pid}/chapters/2/stages/chapter_frame", json={"content": "x", "rev": 1}).status_code == 409
    assert c.post(f"/api/projects/{pid}/chapters/2/stages/chapter_frame/confirm").status_code == 200

    # 第 2 章初稿：薄章 → 手动编辑补齐 → 待确认
    events = _ch_generate(c, pid, 2, "draft", script, DRAFT_THIN)
    assert events[-1][1]["artifact"]["status"] == "blocked"
    r = c.put(f"/api/projects/{pid}/chapters/2/stages/draft", json={"content": _long(DRAFT_OK.replace("第 1 章 碎玉牌", "第 2 章 木牌"), 1900), "rev": 1})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_confirm" and r.json()["gate"]["ok"] is True

    # 6) G03 初稿前置硬门：即使状态被改成已确认，框架本身不合格也不能调用写作模型
    from app.services import chapters as ch_svc
    from app.services import pipeline as pipe_svc

    item3 = ch_svc._find_item(pid, 3)
    ch_svc._write_artifact(pid, item3, "chapter_frame", "# 第 3 章 小考作废 · 章框架\n本章对应规划：第 3 章《小考作废》\n\n## 本章目标\n只有目标。", {"status": "confirmed", "rev": 1})
    state = ch_svc._load_state(pid)
    cs3 = ch_svc._chapter_state(state, 3)
    cs3["chapter_frame"]["status"] = "confirmed"
    pipe_svc._save_state(pid, state)
    calls_before = len(script["calls"])
    r = c.post(f"/api/projects/{pid}/chapters/3/stages/draft/generate", json={"action": "next"})
    assert r.status_code == 409 and "G03 初稿前置硬门" in r.json()["detail"]
    assert len(script["calls"]) == calls_before  # 没有调用写作模型

    # 7) G09 钩子重复（软拦截）
    same = [{"no": 1, "hook": "反转"}, {"no": 2, "hook": "反转"}, {"no": 3, "hook": "反转"}]
    g = ch_svc._check_g09(same, 3)
    assert g and g["id"] == "G09" and g["soft"] is True and g["ok"] is False
    diff = [{"no": 1, "hook": "反转"}, {"no": 2, "hook": "悬念"}, {"no": 3, "hook": "反转"}]
    assert ch_svc._check_g09(diff, 3) is None
    assert ch_svc._check_g09(same, 1) is None

    # 8) 解析器：中文卷号、全角竖线、加粗标题
    parsed = ch_svc.parse_chapter_index("### 第二卷 执法堂下\n- 第 31 章 **执法堂当差**｜调入执法堂｜悬念\n第 32 章（无看点）\n")
    assert parsed[0]["no"] == 31 and parsed[0]["title"] == "执法堂当差" and parsed[0]["volume"] == 2 and parsed[0]["hook"] == "悬念"
    assert parsed[1]["no"] == 32 and parsed[1]["title"] == "（无看点）"

    # 用量记录带 chapter 字段
    usage = [json.loads(x) for x in (book_dir / ".mocore" / "usage.jsonl").read_text("utf-8").strip().splitlines()]
    ch_usage = [u for u in usage if u.get("chapter") == 1]
    assert [u["stage"] for u in ch_usage] == ["chapter_frame"] * 3 + ["draft"] * 2 + ["review"] + ["finalize"] * 2
