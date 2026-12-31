"""M2 冒烟测试：流水线后三环节（人物种子 → 分卷架构 → 章目录），G02 门控与锚点锁定。"""
from __future__ import annotations

import json
import sys

import pytest
from fastapi.testclient import TestClient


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


def _setup(client: TestClient) -> None:
    r = client.post("/api/auth/setup", json={"username": "admin", "password": "mocore-pass-123"})
    assert r.status_code == 201, r.text


def _set_key(client: TestClient, key: str = "sk-test-1234567890abcd") -> None:
    r = client.patch("/api/models/providers/pv_deepseek", json={"api_key": key})
    assert r.status_code == 200, r.text


def _create_project(client: TestClient, line: str = "shuang-gan") -> dict:
    r = client.post(
        "/api/projects",
        json={"name": "洗冤杂役", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": line},
    )
    assert r.status_code == 201, r.text
    return r.json()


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


IDEA_TEXT = """# 构思：洗冤杂役

## 题材判断
玄幻宗门 + 扮猪吃虎打脸，主战场在宗门内部等级压迫。

## 核心卖点
一个被逐出师门的杂役，靠替师兄翻案一路打回宗门大比。

## 目标读者
喜欢看逆袭打脸、节奏快的男频读者。

## 金手指方向
残缺的宗门考核玉符，能看出别人考核成绩里的破绽。

## 线路建议
与爽感线匹配。
"""

CONCEPT_TEXT = """# 深化构思：洗冤杂役

## 故事核四问
主角要拿到复考资格；师兄替他顶罪；执法堂长老挡路；做成则翻案重入门。

## 红海检测
同类退婚打脸很多，本书用考核玉符看破绽，靠规则反杀。

## 书名与简介
主推书名：洗冤杂役。一句话简介：杂役凭一纸考核卷打回宗门大比。

## 前三章方向
第 1 章当众验卷反杀；第 2 章水房旧卷宗；第 3 章小考作废长老亲信资格。

## 文风锚定卡
- **叙述声音**：冷静克制的第三人称限知。
- **人称与时态**：第三人称限知，过去时。
- **句长节奏**：短句为主，动作先于心理。
- **比喻配比**：每千字两到三个，取喻于灶房铁器。
- **示范样段**：灶膛里的火塌了一截，炭灰浮起来，落在沈昼手背上。他没抖。
"""

SEED_TEXT = """# 人物种子：洗冤杂役

## 主角卡
沈昼，十七岁，被逐出师门的灶房杂役，手里有一枚残缺的考核玉符。

**不变特征**
- 不隔夜报仇：当天受的气，当天就要找回场子。
- 先立规矩再掀桌：动手之前先把条文摆出来。
- 从不当众示弱：哪怕被打断骨头也要站直了说话。

**可变表现**
- 使用玉符的代价从耗寿元一步步加重，他出手会越来越克制。
- 从只护师兄一人，慢慢学会护住身边的人。

一句话辨识标签：灶房里的规矩人。

## 核心配角
林照，执法堂执事，表面公事公办，实则替长老善后。

**不变特征**：只认卷宗不认人。
**可变表现**：在沈昼当众拿出铁证后，开始暗中递刀。
与主角的关系张力：他既想秉公，又不敢得罪长老。

## 对手与压力
执法堂长老赵衡，靠名额生意把持宗门考核。他现在赢不了沈昼是因为大比条文压着他；沈昼暂时掀不翻他，是因为师兄还在思过崖。

## 人物关系张力
- 沈昼与赵衡：一个要翻案，一个要捂盖子。
- 沈昼与林照：互相利用又互相提防。
"""

VOLUMES_MISSING = """# 分卷架构：洗冤杂役

## 分卷总览
全书 3 卷，共 90 章。第一卷 引子：第 1–30 章，灶房翻身。第二卷 中盘：第 31–60 章，执法堂对质。第三卷 终局：第 61–90 章，宗门大比翻案。

## 每卷目标
第一卷：沈昼从杂役重新拿到外门资格。第二卷：扳倒赵衡的一半羽翼。第三卷：宗门大比当众翻案。每卷都要把对手抬高一级，让沈昼的玉符代价越来越重。每卷结尾主角都要拿到新的身份或者新的证据，同时失去一样东西，这样读者才会追着下一卷看。这一版的每卷目标写得比较长，但还没有写到高潮和主线。
"""

VOLUMES_FULL = """# 分卷架构：洗冤杂役

## 分卷总览
全书 3 卷，共 90 章，约 65 万字。

| 卷号 | 卷名 | 章节范围 | 预估字数 | 一句话定位 |
|---|---|---|---|---|
| 第一卷 | 灶火重燃 | 第 1–30 章 | 20 万字 | 杂役凭玉符重回外门 |
| 第二卷 | 执法堂下 | 第 31–60 章 | 22 万字 | 用宗门规矩拆长老的台 |
| 第三卷 | 大比翻案 | 第 61–90 章 | 23 万字 | 当众翻案，重入门墙 |

## 每卷目标
- 第一卷：沈昼在灶房被压，借玉符看破考核调包案，拿到外门资格；卷末失去玉符一角，代价加重。
- 第二卷：进入执法堂当差，查出卷宗编号被改，与林照从互相提防到暗中合作；卷末扳倒赵衡的左膀右臂。
- 第三卷：宗门大比当众翻案，师兄冤案昭雪，沈昼重入门墙；卷末面对更大的幕后黑手。

## 卷末高潮
- 第一卷末：外门考核放榜日，沈昼当众指出头名考卷被调包，执事被逼重验，全场哗然。
- 第二卷末：执法堂会审，沈昼甩出被改过的卷宗编号，林照倒戈作证，赵衡当场失态。
- 第三卷末：宗门大比终场，沈昼以杂役之身连过三关，当众翻案，师兄走出思过崖。

## 主线方向
一句话主线：被逐出师门的杂役凭一纸考核卷，用宗门自己的规矩打回宗门大比为师兄翻案。
阶段目标：
1. 第一卷：拿到外门资格，找到卷宗被改的第一条证据。
2. 第二卷：拆掉执法堂长老的一半羽翼，拿到师兄案原件。
3. 第三卷：宗门大比翻案，重入门墙。

## 伏笔边界
允许埋设的伏笔范围：
- 玉符断口上的旧痕（第三卷回收）。
- 林照袖中半张旧卷宗（第二卷回收）。
- 师兄当年认罪的真正原因（第三卷回收）。
禁止提前泄露的信息：
- 玉符真正的来历，第三卷之前不得点破。
- 赵衡背后还有谁，第二卷之前只能给暗示。

## 卷级期待清单
- 当众验卷反杀｜第 1 卷 第 9 章
- 林照倒戈作证｜第 2 卷 第 52 章
- 大比当众翻案｜第 3 卷 第 88 章
- 玉符来历揭晓｜第 3 卷 第 90 章
- 幕后黑手现身｜第 3 卷 第 90 章
"""

_HOOK_CYCLE = ("悬念", "反转", "期待", "危机", "悬置", "情绪")


def _batch1_text() -> str:
    """滚动分章第 1 批（第 1–30 章）合法夹具。"""
    named = {
        1: ("碎玉牌", "管事摔碎考核玉牌却栽赃沈昼", "反转"),
        2: ("水房旧纸", "沈昼在水房发现被改过编号的旧卷宗残页", "悬念"),
        3: ("小考作废", "当众用条文作废长老亲信的考核资格", "期待"),
        4: ("挑水三十担", "赵衡借以下犯上罚他，沈昼咬牙接下", "危机"),
        5: ("灶房夜话", "林照夜里递来半张旧卷宗", "悬置"),
        6: ("重验考卷", "沈昼当众要求重验头名考卷", "反转"),
        7: ("外门名额", "执事被迫补给他一个外门名额", "期待"),
        8: ("名册对不上", "外门名册上少了沈昼的名字", "危机"),
        9: ("当众验卷", "沈昼在放榜日掀出调包铁证", "反转"),
        10: ("外门第一课", "沈昼入外门，被师兄旧友认出", "悬念"),
    }
    lines = [
        "# 分章规划：第 1–30 章",
        "",
        "## 本批目标",
        "第一卷前三十章：沈昼从灶房杂役翻身进入外门，埋下考核调包案的第一条线索，第 30 章卷末小高潮当众打脸赵衡。",
        "",
        "## 分章规划",
        "### 第一卷 灶火重燃",
    ]
    for no in range(1, 31):
        if no in named:
            title, point, hook = named[no]
        else:
            title = f"灶房风波{no}"
            point = f"沈昼在第 {no} 章化解一次小压迫并留一条新线索"
            hook = _HOOK_CYCLE[(no + 1) % len(_HOOK_CYCLE)]
        lines.append(f"第 {no} 章 {title}｜{point}｜{hook}")
    lines += [
        "",
        "## 看点分布",
        "每 3 章一次小兑现，第 3、6、9、12、15、18、21、24、27、30 章为兑现点；第 30 章为卷末小高潮。",
        "",
        "## 批次交接",
        "下一批从第 31 章开始：沈昼已入外门并拿到半张旧卷宗，赵衡开始反击，林照态度松动。",
    ]
    return "\n".join(lines)


CHAPTERS_FULL = _batch1_text()

CHAPTERS_BAD = """# 分章规划：第 1–30 章

## 本批目标
只写了目标，分章规划缺了大量章节。

## 分章规划
第 1 章 碎玉牌｜管事摔碎考核玉牌却栽赃沈昼｜反转
第 2 章 水房旧纸｜沈昼在水房发现被改过编号的旧卷宗残页｜悬念
第 3 章 小考作废｜当众用条文作废长老亲信的考核资格｜期待

## 看点分布
第 3 章一次小兑现。

## 批次交接
下一批从第 31 章开始。
"""

# 旧版全书目录夹具（legacy）：仅用于验证旧门控与旧项目兼容
LEGACY_CHAPTERS = """# 章目录：洗冤杂役

## 章目录
第一卷（第 1–30 章）：
第 1 章 碎玉牌｜管事摔碎考核玉牌却栽赃沈昼｜反转
第 2 章 水房旧纸｜沈昼在水房发现被改过编号的旧卷宗残页｜悬念
第 3 章 小考作废｜当众用条文作废长老亲信的考核资格｜期待
第 10 章 外门第一课｜沈昼入外门，被师兄旧友认出｜悬念
第 31 章 执法堂当差｜沈昼调入执法堂｜悬念
第 90 章 玉符来历｜断口旧痕的来历揭晓｜悬置

## 看点分布
第一卷：每 3 章一次大兑现，落在第 3、6、9 章；其余各章安排小看点与线索铺垫，让读者每三章至少拿到一次明确兑现，同时把考核调包案的证据链一步一步铺开。
第二卷：第 38、45、52、60 章为高潮点，其中第 52 章为卷内最大反转，林照在会审现场倒戈作证，赵衡当场失态。
第三卷：第 75、88、90 章为高潮点，第 88 章为全书最大情绪兑现，沈昼以杂役之身当众翻案，师兄走出思过崖。

## 卷级期待清单
- 当众验卷反杀｜第 1 卷 第 9 章
- 林照倒戈作证｜第 2 卷 第 52 章
- 大比当众翻案｜第 3 卷 第 88 章
- 玉符来历揭晓｜第 3 卷 第 90 章
- 幕后黑手现身｜第 3 卷 第 90 章
"""


def _fake_stream_factory(script: dict):
    async def fake_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        script["calls"].append({"provider": provider["id"], "model": model["id"], "messages": messages, "temperature": temperature})
        text = script["text"]
        for i in range(0, len(text), 48):
            yield {"type": "delta", "text": text[i : i + 48]}
        yield {"type": "done", "finish_reason": "stop", "usage": {"prompt_tokens": 200, "completion_tokens": 500}}

    return fake_stream


def _generate(c: TestClient, pid: str, stage: str, script: dict, text: str, action: str = "next", message: str = ""):
    script["text"] = text
    events = _read_sse(c, f"/api/projects/{pid}/stages/{stage}/generate", {"action": action, "message": message})
    assert events[-1][0] == "done", f"{stage} 未正常结束：{events[-1]}"
    return events


def _by_id(pipe: dict) -> dict:
    return {s["id"]: s for s in pipe["stages"]}


def test_m2_pipeline_five_stages(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    _set_key(c)
    project = _create_project(c)
    pid = project["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import llm

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _fake_stream_factory(script))

    # —— 前置校验：构思 / 深化未确认前，人物种子不能开始
    r = c.post(f"/api/projects/{pid}/stages/character_seed/generate", json={"action": "next"})
    assert r.status_code == 409 and "深化构思" in r.json()["detail"]

    # 1) 构思 → 确认
    _generate(c, pid, "idea", script, IDEA_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/idea/confirm").status_code == 200

    # 2) 深化 → 确认（锁定文风锚定卡）
    _generate(c, pid, "concept", script, CONCEPT_TEXT)
    r = c.post(f"/api/projects/{pid}/stages/concept/confirm")
    assert r.status_code == 200, r.text
    pipe = r.json()["pipeline"]
    assert pipe["anchors"] == {"style": True, "characters": False, "mainline": False, "foreshadow": False}

    # 深化已确认、人物种子未确认时，分卷架构不能越过
    r = c.post(f"/api/projects/{pid}/stages/plan_volumes/generate", json={"action": "next"})
    assert r.status_code == 409 and "人物种子" in r.json()["detail"]

    # 3) 人物种子：规则包按 common → 线路加载，上下文带上已确认的深化稿
    events = _generate(c, pid, "character_seed", script, SEED_TEXT)
    meta = events[0][1]
    assert meta["stage"] == "character_seed" and meta["title"] == "人物种子" and meta["rev"] == 1
    assert meta["rules"] == ["character_seed_common.md", "character_seed_shuang-gan.md"]
    call = script["calls"][-1]
    user_msg = call["messages"][-1]["content"]
    assert "## 已确认的深化构思（02-concept）" in user_msg and "故事核四问" in user_msg
    assert call["temperature"] == pytest.approx(0.7)
    # 人物种子没有程序门控：直接待确认
    art = c.get(f"/api/projects/{pid}/stages/character_seed").json()
    assert art["exists"] and art["status"] == "awaiting_confirm" and art["gate"] is None
    assert art["word_count"] == len("".join(SEED_TEXT.split()))

    # 确认人物种子 → 锁定人物基准
    r = c.post(f"/api/projects/{pid}/stages/character_seed/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["pipeline"]["anchors"] == {"style": True, "characters": True, "mainline": False, "foreshadow": False}
    assert r.json()["project"]["current_stage"] == "plan_volumes"
    chars_md = (book_dir / "anchors" / "characters.md").read_text("utf-8")
    assert "kind: characters" in chars_md and "source: character_seed" in chars_md
    assert "## 主角卡" in chars_md and "## 核心配角" in chars_md and "不变特征" in chars_md
    assert "## 对手与压力" not in chars_md  # 锚点只收主角卡与核心配角

    # 4) 分卷架构：缺小节 → G02 拦截
    events = _generate(c, pid, "plan_volumes", script, VOLUMES_MISSING)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G02" and gate_ev["name"] == "规划缺项" and gate_ev["ok"] is False
    missing = "、".join(gate_ev["missing"])
    assert "卷末高潮" in missing and "主线方向" in missing and "伏笔边界" in missing and "卷级期待清单" in missing
    assert events[-1][1]["artifact"]["status"] == "blocked"
    # 被拦截不能确认
    assert c.post(f"/api/projects/{pid}/stages/plan_volumes/confirm").status_code == 409
    # 确认未通过前不能进入章目录
    r = c.post(f"/api/projects/{pid}/stages/plan_chapters/generate", json={"action": "next"})
    assert r.status_code == 409 and "分卷架构" in r.json()["detail"]

    # 提修改意见重做（带上上一版产物与意见）
    events = _generate(c, pid, "plan_volumes", script, VOLUMES_FULL, action="revise", message="补全卷末高潮、主线方向与伏笔边界")
    call = script["calls"][-1]
    user_msg = call["messages"][-1]["content"]
    assert "## 当前产物（上一版）" in user_msg and "## 作者修改意见" in user_msg and "补全卷末高潮" in user_msg
    assert "## 已确认的人物种子（03-seeds）" in user_msg
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["ok"] is True and events[-1][1]["artifact"]["status"] == "awaiting_confirm"
    assert events[-1][1]["artifact"]["rev"] == 2

    # 确认分卷架构 → 锁定主线方向与伏笔边界
    r = c.post(f"/api/projects/{pid}/stages/plan_volumes/confirm")
    assert r.status_code == 200, r.text
    assert r.json()["pipeline"]["anchors"] == {"style": True, "characters": True, "mainline": True, "foreshadow": True}
    mainline_md = (book_dir / "anchors" / "mainline.md").read_text("utf-8")
    foreshadow_md = (book_dir / "anchors" / "foreshadow.md").read_text("utf-8")
    assert "kind: mainline" in mainline_md and "source: plan_volumes" in mainline_md and "一句话主线" in mainline_md
    assert "kind: foreshadow" in foreshadow_md and "禁止提前泄露" in foreshadow_md
    assert "伏笔边界" not in mainline_md and "主线方向" not in foreshadow_md
    # 卷级期待清单在分卷架构确认时就写入（不再等到章目录）
    exp_md = (book_dir / "stages" / "06-plan-expectations.md").read_text("utf-8")
    assert "stage: plan_expectations" in exp_md and "source: plan_volumes" in exp_md and "当众验卷反杀" in exp_md
    assert "## 卷级期待清单" not in exp_md or "当众验卷反杀" in exp_md

    # 5) 分章规划（滚动分章）：第 1 批必须完整覆盖第 1–30 章 → 缺失章节被 G02 拦截
    events = _generate(c, pid, "plan_chapters", script, CHAPTERS_BAD)
    gate_ev = [d for n, d in events if n == "gate"][-1]
    assert gate_ev["id"] == "G02" and gate_ev["ok"] is False
    assert any("缺少" in m or "缺第" in m for m in gate_ev["missing"]), gate_ev
    assert events[-1][1]["artifact"]["status"] == "blocked"
    call = script["calls"][-1]
    assert "## 已确认的分卷架构（04-plan-volumes）" in call["messages"][-1]["content"]
    assert "第 1–30 章" in call["messages"][-1]["content"]
    assert call["temperature"] == pytest.approx(0.6)
    # 待确认/被拦截批次不进章节目录
    ch = c.get(f"/api/projects/{pid}/chapters").json()
    assert ch["mode"] == "rolling" and ch["total"] == 0 and ch["active_batch"]["start"] == 1

    # 手动编辑补齐：rev 乐观锁冲突 → 409；用正确 rev 保存 → 重新过门控转为待确认
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": CHAPTERS_FULL, "rev": 99})
    assert r.status_code == 409
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": CHAPTERS_FULL, "rev": 1})
    assert r.status_code == 200, r.text
    edited = r.json()
    assert edited["status"] == "awaiting_confirm" and edited["rev"] == 2
    assert edited["gate"]["id"] == "G02" and edited["gate"]["ok"] is True

    # 手动编辑把内容改坏 → 又被打回被拦截
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": "# 章目录：洗冤杂役\n\n## 章目录\n第 1 章 碎玉牌\n", "rev": 2})
    assert r.status_code == 200 and r.json()["status"] == "blocked"
    assert r.json()["gate"]["ok"] is False
    # 改回来再确认
    r = c.put(f"/api/projects/{pid}/stages/plan_chapters", json={"content": CHAPTERS_FULL, "rev": 3})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_confirm"

    r = c.post(f"/api/projects/{pid}/stages/plan_chapters/confirm")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["project"]["current_stage"] == "chapter_frame"
    assert body["batch"]["no"] == 1 and body["batch"]["start"] == 1 and body["batch"]["end"] == 30
    # 期待清单仍来自分卷架构，确认分章规划不会覆盖它
    exp_md = (book_dir / "stages" / "06-plan-expectations.md").read_text("utf-8")
    assert "stage: plan_expectations" in exp_md and "source: plan_volumes" in exp_md and "当众验卷反杀" in exp_md
    # 确认后批次进入章节目录
    ch = c.get(f"/api/projects/{pid}/chapters").json()
    assert ch["mode"] == "rolling" and ch["total"] == 30
    assert ch["items"][0]["no"] == 1 and ch["items"][-1]["no"] == 30

    # 6) 流水线快照：五环节已确认，下一环节章框架尚未开放
    pipe = c.get(f"/api/projects/{pid}/pipeline").json()
    by_id = _by_id(pipe)
    for sid in ("idea", "concept", "character_seed", "plan_volumes", "plan_chapters"):
        assert by_id[sid]["status"] == "confirmed" and by_id[sid]["implemented"] is True, sid
    assert by_id["chapter_frame"]["implemented"] is False and by_id["chapter_frame"]["is_current"] is True
    assert pipe["anchors"] == {"style": True, "characters": True, "mainline": True, "foreshadow": True}
    assert pipe["current_stage"] == "chapter_frame"
    # 未开放环节不可生成
    r = c.post(f"/api/projects/{pid}/stages/chapter_frame/generate", json={"action": "next"})
    assert r.status_code == 422

    # 产物文件与用量
    for name in ("01-idea.md", "02-concept.md", "03-seeds.md", "04-plan-volumes.md", "05-plan-chapters.md"):
        assert (book_dir / "stages" / name).is_file(), name
    usage_lines = (book_dir / ".mocore" / "usage.jsonl").read_text("utf-8").strip().splitlines()
    assert len(usage_lines) == 6  # idea + concept + seed + volumes ×2 + chapters
    stages_used = [json.loads(x)["stage"] for x in usage_lines]
    assert stages_used == ["idea", "concept", "character_seed", "plan_volumes", "plan_volumes", "plan_chapters"]


def test_m2_gate_dispatch_and_anchor_rules(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    _set_key(c)

    from app.services import pipeline as svc

    assert svc._check_gate("idea", "随意") is None
    assert svc._check_gate("character_seed", "随意") is None
    g = svc._check_gate("plan_volumes", "# 分卷架构\n\n## 分卷总览\n太短")
    assert g and g["id"] == "G02" and g["ok"] is False and "内容过短（不足 300 字）" in g["missing"]
    # 卷级期待清单：5 行刚好通过，6 行不通过；带有序列表前缀的行也能正确计数
    g = svc._check_gate("plan_volumes", VOLUMES_FULL)
    assert g and g["ok"] is True, g
    six = VOLUMES_FULL.replace("- 幕后黑手现身｜第 3 卷 第 90 章", "- 幕后黑手现身｜第 3 卷 第 90 章\n- 多出来的一条｜第 3 卷")
    g = svc._check_gate("plan_volumes", six)
    assert g and not g["ok"] and any("超过 5 行" in m for m in g["missing"])
    ordered = VOLUMES_FULL.replace("## 卷级期待清单\n- 当众验卷反杀｜第 1 卷 第 9 章", "## 卷级期待清单\n1. 当众验卷反杀｜第 1 卷 第 9 章")
    g = svc._check_gate("plan_volumes", ordered)
    assert g and g["ok"] is True, g
    # 旧版全书章目录门控仍可用（legacy 项目）
    g = svc._check_gate("plan_chapters", LEGACY_CHAPTERS)
    assert g and g["id"] == "G02" and g["ok"] is True, g
    # 滚动分章批次门控：四个小节 + 连续 1–30 章 + 合法钩子
    from app.services import chapter_plans

    g = chapter_plans.check_gate(CHAPTERS_FULL, 1, 30)
    assert g["ok"] is True, g
    g = chapter_plans.check_gate(CHAPTERS_FULL.replace("第 17 章 灶房风波17｜沈昼在第 17 章化解一次小压迫并留一条新线索｜悬念", "第 17 章 灶房风波17｜沈昼在第 17 章化解一次小压迫并留一条新线索｜乱写"), 1, 30)
    assert not g["ok"] and any("钩子类型不合法" in m for m in g["missing"]), g

    # 另一条线路：情感女频线按线路加载对应规则包
    project = _create_project(c, line="qing-gan")
    pid = project["id"]
    from app.services import llm

    script = {"text": "", "calls": []}
    monkeypatch.setattr(llm, "stream_chat", _fake_stream_factory(script))
    _generate(c, pid, "idea", script, IDEA_TEXT)
    assert c.post(f"/api/projects/{pid}/stages/idea/confirm").status_code == 200
    events = _generate(c, pid, "concept", script, CONCEPT_TEXT)
    names = events[0][1]["rules"]
    assert names == ["concept_common.md", "concept_qing-gan.md", "style_card.md"]
    assert (tmp_path / "data" / "novels" / pid / "anchors" / "style.md").is_file() is False
    r = c.post(f"/api/projects/{pid}/stages/concept/confirm")
    assert r.status_code == 200 and r.json()["pipeline"]["anchors"]["style"] is True
    # 新开一本未确认任何环节的书：锚点全部未锁定
    plain = _create_project(c, line="zhi-gan")
    pipe = c.get(f"/api/projects/{plain['id']}/pipeline").json()
    assert pipe["anchors"] == {"style": False, "characters": False, "mainline": False, "foreshadow": False}
    assert pipe["stages"][2]["implemented"] is True and pipe["stages"][5]["implemented"] is False
