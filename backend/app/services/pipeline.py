"""流水线引擎（当前开放：构思 idea → 深化构思 concept → 人物种子 character_seed → 分卷架构 plan_volumes → 章目录 plan_chapters）。

真源约定（与 docs/02 §4.1 对齐）：
- 环节产物：``stages/01-idea.md`` … ``stages/05-plan-chapters.md``（Markdown + YAML frontmatter）；确认章目录时另写出 ``stages/06-plan-expectations.md``
- 状态机快照：``.mocore/pipeline.json``（丢失时可由产物 frontmatter 重建）
- 锚点锁定：concept → ``anchors/style.md``；character_seed → ``anchors/characters.md``；
  plan_volumes → ``anchors/mainline.md`` 与 ``anchors/foreshadow.md``
- 门控：G01 深化缺项（concept）；G02 规划缺项（plan_volumes / plan_chapters）
"""
from __future__ import annotations

import asyncio
import copy
import json
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import yaml

from . import llm, model_store
from . import projects as projects_svc
from .model_store import ModelConfigError
from .projects import GENRE_LINES, STAGE_NAMES, STAGES
from .projects import ProjectError as _ProjectError
from .rules import load_rules

STAGE_FILES: dict[str, tuple[str, str]] = {
    "idea": ("01-idea.md", "构思"),
    "concept": ("02-concept.md", "深化构思"),
    "character_seed": ("03-seeds.md", "人物种子"),
    "plan_volumes": ("04-plan-volumes.md", "分卷架构"),
    "plan_chapters": ("05-plan-chapters.md", "章目录"),
}
IMPLEMENTED_STAGES = tuple(STAGE_FILES)

# 各环节生成时需要附上的「已确认前置产物」
CONTEXT_SOURCES: dict[str, tuple[str, ...]] = {
    "concept": ("idea",),
    "character_seed": ("concept",),
    "plan_volumes": ("concept", "character_seed"),
    "plan_chapters": ("concept", "character_seed", "plan_volumes"),
}

# 各环节采样温度（规划类更稳，构思类更放）
TEMPERATURES: dict[str, float] = {
    "idea": 0.8,
    "concept": 0.7,
    "character_seed": 0.7,
    "plan_volumes": 0.6,
    "plan_chapters": 0.6,
}

ANCHOR_KINDS = ("style", "characters", "mainline", "foreshadow")

# 正在生成的 (project_id, stage)，防止同一环节并发重复调用模型
_active: set[str] = set()


class PipelineError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "PIPELINE_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _wrap(exc: ProjectError) -> PipelineError:
    return PipelineError(exc.status_code, exc.detail)


# ------------------------------------------------------------------ helpers


def _artifact_path(project_id: str, stage: str) -> Path:
    return projects_svc.project_dir(project_id) / "stages" / STAGE_FILES[stage][0]


def _word_count(text: str) -> int:
    return len(re.sub(r"\s+", "", text or ""))


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            try:
                meta = yaml.safe_load(text[4:end]) or {}
            except yaml.YAMLError:
                meta = {}
            if isinstance(meta, dict):
                return meta, text[end + 5 :].lstrip("\n")
    return {}, text


def _read_artifact_raw(project_id: str, stage: str) -> dict[str, Any] | None:
    path = _artifact_path(project_id, stage)
    if not path.is_file():
        return None
    try:
        meta, body = _parse_frontmatter(path.read_text("utf-8"))
    except OSError:
        return None
    return {"meta": meta, "content": body.rstrip("\n")}


