"""流水线接口：状态机快照、环节产物、SSE 流式生成、确认、人工编辑。"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..deps import get_current_user
from ..services import pipeline as svc
from ..services.pipeline import PipelineError
from ..services.projects import ProjectError

router = APIRouter(prefix="/projects/{project_id}", tags=["pipeline"], dependencies=[Depends(get_current_user)])


class GeneratePayload(BaseModel):
    action: str = "next"  # next | revise
    message: str = ""


class StageEditPayload(BaseModel):
    content: str
    rev: int | None = None


def _http(exc: PipelineError | ProjectError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _sse(event: dict) -> str:
    data = json.dumps(event["data"], ensure_ascii=False)
    return f"event: {event['event']}\ndata: {data}\n\n"


@router.get("/pipeline")
def get_pipeline(project_id: str) -> dict:
    try:
        return svc.get_pipeline(project_id)
    except (PipelineError, ProjectError) as exc:
        raise _http(exc) from exc


@router.get("/stages/{stage}")
def get_artifact(project_id: str, stage: str) -> dict:
    try:
        return svc.get_artifact(project_id, stage)
    except (PipelineError, ProjectError) as exc:
        raise _http(exc) from exc


@router.put("/stages/{stage}")
def put_artifact(project_id: str, stage: str, payload: StageEditPayload) -> dict:
    try:
        return svc.save_manual_edit(project_id, stage, payload.content, payload.rev)
    except (PipelineError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/stages/{stage}/confirm")
def confirm_stage(project_id: str, stage: str) -> dict:
    try:
        return svc.confirm_stage(project_id, stage)
    except (PipelineError, ProjectError) as exc:
        raise _http(exc) from exc


@router.post("/stages/{stage}/generate")
async def generate_stage(project_id: str, stage: str, payload: GeneratePayload) -> StreamingResponse:
    try:
        prep = svc.prepare_generate(project_id, stage, payload.action, payload.message)
    except (PipelineError, ProjectError) as exc:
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
