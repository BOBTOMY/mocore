"""章节接口：章节列表、单章状态、章节环节产物的读 / 手动编辑 / 确认 / SSE 流式生成。"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import chapters as svc
from ..services.chapters import ChapterError
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects/{project_id}", tags=["chapters"], dependencies=[Depends(get_current_user)])


class ChapterGeneratePayload(BaseModel):
    action: str = "next"  # next | revise
    message: str = ""


class ChapterEditPayload(BaseModel):
    content: str
    rev: int | None = None


class ChapterCreatePayload(BaseModel):
    title: str
    point: str = ""
    hook: str = ""


def _http(exc: ChapterError | ProjectError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _sse(event: dict) -> str:
    data = json.dumps(event["data"], ensure_ascii=False)
    return f"event: {event['event']}\ndata: {data}\n\n"


@router.get("/chapters")
def list_chapters(project_id: str) -> dict:
    try:
        return svc.list_chapters(project_id)
    except (ChapterError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/chapters", status_code=201)
def add_chapter(project_id: str, payload: ChapterCreatePayload) -> dict:
    try:
        return svc.add_chapter(project_id, payload.title, payload.point, payload.hook)
    except (ChapterError, ProjectError) as exc:
        raise _http(exc) from exc


@router.get("/chapters/{no}")
def get_chapter(project_id: str, no: int) -> dict:
    try:
        return svc.get_chapter_detail(project_id, no)
    except (ChapterError, ProjectError) as exc:
        raise _http(exc) from exc


@router.get("/chapters/{no}/stages/{stage}")
def get_artifact(project_id: str, no: int, stage: str) -> dict:
    try:
        return svc.get_chapter_artifact(project_id, no, stage)
    except (ChapterError, ProjectError) as exc:
        raise _http(exc) from exc


@router.put("/chapters/{no}/stages/{stage}")
def put_artifact(project_id: str, no: int, stage: str, payload: ChapterEditPayload) -> dict:
    try:
        return svc.save_manual_edit(project_id, no, stage, payload.content, payload.rev)
    except (ChapterError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/chapters/{no}/stages/{stage}/confirm")
def confirm_stage(project_id: str, no: int, stage: str) -> dict:
    try:
        return svc.confirm_stage(project_id, no, stage)
    except (ChapterError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/chapters/{no}/stages/{stage}/generate")
async def generate_stage(project_id: str, no: int, stage: str, payload: ChapterGeneratePayload) -> StreamingResponse:
    try:
        prep = svc.prepare_generate(project_id, no, stage, payload.action, payload.message)
    except (ChapterError, ProjectError) as exc:
        raise _http(exc) from exc

    async def event_stream() -> AsyncIterator[str]:
        try:
            async for event in svc.run_generation(prep):
                yield _sse(event)
        except Exception as exc:  # noqa: BLE001 — 流已开始，只能以 error 事件收尾
            yield _sse({"event": "error", "data": {"code": "INTERNAL_ERROR", "message": f"生成中断：{exc}"}})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