def _write_artifact(project_id: str, stage: str, body: str, meta: dict[str, Any]) -> None:
    path = _artifact_path(project_id, stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    fm: dict[str, Any] = {"stage": stage, "title": STAGE_FILES[stage][1]}
    for key, value in meta.items():
        if key not in fm:
            fm[key] = value
    text = "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, width=1000) + "---\n\n" + body.strip() + "\n"
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


# -------------------------------------------------------------------- state


def _state_path(project_id: str) -> Path:
    return projects_svc.project_dir(project_id) / ".mocore" / "pipeline.json"


def _default_state() -> dict[str, Any]:
    return {"version": 1, "stages": {sid: {"status": "pending"} for sid in STAGES}, "chapters": {}}


def _save_state(project_id: str, state: dict[str, Any]) -> None:
    path = _state_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _load_state(project_id: str) -> dict[str, Any]:
    path = _state_path(project_id)
    data = _default_state()
    if path.is_file():
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("stages"), dict):
            for sid in STAGES:
                if isinstance(raw["stages"].get(sid), dict):
                    data["stages"][sid] = raw["stages"][sid]
        if isinstance(raw, dict) and isinstance(raw.get("chapters"), dict):
            data["chapters"] = raw["chapters"]

    changed = False
    for stage in IMPLEMENTED_STAGES:
        cur = data["stages"][stage]
        art = _read_artifact_raw(project_id, stage)
        status = cur.get("status")
        art_status = art["meta"].get("status") if art else None
        art_status = art_status if art_status in ("awaiting_confirm", "blocked", "confirmed") else "awaiting_confirm"
        if status == "generating":
            # 上次进程中断 / 客户端断线留下的「生成中」
            if art:
                cur["status"] = art_status
                cur["rev"] = int(art["meta"].get("rev") or cur.get("rev") or 1)
                cur["updated_at"] = art["meta"].get("updated_at")
                cur["model"] = art["meta"].get("model")
            else:
                cur["status"] = "pending"
            cur["error"] = None
            changed = True
        elif art and status in (None, "pending"):
            cur["status"] = art_status
            cur["rev"] = int(art["meta"].get("rev") or 1)
            cur["updated_at"] = art["meta"].get("updated_at")
            cur["model"] = art["meta"].get("model")
            changed = True
    if changed:
        _save_state(project_id, data)
    return data


# ------------------------------------------------------------------ gate G01


def _check_g01(content: str) -> dict[str, Any]:
    """深化缺项门控：5 个必填二级小节缺一不可。"""
    headings = [ln.strip() for ln in content.splitlines() if ln.lstrip().startswith("#")]
    checks: list[tuple[str, Any]] = [
        ("故事核四问", lambda h: "故事核" in h and "四" in h),
        ("红海检测", lambda h: "红海" in h),
        ("书名与简介", lambda h: "书名" in h),
        ("前三章方向", lambda h: "前三章" in h),
        ("文风锚定卡", lambda h: "文风" in h),
    ]
    missing = [label for label, fn in checks if not any(fn(h) for h in headings)]
    if _word_count(content) < 200 and "内容过短" not in missing:
        missing.append("内容过短（不足 200 字）")
    if missing:
        return {
            "id": "G01",
            "name": "深化缺项",
            "ok": False,
            "missing": missing,
            "message": f"深化产物缺少必填小节：{'、'.join(missing)}。已停留在本环节，可以补全后重新生成。",
        }
    return {"id": "G01", "name": "深化缺项", "ok": True, "missing": [], "message": "G01 通过：深化必填小节齐全"}


def _headings(content: str) -> list[str]:
    return [ln.strip() for ln in content.splitlines() if ln.lstrip().startswith("#")]


