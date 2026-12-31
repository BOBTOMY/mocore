"""M8 冒烟测试：局部打磨（选中片段讨论 / 局部改写 / 应用回写）与选区定位容错。"""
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
        script["calls"].append(
            {
                "provider": provider["id"],
                "model": model["id"],
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        text = script["text"]
        for i in range(0, len(text), 16):
            yield {"type": "delta", "text": text[i : i + 16]}
        yield {"type": "done", "finish_reason": "stop", "usage": {"prompt_tokens": 100, "completion_tokens": 60}}

    return fake_stream


def _boot(c: TestClient) -> str:
    assert c.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"}).status_code == 201
    assert c.patch("/api/models/providers/pv_deepseek", json={"api_key": "sk-test-1234567890abcd"}).status_code == 200
    r = c.post(
        "/api/projects",
        json={"name": "洗冤杂役", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": "shuang-gan"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_m8_locate_selection_tolerates_markdown():
    from app.services import polish

    raw = "# 标题\n\n他**笑了**一声，转身走了。\n\n- 第一条要点\n- 第二条要点\n\n| 人物 | 作用 |\n| --- | --- |\n| 沈昼 | 主角 |\n"

    # 渲染文本里选中加粗片段（不含 **）→ 只换字，保留两侧 **
    loc = polish.locate_selection(raw, "笑了")
    assert loc is not None
    s, e = loc
    assert raw[s:e] == "笑了"
    assert raw[:s] + "咧嘴笑了" + raw[e:] == "# 标题\n\n他**咧嘴笑了**一声，转身走了。\n\n- 第一条要点\n- 第二条要点\n\n| 人物 | 作用 |\n| --- | --- |\n| 沈昼 | 主角 |\n"

    # 选区跨过加粗标记 → 自动扩到整对 **，不留下半个标记
    loc = polish.locate_selection(raw, "他笑了")
    assert loc is not None
    s, e = polish._balance_markers(raw, *loc)
    assert raw[s:e] == "他**笑了**"

    # 列表项 / 标题（渲染文本不含 # 与 - ）
    assert polish.locate_selection(raw, "第一条要点") is not None
    assert polish.locate_selection(raw, "标题") is not None

    # 选区跨行 / 多空格：空白归一后匹配
    loc = polish.locate_selection(raw, "笑了 一声，转身")
    assert loc is not None
    assert polish.locate_selection(raw, "完全不存在的一句话") is None

    # 表格单元格里的文字（渲染后不含竖线）
    assert polish.locate_selection(raw, "沈昼 主角") is not None
    assert polish.locate_selection(raw, "主角") is not None


def test_m8_polish_stage_discuss_rewrite_apply(client, monkeypatch):
    c, tmp_path = client
    pid = _boot(c)
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import llm

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _fake_stream_factory(script))

    # 先用「构思」环节生成一份书级产物
    script["text"] = T2.IDEA_TEXT
    events = _read_sse(c, f"/api/projects/{pid}/stages/idea/generate", {"action": "next"})
    assert events[-1][0] == "done"
    idea = events[-1][1]["artifact"]
    assert idea["rev"] == 1

    # 选区太短 / 定位不到 / 没有提问 → 422
    r = c.post(f"/api/projects/{pid}/polish/rewrite", json={"target": "stage", "stage": "idea", "selected_text": "一", "instruction": "改"})
    assert r.status_code == 422
    r = c.post(f"/api/projects/{pid}/polish/rewrite", json={"target": "stage", "stage": "idea", "selected_text": "书里根本没有这句话", "instruction": "改"})
    assert r.status_code == 422
    r = c.post(f"/api/projects/{pid}/polish/discuss", json={"target": "stage", "stage": "idea", "selected_text": "一个被逐出师门的杂役", "messages": []})
    assert r.status_code == 422
    # 目标类型非法 / 章节缺章节号
    r = c.post(f"/api/projects/{pid}/polish/rewrite", json={"target": "xxx", "stage": "idea", "selected_text": "一个被逐出师门的杂役", "instruction": "改"})
    assert r.status_code == 422
    r = c.post(f"/api/projects/{pid}/polish/rewrite", json={"target": "chapter", "stage": "draft", "selected_text": "随便", "instruction": "改"})
    assert r.status_code == 422

    # 1) 局部改写（SSE）：只返回改写片段；代码围栏与「改写后：」前缀会被清掉
    script["text"] = "```text\n改写后：一个被赶出山门的杂役\n```"
    events = _read_sse(
        c,
        f"/api/projects/{pid}/polish/rewrite",
        {
            "target": "stage",
            "stage": "idea",
            "selected_text": "一个被逐出师门的杂役",
            "instruction": "更口语一点",
            "reference": "把「逐出」换成更日常的说法",
        },
    )
    names = [n for n, _ in events]
    assert names[0] == "meta" and names[-1] == "done" and "delta" in names
    meta = events[0][1]
    assert meta["model"] == "deepseek-flash" and meta["task"] == "finalize" and meta["target"] == "stage"
    done = events[-1][1]
    assert done["text"] == "一个被赶出山门的杂役"
    call = script["calls"][-1]
    assert call["provider"] == "pv_deepseek" and call["model"] == "deepseek-flash"
    assert call["temperature"] == pytest.approx(0.8) and call["max_tokens"] == 8192
    sys_msg, user_msg = call["messages"][0], call["messages"][1]
    assert sys_msg["role"] == "system" and "只输出改写后的片段正文本身" in sys_msg["content"]
    assert "【作者选中的片段】\n一个被逐出师门的杂役" in user_msg["content"]
    assert "开书环节「构思」" in user_msg["content"] and "【改写要求】\n更口语一点" in user_msg["content"]
    assert "把「逐出」换成更日常的说法" in user_msg["content"]
    # 只读：改写不落盘，产物还是第 1 版
    assert c.get(f"/api/projects/{pid}/stages/idea").json()["rev"] == 1

    # 2) 局部讨论（SSE，多轮）：带上下文 + 讨论历史；路由走「审查」线路
    script["text"] = "这句钩子偏软，建议把「翻案」落成具体动作，比如当众验卷。"
    events = _read_sse(
        c,
        f"/api/projects/{pid}/polish/discuss",
        {
            "target": "stage",
            "stage": "idea",
            "selected_text": "一个被逐出师门的杂役",
            "messages": [
                {"role": "assistant", "content": "（早期寒暄，应被忽略）"},
                {"role": "user", "content": "这句卖点够不够抓人？"},
            ],
        },
    )
    assert events[0][0] == "meta" and events[0][1]["task"] == "review"
    assert events[-1][0] == "done"
    assert events[-1][1]["text"].startswith("这句钩子偏软")
    dcall = script["calls"][-1]
    assert dcall["model"] == "deepseek-flash" and dcall["temperature"] == pytest.approx(0.7)
    msgs = dcall["messages"]
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert "【作者选中的片段】\n一个被逐出师门的杂役" in msgs[1]["content"]
    assert "【所在环节全文" in msgs[1]["content"] and T2.IDEA_TEXT[:20] in msgs[1]["content"]
    assert msgs[3]["content"] == "这句卖点够不够抓人？"

    # 3) 应用局部改写
    # rev 过期 → 409
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={
            "target": "stage",
            "stage": "idea",
            "selected_text": "一个被逐出师门的杂役",
            "revised_text": "一个被赶出山门的杂役",
            "base_rev": 99,
        },
    )
    assert r.status_code == 409
    # 定位不到 → 422
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={"target": "stage", "stage": "idea", "selected_text": "不存在的选区", "revised_text": "新文本", "base_rev": 1},
    )
    assert r.status_code == 422
    # 改写结果与原文一致 → 422
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={
            "target": "stage",
            "stage": "idea",
            "selected_text": "一个被逐出师门的杂役",
            "revised_text": "一个被逐出师门的杂役",
            "base_rev": 1,
        },
    )
    assert r.status_code == 422
    # 正常替换：只改那一句，版本号 +1，状态重新过门控
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={
            "target": "stage",
            "stage": "idea",
            "selected_text": "一个被逐出师门的杂役",
            "revised_text": "一个被赶出山门的杂役",
            "base_rev": 1,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    art = body["artifact"]
    assert body["applied"] == 1 and len(body["replaced"]) == 1
    assert body["replaced"][0]["old"] == "一个被逐出师门的杂役"
    assert body["replaced"][0]["new"] == "一个被赶出山门的杂役"
    assert art["rev"] == 2 and art["status"] in ("awaiting_confirm", "blocked")
    assert "一个被赶出山门的杂役" in art["content"] and "一个被逐出师门的杂役" not in art["content"]
    assert art["content"] == T2.IDEA_TEXT.replace("一个被逐出师门的杂役", "一个被赶出山门的杂役", 1).strip()
    assert art["word_count"] == len("".join(art["content"].split()))
    raw_md = (book_dir / "stages" / "01-idea.md").read_text("utf-8")
    assert "一个被赶出山门的杂役" in raw_md and "rev: 2" in raw_md and "edited: manual" in raw_md

    # 确认后再局部替换（已确认产物）：状态保持已确认，版本号继续 +1
    assert c.post(f"/api/projects/{pid}/stages/idea/confirm").status_code == 200
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={
            "target": "stage",
            "stage": "idea",
            "selected_text": "一路打回宗门大比",
            "revised_text": "一路杀回宗门大比",
            "base_rev": 2,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["artifact"]["status"] == "confirmed" and r.json()["artifact"]["rev"] == 3

    # 用量日志追加了 polish_discuss / polish_rewrite
    usage_lines = (book_dir / ".mocore" / "usage.jsonl").read_text("utf-8").strip().split("\n")
    actions = [json.loads(line)["action"] for line in usage_lines]
    assert "polish_discuss" in actions and "polish_rewrite" in actions


def test_m8_polish_chapter_artifact(client, monkeypatch):
    c, tmp_path = client
    pid = _boot(c)

    from app.services import llm

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _fake_stream_factory(script))

    # 推到第 1 章初稿待确认
    T3._prepare_book_to_chapters(c, pid, script)
    T3._ch_generate(c, pid, 1, "chapter_frame", script, T3.FRAME_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/chapter_frame/confirm").status_code == 200
    events = T3._ch_generate(c, pid, 1, "draft", script, T3.DRAFT_OK)
    draft = events[-1][1]["artifact"]
    assert draft["status"] == "awaiting_confirm" and draft["rev"] == 1

    # 改写 SSE：带章节位置信息
    script["text"] = "灶膛里的火塌下去半截"
    events = _read_sse(
        c,
        f"/api/projects/{pid}/polish/rewrite",
        {
            "target": "chapter",
            "chapter_no": 1,
            "stage": "draft",
            "selected_text": "灶膛里的火塌了半截",
            "instruction": "动作更具体",
        },
    )
    assert events[-1][0] == "done" and events[-1][1]["text"] == "灶膛里的火塌下去半截"
    user_msg = script["calls"][-1]["messages"][-1]["content"]
    assert "第 1 章《碎玉牌》 · 初稿" in user_msg and "【作者选中的片段】\n灶膛里的火塌了半截" in user_msg

    # 讨论 SSE（章节）
    script["text"] = "开头稍慢，可以把炭灰落在手背上的细节提前。"
    events = _read_sse(
        c,
        f"/api/projects/{pid}/polish/discuss",
        {
            "target": "chapter",
            "chapter_no": 1,
            "stage": "draft",
            "selected_text": "灶膛里的火塌了半截",
            "messages": [{"role": "user", "content": "开头节奏怎么样？"}],
        },
    )
    assert events[-1][0] == "done" and "开头稍慢" in events[-1][1]["text"]

    # 应用：只替换那一处，版本号 +1；初稿字数仍过 G06
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={
            "target": "chapter",
            "chapter_no": 1,
            "stage": "draft",
            "selected_text": "灶膛里的火塌了半截",
            "revised_text": "灶膛里的火塌下去半截",
            "base_rev": 1,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    art = body["artifact"]
    assert art["rev"] == 2 and art["status"] == "awaiting_confirm" and art["no"] == 1
    assert art["content"].count("灶膛里的火塌下去半截") == 1
    assert art["content"].count("灶膛里的火塌了半截") == T3.DRAFT_OK.count("灶膛里的火塌了半截") - 1
    assert art["content"] == T3.DRAFT_OK.replace("灶膛里的火塌了半截", "灶膛里的火塌下去半截", 1).strip()
    assert art["gate"] and art["gate"]["ok"] is True

    # 章节号不存在 → 404；rev 过期 → 409
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={"target": "chapter", "chapter_no": 99, "stage": "draft", "selected_text": "灶膛", "revised_text": "x", "base_rev": 2},
    )
    assert r.status_code == 404
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={
            "target": "chapter",
            "chapter_no": 1,
            "stage": "draft",
            "selected_text": "灶膛里的火塌下去半截",
            "revised_text": "灶膛里的火又塌下去半截",
            "base_rev": 1,
        },
    )
    assert r.status_code == 409

    # 批量：同一段文字在初稿里出现多次，两条相同选区依次落到两个不同位置；一次写盘 rev +1
    old_count = art["content"].count("灶膛里的火塌了半截")
    assert old_count >= 2
    r = c.post(
        f"/api/projects/{pid}/polish/apply",
        json={
            "target": "chapter",
            "chapter_no": 1,
            "stage": "draft",
            "base_rev": 2,
            "edits": [
                {"selected_text": "灶膛里的火塌了半截", "revised_text": "灶膛里的火塌下去半截"},
                {"selected_text": "灶膛里的火塌了半截", "revised_text": "灶膛里的火塌下去半截"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"] == 2 and body["artifact"]["rev"] == 3
    assert body["artifact"]["status"] == "awaiting_confirm" and body["artifact"]["gate"]["ok"] is True
    assert body["replaced"][0]["start"] < body["replaced"][1]["start"]
    assert body["artifact"]["content"].count("灶膛里的火塌了半截") == old_count - 2
    assert body["artifact"]["content"].count("灶膛里的火塌下去半截") == 3
    assert body["artifact"]["word_count"] == len("".join(body["artifact"]["content"].split()))


def test_m8_polish_batch_apply_stage_atomic(client, monkeypatch):
    """书级产物批量应用：两处一次写盘；任一条失败整批不落盘并指明第几条。"""
    c, tmp_path = client
    pid = _boot(c)

    from app.services import llm, polish

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _fake_stream_factory(script))
    script["text"] = T2.IDEA_TEXT
    assert _read_sse(c, f"/api/projects/{pid}/stages/idea/generate", {"action": "next"})[-1][0] == "done"
    url = f"/api/projects/{pid}/polish/apply"
    base = {"target": "stage", "stage": "idea"}

    # 空清单 / 什么字段都没给 → 422
    assert c.post(url, json={**base, "edits": [], "base_rev": 1}).status_code == 422
    assert c.post(url, json={**base, "base_rev": 1}).status_code == 422
    # 缺少改写结果 → 422 且指明第几条
    r = c.post(url, json={**base, "base_rev": 1, "edits": [{"selected_text": "一个被逐出师门的杂役", "revised_text": "  "}]})
    assert r.status_code == 422 and "第 1 条" in r.json()["detail"]
    # 改写结果与原文相同 → 422 且指明第几条
    r = c.post(
        url,
        json={**base, "base_rev": 1, "edits": [{"selected_text": "一个被逐出师门的杂役", "revised_text": "一个被逐出师门的杂役"}]},
    )
    assert r.status_code == 422 and "第 1 条" in r.json()["detail"]

    # 两处一起改 → 一次写盘：rev 只 +1
    r = c.post(
        url,
        json={
            **base,
            "base_rev": 1,
            "edits": [
                {"selected_text": "一个被逐出师门的杂役", "revised_text": "一个被赶出山门的杂役"},
                {"selected_text": "一路打回宗门大比", "revised_text": "一路杀回宗门大比"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"] == 2 and len(body["replaced"]) == 2
    art = body["artifact"]
    assert art["rev"] == 2 and art["status"] in ("awaiting_confirm", "blocked")
    expected = T2.IDEA_TEXT.replace("一个被逐出师门的杂役", "一个被赶出山门的杂役", 1).replace("一路打回宗门大比", "一路杀回宗门大比", 1).strip()
    assert art["content"] == expected
    assert body["replaced"][0]["start"] < body["replaced"][1]["start"]
    assert body["replaced"][0]["old"] == "一个被逐出师门的杂役" and body["replaced"][0]["new"] == "一个被赶出山门的杂役"
    assert art["word_count"] == len("".join(art["content"].split()))

    # 任一条定位失败 → 整批不落盘，指明第 2 条
    r = c.post(
        url,
        json={
            **base,
            "base_rev": 2,
            "edits": [
                {"selected_text": "残缺的宗门考核玉符", "revised_text": "残缺的宗门考校玉符"},
                {"selected_text": "正文里根本没有这句话", "revised_text": "随便改改"},
            ],
        },
    )
    assert r.status_code == 422 and "第 2 条" in r.json()["detail"]
    after = c.get(f"/api/projects/{pid}/stages/idea").json()
    assert after["rev"] == 2 and after["content"] == expected
    assert "残缺的宗门考校玉符" not in after["content"]

    # 两条选区重叠（同一处文字只出现一次却提交了两条）→ 422 指出第 2 条
    r = c.post(
        url,
        json={
            **base,
            "base_rev": 2,
            "edits": [
                {"selected_text": "残缺的宗门考核玉符", "revised_text": "残缺的宗门考校玉符"},
                {"selected_text": "残缺的宗门考核玉符", "revised_text": "残缺的宗门考校玉牌"},
            ],
        },
    )
    assert r.status_code == 422 and "第 2 条" in r.json()["detail"]
    assert c.get(f"/api/projects/{pid}/stages/idea").json()["rev"] == 2

    # base_rev 过期 → 409
    r = c.post(
        url,
        json={**base, "base_rev": 1, "edits": [{"selected_text": "残缺的宗门考核玉符", "revised_text": "残缺的宗门考校玉符"}]},
    )
    assert r.status_code == 409
    assert c.get(f"/api/projects/{pid}/stages/idea").json()["rev"] == 2

    # 同一关键词出现多次：两条相同选区依次落到前面的两个不同位置
    assert T2.IDEA_TEXT.count("宗门") == 4
    r = c.post(
        url,
        json={
            **base,
            "base_rev": 2,
            "edits": [
                {"selected_text": "宗门", "revised_text": "山门"},
                {"selected_text": "宗门", "revised_text": "门派"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"] == 2 and body["artifact"]["rev"] == 3
    assert body["replaced"][0]["start"] < body["replaced"][1]["start"]
    assert body["replaced"][0]["new"] == "山门" and body["replaced"][1]["new"] == "门派"
    assert body["artifact"]["content"].count("宗门") == 2
    assert body["artifact"]["content"].count("山门") == 2  # 先前替换出的「山门」+ 这次新增的一处

    # 已确认产物上批量应用：确认状态保持，版本号 +1
    assert c.post(f"/api/projects/{pid}/stages/idea/confirm").status_code == 200
    r = c.post(
        url,
        json={
            **base,
            "base_rev": 3,
            "edits": [
                {"selected_text": "残缺的宗门考核玉符", "revised_text": "残缺的宗门考校玉符"},
                {"selected_text": "与爽感线匹配", "revised_text": "与爽感线完全匹配"},
            ],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["artifact"]["status"] == "confirmed" and r.json()["artifact"]["rev"] == 4

    # locate_selection 的 start_at 参数与 _locate_free 行为
    raw_text = "# 标题\n\n雨落下来，他站着没动。雨落下来，他还是没动。\n"
    assert polish.locate_selection(raw_text, "雨落下来") == (6, 10)
    assert polish.locate_selection(raw_text, "雨落下来", 10) == (17, 21)
    assert polish._locate_free(raw_text, "雨落下来", [(6, 10)]) == (17, 21)
    assert polish._locate_free(raw_text, "雨落下来", [(6, 10), (17, 21)]) is None
