"""模型服务商与任务路由的读写（providers.yaml / routes.yaml 是真源）。

- API Key 只以 AES-GCM 密文（``api_key_enc``）落盘，对外只给掩码；
- 路由支持「统一模型」与「按任务精细分配」两种模式；
- 解析任务路由时校验服务商存在、模型存在、Key 已填。
"""
from __future__ import annotations

import copy
import os
import re
import secrets
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

import yaml

from ..core.config import settings
from ..core.crypto import decrypt_secret, encrypt_secret, mask_secret

PROTOCOLS: dict[str, str] = {
    "openai": "OpenAI 兼容",
    "anthropic": "Anthropic",
    "ollama": "本地 Ollama",
}

# 任务（路由粒度）与环节 id 对应；summary 只做路由不做环节
TASKS: list[dict[str, str]] = [
    {"id": "idea", "label": "构思", "desc": "一句话脑洞 → 选题判断与线路建议"},
    {"id": "concept", "label": "深化构思", "desc": "故事核四问、书名简介、前三章方向、文风锚定卡"},
    {"id": "character_seed", "label": "人物种子", "desc": "主角与核心配角的不变 / 可变特征"},
    {"id": "plan_volumes", "label": "分卷架构", "desc": "卷数、每卷目标与卷末高潮"},
    {"id": "plan_chapters", "label": "章目录", "desc": "逐章目录、看点与卷级期待"},
    {"id": "chapter_frame", "label": "章框架", "desc": "章际承接、主线、阻碍、破局、代价、钩子"},
    {"id": "draft", "label": "初稿", "desc": "按框架与本章材料写正文"},
    {"id": "review", "label": "审查", "desc": "签约编辑视角的问题清单"},
    {"id": "finalize", "label": "定稿", "desc": "纠错精修并回写账本"},
    {"id": "summary", "label": "章节摘要", "desc": "定稿后的结构化摘要"},
]
TASK_IDS = [t["id"] for t in TASKS]
# 新版「思考模式」：off = 非思考，high / max = 思考开启 + 强度
# （对齐 DeepSeek 官方接口：thinking.type = enabled / disabled，reasoning_effort 只认 high / max）
THINKING_LEVELS = ("off", "high", "max")
# 旧版「思考强度」字段，仅用于读取旧配置时归一化到 thinking，不再写出
REASONING_LEVELS = ("low", "medium", "high")

# 服务商预填模板（不含 Key；以厂商最新文档为准）
PROVIDER_TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "deepseek",
        "name": "DeepSeek",
        "protocol": "openai",
        "base_url": "https://api.deepseek.com",
        "thinking_mode": "deepseek",
        "models": [
            {"id": "deepseek-flash", "label": "DeepSeek V4.1 Flash", "context_window": 1000000, "max_output": 384000, "supports_structured": True},
            {"id": "deepseek-v4-pro", "label": "DeepSeek V4 Pro", "context_window": 1000000, "max_output": 384000, "supports_structured": True},
        ],
    },
    {
        "key": "kimi",
        "name": "月之暗面 Kimi",
        "protocol": "openai",
        "base_url": "https://api.moonshot.cn/v1",
        "models": [
            {"id": "kimi-k2-turbo-preview", "label": "Kimi K2 Turbo", "context_window": 128000, "max_output": 8192},
        ],
    },
    {
        "key": "qwen",
        "name": "通义千问",
        "protocol": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": [
            {"id": "qwen-plus", "label": "Qwen Plus", "context_window": 128000, "max_output": 8192},
            {"id": "qwen-max", "label": "Qwen Max", "context_window": 32000, "max_output": 8192},
        ],
    },
    {
        "key": "doubao",
        "name": "字节豆包（火山方舟）",
        "protocol": "openai",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "models": [],
    },
    {
        "key": "zhipu",
        "name": "智谱 GLM",
        "protocol": "openai",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": [{"id": "glm-4-plus", "label": "GLM-4 Plus", "context_window": 128000, "max_output": 4096}],
    },
    {
        "key": "minimax",
        "name": "MiniMax",
        "protocol": "openai",
        "base_url": "https://api.minimax.chat/v1",
        "models": [{"id": "MiniMax-Text-01", "label": "MiniMax Text 01", "context_window": 1000000, "max_output": 8192}],
    },
    {
        "key": "openai",
        "name": "OpenAI",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "models": [{"id": "gpt-4o", "label": "GPT-4o", "context_window": 128000, "max_output": 16384}],
    },
    {
        "key": "anthropic",
        "name": "Anthropic",
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com",
        "models": [{"id": "claude-sonnet-4-5", "label": "Claude Sonnet 4.5", "context_window": 200000, "max_output": 8192}],
    },
    {
        "key": "ollama",
        "name": "本地 Ollama",
        "protocol": "ollama",
        "base_url": "http://192.168.1.10:11434",
        "models": [],
    },
]