def _check_g02_volumes(content: str) -> dict[str, Any]:
    """规划缺项门控（分卷架构）：分卷总览 / 每卷目标 / 卷末高潮 / 主线方向 / 伏笔边界 / 卷级期待清单（≤ 5 行），正文 ≥ 300 字。"""
    headings = _headings(content)
    checks: list[tuple[str, Any]] = [
        ("分卷总览", lambda h: "分卷" in h or "卷目" in h),
        ("每卷目标", lambda h: "每卷" in h or "各卷" in h or "卷目标" in h),
        ("卷末高潮", lambda h: "高潮" in h),
        ("主线方向", lambda h: "主线" in h),
        ("伏笔边界", lambda h: "伏笔" in h),
        ("卷级期待清单", lambda h: "期待" in h),
    ]
    missing = [label for label, fn in checks if not any(fn(h) for h in headings)]
    exp = _extract_heading_section(content, lambda h: h.startswith("#") and "期待" in h)
    exp_lines = [ln for ln in exp.splitlines() if re.sub(r"^[\s\-\*\u2022\d.、:：)）]+", "", ln).strip()]
    if exp and not exp_lines:
        missing.append("卷级期待清单为空")
    if exp and len(exp_lines) > 5:
        missing.append(f"卷级期待清单超过 5 行（当前 {len(exp_lines)} 行）")
    if _word_count(content) < 300:
        missing.append("内容过短（不足 300 字）")
    if missing:
        return {
            "id": "G02",
            "name": "规划缺项",
            "ok": False,
            "missing": missing,
            "message": f"分卷架构缺少必填小节或不符合要求：{'、'.join(missing)}。已停留在本环节，可以补全后重新生成。",
        }
    return {"id": "G02", "name": "规划缺项", "ok": True, "missing": [], "message": "G02 通过：分卷架构必填小节齐全，卷级期待清单不超过 5 行"}


def _check_g02_chapters(content: str) -> dict[str, Any]:
    """规划缺项门控（章目录）：章目录 / 看点分布 / 卷级期待清单（≤ 5 行），正文 ≥ 400 字。"""
    headings = _headings(content)
    checks: list[tuple[str, Any]] = [
        ("章目录", lambda h: "章目录" in h or "章节" in h),
        ("看点分布", lambda h: "看点" in h),
        ("卷级期待清单", lambda h: "期待" in h),
    ]
    missing = [label for label, fn in checks if not any(fn(h) for h in headings)]
    if _word_count(content) < 400:
        missing.append("内容过短（不足 400 字）")
    exp = _extract_heading_section(content, lambda h: h.startswith("#") and "期待" in h)
    exp_lines = [ln for ln in exp.splitlines() if re.sub(r"^[\s\-\*\u2022\d.、:：)）]+", "", ln).strip()]
    if exp and len(exp_lines) > 5:
        missing.append(f"卷级期待清单超过 5 行（当前 {len(exp_lines)} 行）")
    if missing:
        return {
            "id": "G02",
            "name": "规划缺项",
            "ok": False,
            "missing": missing,
            "message": f"章目录缺少必填小节或不符合要求：{'、'.join(missing)}。已停留在本环节，可以补全后重新生成。",
        }
    return {"id": "G02", "name": "规划缺项", "ok": True, "missing": [], "message": "G02 通过：章目录必填小节齐全，卷级期待清单不超过 5 行"}


def _check_gate(stage: str, content: str) -> dict[str, Any] | None:
    """按环节分派门控；返回 None 表示本环节没有程序门控。"""
    if stage == "concept":
        return _check_g01(content)
    if stage == "plan_volumes":
        return _check_g02_volumes(content)
    if stage == "plan_chapters":
        return _check_g02_chapters(content)
    return None


def _extract_heading_section(content: str, predicate: Any) -> str:
    lines = content.splitlines()
    start = None
    for i, line in enumerate(lines):
        if predicate(line.strip()):
            start = i + 1
            break
    if start is None:
        return ""
    out: list[str] = []
    for line in lines[start:]:
        if re.match(r"^#{1,2}\s", line.strip()):
            break
        out.append(line)
    return "\n".join(out).strip()


def _sections_matching(content: str, predicate: Any) -> str:
    """抽取所有匹配 predicate 的一/二级标题及其正文（用于多小节合并成一份锚点）。"""
    out: list[str] = []
    keep = False
    for line in content.splitlines():
        stripped = line.strip()
        if re.match(r"^#{1,2}\s", stripped):
            keep = bool(predicate(stripped))
        if keep:
            out.append(line)
    return "\n".join(out).strip()


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _write_anchor(project_id: str, kind: str, source: str, body: str, now: str) -> None:
    """把一段锚点正文写成 ``anchors/<kind>.md``（带 kind / source / locked_at / rev 头信息）。"""
    if not body.strip():
        return
    fm = {"kind": kind, "source": source, "locked_at": now, "rev": 1}
    text = "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, width=1000) + "---\n\n" + body.strip() + "\n"
    _write_text_atomic(projects_svc.project_dir(project_id) / "anchors" / f"{kind}.md", text)


