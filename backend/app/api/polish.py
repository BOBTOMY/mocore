"""局部打磨接口：选中片段的讨论 / 局部改写（SSE 流式）与应用回写。"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import polish as svc
from ..services.polish import PolishError

router = APIRouter(prefix="/projects/{project_id}/polish", tags=["polish"], dependencies=[Depends(get_current_user)])


class TargetPayload(BaseModel):
    target: str = "stage"  # stage | chapter
    stage: str
    chapter_no: int | None = None
    selected_text: str


class DiscussPayload(TargetPayload):
    messages: list[dict[str, Any]] = []


class RewritePayload(TargetPayload):
    instruction: str = ""
    reference: str = ""


class ApplyPayload(TargetPayload):
    revised_text: str
    base_rev: int | None = None


def _http(exc: PolishError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _sse(event: dict) -> str:
    data = json.dumps(event["data"], ensure_ascii=False)
    return f"event: {event['event']}\ndata: {data}\n\n"


def _stream(prep: dict) -> StreamingResponse:
    async def event_stream() -> AsyncIterator[str]:
        async for event in svc.run_stream(prep):
            yield _sse(event)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/discuss")
def discuss(project_id: str, payload: DiscussPayload) -> StreamingResponse:
    try:
        prep = svc.prepare_discuss(
            project_id, payload.target, payload.stage, payload.chapter_no, payload.selected_text, payload.messages
        )
    except PolishError as exc:
        raise _http(exc) from exc
    return _stream(prep)


@router.post("/rewrite")
def rewrite(project_id: str, payload: RewritePayload) -> StreamingResponse:
    try:
        prep = svc.prepare_rewrite(
            project_id,
            payload.target,
            payload.stage,
            payload.chapter_no,
            payload.selected_text,
            payload.instruction,
            payload.reference,
        )
    except PolishError as exc:
        raise _http(exc) from exc
    return _stream(prep)


@router.post("/apply")
def apply(project_id: str, payload: ApplyPayload) -> dict:
    try:
        return svc.apply_rewrite(
            project_id,
            payload.target,
            payload.stage,
            payload.chapter_no,
            payload.selected_text,
            payload.revised_text,
            payload.base_rev,
        )
    except PolishError as exc:
        raise _http(exc) from exc
