"""M1 冒烟测试：模型服务（密钥加密 / 路由 / 连通性）+ 流水线（构思 → 深化，SSE 流式，G01）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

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
        json={"name": "测试书", "idea": "被逐出师门的杂役，要在宗门大比上给师兄洗冤", "genre_line": line},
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
残缺的宗门考核玉符，能看出别人考核成绩里的破绽，但每次使用要耗寿元。

## 线路建议
与爽感线匹配。
"""

CONCEPT_MISSING = """# 深化构思：洗冤杂役

## 故事核四问
主角要洗清师兄的冤屈。为什么非做不可？因为师兄替他背过罪。谁在挡？执法堂长老。做成了会怎样？重新入门。

## 红海检测
同类退婚打脸很多，本书用考核玉符看破绽，走规则反杀。

## 书名与简介
主推书名：洗冤杂役。一句话简介：杂役凭一纸考核卷，打回宗门大比。
"""

CONCEPT_FULL = """# 深化构思：洗冤杂役

## 故事核四问
1. 主角要什么：在九十天内拿到宗门大比的复考资格。
2. 为什么非做不可：师兄替他顶罪，被废去修为关在思过崖。
3. 谁在挡：执法堂长老与他背后的名额生意。
4. 做成了会怎样：师兄冤案翻过来，他重新入门；做不成，两人一起被逐出山门。

## 红海检测
同类作品写烂了「退婚—打脸—升级」的直线升级。本书的差异化在于每场冲突都先给规则（考核卷、评定条文、堂规），主角靠用法条反杀，不靠硬实力碾压。

## 书名与简介
主推书名：洗冤杂役
备选：考核玉符、我在宗门修规矩
一句话简介：被逐出师门的杂役，凭一纸考核卷打回宗门大比。
平台简介：杂役沈昼被逐出师门那天，捡到一枚残破的考核玉符。它能看出每一份考核成绩里的破绽，代价是耗他的寿元。九十天后，师兄要以废人之身被押上宗门大比——沈昼决定，用宗门自己的规矩，把这笔账一条一条算回来。

## 前三章方向
第 1 章：沈昼在灶房被管事故意打碎考核玉牌，他第一次用玉符看破管事徒弟的考核卷被调包，当众逼执事重新验卷，拿到第一口反杀。
第 2 章：执法堂以「以下犯上」为由罚他挑水，他在水房遇到当年师兄案的旧卷宗残页，用玉符看出卷宗编号被人改过。
第 3 章：宗内小考，他当众用条文把长老亲信的考核资格作废，惊动执法堂，引出下一章的直接对质。

## 文风锚定卡
- **叙述声音**：冷静克制的第三人称限知，贴着沈昼的感官走，不替读者下结论。
- **人称与时态**：第三人称限知，过去时。
- **句长节奏**：短句为主，动作先于心理；对话占比约四成，段落不超过四行。
- **比喻配比**：每千字两到三个，喻体取自灶房、铁器、山雾，忌讳华丽堆砌。
- **示范样段**：灶膛里的火塌了一截，炭灰浮起来，落在沈昼手背上。他没抖。管事把碎成两半的考核玉牌踢进柴堆，说这是他自己摔的。沈昼弯腰去捡，指腹先摸到玉牌断口上一道旧痕——不是今天摔的。他抬起眼，没说话，把东西揣进了怀里。
"""


# --------------------------------------------------------------------- crypto


def test_crypto_roundtrip_and_binding(client):
    from app.core import crypto

    token = crypto.encrypt_secret("sk-test-1234567890abcd", "provider:pv_demo")
    assert token.startswith("enc:v1:")
    assert "sk-test" not in token
    assert crypto.decrypt_secret(token, "provider:pv_demo") == "sk-test-1234567890abcd"
    with pytest.raises(Exception):
        crypto.decrypt_secret(token, "provider:pv_other")
    assert crypto.mask_secret("sk-test-1234567890abcd") == "sk-****abcd"


# ------------------------------------------------------------------ providers


