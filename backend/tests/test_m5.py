"""M5 冒烟测试：G07 结构废片（程序规则 + 轻量模型判定）、G10 人名一致软提示、TXT / Markdown 导出。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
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


def _judge_aware_factory(script: dict):
    """结构废片判定（系统提示含「结构废片判定」）返回 script["judge"]，其余环节返回 script["text"]。"""

    async def fake_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        system = messages[0]["content"] if messages else ""
        judge = "结构废片判定" in system
        script["calls"].append({"provider": provider["id"], "model": model["id"], "system": system, "temperature": temperature, "judge": judge})
        text = script.get("judge", "") if judge else script["text"]
        for i in range(0, len(text), 64):
            yield {"type": "delta", "text": text[i : i + 64]}
        yield {"type": "done", "finish_reason": "stop", "usage": {"prompt_tokens": 200, "completion_tokens": 300}}

    return fake_stream


OUTLINE_DRAFT = """# 第 1 章 碎玉牌

## 场景一
- 沈昼被管事栽赃
- 管事摔碎考核玉牌
- 沈昼捡起玉牌

## 场景二
- 沈昼去外门放榜处
- 沈昼当众念条文
- 执事被迫重验
- 管事脸色发白
"""

TALK_DRAFT = "以下是本章正文：\n\n" + T3.DRAFT_OK


def _para(n: int) -> str:
    base = "灶膛里的火塌了半截炭灰浮起来落在沈昼手背管事在门口冷眼看着"
    return (base * 20)[: n - 1] + "。"


SUSPECT_DRAFT = "# 第 1 章 碎玉牌\n\n" + "\n\n".join([_para(88) for _ in range(21)])

FINAL_WITH_LIN = T3.FINAL_OK.replace("灶膛里的火塌了半截", "灶膛里的火塌了半截，林照在门边合上名册", 1)


def test_m5_gates_and_export(client, monkeypatch):
    c, tmp_path = client
    r = c.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"})
    assert r.status_code == 201
    assert c.patch("/api/models/providers/pv_deepseek", json={"api_key": "sk-test-1234567890abcd"}).status_code == 200
    r = c.post("/api/projects", json={"name": "洗冤杂役", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": "shuang-gan"})
    assert r.status_code == 201
    pid = r.json()["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import chapters as ch_svc
    from app.services import ledger as ledger_svc
    from app.services import llm

    script = {"text": "", "judge": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _judge_aware_factory(script))
    T3._prepare_book_to_chapters(c, pid, script)

    # ---------- G07 程序规则（单元） ----------
    assert ch_svc._check_g07(T3.DRAFT_OK) is None and ch_svc._check_g07(T3.FINAL_OK) is None
    g = ch_svc._check_g07(OUTLINE_DRAFT)
    assert g and g["id"] == "G07" and g["ok"] is False and any("提纲" in m for m in g["missing"])
    g = ch_svc._check_g07(TALK_DRAFT)
    assert g and any("流程话术" in m for m in g["missing"])
    frag = "# 第 1 章 碎玉牌\n\n灶膛里的火塌了半截炭灰浮起来落在沈昼手背上他把碎成两半的考核玉牌捡起来指腹摸到断口旧痕\n\n管事把柴刀往灶台上一磕震得灰尘直落\n\n沈昼抬起眼看向门口围着的外门弟子\n\n外门弟子哄笑起来声音越来越大\n\n管事脸色发白发青一句话也说不出\n\n执事低下头假装在翻手里的名册\n\n林照合上名册转身离开放榜处"
    g = ch_svc._check_g07(frag)
    assert g and any("残句" in m for m in g["missing"])
    assert ch_svc._check_g10(pid, 1, T3.DRAFT_OK) is None  # 正常初稿：沈昼已在人物基准里，不误报

    # 第 1 章章框架
    T3._ch_generate(c, pid, 1, "chapter_frame", script, T3.FRAME_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/chapter_frame/confirm").status_code == 200

    # ---------- 导出前置：没有定稿不能导出 ----------
    r = c.get(f"/api/projects/{pid}/export/txt")
    assert r.status_code == 409 and "定稿" in r.json()["detail"]
    r = c.get(f"/api/projects/{pid}/export/chapters/1")
    assert r.status_code == 409 and "定稿" in r.json()["detail"]

    # ---------- G07 提纲式：硬拦截（G08 第 1 次） ----------
    events = T3._ch_generate(c, pid, 1, "draft", script, OUTLINE_DRAFT)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G07" and gate_ev["name"] == "结构废片" and gate_ev["ok"] is False
    assert gate_ev["fail_count"] == 1 and "提纲" in gate_ev["message"]
    assert events[-1][1]["artifact"]["status"] == "blocked"
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/draft/confirm").status_code == 409
    assert not any(x["judge"] for x in script["calls"])  # 程序规则已判废，不调判定模型

    # ---------- G07 流程话术：硬拦截 ----------
    events = T3._ch_generate(c, pid, 1, "draft", script, TALK_DRAFT)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G07" and gate_ev["fail_count"] == 2 and any("流程话术" in m for m in gate_ev["missing"])

    # ---------- G07 轻量模型判定：疑似但程序规则未命中 → 调「审查」路由模型 ----------
    assert ch_svc._check_g07(SUSPECT_DRAFT) is None
    assert ch_svc._g07_suspicion(SUSPECT_DRAFT)  # 有疑似信号
    assert ch_svc._g07_suspicion(T3.DRAFT_OK) == []  # 正常初稿不触发判定
    script["judge"] = '```json\n{"pass": true, "reasons": []}\n```'
    events = T3._ch_generate(c, pid, 1, "draft", script, SUSPECT_DRAFT)
    judge_calls = [x for x in script["calls"] if x["judge"]]
    assert len(judge_calls) == 1 and judge_calls[0]["temperature"] == 0.0
    assert any("结构废片判定" in x["system"] for x in judge_calls)
    done = events[-1][1]
    assert done["artifact"]["status"] == "awaiting_confirm" and done["artifact"]["gate"]["ok"] is True
    usage = [json.loads(x) for x in (book_dir / ".mocore" / "usage.jsonl").read_text("utf-8").strip().splitlines()]
    assert any(u["stage"] == "g07_judge" and u["chapter"] == 1 for u in usage)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/draft/confirm").status_code == 200

    # ---------- G10 软提示（draft）：未登记人名，不拦确认 ----------
    # 重做初稿：先用正常初稿（章节已确认不能再生成）——改在第二章验证 G10（见下）；这里先走完第 1 章
    T3._ch_generate(c, pid, 1, "review", script, T3.REVIEW_OK)
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/review/confirm").status_code == 200
    T3._ch_generate(c, pid, 1, "finalize", script, T3.FINAL_OK)
    events = T3._ch_generate(c, pid, 1, "finalize", script, T3.FINAL_OK, action="revise", message="微调结尾")
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G11" and gate_ev["ok"] is True and "notices" not in gate_ev
    assert c.post(f"/api/projects/{pid}/chapters/1/stages/finalize/confirm").status_code == 200
    assert c.get(f"/api/projects/{pid}").json()["chapter_count"] == 1

    # ---------- 导出：全书 TXT ----------
    r = c.get(f"/api/projects/{pid}/export/txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    cd = r.headers["content-disposition"]
    assert "attachment" in cd and "filename*=UTF-8''" in cd and "%E6%B4%97%E5%86%A4%E6%9D%82%E5%BD%B9" in cd
    text = r.text
    assert text.startswith("《洗冤杂役》\n全书 1 章") and "第 1 章 碎玉牌\n\n灶膛里的火塌了半截" in text
    assert "# 第 1 章" not in text and text.endswith("\n")
    saved = book_dir / "exports" / "洗冤杂役-全书.txt"
    assert saved.is_file() and saved.read_text("utf-8") == text

    # 单章 TXT / Markdown / 错误分支
    r = c.get(f"/api/projects/{pid}/export/chapters/1")
    assert r.status_code == 200 and r.text.startswith("第 1 章 碎玉牌\n\n灶膛里的火塌了半截")
    assert "# 第 1 章" not in r.text and "filename*=UTF-8''" in r.headers["content-disposition"]
    assert (book_dir / "exports" / "第0001章-碎玉牌.txt").is_file()
    r = c.get(f"/api/projects/{pid}/export/chapters/1", params={"format": "md"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/markdown") and r.text.startswith("# 第 1 章 碎玉牌")
    assert (book_dir / "exports" / "第0001章-碎玉牌.md").is_file()
    assert c.get(f"/api/projects/{pid}/export/chapters/1", params={"format": "pdf"}).status_code == 422
    assert c.get(f"/api/projects/{pid}/export/chapters/999").status_code == 404
    # 第 2 章未定稿 → 不能导出
    r = c.get(f"/api/projects/{pid}/export/chapters/2")
    assert r.status_code == 409 and "第 2 章" in r.json()["detail"]

    # ---------- 第 2 章：G10 软提示 ----------
    frame2 = T3.FRAME_OK.replace("第 1 章 碎玉牌", "第 2 章 水房旧纸").replace("第 1 章《碎玉牌》", "第 2 章《水房旧纸》")
    T3._ch_generate(c, pid, 2, "chapter_frame", script, frame2)
    assert c.post(f"/api/projects/{pid}/chapters/2/stages/chapter_frame/confirm").status_code == 200
    draft2 = T3.DRAFT_OK.replace("# 第 1 章 碎玉牌", "# 第 2 章 水房旧纸") + "\n\n林昭冷笑一声，把名册合上。\n\n林昭低头看着名册。"
    events = T3._ch_generate(c, pid, 2, "draft", script, draft2)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G10" and gate_ev["name"] == "人名一致" and gate_ev["soft"] is True and gate_ev["ok"] is False
    assert any("林昭" in m and "2 次" in m for m in gate_ev["missing"])
    assert [n["id"] for n in gate_ev["notices"]] == ["G10"]
    assert events[-1][1]["artifact"]["status"] == "awaiting_confirm"  # 软提示不拦确认
    assert c.post(f"/api/projects/{pid}/chapters/2/stages/draft/confirm").status_code == 200

    # 死亡人物再出场（单元，直接读账本）：第 1 章登记身亡，第 2 章仍出现 → 提示
    items = ledger_svc._load(pid, "characters")
    items.append(
        {
            "id": "ch_dead01",
            "name": "赵衡",
            "aliases": [],
            "role": "执法堂长老",
            "faction": "执法堂",
            "immutable_traits": [],
            "mutable_traits": [],
            "current_state": "坠崖身亡",
            "relations": [],
            "first_chapter": 1,
            "last_seen_chapter": 1,
            "status": "dead",
            "confirm": "confirmed",
            "origin": "extract",
            "source_chapter": 1,
            "created_at": ledger_svc._now(),
            "updated_at": ledger_svc._now(),
            "confirmed_at": ledger_svc._now(),
            "supersedes": None,
            "superseded_by": None,
        }
    )
    ledger_svc._save(pid, "characters", items)
    g10 = ch_svc._check_g10(pid, 2, "赵衡抬头看向远处，什么也没说。")
    assert g10 and g10["id"] == "G10" and g10["soft"] is True and any("已身亡" in m and "赵衡" in m for m in g10["missing"])
    assert ch_svc._check_g10(pid, 1, "赵衡抬头看向远处，什么也没说。") is None  # 同一章内不报

    # 定稿也带 G10 软提示（正文里再出现未登记人名）
    T3._ch_generate(c, pid, 2, "review", script, T3.REVIEW_OK.replace("第 1 章", "第 2 章"))
    assert c.post(f"/api/projects/{pid}/chapters/2/stages/review/confirm").status_code == 200
    final2 = (T3.FINAL_OK.replace("# 第 1 章 碎玉牌", "# 第 2 章 水房旧纸") + "\n\n林昭冷笑一声，把名册合上。\n\n林昭低头看着名册。")
    events = T3._ch_generate(c, pid, 2, "finalize", script, final2)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G10" and gate_ev["soft"] is True and gate_ev["notices"][0]["id"] == "G10"
    assert events[-1][1]["artifact"]["status"] == "awaiting_confirm"
    assert c.post(f"/api/projects/{pid}/chapters/2/stages/finalize/confirm").status_code == 200
    r = c.get(f"/api/projects/{pid}/export/txt")
    assert r.status_code == 200 and "全书 2 章" in r.text and "第 2 章 水房旧纸" in r.text

    # ---------- 第 3 章：G07 连续 3 次 → G08 熔断；手动编辑通过门控后解除 ----------
    frame3 = T3.FRAME_OK.replace("第 1 章 碎玉牌", "第 3 章 小考作废").replace("第 1 章《碎玉牌》", "第 3 章《小考作废》")
    T3._ch_generate(c, pid, 3, "chapter_frame", script, frame3)
    assert c.post(f"/api/projects/{pid}/chapters/3/stages/chapter_frame/confirm").status_code == 200
    for i in (1, 2, 3):
        events = T3._ch_generate(c, pid, 3, "draft", script, OUTLINE_DRAFT)
        gate_ev = [d for n, d in events if n == "gate"][-1]
        assert gate_ev["id"] == "G07" and gate_ev["fail_count"] == i
        if i < 3:
            assert events[-1][1]["artifact"]["status"] == "blocked" and not gate_ev.get("fused")
        else:
            assert events[-1][1]["artifact"]["status"] == "needs_human" and gate_ev.get("fused") is True and "熔断" in gate_ev["message"]
    r = c.post(f"/api/projects/{pid}/chapters/3/stages/draft/generate", json={"action": "next"})
    assert r.status_code == 409 and "熔断" in r.json()["detail"]
    cur = c.get(f"/api/projects/{pid}/chapters/3/stages/draft").json()
    r = c.put(f"/api/projects/{pid}/chapters/3/stages/draft", json={"content": T3.DRAFT_OK, "rev": cur["rev"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "awaiting_confirm" and r.json()["gate"]["ok"] is True
    assert c.post(f"/api/projects/{pid}/chapters/3/stages/draft/confirm").status_code == 200
