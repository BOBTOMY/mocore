"""一键推进（Auto mode）：从作品当前进度自动找到下一个可执行的步骤，流式生成并按策略推进。

策略：
- auto_confirm=False（默认）：只生成下一个待做步骤，产出后停在「待确认」等作者确认（门控拦截 / 熔断 / 出错同样停下）。
- auto_confirm=True：自动确认通过门控的步骤（先开书五环节，再逐章四环节），连续推进，直到本次完成 max_chapters 章定稿。

SSE 事件：
- meta        {project_id, auto_confirm, max_chapters, next}
- step_start  {index, kind: "stage"|"chapter", stage, name, chapter, chapter_title}
- delta       {text, kind, stage, chapter}
- thinking    {chars, kind, stage, chapter}
- gate        {…gate, kind, stage, chapter}
- step_done   {index, kind, stage, name, chapter, chapter_title, status: awaiting_confirm|blocked|needs_human|error, word_count, gate, message?}
- confirmed   {index, kind, stage, name, chapter, chapter_title}
- chapter_done {no, title, word_count, finalized_total, finalized_this_run}
- stop        {reason, message, next, project, steps, finalized_this_run}
"""
from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator

from . import chapters as ch_svc
from . import pipeline as pipe
from . import projects as projects_svc
from .projects import STAGE_NAMES

OPENING_STAGES: tuple[str, ...] = tuple(pipe.STAGE_FILES)
MAX_CHAPTERS_LIMIT = 20
# 同一作品同时只允许一次一键推进
_running: set[str] = set()


class AutoError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "AUTO_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _exc_msg(exc: Exception) -> str:
    return str(getattr(exc, "detail", None) or getattr(exc, "message", None) or exc)


def _action(status: str) -> str:
    if status == "awaiting_confirm":
        return "await_confirm"
    if status == "blocked":
        return "blocked"
    if status == "needs_human":
        return "needs_human"
    if status == "generating":
        return "busy"
    return "generate"


def _step_label(step: dict[str, Any]) -> str:
    if step["kind"] == "stage":
        batch = step.get("batch") or {}
        if batch.get("range_label"):
            return f"「{step['name']} · {batch['range_label']}」"
        return f"「{step['name']}」"
    return f"第 {step['chapter']} 章《{step.get('chapter_title') or ''}》· {step['name']}"


def next_step(project_id: str) -> dict[str, Any] | None:
    """找下一个需要动作的步骤；全部定稿返回 None。
    返回 {kind, stage, name, chapter, chapter_title, status, action}，action ∈ generate / await_confirm / blocked / needs_human / busy。"""
    projects_svc.load_project(project_id)
    state = ch_svc._load_state(project_id)
    from . import chapter_plans

    rolling = chapter_plans.detect_mode(project_id) == "rolling"
    for sid in OPENING_STAGES:
        st = state["stages"].get(sid) or {}
        status = st.get("status") or "pending"
        if status == "confirmed":
            continue
        step: dict[str, Any] = {
            "kind": "stage",
            "stage": sid,
            "name": STAGE_NAMES.get(sid, sid),
            "chapter": None,
            "chapter_title": None,
            "status": status,
            "action": _action(status),
        }
        if sid == "plan_chapters" and rolling:
            brief = chapter_plans.current_brief(project_id)
            if brief:
                step["batch"] = {"no": brief["no"], "start": brief["start"], "end": brief["end"], "range_label": brief["range_label"]}
        return step
    items = sorted(ch_svc.get_index(project_id), key=lambda x: int(x["no"]))
    for item in items:
        no = int(item["no"])
        cs = state.get("chapters", {}).get(str(no), {})
        for sid in ch_svc.CHAPTER_STAGES:
            st = cs.get(sid) or {}
            status = st.get("status") or "pending"
            if status == "confirmed":
                continue
            return {
                "kind": "chapter",
                "stage": sid,
                "name": ch_svc.CHAPTER_FILES[sid][1],
                "chapter": no,
                "chapter_title": item.get("title") or "",
                "status": status,
                "action": _action(status),
            }
    # 滚动分章：本批全部定稿后，下一步是排下一批 30 章
    if rolling:
        nb = chapter_plans.next_range_info(project_id)
        if nb is not None:
            st = state["stages"].get("plan_chapters") or {}
            status = "pending" if not nb.get("pending") else (st.get("status") or "awaiting_confirm")
            return {
                "kind": "stage",
                "stage": "plan_chapters",
                "name": STAGE_NAMES.get("plan_chapters", "章目录"),
                "chapter": None,
                "chapter_title": None,
                "status": status,
                "action": _action(status) if nb.get("pending") else "generate",
                "batch": {"no": nb["batch_no"], "start": nb["start"], "end": nb["end"], "range_label": nb["range_label"]},
            }
    return None