PROVIDER_ID_RE = re.compile(r"^pv_[0-9a-z]{6}$")
_UNIFIED_DEFAULT = {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"}

# DeepSeek 官方当前两款模型（见 https://api-docs.deepseek.com/zh-cn/quick_start/pricing/）
_DEEPSEEK_LEGACY_MODEL_IDS: dict[str, str] = {
    "deepseek-reasoner": "deepseek-v4-pro",
    "deepseek-chat": "deepseek-flash",
}


class ModelConfigError(Exception):
    """模型配置不可用（未填 Key、服务商 / 模型不存在等）。"""

    def __init__(self, message: str, code: str = "MODEL_CONFIG"):
        super().__init__(message)
        self.message = message
        self.code = code


# --------------------------------------------------------------------------- IO


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, OSError, yaml.YAMLError):
        return {}


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_providers() -> list[dict[str, Any]]:
    data = _read_yaml(settings.providers_path)
    items = data.get("providers")
    return [p for p in items if isinstance(p, dict)] if isinstance(items, list) else []


def save_providers(providers: list[dict[str, Any]]) -> None:
    _write_yaml(settings.providers_path, {"providers": providers})


def find_provider(provider_id: str) -> dict[str, Any] | None:
    for p in load_providers():
        if p.get("id") == provider_id:
            return p
    return None


# --------------------------------------------------------------------- providers


def provider_api_key(provider: dict[str, Any]) -> str:
    token = provider.get("api_key_enc")
    if not token:
        return ""
    try:
        return decrypt_secret(str(token), f"provider:{provider['id']}")
    except Exception:  # noqa: BLE001 — 主密钥变了 / 密文损坏时按未配置处理
        return ""


def public_provider(p: dict[str, Any]) -> dict[str, Any]:
    key = provider_api_key(p)
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "protocol": p.get("protocol"),
        "protocol_label": PROTOCOLS.get(str(p.get("protocol")), str(p.get("protocol"))),
        "kind": "local" if p.get("protocol") == "ollama" else "cloud",
        "base_url": p.get("base_url"),
        "thinking_mode": p.get("thinking_mode"),
        "default": bool(p.get("default")),
        "has_key": bool(key),
        "key_masked": mask_secret(key),
        "models": [_public_model(m) for m in (p.get("models") or []) if isinstance(m, dict) and m.get("id")],
    }


def _public_model(m: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": m.get("id"),
        "label": m.get("label") or m.get("id"),
        "context_window": int(m.get("context_window") or 0),
        "max_output": int(m.get("max_output") or 0),
        "supports_structured": bool(m.get("supports_structured")),
        "reasoning": m.get("reasoning"),
    }


def _clean_models(models: Any) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in models or []:
        if isinstance(m, str):
            m = {"id": m.strip()}
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "").strip()
        if not mid or mid in seen:
            continue
        seen.add(mid)
        item: dict[str, Any] = {"id": mid, "label": str(m.get("label") or mid)}
        for key in ("context_window", "max_output"):
            if m.get(key):
                item[key] = int(m[key])
        if m.get("supports_structured"):
            item["supports_structured"] = True
        if m.get("reasoning") in REASONING_LEVELS:
            item["reasoning"] = m["reasoning"]
        cleaned.append(item)
    return cleaned


