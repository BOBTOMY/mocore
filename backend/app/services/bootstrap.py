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
            "base_url": "https://api.deepseek.com",
            "thinking_mode": "deepseek",
            "api_key_enc": None,
            "default": True,
            "models": [
                {
                    "id": "deepseek-flash",
                    "label": "DeepSeek V4.1 Flash",
                    "context_window": 1000000,
                    "max_output": 384000,
                    "supports_structured": True,
                },
                {
                    "id": "deepseek-v4-pro",
                    "label": "DeepSeek V4 Pro",
                    "context_window": 1000000,
                    "max_output": 384000,
                    "supports_structured": True,
                },
            ],
        }
    ]
}

# 默认路由：规划类任务用 V4 Pro + 思考·高；成文与整理类任务用 Flash + 非思考
# （两款模型均支持思考 / 非思考切换；thinking: off = disabled，high/max = enabled + reasoning_effort）
ROUTES_SEED: dict[str, Any] = {
    "mode": "fine",
    "routes": {
        "idea": {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"},
        "concept": {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "high"},
        "character_seed": {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"},
        "plan_volumes": {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "high"},
        "plan_chapters": {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "high"},
        "chapter_frame": {"provider": "pv_deepseek", "model": "deepseek-v4-pro", "thinking": "high"},
        "draft": {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"},
        "review": {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"},
        "finalize": {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"},
        "summary": {"provider": "pv_deepseek", "model": "deepseek-flash", "thinking": "off"},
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
