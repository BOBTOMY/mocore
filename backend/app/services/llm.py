"""模型网关：把三家协议（OpenAI 兼容 / Anthropic / Ollama）统一成内部流式接口。

对外只暴露：
- ``stream_chat``：异步生成器，产出 {"type": "thinking"|"delta", ...} 与 {"type": "done", ...}
- ``test_connection`` / ``discover_models``：连通性测试与模型发现
"""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .model_store import provider_api_key

CONNECT_TIMEOUT = 15.0
READ_TIMEOUT = 180.0
_RETRY_DELAYS = (2.0, 6.0)


class LLMError(Exception):
    def __init__(self, message: str, code: str = "LLM_ERROR", status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


# DeepSeek 思考模式下 max_tokens 同时限制「思维链 + 最终回答」；官方默认 high 64K、max 128K。
# 如果沿用非思考模式的 8K，长环节（章目录等）会把额度耗在思考上，最终 content 为空。
DEEPSEEK_THINKING_MAX_TOKENS: dict[str, int] = {"high": 65536, "max": 131072}


def completion_max_tokens(
    provider: dict[str, Any], model_meta: dict[str, Any], *, cap: int = 8192, unknown: int = 4096
) -> int:
    """计算本次请求的 max_tokens。

    - DeepSeek 思考模式（thinking != off）：按官方默认给足（high 64K / max 128K），且不超过模型 max_output；
    - 其他情况：不超过模型 max_output 与调用方给的产出上限 cap（模型没写 max_output 时用 unknown）。
    """
    max_out = int(model_meta.get("max_output") or 0)
    level = model_meta.get("thinking")
    if provider.get("thinking_mode") == "deepseek" and level != "off":
        want = DEEPSEEK_THINKING_MAX_TOKENS["max" if level == "max" else "high"]
        return min(max_out, want) if max_out > 0 else want
    return min(max_out or unknown, cap)


def empty_output_message(finish_reason: str | None, thinking_chars: int = 0, *, noun: str = "正文") -> str:
    """模型没有产出任何正文时，按结束原因给出可操作的提示（区分「思考耗尽额度」「被过滤」「只思考没写」）。"""
    if finish_reason == "length":
        if thinking_chars > 0:
            return (
                f"模型把输出额度用完了（已思考 {thinking_chars} 字，还没开始写{noun}）。"
                f"请到「模型服务」把该环节的思考档位降到「高 / 关闭」，或换输出上限更大的模型后重试"
            )
        return f"模型输出达到长度上限，没有写出{noun}。请换一个输出上限更大的模型，或降低该环节的思考档位后重试"
    if finish_reason == "content_filter":
        return f"输出内容被模型服务的安全过滤拦截，没有返回{noun}。请调整表述或换一个模型后重试"
    if finish_reason == "insufficient_system_resource":
        return f"模型服务当前推理资源不足，生成被中断，没有返回{noun}。请稍后重试"
    if thinking_chars > 0:
        return f"模型只返回了思考过程，没有写出{noun}。请重试，或把该环节的思考档位调低 / 换一个模型"
    return f"模型没有返回任何{noun}，请重试或换一个模型"


def _client(timeout_read: float = READ_TIMEOUT) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(connect=CONNECT_TIMEOUT, read=timeout_read, write=15.0, pool=15.0))


def _join(base: str, path: str) -> str:
    return f"{base.rstrip('/')}/{path.lstrip('/')}"


def _anthropic_url(base: str) -> str:
    base = base.rstrip("/")
    if base.endswith("/v1"):
        return f"{base}/messages"
    return f"{base}/v1/messages"


def _norm_finish(reason: str | None) -> str:
    if not reason:
        return "stop"
    mapping = {
        "stop": "stop",
        "end_turn": "stop",
        "stop_sequence": "stop",
        "length": "length",
        "max_tokens": "length",
        "content_filter": "content_filter",
        "insufficient_system_resource": "insufficient_system_resource",
    }
    return mapping.get(reason, "stop" if reason not in ("error",) else "error")


def _norm_usage(raw: dict[str, Any]) -> dict[str, int]:
    prompt = raw.get("prompt_tokens") or raw.get("input_tokens") or 0
    completion = raw.get("completion_tokens") or raw.get("output_tokens") or 0
    return {"prompt_tokens": int(prompt or 0), "completion_tokens": int(completion or 0)}


def _extract_error(body: str) -> str:
    try:
        obj = json.loads(body)
    except Exception:  # noqa: BLE001
        return body.strip()[:200]
    if isinstance(obj, dict):
        err = obj.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("type") or "")[:200]
        if isinstance(err, str):
            return err[:200]
        for key in ("message", "detail", "msg"):
            if obj.get(key):
                return str(obj[key])[:200]
    return ""