def _lock_style_anchor(project_id: str, content: str, now: str) -> None:
    section = _extract_heading_section(content, lambda h: h.startswith("#") and "文风" in h)
    _write_anchor(project_id, "style", "concept", section, now)


def _write_plan_expectations(project_id: str, content: str, now: str, source: str = "plan_volumes") -> None:
    """确认分卷架构时，把「卷级期待清单」单独写成 stages/06-plan-expectations.md（旧版章目录确认时也会补写）。"""
    section = _extract_heading_section(content, lambda h: h.startswith("#") and "期待" in h)
    if not section:
        return
    fm = {
        "stage": "plan_expectations",
        "title": "卷级期待清单",
        "status": "confirmed",
        "source": source,
        "updated_at": now,
        "word_count": _word_count(section),
    }
    text = "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, width=1000) + "---\n\n" + section + "\n"
    _write_text_atomic(projects_svc.project_dir(project_id) / "stages" / "06-plan-expectations.md", text)


def _lock_anchors_for(project_id: str, stage: str, content: str, now: str) -> None:
    """环节确认时锁定对应锚点（只有确认才会写 anchors/，待确认或修改意见重做不碰锚点）。"""
    if stage == "concept":
        _lock_style_anchor(project_id, content, now)
    elif stage == "character_seed":
        body = _sections_matching(content, lambda h: h.startswith("#") and ("主角" in h or "配角" in h))
        _write_anchor(project_id, "characters", "character_seed", body or content, now)
    elif stage == "plan_volumes":
        mainline = _extract_heading_section(content, lambda h: h.startswith("#") and "主线" in h)
        foreshadow = _extract_heading_section(content, lambda h: h.startswith("#") and "伏笔" in h)
        _write_anchor(project_id, "mainline", "plan_volumes", mainline, now)
        _write_anchor(project_id, "foreshadow", "plan_volumes", foreshadow, now)
        _write_plan_expectations(project_id, content, now, source="plan_volumes")
    elif stage == "plan_chapters":
        # 兼容旧版全书章目录（legacy）：期待清单仍从旧章目录产物里抽一次
        _write_plan_expectations(project_id, content, now, source="plan_chapters")
        # 解析章目录，生成章节索引（.mocore/chapters.json），供章节工作区逐章推进
        from . import chapters as chapters_svc

        chapters_svc.sync_index(project_id)


# -------------------------------------------------------------- read outputs


def get_artifact(project_id: str, stage: str) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in STAGES:
        raise PipelineError(404, "环节不存在")
    if stage not in STAGE_FILES:
        raise PipelineError(422, f"「{STAGE_NAMES.get(stage, stage)}」环节将在后续版本开放")
    state = _load_state(project_id)
    cur = state["stages"][stage]
    raw = _read_artifact_raw(project_id, stage)
    title = STAGE_FILES[stage][1]
    if raw is None:
        out = {
            "stage": stage,
            "title": title,
            "exists": False,
            "status": cur.get("status", "pending"),
            "content": None,
            "word_count": 0,
            "rev": 0,
            "model": None,
            "updated_at": None,
            "gate": cur.get("gate"),
            "error": cur.get("error"),
        }
    else:
        meta = raw["meta"]
        out = {
            "stage": stage,
            "title": title,
            "exists": True,
            "status": cur.get("status"),
            "content": raw["content"],
            "word_count": _word_count(raw["content"]),
            "rev": int(meta.get("rev") or cur.get("rev") or 1),
            "model": meta.get("model") or cur.get("model"),
            "updated_at": meta.get("updated_at") or cur.get("updated_at"),
            "gate": cur.get("gate"),
            "error": cur.get("error"),
        }
        if stage == "plan_chapters" and meta.get("start_chapter") is not None:
            try:
                out["batch"] = {
                    "no": int(meta.get("batch_no") or 1),
                    "start": int(meta["start_chapter"]),
                    "end": int(meta["end_chapter"]),
                    "range_label": meta.get("range_label") or f"第 {int(meta['start_chapter'])}–{int(meta['end_chapter'])} 章",
                }
            except (TypeError, ValueError):
                pass
    return out


