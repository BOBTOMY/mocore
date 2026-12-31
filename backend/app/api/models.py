"""模型服务：服务商（Key 加解密、连通性测试、模型发现）与任务路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import llm, model_store
from ..services.model_store import ModelConfigError

router = APIRouter(prefix="/models", tags=["models"], dependencies=[Depends(get_current_user)])


class ModelIn(BaseModel):
    id: str
    label: str | None = None
    context_window: int | None = None
    max_output: int | None = None
    supports_structured: bool | None = None
    reasoning: str | None = None


class ProviderCreate(BaseModel):
    name: str
    protocol: str = "openai"
    base_url: str
    api_key: str | None = None
    models: list[ModelIn] | None = None
    thinking_mode: str | None = None


class ProviderPatch(BaseModel):
    name: str | None = None
    protocol: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    models: list[ModelIn] | None = None
    default: bool | None = None
    thinking_mode: str | None = None


class RoutesPayload(BaseModel):
    mode: str | None = None
    routes: dict[str, Any] | None = None
    unified: dict[str, Any] | None = None


def _http(exc: ModelConfigError) -> HTTPException:
    if exc.code == "NOT_FOUND":
        status = 404
    elif exc.code == "IN_USE":
        status = 409
    elif exc.code in ("INVALID", "VALIDATION"):
        status = 422
    else:
        status = 400
    return HTTPException(status_code=status, detail=exc.message)


@router.get("/templates")
def list_templates() -> dict:
    return {"items": model_store.PROVIDER_TEMPLATES}


@router.get("/providers")
def list_providers() -> dict:
    items = [model_store.public_provider(p) for p in model_store.load_providers()]
    return {"items": items, "total": len(items)}


@router.post("/providers", status_code=201)
def create_provider(payload: ProviderCreate) -> dict:
    try:
        return model_store.create_provider(payload.model_dump())
    except ModelConfigError as exc:
        raise _http(exc) from exc


@router.patch("/providers/{provider_id}")
def patch_provider(provider_id: str, payload: ProviderPatch) -> dict:
    data = payload.model_dump(exclude_unset=True)
    try:
        return model_store.update_provider(provider_id, data, set(payload.model_fields_set))
    except ModelConfigError as exc:
        raise _http(exc) from exc


@router.delete("/providers/{provider_id}", status_code=204)
def delete_provider(provider_id: str) -> Response:
    try:
        model_store.delete_provider(provider_id)
    except ModelConfigError as exc:
        raise _http(exc) from exc
    return Response(status_code=204)


@router.post("/providers/{provider_id}/test")
async def test_provider(provider_id: str) -> dict:
    provider = model_store.find_provider(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="服务商不存在")
    result = await llm.test_connection(provider)
    result["provider_id"] = provider_id
    return result


@router.post("/providers/{provider_id}/discover")
async def discover_provider_models(provider_id: str) -> dict:
    provider = model_store.find_provider(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail="服务商不存在")
    try:
        names = await llm.discover_models(provider)
    except llm.LLMError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    # 合并进服务商模型列表（保留已有模型的元信息，只补新出现的）
    existing = list(provider.get("models") or [])
    known = {m.get("id") for m in existing}
    merged = existing + [{"id": name, "label": name} for name in names if name not in known]
    updated = model_store.update_provider(provider_id, {"models": merged}, {"models"})
    updated["discovered"] = names
    return updated


@router.get("/routes")
def get_routes() -> dict:
    return model_store.public_routes_config()


@router.put("/routes")
def put_routes(payload: RoutesPayload) -> dict:
    try:
        return model_store.save_routes_config(payload.model_dump())
    except ModelConfigError as exc:
        raise _http(exc) from exc