def _error_from_response(status: int, body: str) -> LLMError:
    detail = _extract_error(body)
    if status in (401, 403):
        msg, code = "API Key 无效或没有权限（401）", "AUTH"
    elif status == 402:
        msg, code = "服务商账户余额不足（402）", "INSUFFICIENT"
    elif status == 429:
        msg, code = "请求过于频繁或额度用尽（429），请稍后重试", "RATE_LIMIT"
    elif status == 404:
        msg, code = "接口地址或模型不存在（404），请检查 Base URL 与模型名", "NOT_FOUND"
    elif status == 400:
        msg, code = "请求被服务商拒绝（400）", "BAD_REQUEST"
    elif status >= 500:
        msg, code = f"服务商暂时不可用（{status}），请稍后重试", "UPSTREAM"
    else:
        msg, code = f"模型调用失败（{status}）", "HTTP_ERROR"
    if detail:
        msg = f"{msg}：{detail}"
    return LLMError(msg, code=code, status_code=status)


# ----------------------------------------------------------------- streams


async def _stream_openai(
    client: httpx.AsyncClient,
    provider: dict[str, Any],
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float | None,
    max_tokens: int | None,
    key: str,
    thinking: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    url = _join(str(provider["base_url"]), "chat/completions")
    payload: dict[str, Any] = {"model": model_id, "messages": messages, "stream": True}
    # DeepSeek 思考模式（https://api-docs.deepseek.com/zh-cn/guides/thinking_mode）：
    #   thinking: {"type": "enabled" | "disabled"}，默认 enabled
    #   reasoning_effort: "high" | "max"（low / medium 会被映射为 high）
    #   思考模式下 temperature 等采样参数不生效，故不发送
    thinking_on = False
    if provider.get("thinking_mode") == "deepseek":
        if thinking == "off":
            payload["thinking"] = {"type": "disabled"}
        else:
            payload["thinking"] = {"type": "enabled"}
            payload["reasoning_effort"] = thinking if thinking in ("high", "max") else "high"
            thinking_on = True
    if temperature is not None and not thinking_on and "reasoner" not in model_id:
        payload["temperature"] = temperature
    if max_tokens:
        payload["max_tokens"] = max_tokens
    headers = {"Authorization": f"Bearer {key}", "Accept": "text/event-stream"}

    usage: dict[str, int] = {}
    finish: str | None = None
    async with client.stream("POST", url, headers=headers, json=payload) as resp:
        if resp.status_code >= 400:
            body = (await resp.aread()).decode("utf-8", "replace")
            raise _error_from_response(resp.status_code, body)
        async for line in resp.aiter_lines():
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(obj.get("usage"), dict) and obj["usage"]:
                usage = _norm_usage(obj["usage"])
            if obj.get("error"):
                raise LLMError(f"模型返回错误：{_extract_error(data) or '未知错误'}", code="UPSTREAM")
            choices = obj.get("choices") or []
            if not choices:
                continue
            choice = choices[0] or {}
            delta = choice.get("delta") or {}
            thinking = delta.get("reasoning_content")
            if thinking:
                yield {"type": "thinking", "text": thinking}
            content = delta.get("content")
            if content:
                yield {"type": "delta", "text": content}
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
    yield {"type": "done", "finish_reason": _norm_finish(finish), "usage": usage}


async def _stream_anthropic(
    client: httpx.AsyncClient,
    provider: dict[str, Any],
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float | None,
    max_tokens: int | None,
    key: str,
) -> AsyncIterator[dict[str, Any]]:
    url = _anthropic_url(str(provider["base_url"]))
    system_parts = [m["content"] for m in messages if m.get("role") == "system"]
    chat = [{"role": m["role"], "content": m["content"]} for m in messages if m.get("role") != "system"]
    payload: dict[str, Any] = {
        "model": model_id,
        "max_tokens": max_tokens or 4096,
        "messages": chat,
        "stream": True,
    }
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    if temperature is not None:
        payload["temperature"] = temperature
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "Accept": "text/event-stream"}

    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    finish: str | None = None
    async with client.stream("POST", url, headers=headers, json=payload) as resp:
        if resp.status_code >= 400:
            body = (await resp.aread()).decode("utf-8", "replace")
            raise _error_from_response(resp.status_code, body)
        async for line in resp.aiter_lines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            try:
                obj = json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
            kind = obj.get("type")
            if kind == "message_start":
                usage["prompt_tokens"] = int(((obj.get("message") or {}).get("usage") or {}).get("input_tokens") or 0)
            elif kind == "content_block_delta":
                delta = obj.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    yield {"type": "delta", "text": delta["text"]}
                elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
                    yield {"type": "thinking", "text": delta["thinking"]}
            elif kind == "message_delta":
                usage["completion_tokens"] = int((obj.get("usage") or {}).get("output_tokens") or usage["completion_tokens"])
                stop = (obj.get("delta") or {}).get("stop_reason")
                if stop:
                    finish = stop
            elif kind == "error":
                err = obj.get("error") or {}
                raise LLMError(f"模型返回错误：{err.get('message') or '未知错误'}", code="UPSTREAM")
            elif kind == "message_stop":
                break
    yield {"type": "done", "finish_reason": _norm_finish(finish), "usage": usage}