def _validate_provider_fields(name: str, protocol: str, base_url: str) -> tuple[str, str, str]:
    name = " ".join((name or "").split())
    if not name:
        raise ModelConfigError("请填写服务商名称", "INVALID")
    if len(name) > 40:
        raise ModelConfigError("服务商名称最多 40 个字", "INVALID")
    if protocol not in PROTOCOLS:
        raise ModelConfigError("协议只能是 openai / anthropic / ollama 之一", "INVALID")
    base_url = (base_url or "").strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", base_url):
        raise ModelConfigError("Base URL 需以 http:// 或 https:// 开头", "INVALID")
    return name, protocol, base_url


def _clean_thinking_mode(value: Any) -> str | None:
    """服务商是否支持 DeepSeek 风格思考开关（thinking / reasoning_effort 请求字段）。"""
    mode = str(value or "").strip()
    return mode if mode in ("deepseek",) else None


def create_provider(payload: dict[str, Any]) -> dict[str, Any]:
    name, protocol, base_url = _validate_provider_fields(
        str(payload.get("name") or ""), str(payload.get("protocol") or "openai"), str(payload.get("base_url") or "")
    )
    providers = load_providers()
    for _ in range(20):
        pid = f"pv_{secrets.token_hex(3)}"
        if not any(p.get("id") == pid for p in providers):
            break
    else:  # pragma: no cover
        raise ModelConfigError("生成服务商编号失败，请重试", "INTERNAL")

    item: dict[str, Any] = {
        "id": pid,
        "name": name,
        "protocol": protocol,
        "base_url": base_url,
        "api_key_enc": None,
        "default": not providers,
        "models": _clean_models(payload.get("models")),
    }
    thinking_mode = _clean_thinking_mode(payload.get("thinking_mode"))
    if thinking_mode:
        item["thinking_mode"] = thinking_mode
    api_key = str(payload.get("api_key") or "").strip()
    if api_key:
        item["api_key_enc"] = encrypt_secret(api_key, f"provider:{pid}")
    providers.append(item)
    save_providers(providers)
    return public_provider(item)


def update_provider(provider_id: str, payload: dict[str, Any], provided: set[str]) -> dict[str, Any]:
    providers = load_providers()
    target = next((p for p in providers if p.get("id") == provider_id), None)
    if target is None:
        raise ModelConfigError("服务商不存在", "NOT_FOUND")

    name = str(payload.get("name", target.get("name")) or "")
    protocol = str(payload.get("protocol", target.get("protocol")) or "openai")
    base_url = str(payload.get("base_url", target.get("base_url")) or "")
    name, protocol, base_url = _validate_provider_fields(name, protocol, base_url)
    target.update({"name": name, "protocol": protocol, "base_url": base_url})
    if "thinking_mode" in provided:
        thinking_mode = _clean_thinking_mode(payload.get("thinking_mode"))
        if thinking_mode:
            target["thinking_mode"] = thinking_mode
        else:
            target.pop("thinking_mode", None)

    if "api_key" in provided:
        api_key = str(payload.get("api_key") or "").strip()
        target["api_key_enc"] = encrypt_secret(api_key, f"provider:{provider_id}") if api_key else None
    if "models" in provided:
        target["models"] = _clean_models(payload.get("models"))
    if "default" in provided:
        flag = bool(payload.get("default"))
        if flag:
            for p in providers:
                p["default"] = p.get("id") == provider_id
        else:
            target["default"] = False

    save_providers(providers)
    return public_provider(target)