def get_pipeline(project_id: str) -> dict[str, Any]:
    try:
        project = projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    state = _load_state(project_id)
    current = project.get("current_stage") or "idea"
    stages: list[dict[str, Any]] = []
    for idx, sid in enumerate(STAGES):
        st = state["stages"][sid]
        implemented = sid in STAGE_FILES
        entry: dict[str, Any] = {
            "id": sid,
            "name": STAGE_NAMES[sid],
            "order": idx,
            "scope": "book" if sid in ("idea", "concept", "character_seed", "plan_volumes", "plan_chapters") else "chapter",
            "implemented": implemented,
            "status": st.get("status", "pending"),
            "rev": st.get("rev"),
            "model": st.get("model"),
            "updated_at": st.get("updated_at"),
            "confirmed_at": st.get("confirmed_at"),
            "gate": st.get("gate"),
            "error": st.get("error"),
            "has_artifact": bool(implemented and _artifact_path(project_id, sid).is_file()),
            "is_current": sid == current,
        }
        if sid == "plan_chapters":
            art = _read_artifact_raw(project_id, "plan_chapters") if entry["has_artifact"] else None
            if art is not None and art["meta"].get("start_chapter") is not None:
                try:
                    entry["batch"] = {
                        "no": int(art["meta"].get("batch_no") or 1),
                        "start": int(art["meta"]["start_chapter"]),
                        "end": int(art["meta"]["end_chapter"]),
                        "range_label": art["meta"].get("range_label")
                        or f"第 {int(art['meta']['start_chapter'])}–{int(art['meta']['end_chapter'])} 章",
                    }
                except (KeyError, TypeError, ValueError):
                    pass
        stages.append(entry)
    anchors = {
        kind: (projects_svc.project_dir(project_id) / "anchors" / f"{kind}.md").is_file() for kind in ANCHOR_KINDS
    }
    return {"project_id": project_id, "current_stage": current, "stages": stages, "anchors": anchors}


# --------------------------------------------------------------- generation


def _restore_after_failure(project_id: str, stage: str, prev_snapshot: dict[str, Any], error_msg: str | None) -> None:
    try:
        state = _load_state(project_id)
        restored = copy.deepcopy(prev_snapshot)
        restored["error"] = error_msg
        state["stages"][stage] = restored
        _save_state(project_id, state)
    except Exception:  # noqa: BLE001 — 回滚失败不掩盖原始错误
        pass