def auto_status(project_id: str) -> dict[str, Any]:
    project = projects_svc.get_project(project_id)
    step = next_step(project_id)
    return {"next": step, "all_done": step is None, "project": project, "running": project_id in _running}


def release(project_id: str) -> None:
    _running.discard(project_id)


def prepare_auto(project_id: str, *, auto_confirm: bool = False, max_chapters: int = 1) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except projects_svc.ProjectError as exc:
        raise AutoError(exc.status_code, exc.detail) from exc
    if isinstance(max_chapters, bool) or not isinstance(max_chapters, int) or max_chapters < 1 or max_chapters > MAX_CHAPTERS_LIMIT:
        raise AutoError(422, f"本次最多完成章节数需在 1–{MAX_CHAPTERS_LIMIT} 之间")
    if project_id in _running:
        raise AutoError(409, "该作品正在一键推进中，请稍候")
    step = next_step(project_id)
    if step is None:
        raise AutoError(409, "全书章节都已定稿，没有可推进的步骤了")
    if step["action"] == "blocked":
        raise AutoError(409, f"{_step_label(step)}上一版未通过门控，请先到对应页面重新生成或手动编辑补齐")
    if step["action"] == "needs_human":
        raise AutoError(409, f"{_step_label(step)}连续 3 次未通过门控，已熔断，需要人工编辑补齐")
    if step["action"] == "busy":
        raise AutoError(409, f"{_step_label(step)}正在生成中，请稍候")
    _running.add(project_id)
    max_steps = max(40, max_chapters * 6 + 10)
    return {"project_id": project_id, "auto_confirm": bool(auto_confirm), "max_chapters": max_chapters, "next": step, "max_steps": max_steps}


def _confirm(project_id: str, step: dict[str, Any]) -> None:
    if step["kind"] == "stage":
        pipe.confirm_stage(project_id, step["stage"])
    else:
        ch_svc.confirm_stage(project_id, step["chapter"], step["stage"])