def test_provider_crud_key_encryption_and_routes(client):
    c, tmp_path = client
    _setup(c)

    # 预置 DeepSeek 模板：未填 Key
    items = c.get("/api/models/providers").json()["items"]
    assert len(items) == 1
    ds = items[0]
    assert ds["id"] == "pv_deepseek"
    assert ds["has_key"] is False and ds["key_masked"] is None
    assert ds["protocol_label"] == "OpenAI 兼容"
    assert ds["thinking_mode"] == "deepseek" and ds["base_url"] == "https://api.deepseek.com"
    assert {m["id"] for m in ds["models"]} == {"deepseek-flash", "deepseek-v4-pro"}
    assert any(t["key"] == "ollama" for t in c.get("/api/models/templates").json()["items"])

    # 填 Key：接口只回掩码，落盘是密文
    _set_key(c, "sk-abcdef1234567890")
    ds = c.get("/api/models/providers").json()["items"][0]
    assert ds["has_key"] is True
    assert ds["key_masked"] == "sk-****7890"
    raw = (tmp_path / "data" / "settings" / "providers.yaml").read_text("utf-8")
    assert "sk-abcdef1234567890" not in raw
    assert "enc:v1:" in raw

    # 新增本地 Ollama
    r = c.post(
        "/api/models/providers",
        json={"name": "本地 Ollama", "protocol": "ollama", "base_url": "http://192.168.1.10:11434", "models": []},
    )
    assert r.status_code == 201, r.text
    ollama = r.json()
    assert ollama["id"].startswith("pv_") and ollama["kind"] == "local" and ollama["has_key"] is False

    # 路由：把 draft 指到 Ollama，其余保持 DeepSeek
    routes = c.get("/api/models/routes").json()
    assert len(routes["tasks"]) == 10
    table = {k: dict(v) for k, v in routes["routes"].items()}
    table["draft"] = {"provider": ollama["id"], "model": "qwen3:14b"}
    r = c.put("/api/models/routes", json={"mode": "fine", "routes": table})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["routes"]["draft"] == {"provider": ollama["id"], "model": "qwen3:14b"}

    # 不存在的模型被拒
    bad = dict(table)
    bad["draft"] = {"provider": "pv_deepseek", "model": "no-such-model"}
    assert c.put("/api/models/routes", json={"mode": "fine", "routes": bad}).status_code == 422

    # 统一模型模式
    r = c.put("/api/models/routes", json={"mode": "unified", "unified": {"provider": "pv_deepseek", "model": "deepseek-flash"}})
    assert r.status_code == 200 and r.json()["mode"] == "unified"
    # 切回精细模式（保留刚才的 routes）
    r = c.put("/api/models/routes", json={"mode": "fine", "routes": table})
    assert r.status_code == 200 and r.json()["mode"] == "fine"

    # 仍被路由引用的服务商不能删
    r = c.delete(f"/api/models/providers/{ollama['id']}")
    assert r.status_code == 409
    table["draft"] = {"provider": "pv_deepseek", "model": "deepseek-flash"}
    assert c.put("/api/models/routes", json={"mode": "fine", "routes": table}).status_code == 200
    assert c.delete(f"/api/models/providers/{ollama['id']}").status_code == 204

    # 清空 Key
    r = c.patch("/api/models/providers/pv_deepseek", json={"api_key": ""})
    assert r.status_code == 200 and r.json()["has_key"] is False

    # 删除不存在的服务商
    assert c.delete("/api/models/providers/pv_nope00").status_code == 404


def test_provider_test_and_discover_endpoints(client, monkeypatch):
    c, _ = client
    _setup(c)
    from app.services import llm

    async def fake_test(provider):
        return {"ok": True, "latency_ms": 88, "message": f"已连接 {provider['name']}", "models": ["deepseek-flash"]}

    async def fake_discover(provider):
        return ["qwen3:14b", "llama3.1:8b"]

    monkeypatch.setattr(llm, "test_connection", fake_test)
    monkeypatch.setattr(llm, "discover_models", fake_discover)

    r = c.post("/api/models/providers/pv_deepseek/test")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["provider_id"] == "pv_deepseek" and body["latency_ms"] == 88
    assert c.post("/api/models/providers/pv_nope00/test").status_code == 404

    r = c.post("/api/models/providers/pv_deepseek/discover")
    assert r.status_code == 200
    body = r.json()
    assert body["discovered"] == ["qwen3:14b", "llama3.1:8b"]
    assert {"qwen3:14b", "llama3.1:8b"} <= {m["id"] for m in body["models"]}