def _record_usage(project_id: str, prep: dict[str, Any], usage: dict[str, Any], elapsed_ms: int, finish_reason: str, wc: int) -> None:
    path = projects_svc.project_dir(project_id) / ".mocore" / "usage.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": projects_svc._now(),
        "project_id": project_id,
        "stage": prep["stage"],
        "action": prep["action"],
        "provider": prep["provider"].get("id"),
        "model": prep["model_id"],
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "elapsed_ms": elapsed_ms,
        "finish_reason": finish_reason,
        "word_count": wc,
    }
    try:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def prepare_generate(project_id: str, stage: str, action: str, message: str) -> dict[str, Any]:
    """生成前的全部校验与上下文装配（同步、可抛 PipelineError）；成功后占住并发锁。"""
    try:
        project = projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in STAGES:
        raise PipelineError(404, "环节不存在")
    if stage not in STAGE_FILES:
        raise PipelineError(422, f"「{STAGE_NAMES.get(stage, stage)}」环节将在后续版本开放；当前已开放「构思 → 深化构思 → 人物种子 → 分卷架构 → 章目录」。")
    if stage == "plan_chapters":
        from . import chapter_plans

        if chapter_plans.detect_mode(project_id) == "rolling":
            return chapter_plans.prepare_generate(project_id, action, message)

    key = f"{project_id}:{stage}"
    state = _load_state(project_id)
    cur = state["stages"][stage]
    if key in _active or cur.get("status") == "generating":
        raise PipelineError(409, "该环节正在生成中，请稍候")
    if cur.get("status") == "confirmed":
        raise PipelineError(409, "该环节已确认；如需重做，请等待回退功能开放")
    # 前置环节：最近一个已开放的前序环节必须已确认，才允许生成当前环节
    idx = STAGES.index(stage)
    for prev in reversed(STAGES[:idx]):
        if prev in STAGE_FILES:
            if state["stages"][prev].get("status") != "confirmed":
                raise PipelineError(409, f"请先确认「{STAGE_NAMES[prev]}」环节，再开始{STAGE_NAMES[stage]}")
            break

    message = (message or "").strip()
    if action == "revise" and not message:
        raise PipelineError(422, "请先写下修改意见，再让模型重做")
    act = "revise" if message else "next"

    prev_raw = _read_artifact_raw(project_id, stage)
    if act == "revise" and prev_raw is None:
        act = "next"

    try:
        provider, model_id, model_meta = model_store.resolve_task_route(stage)
    except ModelConfigError as exc:
        raise PipelineError(409, exc.message, code=exc.code) from exc

    genre_line = str(project.get("genre_line") or "shuang-gan")
    line_name = GENRE_LINES.get(genre_line, {}).get("name", genre_line)
    rules_text, rule_names = load_rules(stage, genre_line)
    system = rules_text or "你是墨核 MoCore 的长篇网文策划编辑，擅长把一句话脑洞变成可执行的选题判断。"

    user_parts: list[str] = [
        "## 本书信息",
        f"- 书名：{project.get('name') or '未定'}",
        f"- 线路：{line_name}（{genre_line}）",
        f"- 一句话脑洞：{project.get('idea') or '（未填写）'}",
    ]
    for src in CONTEXT_SOURCES.get(stage, ()):
        src_raw = _read_artifact_raw(project_id, src)
        if src_raw:
            stem = STAGE_FILES[src][0].removesuffix(".md")
            user_parts += ["", f"## 已确认的{STAGE_FILES[src][1]}（{stem}）", src_raw["content"].strip()]

    if act == "revise" and prev_raw is not None:
        user_parts += [
            "",
            "## 当前产物（上一版）",
            prev_raw["content"].strip(),
            "",
            "## 作者修改意见",
            message,
            "",
            "请按修改意见重做本环节产物：保留仍然成立的内容并改进，直接输出完整的新版 Markdown 正文（不要输出 diff，不要解释你改了什么）。",
        ]
    else:
        gate = cur.get("gate") or {}
        if cur.get("status") == "blocked" and gate.get("missing"):
            user_parts += ["", f"注意：上一版缺少以下必填小节：{'、'.join(gate['missing'])}。这次务必按输出格式补齐全部必填小节。"]
        user_parts += ["", f"请开始「{STAGE_NAMES[stage]}」环节，直接输出 Markdown 正文。"]

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(user_parts)},
    ]
    max_tokens = llm.completion_max_tokens(provider, model_meta, cap=8192, unknown=4096)

    _active.add(key)
    return {
        "project_id": project_id,
        "stage": stage,
        "action": act,
        "message": message,
        "project": project,
        "state": state,
        "prev_status": cur.get("status", "pending"),
        "prev_rev": int(cur.get("rev") or 0),
        "provider": provider,
        "model_id": model_id,
        "model_meta": model_meta,
        "messages": messages,
        "temperature": TEMPERATURES.get(stage, 0.7),
        "max_tokens": max_tokens,
        "rule_names": rule_names,
    }