def _route_refs(config: dict[str, Any]) -> set[str]:
    used: set[str] = set()
    for r in (config.get("routes") or {}).values():
        if isinstance(r, dict) and r.get("provider"):
            used.add(str(r["provider"]))
    unified = config.get("unified")
    if isinstance(unified, dict) and unified.get("provider"):
        used.add(str(unified["provider"]))
    return used


def delete_provider(provider_id: str) -> None:
    providers = load_providers()
    if not any(p.get("id") == provider_id for p in providers):
        raise ModelConfigError("服务商不存在", "NOT_FOUND")
    if provider_id in _route_refs(get_routes_config()):
        raise ModelConfigError("模型路由仍在使用该服务商，请先到「模型路由」里换掉再删除", "IN_USE")
    providers = [p for p in providers if p.get("id") != provider_id]
    if providers and not any(p.get("default") for p in providers):
        providers[0]["default"] = True
    save_providers(providers)


# ------------------------------------------------------------------------ routes


def get_routes_config() -> dict[str, Any]:
    data = _read_yaml(settings.routes_path)
    mode = data.get("mode") if data.get("mode") in ("fine", "unified") else "fine"
    routes = data.get("routes") if isinstance(data.get("routes"), dict) else {}
    unified = data.get("unified") if isinstance(data.get("unified"), dict) else None
    if not unified:
        first = next((v for v in routes.values() if isinstance(v, dict)), None)
        unified = copy.deepcopy(first) if first else dict(_UNIFIED_DEFAULT)
    return {
        "mode": mode,
        "routes": copy.deepcopy(routes),
        "unified": copy.deepcopy(unified),
        "fallback": copy.deepcopy(data.get("fallback") or {}),
    }


def _validate_route_ref(ref: Any, providers: dict[str, dict[str, Any]], label: str) -> dict[str, Any]:
    if not isinstance(ref, dict):
        raise ModelConfigError(f"{label}：缺少路由配置", "INVALID")
    pid = str(ref.get("provider") or "")
    mid = str(ref.get("model") or "")
    if not pid or not mid:
        raise ModelConfigError(f"{label}：请选择服务商和模型", "INVALID")
    provider = providers.get(pid)
    if provider is None:
        raise ModelConfigError(f"{label}：服务商 {pid} 不存在", "INVALID")
    models = provider.get("models") or []
    if models and not any(m.get("id") == mid for m in models):
        raise ModelConfigError(f"{label}：服务商「{provider.get('name')}」下没有模型 {mid}", "INVALID")
    out: dict[str, Any] = {"provider": pid, "model": mid}
    thinking = ref.get("thinking")
    if thinking in (None, ""):
        # 兼容旧配置：reasoning=low/medium/high 一律归一为「思考·高」（对齐 DeepSeek：low/medium 视为 high）
        if ref.get("reasoning") in REASONING_LEVELS:
            out["thinking"] = "high"
    elif thinking in THINKING_LEVELS:
        out["thinking"] = thinking
    else:
        raise ModelConfigError(f"{label}：思考模式只能是 off / high / max 之一", "INVALID")
    return out


def public_routes_config() -> dict[str, Any]:
    cfg = get_routes_config()
    return {
        "mode": cfg["mode"],
        "routes": cfg["routes"],
        "unified": cfg["unified"],
        "tasks": TASKS,
    }


def save_routes_config(payload: dict[str, Any]) -> dict[str, Any]:
    providers = {str(p.get("id")): p for p in load_providers()}
    mode = payload.get("mode") if payload.get("mode") in ("fine", "unified") else "fine"
    existing = get_routes_config()

    if mode == "unified":
        unified = _validate_route_ref(payload.get("unified") or existing.get("unified"), providers, "统一模型")
        new = {
            "mode": "unified",
            "unified": unified,
            "routes": copy.deepcopy(existing["routes"]),
            "fallback": existing["fallback"],
        }
    else:
        incoming = payload.get("routes")
        if not isinstance(incoming, dict):
            raise ModelConfigError("缺少路由表 routes", "INVALID")
        routes: dict[str, Any] = {}
        for task in TASKS:
            tid = task["id"]
            ref = incoming.get(tid) if tid in incoming else existing["routes"].get(tid)
            routes[tid] = _validate_route_ref(ref, providers, task["label"])
        unified = _validate_route_ref(payload.get("unified") or existing.get("unified"), providers, "统一模型")
        new = {"mode": "fine", "unified": unified, "routes": routes, "fallback": existing["fallback"]}

    _write_yaml(settings.routes_path, new)
    return public_routes_config()