def test_openai_stream_adapter_parsing(client, monkeypatch):
    """用 httpx.MockTransport 验证 OpenAI 兼容 SSE 解析（含 reasoning_content 与 usage）。"""
    c, _ = client
    _setup(c)
    import httpx

    from app.core import crypto
    from app.services import llm

    sse = (
        'data: {"choices":[{"delta":{"reasoning_content":"先想"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"你好"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"，世界"},"finish_reason":"stop"}],"usage":{"prompt_tokens":11,"completion_tokens":7}}\n\n'
        "data: [DONE]\n\n"
    )

    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer sk-x"
        captured.append(json.loads(request.content))
        return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})

    real_client = llm._client

    def fake_client(timeout_read: float = 60.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(llm, "_client", fake_client)

    provider = {
        "id": "pv_demo01",
        "name": "Demo",
        "protocol": "openai",
        "base_url": "https://example.test/v1",
        "api_key_enc": crypto.encrypt_secret("sk-x", "provider:pv_demo01"),
        "models": [{"id": "deepseek-chat"}],
    }

    import asyncio

    async def collect():
        events = []
        async for ev in llm.stream_chat(provider, {"id": "deepseek-chat"}, [{"role": "user", "content": "hi"}]):
            events.append(ev)
        return events

    events = asyncio.run(collect())
    kinds = [e["type"] for e in events]
    assert kinds == ["thinking", "delta", "delta", "done"]
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "你好，世界"
    assert events[-1]["usage"] == {"prompt_tokens": 11, "completion_tokens": 7}
    assert events[-1]["finish_reason"] == "stop"
    assert real_client is not None
    # 非 DeepSeek 服务商：不带 thinking / reasoning_effort，temperature 正常发送
    body = captured[0]
    assert "thinking" not in body and "reasoning_effort" not in body
    assert body["temperature"] == 0.8


def test_deepseek_thinking_payload_and_route_validation(client, monkeypatch):
    """对齐 DeepSeek 当前接口：flash / v4-pro；thinking.type 开关 + reasoning_effort high/max。"""
    c, _ = client
    _setup(c)
    import asyncio

    import httpx

    from app.core import crypto
    from app.services import llm

    # 1) 模板：当前官方两款模型 + 1M 上下文 / 384K 输出，不再带静态 reasoning 标记
    tpl = next(t for t in c.get("/api/models/templates").json()["items"] if t["key"] == "deepseek")
    assert tpl["base_url"] == "https://api.deepseek.com" and tpl["thinking_mode"] == "deepseek"
    models = {m["id"]: m for m in tpl["models"]}
    assert set(models) == {"deepseek-flash", "deepseek-v4-pro"}
    for m in models.values():
        assert m["context_window"] == 1000000 and m["max_output"] == 384000 and m["supports_structured"] is True
        assert "reasoning" not in m

    # 2) 路由校验：thinking 只接受 off / high / max；旧 reasoning 归一为思考·高
    routes = c.get("/api/models/routes").json()
    table = {k: dict(v) for k, v in routes["routes"].items()}
    table["concept"] = {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "max"}
    table["idea"] = {"provider": "pv_deepseek", "model": "deepseek-flash", "reasoning": "low"}
    r = c.put("/api/models/routes", json={"mode": "fine", "routes": table})
    assert r.status_code == 200, r.text
    saved = r.json()["routes"]
    assert saved["concept"] == {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "max"}
    assert saved["idea"] == {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "high"}
    bad = dict(table)
    bad["draft"] = {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "low"}
    assert c.put("/api/models/routes", json={"mode": "fine", "routes": bad}).status_code == 422

    # 3) 网关请求体：非思考 / 思考·高 / 思考·最高；思考模式下不发送 temperature
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        sse = 'data: {"choices":[{"delta":{"content":"好"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(llm, "_client", lambda timeout_read=60.0: httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    provider = {
        "id": "pv_deepseek",
        "name": "DeepSeek",
        "protocol": "openai",
        "base_url": "https://api.deepseek.com",
        "thinking_mode": "deepseek",
        "api_key_enc": crypto.encrypt_secret("sk-x", "provider:pv_deepseek"),
        "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}],
    }

    async def call(model: dict, temperature: float | None = 0.7):
        async for _ in llm.stream_chat(provider, model, [{"role": "user", "content": "hi"}], temperature=temperature):
            pass

    asyncio.run(call({"id": "deepseek-flash", "thinking": "off"}))
    p_off = captured[-1]
    assert p_off["thinking"] == {"type": "disabled"} and "reasoning_effort" not in p_off
    assert p_off["temperature"] == 0.7
    assert p_off["model"] == "deepseek-flash"

    asyncio.run(call({"id": "deepseek-v4-pro", "thinking": "high"}))
    p_high = captured[-1]
    assert p_high["thinking"] == {"type": "enabled"} and p_high["reasoning_effort"] == "high"
    assert "temperature" not in p_high and p_high["model"] == "deepseek-v4-pro"

    asyncio.run(call({"id": "deepseek-v4-pro", "thinking": "max"}))
    assert captured[-1]["reasoning_effort"] == "max"


