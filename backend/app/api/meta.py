"""元数据：线路、环节枚举，给前端下拉与卡片用。"""
from __future__ import annotations

from fastapi import APIRouter

from ..core.config import APP_NAME, APP_VERSION
from ..services.projects import GENRE_LINES, STAGES, STATUSES

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("")
def get_meta() -> dict:
    return {
        "app": {"name": APP_NAME, "version": APP_VERSION},
        "genre_lines": [{"id": key, **value} for key, value in GENRE_LINES.items()],
        "stages": list(STAGES),
        "statuses": list(STATUSES),
    }