def resolve_task_route(purpose: str) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """按任务解析出 (provider 原始配置, model id, model 元信息)；不可用时抛 ModelConfigError。"""
    cfg = get_routes_config()
    if cfg["mode"] == "unified":
        ref = cfg["unified"]
    else:
        ref = cfg["routes"].get(purpose) or cfg["unified"]
    if not isinstance(ref, dict) or not ref.get("provider") or not ref.get("model"):
        raise ModelConfigError("还没有配置模型路由，请先到「模型服务」里选择模型", "NO_ROUTE")

    provider = find_provider(str(ref["provider"]))
    if provider is None:
        raise ModelConfigError(f"路由指向的服务商 {ref['provider']} 不存在，请到「模型服务」重新选择", "NO_PROVIDER")

    model_id = str(ref["model"])
    model_meta = next((m for m in (provider.get("models") or []) if m.get("id") == model_id), None)
    if model_meta is None:
        if provider.get("models"):
            raise ModelConfigError(
                f"服务商「{provider.get('name')}」下没有模型 {model_id}，请到「模型服务」重新选择", "NO_MODEL"
            )
        model_meta = {"id": model_id}

    if provider.get("protocol") != "ollama" and not provider_api_key(provider):
        raise ModelConfigError(
            f"还没有填写「{provider.get('name')}」的 API Key，请先到「模型服务」里填好 Key 再开始生成。", "NO_API_KEY"
        )

    meta = {
        "id": model_id,
        "label": model_meta.get("label") or model_id,
        "context_window": int(model_meta.get("context_window") or 0),
        "max_output": int(model_meta.get("max_output") or 0),
        "reasoning": ref.get("reasoning") or model_meta.get("reasoning"),
        "thinking": ref.get("thinking"),
    }
    return provider, model_id, meta


def route_summary(purpose: str) -> dict[str, Any]:
    """给前端展示用：当前任务会用哪个服务商 / 模型（不抛异常）。"""
    try:
        provider, model_id, meta = resolve_task_route(purpose)
        return {"provider": provider.get("id"), "provider_name": provider.get("name"), "model": model_id, "ready": True}
    except ModelConfigError as exc:
        cfg = get_routes_config()
        ref = cfg["unified"] if cfg["mode"] == "unified" else (cfg["routes"].get(purpose) or cfg["unified"])
        return {
            "provider": (ref or {}).get("provider"),
            "provider_name": None,
            "model": (ref or {}).get("model"),
            "ready": False,
            "reason": exc.message,
        }


# ------------------------------------------------------------------ migrations


def _deepseek_default_models() -> dict[str, dict[str, Any]]:
    tpl = next((t for t in PROVIDER_TEMPLATES if t.get("key") == "deepseek"), None)
    return {m["id"]: dict(m) for m in (tpl or {}).get("models", [])}


def _is_deepseek_provider(p: dict[str, Any]) -> bool:
    if p.get("protocol") != "openai":
        return False
    if p.get("id") == "pv_deepseek":
        return True
    host = (urlsplit(str(p.get("base_url") or "")).hostname or "").lower()
    if host == "deepseek.com" or host.endswith(".deepseek.com"):
        return True
    return str(p.get("name") or "").strip().lower() == "deepseek"


