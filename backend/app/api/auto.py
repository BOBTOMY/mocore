"""一键推进接口：查询下一处可推进的步骤、SSE 自动推进。"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import auto as svc
from ..services.auto import AutoError
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects/{project_id}/auto", tags=["auto"], dependencies=[Depends(get_current_user)])


class AutoPayload(BaseModel):
    auto_confirm: bool = False
    max_chapters: int = 1


def _http(exc: AutoError | ProjectError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _sse(event: dict) -> str:
    data = json.dumps(event["data"], ensure_ascii=False)
    return f"event: {event['event']}\ndata: {data}\n\n"


@router.get("/next")
def auto_next(project_id: str) -> dict:
    try:
        return svc.auto_status(project_id)
    except (AutoError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/advance")
async def auto_advance(project_id: str, payload: AutoPayload | None = None) -> StreamingResponse:
    payload = payload or AutoPayload()
    try:
        prep = svc.prepare_auto(project_id, auto_confirm=payload.auto_confirm, max_chapters=payload.max_chapters)
    except (AutoError, ProjectError) as exc:
        raise _http(exc) from exc

    async def event_stream() -> AsyncIterator[str]:
        try:
            async for event in svc.run_auto(prep):
                yield _sse(event)
        except Exception as exc:  # noqa: BLE001 — 流已开始，只能以 error 事件收尾
            yield _sse({"event": "error", "data": {"code": "INTERNAL_ERROR", "message": f"一键推进中断：{exc}"}})
        finally:
            svc.release(project_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
