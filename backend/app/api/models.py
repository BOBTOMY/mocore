"""模型服务商与路由（M0 只读：展示初始化时预置的 DeepSeek 模板）。"""
from __future__ import annotations

from typing import Any

import yaml
from fastapi import APIRouter, Depends

from ..core.config import settings
from ..deps import get_current_user

router = APIRouter(prefix="/models", tags=["models"], dependencies=[Depends(get_current_user)])


def _read_yaml(path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, OSError, yaml.YAMLError):
        return {}


@router.get("/providers")
def list_providers() -> dict:
    data = _read_yaml(settings.providers_path)
    items = []
    for p in data.get("providers", []) or []:
        items.append(
            {
                "id": p.get("id"),
                "name": p.get("name"),
                "protocol": p.get("protocol"),
                "base_url": p.get("base_url"),
                "has_key": bool(p.get("api_key_enc")),
                "default": bool(p.get("default")),
                "models": [
                    {"id": m.get("id"), "label": m.get("label", m.get("id"))}
                    for m in (p.get("models") or [])
                ],
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/routes")
def get_routes() -> dict:
    return _read_yaml(settings.routes_path)