async def _stream_ollama(
    client: httpx.AsyncClient,
    provider: dict[str, Any],
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float | None,
    max_tokens: int | None,
    key: str,
    context_window: int = 0,
) -> AsyncIterator[dict[str, Any]]:
    url = _join(str(provider["base_url"]), "api/chat")
    payload: dict[str, Any] = {"model": model_id, "messages": messages, "stream": True}
    options: dict[str, Any] = {}
    if temperature is not None:
        options["temperature"] = temperature
    if max_tokens:
        options["num_predict"] = max_tokens
    if context_window:
        options["num_ctx"] = context_window
    if options:
        payload["options"] = options
    headers = {"Authorization": f"Bearer {key}"} if key else {}

    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    finish: str | None = None
    async with client.stream("POST", url, headers=headers, json=payload) as resp:
        if resp.status_code >= 400:
            body = (await resp.aread()).decode("utf-8", "replace")
            raise _error_from_response(resp.status_code, body)
        async for line in resp.aiter_lines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("error"):
                raise LLMError(f"Ollama 返回错误：{str(obj['error'])[:200]}", code="UPSTREAM")
            msg = obj.get("message") or {}
            if msg.get("thinking"):
                yield {"type": "thinking", "text": msg["thinking"]}
            if msg.get("content"):
                yield {"type": "delta", "text": msg["content"]}
            if obj.get("done"):
                finish = obj.get("done_reason") or "stop"
                usage = {
                    "prompt_tokens": int(obj.get("prompt_eval_count") or 0),
                    "completion_tokens": int(obj.get("eval_count") or 0),
                }
                break
    yield {"type": "done", "finish_reason": _norm_finish(finish), "usage": usage}


async def _stream_once(
    provider: dict[str, Any],
    model: dict[str, Any],
    messages: list[dict[str, str]],
    temperature: float | None,
    max_tokens: int | None,
    key: str,
) -> AsyncIterator[dict[str, Any]]:
    protocol = str(provider.get("protocol") or "openai")
    model_id = str(model["id"])
    async with _client() as client:
        if protocol == "anthropic":
            gen = _stream_anthropic(client, provider, model_id, messages, temperature, max_tokens, key)
        elif protocol == "ollama":
            gen = _stream_ollama(
                client, provider, model_id, messages, temperature, max_tokens, key, int(model.get("context_window") or 0)
            )
        else:
            gen = _stream_openai(
                client, provider, model_id, messages, temperature, max_tokens, key, thinking=model.get("thinking")
            )
        async for event in gen:
            yield event


