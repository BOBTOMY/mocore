"""M4 冒烟测试：四本账（记忆库）—— 定稿后归纳 → 待确认 → 确认 / 驳回 / 编辑 / 手动新增 → 注入后续章节上下文。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml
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


DELTA_OK = """```json
{
  "summary": {
    "events": ["管事摔碎沈昼的考核玉牌并栽赃", "沈昼当众念出外门考核条文逼管事重验", "林照出面作证，管事被执事带走", "林照留话让沈昼明天到执法堂"],
    "character_changes": ["沈昼：从被栽赃的杂役变成敢当众立规矩的人", "管事：栽赃败露，被执法堂带走"],
    "mainline_progress": "沈昼拿到进入执法堂当差的机会，洗冤线启动",
    "foreshadow_handled": ["碎玉牌旧痕"],
    "hook": "林照那句「明天到执法堂来」——悬念"
  },
  "characters": [
    {"name": "沈昼", "aliases": ["沈杂役"], "role": "外门杂役", "faction": "外门", "immutable_traits": ["不隔夜报仇，先立规矩再掀桌"], "mutable_traits": ["敢当众念条文"], "current_state": "洗清栽赃，被林照点名明日到执法堂", "relations": [{"target": "林照", "relation": "递刀的人", "note": "第一次主动帮他"}], "first_chapter": 1, "last_seen_chapter": 1, "status": "active"},
    {"name": "林照", "aliases": [], "role": "执法堂当差", "faction": "执法堂", "immutable_traits": ["看戏不出手"], "mutable_traits": ["对沈昼起了兴趣"], "current_state": "约沈昼明日执法堂见", "relations": [], "first_chapter": 1, "last_seen_chapter": 1, "status": "active"}
  ],
  "facts": [
    {"subject": "沈昼", "predicate": "持有", "object": "碎成两半的考核玉牌", "chapter": 1, "status": "active", "tags": ["物品"], "note": "断口有旧痕"},
    {"subject": "管事", "predicate": "栽赃", "object": "沈昼摔碎考核玉牌", "chapter": 1, "status": "active", "tags": ["冲突"], "note": "被当众拆穿"},
    {"subject": "沈昼", "predicate": "背下", "object": "外门考核条文", "chapter": 1, "status": "active", "tags": ["规则"], "note": ""}
  ],
  "foreshadows": [
    {"name": "碎玉牌旧痕", "planted_chapter": 1, "status": "pending", "due_chapter": 20, "payoff_direction": "玉牌不是今天摔碎的，旧痕牵出当年冤案", "forbidden_reveal": "旧痕是谁造成的", "payoff_chapter": null},
    {"name": "林照的来意", "planted_chapter": 1, "status": "pending", "due_chapter": 5, "payoff_direction": "林照为何点名沈昼去执法堂", "forbidden_reveal": "林照背后的人", "payoff_chapter": null}
  ]
}
```"""


def test_m4_ledger(client, monkeypatch):
    c, tmp_path = client
    r = c.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"})
    assert r.status_code == 201
    assert c.patch("/api/models/providers/pv_deepseek", json={"api_key": "sk-test-1234567890abcd"}).status_code == 200
    r = c.post("/api/projects", json={"name": "洗冤杂役", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": "shuang-gan"})
    assert r.status_code == 201
    pid = r.json()["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import ledger as ledger_svc
    from app.services import llm

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", T3._fake_stream_factory(script))

    T3._prepare_book_to_chapters(c, pid, script)
    T3._ch_generate(c, pid, 1, "chapter_frame", script, T3.FRAME_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/chapter_frame/confirm").status_code == 200
    T3._ch_generate(c, pid, 1, "draft", script, T3.DRAFT_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/draft/confirm").status_code == 200
    T3._ch_generate(c, pid, 1, "review", script, T3.REVIEW_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/review/confirm").status_code == 200

    # 定稿还没确认 → 不能归纳；账本为空
    r = c.post(f"/api/projects/{pid}/chapters/1/ledger/extract")
    assert r.status_code == 409 and "定稿" in r.json()["detail"]
    led = c.get(f"/api/projects/{pid}/chapters/1/ledger").json()
    assert led["extracted"] is False and led["pending_total"] == 0
    assert led["entries"] == {"characters": [], "facts": [], "foreshadows": [], "summaries": []}
    assert not any((book_dir / "ledger").glob("*.jsonl"))

    T3._ch_generate(c, pid, 1, "finalize", script, T3.FINAL_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/finalize/confirm").status_code == 200

    # 1) 归纳：模型输出不是 JSON → 422，不落任何待确认条目
    script["text"] = "抱歉，我无法输出 JSON。"
    r = c.post(f"/api/projects/{pid}/chapters/1/ledger/extract")
    assert r.status_code == 422 and "JSON" in r.json()["detail"]
    assert c.get(f"/api/projects/{pid}/ledger").json()["pending_total"] == 0
    last = script["calls"][-1]
    assert "账本回写" in last["messages"][0]["content"]
    user_msg = last["messages"][1]["content"]
    assert "## 本章定稿正文" in user_msg and "灶膛里的火塌了半截" in user_msg
    assert "## 人物基准（人名以此为准）" in user_msg

    # 2) 正常归纳：2 人物 + 3 事实 + 2 伏笔 + 1 摘要 = 8 条待确认
    script["text"] = DELTA_OK
    r = c.post(f"/api/projects/{pid}/chapters/1/ledger/extract")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["created"] == {"characters": 2, "facts": 3, "foreshadows": 2, "summaries": 1}
    assert body["ledger"]["extracted"] is True
    assert body["summary"]["pending_total"] == 8 and body["ledger"]["pending_total"] == 8
    chars = body["ledger"]["entries"]["characters"]
    assert [x["name"] for x in chars] == ["沈昼", "林照"]
    assert all(x["confirm"] == "pending" for x in chars)
    assert chars[0]["immutable_traits"] == ["不隔夜报仇，先立规矩再掀桌"]
    assert chars[0]["relations"] == [{"target": "林照", "relation": "递刀的人", "note": "第一次主动帮他"}]
    sums = body["ledger"]["entries"]["summaries"]
    assert len(sums) == 1 and sums[0]["chapter"] == 1 and sums[0]["title"] == "碎玉牌"
    assert sums[0]["events"][0] == "管事摔碎沈昼的考核玉牌并栽赃"

    # 账本文件落盘（JSONL，每行一条，confirm=pending）+ usage 记录 stage=ledger
    assert (book_dir / "ledger" / "characters.jsonl").is_file()
    fact_lines = [json.loads(x) for x in (book_dir / "ledger" / "facts.jsonl").read_text("utf-8").splitlines() if x.strip()]
    assert len(fact_lines) == 3 and all(x["confirm"] == "pending" and x["source_chapter"] == 1 for x in fact_lines)
    usage = [json.loads(x) for x in (book_dir / ".mocore" / "usage.jsonl").read_text("utf-8").splitlines()]
    assert usage[-1]["stage"] == "ledger" and usage[-1]["chapter"] == 1 and usage[-1]["action"] == "extract"

    # 3) 待确认条目一律不注入第 2 章上下文
    T3._ch_generate(c, pid, 2, "chapter_frame", script, T3.FRAME_OK_2)
    prompt = script["calls"][-1]["messages"][1]["content"]
    assert "## 记忆库" not in prompt

    # 4) 确认 / 驳回
    pend = c.get(f"/api/projects/{pid}/ledger/characters?confirm=pending").json()
    assert pend["counts"] == {"total": 2, "pending": 2, "confirmed": 0, "rejected": 0}
    shen = next(x for x in pend["items"] if x["name"] == "沈昼")
    lin = next(x for x in pend["items"] if x["name"] == "林照")
    r = c.post(f"/api/projects/{pid}/ledger/characters/{shen['id']}/confirm")
    assert r.status_code == 200
    assert r.json()["item"]["confirm"] == "confirmed" and r.json()["item"]["effective"] is True
    assert r.json()["summary"]["pending_total"] == 7
    r = c.post(f"/api/projects/{pid}/ledger/characters/{lin['id']}/reject")
    assert r.status_code == 200 and r.json()["item"]["confirm"] == "rejected" and r.json()["item"]["effective"] is False
    # 已确认的重复确认是幂等的
    assert c.post(f"/api/projects/{pid}/ledger/characters/{shen['id']}/confirm").status_code == 200

    facts = c.get(f"/api/projects/{pid}/ledger/facts").json()["items"]
    jewel = next(x for x in facts if x["object"] == "碎成两半的考核玉牌")
    assert c.post(f"/api/projects/{pid}/ledger/facts/{jewel['id']}/confirm").status_code == 200
    for x in facts:
        if x["id"] != jewel["id"]:
            assert c.post(f"/api/projects/{pid}/ledger/facts/{x['id']}/reject").status_code == 200

    fores = c.get(f"/api/projects/{pid}/ledger/foreshadows").json()["items"]
    old_trace = next(x for x in fores if x["name"] == "碎玉牌旧痕")
    other_fore = next(x for x in fores if x["name"] != "碎玉牌旧痕")
    assert c.post(f"/api/projects/{pid}/ledger/foreshadows/{old_trace['id']}/confirm").status_code == 200
    assert c.post(f"/api/projects/{pid}/ledger/foreshadows/{other_fore['id']}/reject").status_code == 200

    pend_sums = c.get(f"/api/projects/{pid}/ledger/summaries?confirm=pending").json()["items"]
    assert len(pend_sums) == 1
    r = c.post(f"/api/projects/{pid}/ledger/summaries/{pend_sums[0]['id']}/confirm")
    assert r.status_code == 200
    summary_yaml = book_dir / "chapters" / "0001-碎玉牌" / "summary.yaml"
    assert summary_yaml.is_file()
    sy = yaml.safe_load(summary_yaml.read_text("utf-8"))
    assert sy["chapter"] == 1 and sy["source"] == "ledger"
    assert sy["events"][0] == "管事摔碎沈昼的考核玉牌并栽赃" and sy["hook"].startswith("林照那句")

    # 5) 已确认条目注入第 2 章上下文；驳回的不注入；meta 带 ledger 计数
    events = T3._ch_generate(c, pid, 2, "chapter_frame", script, T3.FRAME_OK_2)
    meta_ev = [d for n, d in events if n == "meta"][0]
    assert meta_ev["ledger"] == {"characters": 1, "facts": 1, "foreshadows": 1, "summaries": 1}
    prompt = script["calls"][-1]["messages"][1]["content"]
    assert "## 记忆库（已确认，仅含第 2 章之前已生效的条目）" in prompt
    block = prompt.split("## 记忆库")[1].split("## 上一章结尾")[0]
    assert "沈昼（外门杂役｜外门）" in block
    assert "当前状态：洗清栽赃，被林照点名明日到执法堂" in block
    assert "不变特征：不隔夜报仇，先立规矩再掀桌" in block
    assert "林照（执法堂当差｜执法堂）" not in block
    assert "- 沈昼｜持有｜碎成两半的考核玉牌（第 1 章）｜断口有旧痕" in block
    assert "- 管事｜栽赃｜沈昼摔碎考核玉牌" not in block and "- 沈昼｜背下｜外门考核条文" not in block
    assert "碎玉牌旧痕（第 1 章埋下｜待收｜预计第 20 章回收）：回收方向：玉牌不是今天摔碎的，旧痕牵出当年冤案；禁泄：旧痕是谁造成的" in block
    assert "林照的来意" not in block
    assert "第 1 章《碎玉牌》：事件：管事摔碎沈昼的考核玉牌并栽赃" in block and "章末钩子：林照那句" in block

    # 第 1 章自己的上下文里不应出现来自第 1 章的账本（只含之前章节）
    block1, counts1 = ledger_svc.context_block(pid, 1)
    assert block1 == "" and counts1 == {"characters": 0, "facts": 0, "foreshadows": 0, "summaries": 0}

    # 6) 手动新增同名人物 → 自动取代旧条目；上下文用新状态整体替换
    r = c.post(
        f"/api/projects/{pid}/ledger/characters",
        json={
            "name": "沈昼",
            "role": "执法堂当差",
            "current_state": "入职执法堂，开始查玉牌旧案",
            "immutable_traits": ["不隔夜报仇，先立规矩再掀桌"],
            "last_seen_chapter": 31,
        },
    )
    assert r.status_code == 200, r.text
    new_char = r.json()["item"]
    assert new_char["confirm"] == "confirmed" and new_char["origin"] == "manual"
    assert new_char["supersedes"] == shen["id"]
    confirmed_now = c.get(f"/api/projects/{pid}/ledger/characters?confirm=confirmed").json()["items"]
    old_after = next(x for x in confirmed_now if x["id"] == shen["id"])
    assert old_after["superseded_by"] == new_char["id"] and old_after["effective"] is False
    assert next(x for x in confirmed_now if x["id"] == new_char["id"])["effective"] is True

    T3._ch_generate(c, pid, 2, "chapter_frame", script, T3.FRAME_OK_2)
    prompt = script["calls"][-1]["messages"][1]["content"]
    block = prompt.split("## 记忆库")[1].split("## 上一章结尾")[0]
    assert "沈昼（执法堂当差）" in block and "入职执法堂，开始查玉牌旧案" in block
    assert "洗清栽赃" not in block

    # 7) 编辑条目 / 校验 / 未知类型 / 删除
    r = c.patch(f"/api/projects/{pid}/ledger/facts/{jewel['id']}", json={"note": "旧痕是第三卷的引子", "tags": ["物品", "核心"]})
    assert r.status_code == 200 and r.json()["item"]["note"] == "旧痕是第三卷的引子" and r.json()["item"]["tags"] == ["物品", "核心"]
    r = c.post(f"/api/projects/{pid}/ledger/facts", json={"subject": "沈昼", "predicate": "知道"})
    assert r.status_code == 422 and "主体" in r.json()["detail"]
    assert c.get(f"/api/projects/{pid}/ledger/unknown").status_code == 404
    r = c.post(f"/api/projects/{pid}/ledger/foreshadows", json={"name": "碎玉牌旧痕", "status": "paid", "payoff_chapter": 2, "planted_chapter": 1})
    assert r.status_code == 200
    fores_conf = c.get(f"/api/projects/{pid}/ledger/foreshadows?confirm=confirmed").json()["items"]
    paid = next(x for x in fores_conf if x["id"] == r.json()["item"]["id"])
    old_fore_after = next(x for x in fores_conf if x["id"] == old_trace["id"])
    assert paid["supersedes"] == old_trace["id"] and old_fore_after["superseded_by"] == paid["id"]
    # 删除取代别条的新条目 → 旧条目恢复生效
    assert c.delete(f"/api/projects/{pid}/ledger/foreshadows/{paid['id']}").status_code == 200
    restored = next(x for x in c.get(f"/api/projects/{pid}/ledger/foreshadows?confirm=confirmed").json()["items"] if x["id"] == old_trace["id"])
    assert restored["effective"] is True and "superseded_by" not in restored
    # 删除手动人物 → 旧人物恢复生效
    assert c.delete(f"/api/projects/{pid}/ledger/characters/{new_char['id']}").status_code == 200
    restored_char = next(x for x in c.get(f"/api/projects/{pid}/ledger/characters?confirm=confirmed").json()["items"] if x["id"] == shen["id"])
    assert restored_char["effective"] is True

    # 8) 重新归纳是幂等的：已确认 / 已驳回的都不会再被建议，已有摘要不覆盖
    script["text"] = DELTA_OK
    r = c.post(f"/api/projects/{pid}/chapters/1/ledger/extract")
    assert r.status_code == 200, r.text
    assert r.json()["created"] == {"characters": 0, "facts": 0, "foreshadows": 0, "summaries": 0}

    # 9) 检索 / 过滤 / 列表统计
    s = c.get(f"/api/projects/{pid}/ledger").json()
    assert set(s["counts"].keys()) == {"characters", "facts", "foreshadows", "summaries"}
    assert s["counts"]["summaries"] == {"total": 1, "pending": 0, "confirmed": 1, "rejected": 0}
    found = c.get(f"/api/projects/{pid}/ledger/characters?q=沈昼").json()["items"]
    assert found and all("沈昼" in json.dumps(x, ensure_ascii=False) for x in found)
    ch1_facts = c.get(f"/api/projects/{pid}/ledger/facts?chapter=1").json()["items"]
    assert len(ch1_facts) == 3
    assert c.get(f"/api/projects/{pid}/ledger/facts?chapter=2").json()["items"] == []
    led2 = c.get(f"/api/projects/{pid}/chapters/2/ledger").json()
    assert led2["extracted"] is False and led2["entries"]["characters"] == []
    led1 = c.get(f"/api/projects/{pid}/chapters/1/ledger").json()
    assert led1["extracted"] is True
    assert len(led1["entries"]["characters"]) == 2 and len(led1["entries"]["summaries"]) == 1

    # 10) 摘要被驳回后：重新归纳不会覆盖已确认摘要；拦截已确认摘要的重复确认路径（手动建同章摘要会取代旧摘要）
    man = c.post(
        f"/api/projects/{pid}/ledger/summaries",
        json={"chapter": 1, "title": "碎玉牌", "events": ["手动改写的摘要事件"], "hook": "悬念"},
    )
    assert man.status_code == 200
    new_sum = man.json()["item"]
    all_sums = c.get(f"/api/projects/{pid}/ledger/summaries").json()["items"]
    old_sum = next(x for x in all_sums if x["id"] == pend_sums[0]["id"])
    assert new_sum["supersedes"] == old_sum["id"] and old_sum["superseded_by"] == new_sum["id"]
    sy2 = yaml.safe_load(summary_yaml.read_text("utf-8"))
    assert sy2["events"] == ["手动改写的摘要事件"]