async def run_auto(prep: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    project_id: str = prep["project_id"]
    auto_confirm: bool = prep["auto_confirm"]
    max_chapters: int = prep["max_chapters"]
    max_steps: int = prep["max_steps"]

    finalized_this_run = 0
    steps_done = 0
    stop_reason = "max_steps"
    stop_message = "已达到本次推进的步数上限，稍后再点一次可继续"

    yield {
        "event": "meta",
        "data": {"project_id": project_id, "auto_confirm": auto_confirm, "max_chapters": max_chapters, "next": prep["next"]},
    }

    try:
        while steps_done < max_steps:
            step = next_step(project_id)
            if step is None:
                stop_reason, stop_message = "completed", "全书章节都已定稿，没有可推进的步骤了"
                break
            kind = step["kind"]
            stage = step["stage"]
            chapter = step.get("chapter")
            batch = step.get("batch")
            action = step["action"]
            label = _step_label(step)

            if action == "blocked":
                stop_reason, stop_message = "blocked", f"{label}上一版未通过门控，已停下，请到对应页面重新生成或手动编辑补齐"
                break
            if action == "needs_human":
                stop_reason, stop_message = "needs_human", f"{label}连续 3 次未通过门控，已熔断，需要人工编辑补齐"
                break
            if action == "busy":
                stop_reason, stop_message = "busy", f"{label}正在生成中，请稍候"
                break

            # 已有「待确认」的产物：自动模式下直接确认；否则停在这里
            if action == "await_confirm":
                if not auto_confirm:
                    stop_reason, stop_message = "awaiting_confirm", f"{label}已生成，等待你确认"
                    break
                try:
                    _confirm(project_id, step)
                except Exception as exc:  # noqa: BLE001
                    stop_reason, stop_message = "error", f"确认{label}失败：{_exc_msg(exc)}"
                    break
                steps_done += 1
                yield {"event": "confirmed", "data": {"index": steps_done, "kind": kind, "stage": stage, "name": step["name"], "chapter": chapter, "chapter_title": step.get("chapter_title"), **({"batch": batch} if batch else {})}}
                if kind == "chapter" and stage == "finalize":
                    finalized_this_run += 1
                    proj = projects_svc.get_project(project_id)
                    yield {"event": "chapter_done", "data": {"no": chapter, "title": step.get("chapter_title") or "", "finalized_total": proj.get("chapter_count", 0), "finalized_this_run": finalized_this_run}}
                continue

            # 章节数上限：在准备开新一章 / 排下一批分章规划前检查（避免写完最后一批最后一章还白排下一批）
            if finalized_this_run >= max_chapters and (kind == "chapter" or (kind == "stage" and stage == "plan_chapters")):
                stop_reason, stop_message = "chapters_done", f"本次已完成 {finalized_this_run} 章（上限 {max_chapters} 章），下一处：{label}"
                break

            index = steps_done + 1
            yield {"event": "step_start", "data": {"index": index, "kind": kind, "stage": stage, "name": step["name"], "chapter": chapter, "chapter_title": step.get("chapter_title"), **({"batch": batch} if batch else {})}}

            try:
                if kind == "stage":
                    gen_prep = pipe.prepare_generate(project_id, stage, "next", "")
                else:
                    gen_prep = ch_svc.prepare_generate(project_id, chapter, stage, "next", "")
            except Exception as exc:  # noqa: BLE001
                msg = _exc_msg(exc)
                yield {"event": "step_done", "data": {"index": index, "kind": kind, "stage": stage, "name": step["name"], "chapter": chapter, "chapter_title": step.get("chapter_title"), **({"batch": batch} if batch else {}), "status": "error", "word_count": 0, "gate": None, "message": msg}}
                stop_reason, stop_message = "error", f"{label}无法开始生成：{msg}"
                break

            runner = pipe.run_generation(gen_prep) if kind == "stage" else ch_svc.run_generation(gen_prep)
            outcome: dict[str, Any] | None = None
            gen_error: dict[str, Any] | None = None
            gate: dict[str, Any] | None = None
            try:
                async for ev in runner:
                    etype, data = ev["event"], ev["data"]
                    if etype == "delta":
                        yield {"event": "delta", "data": {"text": data.get("text", ""), "kind": kind, "stage": stage, "chapter": chapter}}
                    elif etype == "thinking":
                        yield {"event": "thinking", "data": {"chars": data.get("chars", 0), "kind": kind, "stage": stage, "chapter": chapter}}
                    elif etype == "gate":
                        gate = data
                        yield {"event": "gate", "data": {**data, "kind": kind, "stage": stage, "chapter": chapter}}
                    elif etype == "done":
                        outcome = data
                    elif etype == "error":
                        gen_error = data
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                gen_error = {"code": "INTERNAL_ERROR", "message": str(exc)}

            if gen_error is not None:
                msg = str(gen_error.get("message") or "生成失败")
                yield {"event": "step_done", "data": {"index": index, "kind": kind, "stage": stage, "name": step["name"], "chapter": chapter, "chapter_title": step.get("chapter_title"), **({"batch": batch} if batch else {}), "status": "error", "word_count": 0, "gate": gate, "message": msg}}
                stop_reason, stop_message = "error", f"{label}生成失败：{msg}"
                break

            artifact = (outcome or {}).get("artifact") or {}
            status = str(artifact.get("status") or "awaiting_confirm")
            word_count = int(artifact.get("word_count") or 0)
            yield {"event": "step_done", "data": {"index": index, "kind": kind, "stage": stage, "name": step["name"], "chapter": chapter, "chapter_title": step.get("chapter_title"), **({"batch": batch} if batch else {}), "status": status, "word_count": word_count, "gate": gate}}
            steps_done += 1

            if status == "blocked":
                stop_reason, stop_message = "blocked", str((gate or {}).get("message") or f"{label}被门控拦截")
                break
            if status == "needs_human":
                stop_reason, stop_message = "needs_human", str((gate or {}).get("message") or f"{label}连续 3 次未通过门控，已熔断，需要人工编辑补齐")
                break
            if not auto_confirm:
                stop_reason, stop_message = "awaiting_confirm", f"{label}已生成，等待你确认"
                break
            try:
                _confirm(project_id, step)
            except Exception as exc:  # noqa: BLE001
                stop_reason, stop_message = "error", f"确认{label}失败：{_exc_msg(exc)}"
                break
            yield {"event": "confirmed", "data": {"index": index, "kind": kind, "stage": stage, "name": step["name"], "chapter": chapter, "chapter_title": step.get("chapter_title"), **({"batch": batch} if batch else {})}}
            if kind == "chapter" and stage == "finalize":
                finalized_this_run += 1
                proj = projects_svc.get_project(project_id)
                yield {"event": "chapter_done", "data": {"no": chapter, "title": step.get("chapter_title") or "", "word_count": word_count, "finalized_total": proj.get("chapter_count", 0), "finalized_this_run": finalized_this_run}}
    finally:
        _running.discard(project_id)

    nxt = next_step(project_id)
    yield {
        "event": "stop",
        "data": {
            "reason": stop_reason,
            "message": stop_message,
            "next": nxt,
            "project": projects_svc.get_project(project_id),
            "steps": steps_done,
            "finalized_this_run": finalized_this_run,
        },
    }