async def stream_chat(
    provider: dict[str, Any],
    model: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    temperature: float | None = 0.8,
    max_tokens: int | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """流式调用模型；首个 token 之前对 429 / 5xx / 网络错误最多重试 2 次。"""
    key = provider_api_key(provider)
    attempts = 0
    while True:
        attempts += 1
        yielded = False
        try:
            async for event in _stream_once(provider, model, messages, temperature, max_tokens, key):
                if event["type"] in ("delta", "thinking"):
                    yielded = True
                yield event
            return
        except LLMError as exc:
            retryable = exc.status_code == 429 or (exc.status_code or 0) >= 500
            if yielded or not retryable or attempts > len(_RETRY_DELAYS):
                raise
            await asyncio.sleep(_RETRY_DELAYS[attempts - 1])
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            if yielded or attempts > len(_RETRY_DELAYS):
                raise LLMError("连接模型服务失败，请检查网络或 Base URL 是否正确", code="NETWORK") from exc
            await asyncio.sleep(_RETRY_DELAYS[attempts - 1])
        except httpx.ReadTimeout as exc:
            if yielded or attempts > len(_RETRY_DELAYS):
                raise LLMError("模型响应超时，请稍后重试或换一个更快的模型", code="TIMEOUT") from exc
            await asyncio.sleep(_RETRY_DELAYS[attempts - 1])
        except httpx.HTTPError as exc:
            raise LLMError(f"网络请求失败：{exc.__class__.__name__}", code="NETWORK") from exc


# ------------------------------------------------------------ test / discover


async def test_connection(provider: dict[str, Any]) -> dict[str, Any]:
    """连通性测试：返回 {ok, latency_ms, message, models[]}。不抛异常。"""
    protocol = str(provider.get("protocol") or "openai")
    base = str(provider.get("base_url") or "").rstrip("/")
    key = provider_api_key(provider)
    models_cfg = [m.get("id") for m in (provider.get("models") or []) if isinstance(m, dict) and m.get("id")]
    started = time.perf_counter()

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    try:
        async with _client(20.0) as client:
            if protocol == "ollama":
                resp = await client.get(_join(base, "api/tags"))
                if resp.status_code >= 400:
                    raise _error_from_response(resp.status_code, resp.text)
                names = [str(m.get("name")) for m in (resp.json().get("models") or []) if m.get("name")]
                return {"ok": True, "latency_ms": elapsed(), "message": f"已连接，发现 {len(names)} 个模型", "models": names}

            if protocol == "anthropic":
                url = _anthropic_url(base)
                model_id = models_cfg[0] if models_cfg else "claude-sonnet-4-5"
                resp = await client.post(
                    url,
                    headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                    json={"model": model_id, "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]},
                )
                if resp.status_code >= 400:
                    raise _error_from_response(resp.status_code, resp.text)
                return {"ok": True, "latency_ms": elapsed(), "message": "已连接，鉴权通过", "models": models_cfg}

            headers = {"Authorization": f"Bearer {key}"}
            resp = await client.get(_join(base, "models"), headers=headers)
            if resp.status_code == 200:
                try:
                    ids = [str(m.get("id")) for m in (resp.json().get("data") or []) if m.get("id")]
                except Exception:  # noqa: BLE001
                    ids = []
                names = ids[:40] if ids else models_cfg
                return {"ok": True, "latency_ms": elapsed(), "message": f"已连接，鉴权通过（{len(ids)} 个模型可用）", "models": names}
            if resp.status_code in (401, 403):
                raise _error_from_response(resp.status_code, resp.text)
            if resp.status_code not in (404, 405) and resp.status_code < 500:
                raise _error_from_response(resp.status_code, resp.text)

            # 有些兼容网关没有 /models：退化为 1 token 的最小对话请求
            if not models_cfg:
                raise LLMError("无法确认连通性：/models 不存在且服务商未配置模型列表", code="NO_MODEL")
            resp = await client.post(
                _join(base, "chat/completions"),
                headers=headers,
                json={
                    "model": models_cfg[0],
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                    "stream": False,
                },
            )
            if resp.status_code >= 400:
                raise _error_from_response(resp.status_code, resp.text)
            return {"ok": True, "latency_ms": elapsed(), "message": "已连接，鉴权通过", "models": models_cfg}
    except LLMError as exc:
        return {"ok": False, "latency_ms": elapsed(), "message": exc.message, "models": []}
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "latency_ms": elapsed(),
            "message": f"连接失败（{exc.__class__.__name__}），请检查 Base URL 与网络",
            "models": [],
        }


async def discover_models(provider: dict[str, Any]) -> list[str]:
    """列出服务商可用模型（Ollama /api/tags 或 OpenAI 兼容 /models）。"""
    protocol = str(provider.get("protocol") or "openai")
    base = str(provider.get("base_url") or "").rstrip("/")
    key = provider_api_key(provider)
    try:
        async with _client(20.0) as client:
            if protocol == "ollama":
                resp = await client.get(_join(base, "api/tags"))
                if resp.status_code >= 400:
                    raise _error_from_response(resp.status_code, resp.text)
                return [str(m.get("name")) for m in (resp.json().get("models") or []) if m.get("name")]
            if protocol == "anthropic":
                return []
            resp = await client.get(_join(base, "models"), headers={"Authorization": f"Bearer {key}"})
            if resp.status_code >= 400:
                raise _error_from_response(resp.status_code, resp.text)
            return [str(m.get("id")) for m in (resp.json().get("data") or []) if m.get("id")]
    except httpx.HTTPError as exc:
        raise LLMError(f"连接失败（{exc.__class__.__name__}），请检查 Base URL 与网络", code="NETWORK") from exc
