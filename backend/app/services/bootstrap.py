"""首次初始化时写入默认模型服务商与默认路由（DeepSeek 模板，Key 由用户自填）。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

from ..core.config import settings

PROVIDERS_SEED: dict[str, Any] = {
    "providers": [
        {
            "id": "pv_deepseek",
            "name": "DeepSeek",
            "protocol": "openai",
            "base_url": "https://api.deepseek.com/v1",
            "api_key_enc": None,
            "default": True,
            "models": [
                {
                    "id": "deepseek-reasoner",
                    "label": "DeepSeek Reasoner",
                    "context_window": 128000,
                    "max_output": 65536,
                    "supports_structured": True,
                    "reasoning": "high",
                },
                {
                    "id": "deepseek-chat",
                    "label": "DeepSeek Chat",
                    "context_window": 128000,
                    "max_output": 8192,
                    "supports_structured": True,
                },
            ],
        }
    ]
}

ROUTES_SEED: dict[str, Any] = {
    "mode": "fine",
    "routes": {
        "idea": {"provider": "pv_deepseek", "model": "deepseek-chat"},
        "concept": {"provider": "pv_deepseek", "model": "deepseek-reasoner", "reasoning": "high"},
        "character_seed": {"provider": "pv_deepseek", "model": "deepseek-chat"},
        "plan_volumes": {"provider": "pv_deepseek", "model": "deepseek-reasoner", "reasoning": "high"},
        "plan_chapters": {"provider": "pv_deepseek", "model": "deepseek-reasoner", "reasoning": "high"},
        "chapter_frame": {"provider": "pv_deepseek", "model": "deepseek-reasoner", "reasoning": "medium"},
        "draft": {"provider": "pv_deepseek", "model": "deepseek-chat"},
        "review": {"provider": "pv_deepseek", "model": "deepseek-chat"},
        "finalize": {"provider": "pv_deepseek", "model": "deepseek-chat"},
        "summary": {"provider": "pv_deepseek", "model": "deepseek-chat"},
    },
    "fallback": {},
}


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def seed_default_models() -> None:
    """只在文件不存在时写入，不覆盖用户已有配置。"""
    if not settings.providers_path.exists():
        _write_yaml(settings.providers_path, PROVIDERS_SEED)
    if not settings.routes_path.exists():
        _write_yaml(settings.routes_path, ROUTES_SEED)