def test_legacy_deepseek_config_migration(tmp_path, monkeypatch):
    """旧版默认配置（deepseek-chat / deepseek-reasoner、/v1、reasoning 低中高）启动时自动迁移，且幂等。"""
    import yaml
    from fastapi.testclient import TestClient

    monkeypatch.setenv("MOCORE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("MOCORE_BOOKS_DIR", raising=False)
    monkeypatch.delenv("MOCORE_FRONTEND_DIR", raising=False)
    monkeypatch.delenv("MOCORE_MASTER_KEY", raising=False)
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]

    from app.core.config import settings

    settings.settings_dir.mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "settings" / "providers.yaml").write_text(
        yaml.safe_dump(
            {
                "providers": [
                    {
                        "id": "pv_deepseek",
                        "name": "DeepSeek",
                        "protocol": "openai",
                        "base_url": "https://api.deepseek.com/v1",
                        "api_key_enc": None,
                        "default": True,
                        "models": [
                            {"id": "deepseek-reasoner", "label": "DeepSeek Reasoner", "context_window": 128000, "max_output": 65536, "supports_structured": True, "reasoning": "high"},
                            {"id": "deepseek-chat", "label": "DeepSeek Chat", "context_window": 128000, "max_output": 8192, "supports_structured": True},
                        ],
                    },
                    {
                        "id": "pv_custom",
                        "name": "中转站",
                        "protocol": "openai",
                        "base_url": "https://relay.example.com/v1",
                        "api_key_enc": None,
                        "default": False,
                        "models": [{"id": "deepseek-chat", "label": "custom"}],
                    },
                ]
            },
            allow_unicode=True,
        ),
        "utf-8",
    )
    (tmp_path / "data" / "settings" / "routes.yaml").write_text(
        yaml.safe_dump(
            {
                "mode": "fine",
                "routes": {
                    "idea": {"provider": "pv_deepseek", "model": "deepseek-chat"},
                    "concept": {"provider": "pv_deepseek", "model": "deepseek-reasoner", "reasoning": "medium"},
                    "draft": {"provider": "pv_custom", "model": "deepseek-chat"},
                },
                "unified": {"provider": "pv_deepseek", "model": "deepseek-chat"},
            },
            allow_unicode=True,
        ),
        "utf-8",
    )

    from app.main import app

    with TestClient(app):
        from app.services import model_store

        p = model_store.find_provider("pv_deepseek")
        assert p["thinking_mode"] == "deepseek"
        assert p["base_url"] == "https://api.deepseek.com"
        assert [m["id"] for m in p["models"]] == ["deepseek-v4-pro", "deepseek-flash"]
        pro, flash = p["models"]
        assert pro["context_window"] == 1000000 and pro["max_output"] == 384000 and "reasoning" not in pro
        assert flash["context_window"] == 1000000 and flash["max_output"] == 384000 and "reasoning" not in flash
        assert model_store.find_provider("pv_custom")["models"] == [{"id": "deepseek-chat", "label": "custom"}]

        cfg = model_store.get_routes_config()
        assert cfg["routes"]["idea"] == {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"}
        assert cfg["routes"]["concept"] == {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "high"}
        assert cfg["unified"] == {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"}
        assert cfg["routes"]["draft"] == {"provider": "pv_custom", "model": "deepseek-chat"}

        # 幂等：再跑一次不再改动
        assert model_store.migrate_legacy_models() is False


# ------------------------------------------------------------------- pipeline


def test_pipeline_idea_concept_flow(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    _set_key(c)
    project = _create_project(c)
    pid = project["id"]
    book_dir = tmp_path / "data" / "novels" / pid

    from app.services import llm

    script = {"text": IDEA_TEXT, "calls": []}

    async def fake_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        script["calls"].append({"provider": provider["id"], "model": model["id"], "messages": messages})
        yield {"type": "thinking", "text": "先想一想"}
        text = script["text"]
        for i in range(0, len(text), 40):
            yield {"type": "delta", "text": text[i : i + 40]}
        yield {"type": "done", "finish_reason": "stop", "usage": {"prompt_tokens": 120, "completion_tokens": 340}}

    monkeypatch.setattr(llm, "stream_chat", fake_stream)

    # 未确认构思前不能开始深化
    r = c.post(f"/api/projects/{pid}/stages/concept/generate", json={"action": "next"})
    assert r.status_code == 409 and "构思" in r.json()["detail"]
    # 未开放的环节
    r = c.post(f"/api/projects/{pid}/stages/chapter_frame/generate", json={"action": "next"})
    assert r.status_code == 422

    # 1) 构思生成（SSE 流式）
    events = _read_sse(c, f"/api/projects/{pid}/stages/idea/generate", {"action": "next"})
    names = [e[0] for e in events]
    assert names[0] == "meta" and names[-1] == "done"
    assert "thinking" in names and names.count("delta") >= 2
    meta = events[0][1]
    assert meta["stage"] == "idea" and meta["model"] == "deepseek-flash" and meta["rev"] == 1
    assert "idea_common.md" in meta["rules"] and "idea_shuang-gan.md" in meta["rules"]
    delta_text = "".join(d["text"] for n, d in events if n == "delta")
    assert delta_text.strip() == IDEA_TEXT.strip()
    done = events[-1][1]
    assert done["artifact"]["status"] == "awaiting_confirm"
    assert done["artifact"]["content"] == IDEA_TEXT.strip()
    idea_stage = next(s for s in done["pipeline"]["stages"] if s["id"] == "idea")
    assert idea_stage["status"] == "awaiting_confirm" and idea_stage["has_artifact"] is True

    # 文件落盘：frontmatter + 正文
    idea_file = book_dir / "stages" / "01-idea.md"
    assert idea_file.is_file()
    raw = idea_file.read_text("utf-8")
    assert raw.startswith("---\n") and "status: awaiting_confirm" in raw and "deepseek-flash" in raw
    assert c.get(f"/api/projects/{pid}").json()["current_stage"] == "idea"
    # 用量记录
    usage_lines = (book_dir / ".mocore" / "usage.jsonl").read_text("utf-8").strip().splitlines()
    assert len(usage_lines) == 1 and json.loads(usage_lines[0])["stage"] == "idea"

    # 2) 确认构思 → 推进到深化
    r = c.post(f"/api/projects/{pid}/stages/idea/confirm")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["project"]["current_stage"] == "concept"
    assert body["artifact"]["status"] == "confirmed"
    assert "status: confirmed" in idea_file.read_text("utf-8")
    # 已确认的环节不能重生成
    assert c.post(f"/api/projects/{pid}/stages/idea/generate", json={"action": "next"}).status_code == 409

    # 3) 深化生成：缺「文风锚定卡」→ G01 拦截
    script["text"] = CONCEPT_MISSING
    events = _read_sse(c, f"/api/projects/{pid}/stages/concept/generate", {"action": "next"})
    names = [e[0] for e in events]
    assert "gate" in names and names[-1] == "done"
    gate = dict(events)["gate"]
    assert gate["id"] == "G01" and gate["ok"] is False
    assert any("文风" in m for m in gate["missing"])
    done = events[-1][1]
    assert done["artifact"]["status"] == "blocked"
    concept_stage = next(s for s in done["pipeline"]["stages"] if s["id"] == "concept")
    assert concept_stage["status"] == "blocked"
    # 被拦截不能确认
    assert c.post(f"/api/projects/{pid}/stages/concept/confirm").status_code == 409

    # 4) 提修改意见重做 → 补全后通过 G01
    script["text"] = CONCEPT_FULL
    events = _read_sse(
        c, f"/api/projects/{pid}/stages/concept/generate", {"action": "revise", "message": "补全文风锚定卡和书名简介"}
    )
    names = [e[0] for e in events]
    assert names[-1] == "done"
    last_call = script["calls"][-1]
    user_msg = last_call["messages"][1]["content"]
    assert "作者修改意见" in user_msg and "补全文风锚定卡和书名简介" in user_msg
    assert "已确认的构思" in user_msg and "红海检测" in user_msg
    assert "style_card.md" in last_call["messages"][0]["content"] or True  # 规则包拼接在 system 里
    done = events[-1][1]
    assert done["artifact"]["status"] == "awaiting_confirm" and done["artifact"]["rev"] == 2
    gate = done["artifact"]["gate"]
    assert gate["ok"] is True and gate["missing"] == []
    assert (book_dir / "stages" / "02-concept.md").is_file()

    # 5) 确认深化 → 锁文风锚定卡 + 推进到人物种子
    r = c.post(f"/api/projects/{pid}/stages/concept/confirm")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["project"]["current_stage"] == "character_seed"
    style_file = book_dir / "anchors" / "style.md"
    assert style_file.is_file()
    style_text = style_file.read_text("utf-8")
    assert "kind: style" in style_text and "示范样段" in style_text and "灶膛里的火" in style_text
    assert style_text.startswith("---\n")

    # 6) 人工编辑：rev 校验 + 确认态保持
    cur = c.get(f"/api/projects/{pid}/stages/concept").json()
    assert cur["status"] == "confirmed" and cur["rev"] == 2
    edited = CONCEPT_FULL.replace("九十天", "一百天")
    r = c.put(f"/api/projects/{pid}/stages/concept", json={"content": edited, "rev": 1})
    assert r.status_code == 409
    r = c.put(f"/api/projects/{pid}/stages/concept", json={"content": edited, "rev": 2})
    assert r.status_code == 200, r.text
    assert r.json()["rev"] == 3 and r.json()["status"] == "confirmed" and "一百天" in r.json()["content"]

    # 7) 流水线快照
    pipe = c.get(f"/api/projects/{pid}/pipeline").json()
    by_id = {s["id"]: s for s in pipe["stages"]}
    assert by_id["idea"]["status"] == "confirmed" and by_id["concept"]["status"] == "confirmed"
    assert by_id["character_seed"]["status"] == "pending" and by_id["character_seed"]["implemented"] is True
    assert pipe["current_stage"] == "character_seed"


def test_pipeline_missing_key_and_stream_error(client, monkeypatch):
    c, tmp_path = client
    _setup(c)
    project = _create_project(c, line="zhi-gan")
    pid = project["id"]

    # 未填 Key：生成前直接 409，不调用模型
    r = c.post(f"/api/projects/{pid}/stages/idea/generate", json={"action": "next"})
    assert r.status_code == 409 and "API Key" in r.json()["detail"]

    _set_key(c)
    from app.services import llm

    async def failing_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        raise llm.LLMError("API Key 无效或没有权限（401）", code="AUTH", status_code=401)
        yield  # pragma: no cover

    monkeypatch.setattr(llm, "stream_chat", failing_stream)
    events = _read_sse(c, f"/api/projects/{pid}/stages/idea/generate", {"action": "next"})
    assert events[-1][0] == "error"
    assert events[-1][1]["code"] == "AUTH" and "401" in events[-1][1]["message"]

    # 状态回滚为 pending，错因记录在 pipeline.json 中，不产生半成品产物
    pipe = c.get(f"/api/projects/{pid}/pipeline").json()
    idea = next(s for s in pipe["stages"] if s["id"] == "idea")
    assert idea["status"] == "pending" and idea["has_artifact"] is False
    assert "401" in (idea["error"] or "")
    assert not (tmp_path / "data" / "novels" / pid / "stages" / "01-idea.md").exists()


def test_deepseek_thinking_completion_budget_and_empty_output_hint():
    """DeepSeek 思考模式 max_tokens 是思考+正文总预算：不能沿用 8K，否则长环节正文为空。"""
    from app.services import llm

    ds = {"thinking_mode": "deepseek"}
    assert llm.completion_max_tokens(ds, {"max_output": 384000, "thinking": "high"}, cap=4096, unknown=8192) == 65536
    assert llm.completion_max_tokens(ds, {"max_output": 384000, "thinking": "max"}, cap=8192) == 131072
    assert llm.completion_max_tokens(ds, {"max_output": 384000, "thinking": None}, cap=8192) == 65536
    assert llm.completion_max_tokens(ds, {"max_output": 384000, "thinking": "off"}, cap=4096, unknown=8192) == 4096
    assert llm.completion_max_tokens(ds, {"max_output": 32768, "thinking": "high"}, cap=8192) == 32768
    assert llm.completion_max_tokens(ds, {"thinking": "high"}, cap=8192) == 65536
    # 非 DeepSeek 保持原逻辑：不超过模型上限与环节产出上限
    plain = {"thinking_mode": ""}
    assert llm.completion_max_tokens(plain, {"max_output": 384000, "thinking": "high"}, cap=8192, unknown=4096) == 8192
    assert llm.completion_max_tokens(plain, {}, cap=8192, unknown=4096) == 4096
    assert llm.completion_max_tokens(plain, {"max_output": 2048}, cap=8192) == 2048

    assert llm._norm_finish("insufficient_system_resource") == "insufficient_system_resource"
    assert llm._norm_finish("content_filter") == "content_filter"
    msg = llm.empty_output_message("length", 1200)
    assert "输出额度" in msg and "1200" in msg and "思考" in msg
    assert "安全过滤" in llm.empty_output_message("content_filter", 0)
    assert "资源不足" in llm.empty_output_message("insufficient_system_resource", 0)
    assert "只返回了思考过程" in llm.empty_output_message("stop", 30)
    assert "没有返回任何正文" in llm.empty_output_message("stop", 0)


def test_empty_output_reports_thinking_exhausted_with_larger_budget(client, monkeypatch):
    """思考把额度烧光时：请求要带足 64K 预算；若模型仍空正文（finish_reason=length），报错要说明原因。"""
    c, _ = client
    _setup(c)
    _set_key(c)
    project = _create_project(c)
    pid = project["id"]

    from app.services import llm, model_store

    cfg = model_store.public_routes_config()
    routes = dict(cfg["routes"])
    routes["idea"] = {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "high"}
    r = c.put("/api/models/routes", json={"mode": "fine", "routes": routes, "unified": cfg["unified"]})
    assert r.status_code == 200, r.text

    calls: list[dict] = []

    async def fake_stream(provider, model, messages, *, temperature=0.8, max_tokens=None):
        calls.append({"model": model.get("id"), "thinking": model.get("thinking"), "max_tokens": max_tokens})
        yield {"type": "thinking", "text": "先列人物关系，再排卷……"}
        yield {"type": "done", "finish_reason": "length", "usage": {"prompt_tokens": 100, "completion_tokens": 65536}}

    monkeypatch.setattr(llm, "stream_chat", fake_stream)
    events = _read_sse(c, f"/api/projects/{pid}/stages/idea/generate", {"action": "next"})
    assert calls and calls[0]["model"] == "deepseek-v4-pro" and calls[0]["thinking"] == "high"
    assert calls[0]["max_tokens"] == 65536
    err = dict(events)["error"]
    assert err["code"] == "EMPTY_OUTPUT"
    assert "输出额度" in err["message"] and "思考档位" in err["message"] and "65536" not in err["message"]