async def run_generation(prep: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    """执行一次生成，产出 SSE 事件字典（event/data）。"""
    if prep.get("kind") == "chapter_batch":
        from . import chapter_plans

        async for event in chapter_plans.run_generation(prep):
            yield event
        return
    project_id: str = prep["project_id"]
    stage: str = prep["stage"]
    key = f"{project_id}:{stage}"
    next_rev = prep["prev_rev"] + 1
    state = prep["state"]
    prev_snapshot = copy.deepcopy(state["stages"][stage])
    cur = state["stages"][stage]
    model_ref = {"provider": prep["provider"].get("id"), "model": prep["model_id"]}
    cur.update(
        {
            "status": "generating",
            "rev": next_rev,
            "model": model_ref,
            "updated_at": projects_svc._now(),
            "error": None,
        }
    )
    try:
        _save_state(project_id, state)
    except OSError:
        _active.discard(key)
        raise

    yield {
        "event": "meta",
        "data": {
            "stage": stage,
            "title": STAGE_NAMES[stage],
            "rev": next_rev,
            "action": prep["action"],
            "provider": prep["provider"].get("id"),
            "provider_name": prep["provider"].get("name"),
            "model": prep["model_id"],
            "rules": prep["rule_names"],
        },
    }

    buf: list[str] = []
    thinking_chars = 0
    usage: dict[str, Any] = {}
    finish_reason = "stop"
    started = time.monotonic()
    try:
        async for ev in llm.stream_chat(
            prep["provider"],
            prep["model_meta"],
            prep["messages"],
            temperature=prep["temperature"],
            max_tokens=prep["max_tokens"],
        ):
            etype = ev.get("type")
            if etype == "thinking":
                thinking_chars += len(ev.get("text") or "")
                yield {"event": "thinking", "data": {"chars": thinking_chars}}
            elif etype == "delta":
                text = ev.get("text") or ""
                if text:
                    buf.append(text)
                    yield {"event": "delta", "data": {"text": text}}
            elif etype == "done":
                finish_reason = ev.get("finish_reason") or "stop"
                usage = ev.get("usage") or {}

        content = "".join(buf).strip()
        if not content:
            raise llm.LLMError(llm.empty_output_message(finish_reason, thinking_chars), code="EMPTY_OUTPUT")

        gate = _check_gate(stage, content)
        status = "blocked" if (gate and not gate.get("ok")) else "awaiting_confirm"
        done_at = projects_svc._now()
        wc = _word_count(content)
        meta: dict[str, Any] = {
            "status": status,
            "rev": next_rev,
            "model": model_ref,
            "updated_at": done_at,
            "word_count": wc,
        }
        if finish_reason == "length":
            meta["truncated"] = True
        _write_artifact(project_id, stage, content, meta)

        cur.update(
            {
                "status": status,
                "rev": next_rev,
                "model": model_ref,
                "updated_at": done_at,
                "gate": gate,
                "error": None,
                "confirmed_at": None,
            }
        )
        _save_state(project_id, state)
        _record_usage(project_id, prep, usage, int((time.monotonic() - started) * 1000), finish_reason, wc)
        try:
            project = projects_svc.load_project(project_id)
            project["updated_at"] = done_at
            projects_svc.save_project(project_id, project)
        except ProjectError:
            pass

        if gate:
            yield {"event": "gate", "data": gate}
        yield {"event": "done", "data": {"artifact": get_artifact(project_id, stage), "pipeline": get_pipeline(project_id)}}
    except asyncio.CancelledError:
        _restore_after_failure(project_id, stage, prev_snapshot, "已停止生成")
        raise
    except llm.LLMError as exc:
        _restore_after_failure(project_id, stage, prev_snapshot, exc.message)
        yield {"event": "error", "data": {"code": exc.code, "message": exc.message}}
    except Exception as exc:  # noqa: BLE001
        _restore_after_failure(project_id, stage, prev_snapshot, str(exc))
        yield {"event": "error", "data": {"code": "INTERNAL_ERROR", "message": f"生成失败：{exc}"}}
    finally:
        _active.discard(key)


# ------------------------------------------------------------ confirm / edit


def confirm_stage(project_id: str, stage: str) -> dict[str, Any]:
    try:
        project = projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in STAGES:
        raise PipelineError(404, "环节不存在")
    if stage not in STAGE_FILES:
        raise PipelineError(422, f"「{STAGE_NAMES.get(stage, stage)}」环节将在后续版本开放")
    if stage == "plan_chapters":
        from . import chapter_plans

        if chapter_plans.detect_mode(project_id) == "rolling":
            return chapter_plans.confirm(project_id)

    state = _load_state(project_id)
    cur = state["stages"][stage]
    if f"{project_id}:{stage}" in _active or cur.get("status") == "generating":
        raise PipelineError(409, "正在生成中，请稍候")
    if cur.get("status") != "awaiting_confirm":
        raise PipelineError(409, "只有「待确认」的环节可以确认")
    raw = _read_artifact_raw(project_id, stage)
    if raw is None:
        raise PipelineError(409, "环节产物不存在，请先生成")

    now = projects_svc._now()
    meta = {k: v for k, v in raw["meta"].items() if k not in ("stage", "title")}
    meta.update({"status": "confirmed", "confirmed_at": now})
    _write_artifact(project_id, stage, raw["content"], meta)

    cur.update({"status": "confirmed", "confirmed_at": now, "updated_at": now, "error": None})
    _save_state(project_id, state)

    _lock_anchors_for(project_id, stage, raw["content"], now)

    idx = STAGES.index(stage)
    next_stage = STAGES[idx + 1] if idx + 1 < len(STAGES) else stage
    project["current_stage"] = next_stage
    project["updated_at"] = now
    projects_svc.save_project(project_id, project)
    return {
        "project": projects_svc.get_project(project_id),
        "pipeline": get_pipeline(project_id),
        "artifact": get_artifact(project_id, stage),
    }


def save_manual_edit(project_id: str, stage: str, content: str, rev: int | None = None) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in STAGES:
        raise PipelineError(404, "环节不存在")
    if stage not in STAGE_FILES:
        raise PipelineError(422, f"「{STAGE_NAMES.get(stage, stage)}」环节将在后续版本开放")
    if stage == "plan_chapters":
        from . import chapter_plans

        if chapter_plans.detect_mode(project_id) == "rolling":
            return chapter_plans.save_manual_edit(project_id, content, rev)

    state = _load_state(project_id)
    cur = state["stages"][stage]
    if f"{project_id}:{stage}" in _active or cur.get("status") == "generating":
        raise PipelineError(409, "正在生成中，暂不能编辑")
    raw = _read_artifact_raw(project_id, stage)
    if raw is None:
        raise PipelineError(404, "环节产物不存在，请先生成")
    cur_rev = int(raw["meta"].get("rev") or cur.get("rev") or 1)
    if rev is not None and int(rev) != cur_rev:
        raise PipelineError(409, "产物已被更新，请刷新后再编辑")

    content = (content or "").strip()
    if not content:
        raise PipelineError(422, "内容不能为空")

    now = projects_svc._now()
    new_rev = cur_rev + 1
    gate = _check_gate(stage, content)
    status = cur.get("status")
    if status != "confirmed":
        status = "blocked" if (gate and not gate.get("ok")) else "awaiting_confirm"
    meta = {k: v for k, v in raw["meta"].items() if k not in ("stage", "title")}
    meta.update(
        {
            "status": status,
            "rev": new_rev,
            "updated_at": now,
            "word_count": _word_count(content),
            "edited": "manual",
        }
    )
    _write_artifact(project_id, stage, content, meta)

    cur.update({"status": status, "rev": new_rev, "updated_at": now, "gate": gate, "error": None})
    _save_state(project_id, state)
    return get_artifact(project_id, stage)