def _migrate_provider_models(models: list[Any]) -> tuple[list[dict[str, Any]], bool]:
    defaults = _deepseek_default_models()
    changed = False
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in models or []:
        if not isinstance(m, dict) or not str(m.get("id") or "").strip():
            changed = True
            continue
        mid = str(m["id"]).strip()
        target_id = _DEEPSEEK_LEGACY_MODEL_IDS.get(mid, mid)
        if target_id in seen:
            changed = True
            continue
        seen.add(target_id)
        if target_id != mid:
            out.append(dict(defaults.get(target_id) or {"id": target_id, "label": target_id}))
            changed = True
        elif target_id in defaults and m != defaults[target_id]:
            out.append(dict(defaults[target_id]))
            changed = True
        else:
            out.append(dict(m))
    return out, changed


def _migrate_deepseek_provider(p: dict[str, Any]) -> bool:
    changed = False
    if p.get("thinking_mode") != "deepseek":
        p["thinking_mode"] = "deepseek"
        changed = True
    base = str(p.get("base_url") or "").strip()
    if base.rstrip("/") in ("https://api.deepseek.com/v1", "http://api.deepseek.com/v1"):
        p["base_url"] = "https://api.deepseek.com"
        changed = True
    models, models_changed = _migrate_provider_models(list(p.get("models") or []))
    if models_changed:
        p["models"] = models
        changed = True
    return changed


def _migrate_route_ref(ref: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    out: dict[str, Any] = {"provider": ref.get("provider"), "model": ref.get("model")}
    mid = str(ref.get("model") or "")
    thinking = ref.get("thinking")
    if thinking in THINKING_LEVELS:
        out["thinking"] = thinking
    elif ref.get("reasoning") in REASONING_LEVELS:
        out["thinking"] = "high"
    if mid in _DEEPSEEK_LEGACY_MODEL_IDS:
        out["model"] = _DEEPSEEK_LEGACY_MODEL_IDS[mid]
        if "thinking" not in out:
            # 旧的非思考模型（deepseek-chat）保持非思考；旧的推理模型（deepseek-reasoner）默认思考·高
            out["thinking"] = "high" if mid == "deepseek-reasoner" else "off"
    return out, out != ref


def migrate_legacy_models() -> bool:
    """把旧版 DeepSeek 默认配置迁到当前官方接口（幂等，文件不存在时什么都不做）。

    - 模型：``deepseek-chat`` → ``deepseek-flash``，``deepseek-reasoner`` → ``deepseek-v4-pro``（元信息更新为 1M 上下文 / 384K 输出）
    - Base URL：``https://api.deepseek.com/v1`` → ``https://api.deepseek.com``
    - 服务商标记 ``thinking_mode: deepseek``（模型网关据此发送 ``thinking`` / ``reasoning_effort``）
    - 路由：旧 ``reasoning``（low/medium/high）→ ``thinking``（off / high / max）；旧 chat 路由保持非思考，旧 reasoner 路由为思考·高
    """
    changed = False
    providers = load_providers()
    ds_ids: set[str] = set()
    if providers:
        providers_changed = False
        for p in providers:
            if _is_deepseek_provider(p):
                ds_ids.add(str(p.get("id")))
                if _migrate_deepseek_provider(p):
                    providers_changed = True
        if providers_changed:
            save_providers(providers)
            changed = True

    path = settings.routes_path
    if not path.exists():
        return changed
    data = _read_yaml(path)
    if not data:
        return changed
    routes_changed = False
    routes = data.get("routes")
    if isinstance(routes, dict):
        for tid, ref in list(routes.items()):
            if isinstance(ref, dict) and str(ref.get("provider")) in ds_ids:
                new_ref, c = _migrate_route_ref(ref)
                if c:
                    routes[tid] = new_ref
                    routes_changed = True
    unified = data.get("unified")
    if isinstance(unified, dict) and str(unified.get("provider")) in ds_ids:
        new_unified, c = _migrate_route_ref(unified)
        if c:
            data["unified"] = new_unified
            routes_changed = True
    if routes_changed:
        _write_yaml(path, data)
        changed = True
    return changed
