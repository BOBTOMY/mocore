"""章节流水线（章框架 → 初稿 → 审查 → 定稿）。

真源约定：
- 章节索引：``.mocore/chapters.json``（确认「章目录」时从 ``stages/05-plan-chapters.md`` 解析生成）
- 章节目录：``chapters/0037-灶火/{frame.md, draft.md, review.md, final.md, meta.yaml}``
- 章节状态：``.mocore/pipeline.json`` 的 ``chapters`` 字段（按章号分组，四个环节各自的状态）
- 门控：G03 初稿前置硬门、G04 框架错章、G05 空壳框架、G06 薄章、G09 钩子重复（软）、G08 熔断、G11 字数达标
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

from . import ledger as ledger_svc
from . import llm, model_store
from . import pipeline as pipe
from . import projects as projects_svc
from .model_store import ModelConfigError
from .projects import GENRE_LINES, STAGE_NAMES
from .projects import ProjectError as _ProjectError
from .rules import load_rules

CHAPTER_STAGES: tuple[str, ...] = ("chapter_frame", "draft", "review", "finalize")
CHAPTER_FILES: dict[str, tuple[str, str]] = {
    "chapter_frame": ("frame.md", "章框架"),
    "draft": ("draft.md", "初稿"),
    "review": ("review.md", "审查"),
    "finalize": ("final.md", "定稿"),
}
NEXT_STAGE: dict[str, str | None] = {
    "chapter_frame": "draft",
    "draft": "review",
    "review": "finalize",
    "finalize": None,
}
TEMPERATURES: dict[str, float] = {
    "chapter_frame": 0.7,
    "draft": 0.95,
    "review": 0.3,
    "finalize": 0.6,
}
MAX_TOKENS: dict[str, int] = {"chapter_frame": 4096, "review": 4096}
# G06 薄章：各线路初稿字数下限（PRD §6.2）
DRAFT_MIN_WORDS: dict[str, int] = {"shuang-gan": 1800, "zhi-gan": 2500, "qing-gan": 2200}

# 正在生成的 (project_id, chapter_no, stage)
_active: set[str] = set()


class ChapterError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "CHAPTER_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _wrap(exc: _ProjectError) -> ChapterError:
    return ChapterError(exc.status_code, exc.detail)


def _now() -> str:
    return projects_svc._now()


def _word_count(text: str) -> int:
    return pipe._word_count(text)


# ------------------------------------------------------------ chapter index


def _index_path(project_id: str) -> Path:
    return projects_svc.project_dir(project_id) / ".mocore" / "chapters.json"


_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_to_int(s: str) -> int:
    s = s.strip()
    if s.isdigit():
        return int(s)
    if "十" in s:
        head, _, tail = s.partition("十")
        tens = _CN_DIGITS.get(head, 1) if head else 1
        ones = _CN_DIGITS.get(tail, 0) if tail else 0
        return tens * 10 + ones
    if "百" in s:
        head, _, tail = s.partition("百")
        hundreds = _CN_DIGITS.get(head, 1) if head else 1
        return hundreds * 100 + (_cn_to_int(tail) if tail else 0)
    return _CN_DIGITS.get(s, 0)


_VOLUME_RE = re.compile(r"^[#*\s]*第\s*([一二三四五六七八九十百零两\d]+)\s*卷")
_CHAPTER_RE = re.compile(r"^(?:[-*]\s*)?第\s*(\d+)\s*章[\s：:·\-]*(.*)$")


def parse_chapter_index(md: str) -> list[dict[str, Any]]:
    """从章目录 Markdown 里解析出章节索引：第 N 章 标题｜看点｜钩子。"""
    items: list[dict[str, Any]] = []
    seen: set[int] = set()
    volume = 1
    for raw in (md or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _CHAPTER_RE.match(line)
        if m:
            no = int(m.group(1))
            if no <= 0 or no in seen:
                continue
            rest = m.group(2).strip().strip("*").strip()
            parts = [p.strip().strip("*").strip() for p in re.split(r"[｜|]", rest)]
            title = (parts[0] if parts else "").strip() or f"第{no}章"
            point = parts[1] if len(parts) > 1 else ""
            hook = re.sub(r"[（(].*?[）)]", "", parts[2]).strip() if len(parts) > 2 else ""
            seen.add(no)
            items.append({"no": no, "title": title, "volume": volume, "point": point, "hook": hook, "dir": None})
            continue
        vm = _VOLUME_RE.match(line)
        if vm and not line.startswith("|"):
            # 形如「### 第一卷 灶火重燃」或「第一卷（第 1–30 章）：」的卷标题行
            vol = _cn_to_int(vm.group(1))
            if vol > 0:
                volume = vol
    items.sort(key=lambda x: x["no"])
    return items


def _load_index_raw(project_id: str) -> list[dict[str, Any]]:
    path = _index_path(project_id)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("items") if isinstance(raw, dict) else None
    return items if isinstance(items, list) else []


def _save_index(project_id: str, items: list[dict[str, Any]]) -> None:
    path = _index_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "items": items}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def sync_index(project_id: str) -> list[dict[str, Any]]:
    """按最新的 05-plan-chapters.md 重建章节索引；保留已有条目的 dir 等运行态字段。"""
    raw = pipe._read_artifact_raw(project_id, "plan_chapters")
    parsed = parse_chapter_index(raw["content"] if raw else "")
    existing = {int(x["no"]): x for x in _load_index_raw(project_id) if isinstance(x, dict) and isinstance(x.get("no"), int)}
    merged: list[dict[str, Any]] = []
    for item in parsed:
        old = existing.get(item["no"]) or {}
        merged.append({**item, "dir": old.get("dir")})
    if merged:
        _save_index(project_id, merged)
        return merged
    return _load_index_raw(project_id)


def get_index(project_id: str) -> list[dict[str, Any]]:
    items = _load_index_raw(project_id)
    if items:
        return items
    raw = pipe._read_artifact_raw(project_id, "plan_chapters")
    if raw is None:
        return []
    return sync_index(project_id)


def _find_item(project_id: str, no: int) -> dict[str, Any]:
    for item in get_index(project_id):
        if int(item.get("no", 0)) == no:
            return item
    raise ChapterError(404, f"章节不存在：第 {no} 章不在章目录里")


def _slug(title: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "", title or "")
    return (s[:20] or "chapter").strip("-_") or "chapter"


def _chapter_dir(project_id: str, item: dict[str, Any]) -> Path:
    base = projects_svc.project_dir(project_id) / "chapters"
    d = item.get("dir")
    return base / d if d else (base / f"{int(item['no']):04d}-{_slug(item.get('title', ''))}")


def _ensure_chapter_dir(project_id: str, item: dict[str, Any]) -> Path:
    path = _chapter_dir(project_id, item)
    path.mkdir(parents=True, exist_ok=True)
    if not item.get("dir"):
        item["dir"] = path.name
        items = get_index(project_id)
        for x in items:
            if int(x.get("no", 0)) == int(item["no"]):
                x["dir"] = item["dir"]
        _save_index(project_id, items)
    return path


def _artifact_path(project_id: str, item: dict[str, Any], stage: str) -> Path | None:
    if not item.get("dir"):
        return None
    return projects_svc.project_dir(project_id) / "chapters" / item["dir"] / CHAPTER_FILES[stage][0]


def _read_artifact_raw(project_id: str, item: dict[str, Any], stage: str) -> dict[str, Any] | None:
    path = _artifact_path(project_id, item, stage)
    if path is None or not path.is_file():
        return None
    try:
        meta, body = pipe._parse_frontmatter(path.read_text("utf-8"))
    except OSError:
        return None
    return {"meta": meta, "content": body.rstrip("\n")}


def _write_artifact(project_id: str, item: dict[str, Any], stage: str, body: str, meta: dict[str, Any]) -> None:
    path = _ensure_chapter_dir(project_id, item) / CHAPTER_FILES[stage][0]
    fm: dict[str, Any] = {"stage": stage, "chapter_no": int(item["no"]), "title": item.get("title") or ""}
    for key, value in meta.items():
        if key not in fm:
            fm[key] = value
    text = "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, width=1000) + "---\n\n" + body.strip() + "\n"
    pipe._write_text_atomic(path, text)


def _write_meta_yaml(project_id: str, item: dict[str, Any], state: dict[str, Any]) -> None:
    path = _ensure_chapter_dir(project_id, item) / "meta.yaml"
    cs = state.get("chapters", {}).get(str(item["no"]), {})
    final_raw = _read_artifact_raw(project_id, item, "finalize")
    payload = {
        "no": int(item["no"]),
        "title": item.get("title") or "",
        "volume": item.get("volume") or 1,
        "updated_at": _now(),
        "word_count": _word_count(final_raw["content"]) if final_raw else 0,
        "stages": {sid: (cs.get(sid) or {}).get("status", "pending") for sid in CHAPTER_STAGES},
    }
    pipe._write_text_atomic(path, yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=1000))


# ------------------------------------------------------------- chapter state


def _chapter_state(state: dict[str, Any], no: int) -> dict[str, Any]:
    chapters = state.setdefault("chapters", {})
    cs = chapters.setdefault(str(no), {})
    for sid in CHAPTER_STAGES:
        cs.setdefault(sid, {"status": "pending"})
    return cs


def _valid_art_status(v: Any) -> str:
    return v if v in ("awaiting_confirm", "blocked", "confirmed", "needs_human") else "awaiting_confirm"


def _reconcile(project_id: str, state: dict[str, Any]) -> bool:
    changed = False
    index = {int(x["no"]): x for x in get_index(project_id)}
    for no_str, cs in (state.get("chapters") or {}).items():
        try:
            no = int(no_str)
        except ValueError:
            continue
        item = index.get(no)
        if item is None or not isinstance(cs, dict):
            continue
        for sid in CHAPTER_STAGES:
            cur = cs.setdefault(sid, {"status": "pending"})
            art = _read_artifact_raw(project_id, item, sid)
            status = cur.get("status")
            art_status = _valid_art_status(art["meta"].get("status")) if art else "awaiting_confirm"
            if status == "generating":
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
    return changed


def _load_state(project_id: str) -> dict[str, Any]:
    state = pipe._load_state(project_id)
    if _reconcile(project_id, state):
        pipe._save_state(project_id, state)
    return state


# ------------------------------------------------------------------- gates


def _h2_headings(content: str) -> list[str]:
    return [ln.strip() for ln in content.splitlines() if ln.startswith("## ") and not ln.startswith("### ")]


def _check_frame_gate(content: str, no: int) -> dict[str, Any]:
    """G04 框架错章 + G05 空壳框架：必填 9 项（缺 ≥ 1 项）或正文 < 300 字 → 拦截。"""
    m = re.search(r"本章对应规划\s*[：:]\s*第\s*(\d+)\s*章", content)
    headings = _h2_headings(content)
    checks: list[tuple[str, Any]] = [
        ("本章目标", lambda h: "目标" in h),
        ("承接上章", lambda h: "承接" in h or "上章" in h),
        ("场景节拍", lambda h: "节拍" in h or "场景" in h),
        ("冲突与阻碍", lambda h: "冲突" in h or "阻碍" in h),
        ("转折与兑现", lambda h: "转折" in h or "兑现" in h or "爽点" in h or "高光" in h),
        ("章末钩子", lambda h: "钩子" in h),
        ("伏笔与回收", lambda h: "伏笔" in h or "回收" in h),
        ("出场人物", lambda h: "出场" in h or "人物" in h),
    ]
    missing: list[str] = []
    if m is None:
        missing.append("本章对应规划（本章对应规划：第 N 章《标题》）")
    for label, fn in checks:
        if not any(fn(h) for h in headings):
            missing.append(label)
    if _word_count(content) < 300:
        missing.append("内容过短（不足 300 字）")
    if m is not None and int(m.group(1)) != no:
        return {
            "id": "G04",
            "name": "框架错章",
            "ok": False,
            "missing": [f"框架写的是第 {m.group(1)} 章，当前目标章是第 {no} 章"],
            "message": f"G04 框架错章：这份框架对应第 {m.group(1)} 章，不是当前的第 {no} 章。已退回，请重新生成框架。",
        }
    if missing:
        return {
            "id": "G05",
            "name": "空壳框架",
            "ok": False,
            "missing": missing,
            "message": f"G05 空壳框架：章框架缺少必填项或过短：{'、'.join(missing)}。已退回，请重新生成或手动补齐。",
        }
    return {"id": "G05", "name": "空壳框架", "ok": True, "missing": [], "message": "G05 通过：章框架必填项齐全"}


def _check_g06(content: str, genre_line: str) -> dict[str, Any] | None:
    minimum = DRAFT_MIN_WORDS.get(genre_line, 1800)
    wc = _word_count(content)
    if wc < minimum:
        return {
            "id": "G06",
            "name": "薄章",
            "ok": False,
            "missing": [f"初稿 {wc} 字，低于本线下限 {minimum} 字"],
            "message": f"G06 薄章：初稿只有 {wc} 字，低于本线下限 {minimum} 字。已退回，请重新生成或提修改意见补写。",
        }
    return {"id": "G06", "name": "薄章", "ok": True, "missing": [], "message": f"G06 通过：初稿 {wc} 字，达到本线下限 {minimum} 字"}


def _check_g09(items: list[dict[str, Any]], no: int) -> dict[str, Any] | None:
    cur = next((x for x in items if int(x.get("no", 0)) == no), None)
    hook = (cur or {}).get("hook") or ""
    if not hook:
        return None
    prevs = [x for x in items if int(x.get("no", 0)) in (no - 1, no - 2)]
    prev_hooks = [x.get("hook") or "" for x in prevs]
    if len(prev_hooks) == 2 and all(h == hook for h in prev_hooks):
        return {
            "id": "G09",
            "name": "钩子重复",
            "ok": False,
            "soft": True,
            "missing": [f"章末钩子「{hook}」与前两章相同"],
            "message": f"G09 钩子重复：本章规划钩子「{hook}」与前两章相同，建议改写章末钩子。这是软拦截，可以继续确认。",
        }
    return None


def _check_g11(content: str, draft_content: str) -> dict[str, Any]:
    wc = _word_count(content)
    draft_wc = _word_count(draft_content)
    if wc < draft_wc:
        return {
            "id": "G11",
            "name": "字数达标",
            "ok": False,
            "missing": [f"定稿 {wc} 字，少于初稿 {draft_wc} 字"],
            "message": f"G11 字数达标：定稿只有 {wc} 字，少于初稿的 {draft_wc} 字，有效字数只增不减。已拦截，请补写后重新生成或手动补齐。",
        }
    return {"id": "G11", "name": "字数达标", "ok": True, "missing": [], "message": f"G11 通过：定稿 {wc} 字，不少于初稿 {draft_wc} 字"}


def _check_gate(
    project_id: str,
    item: dict[str, Any],
    stage: str,
    content: str,
    genre_line: str,
    items: list[dict[str, Any]],
) -> dict[str, Any] | None:
    no = int(item["no"])
    if stage == "chapter_frame":
        return _check_frame_gate(content, no)
    if stage == "draft":
        g06 = _check_g06(content, genre_line)
        if g06 and not g06.get("ok"):
            return g06
        return _check_g09(items, no) or g06
    if stage == "finalize":
        draft_raw = _read_artifact_raw(project_id, item, "draft")
        draft_content = draft_raw["content"] if draft_raw else ""
        return _check_g11(content, draft_content)
    return None


def _is_failing(gate: dict[str, Any] | None) -> bool:
    return bool(gate and not gate.get("ok") and not gate.get("soft"))


# ------------------------------------------------------------ read outputs


def _stage_view(project_id: str, item: dict[str, Any], state: dict[str, Any], stage: str) -> dict[str, Any]:
    cs = state.get("chapters", {}).get(str(item["no"]), {})
    cur = cs.get(stage) or {"status": "pending"}
    raw = _read_artifact_raw(project_id, item, stage)
    title = CHAPTER_FILES[stage][1]
    if raw is None:
        return {
            "id": stage,
            "name": title,
            "stage": stage,
            "title": title,
            "exists": False,
            "status": cur.get("status", "pending"),
            "content": None,
            "word_count": 0,
            "rev": 0,
            "model": None,
            "updated_at": None,
            "confirmed_at": cur.get("confirmed_at"),
            "gate": cur.get("gate"),
            "error": cur.get("error"),
        }
    meta = raw["meta"]
    return {
        "id": stage,
        "name": title,
        "stage": stage,
        "title": title,
        "exists": True,
        "status": cur.get("status"),
        "content": raw["content"],
        "word_count": _word_count(raw["content"]),
        "rev": int(meta.get("rev") or cur.get("rev") or 1),
        "model": meta.get("model") or cur.get("model"),
        "updated_at": meta.get("updated_at") or cur.get("updated_at"),
        "confirmed_at": cur.get("confirmed_at"),
        "gate": cur.get("gate"),
        "error": cur.get("error"),
    }


def get_chapter_artifact(project_id: str, no: int, stage: str) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in CHAPTER_STAGES:
        raise ChapterError(404, "章节环节不存在")
    item = _find_item(project_id, no)
    state = _load_state(project_id)
    view = _stage_view(project_id, item, state, stage)
    view["no"] = no
    view["chapter_title"] = item.get("title") or ""
    return view


def _chapter_current(cs: dict[str, Any]) -> str:
    for sid in CHAPTER_STAGES:
        if (cs.get(sid) or {}).get("status") != "confirmed":
            return sid
    return "done"


def get_chapter_detail(project_id: str, no: int) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    items = get_index(project_id)
    item = _find_item(project_id, no)
    state = _load_state(project_id)
    cs = state.get("chapters", {}).get(str(no), {})
    stages = [_stage_view(project_id, item, state, sid) for sid in CHAPTER_STAGES]
    prev_item = next((x for x in items if int(x["no"]) == no - 1), None)
    next_item = next((x for x in items if int(x["no"]) == no + 1), None)
    final_view = stages[-1]
    return {
        "chapter": {
            "no": no,
            "title": item.get("title") or "",
            "volume": item.get("volume") or 1,
            "point": item.get("point") or "",
            "hook": item.get("hook") or "",
        },
        "stages": stages,
        "current_stage": _chapter_current(cs),
        "word_count": final_view["word_count"] if final_view["exists"] else 0,
        "prev": {"no": prev_item["no"], "title": prev_item.get("title") or ""} if prev_item else None,
        "next": {"no": next_item["no"], "title": next_item.get("title") or ""} if next_item else None,
    }


def list_chapters(project_id: str) -> dict[str, Any]:
    try:
        project = projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    index = get_index(project_id)
    state = _load_state(project_id)
    plan_ok = state["stages"].get("plan_chapters", {}).get("status") == "confirmed"
    items: list[dict[str, Any]] = []
    finalized = 0
    for it in index:
        cs = state.get("chapters", {}).get(str(it["no"]), {})
        st = {sid: (cs.get(sid) or {}).get("status", "pending") for sid in CHAPTER_STAGES}
        if st["finalize"] == "confirmed":
            finalized += 1
        final_raw = _read_artifact_raw(project_id, it, "finalize")
        draft_raw = _read_artifact_raw(project_id, it, "draft")
        items.append(
            {
                "no": int(it["no"]),
                "title": it.get("title") or "",
                "volume": it.get("volume") or 1,
                "point": it.get("point") or "",
                "hook": it.get("hook") or "",
                "statuses": st,
                "stage": _chapter_current(cs),
                "done": st["finalize"] == "confirmed",
                "has_frame": _read_artifact_raw(project_id, it, "chapter_frame") is not None,
                "word_count": _word_count(draft_raw["content"]) if draft_raw else 0,
                "final_word_count": _word_count(final_raw["content"]) if final_raw else 0,
            }
        )
    return {
        "ready": plan_ok and bool(index),
        "plan_confirmed": plan_ok,
        "total": len(items),
        "finalized": finalized,
        "current_stage": project.get("current_stage") or "idea",
        "items": items,
    }


# --------------------------------------------------------------- generation


def _tail(text: str, limit: int = 800) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def _anchor_text(project_id: str, kind: str) -> str:
    path = projects_svc.project_dir(project_id) / "anchors" / f"{kind}.md"
    if not path.is_file():
        return ""
    try:
        _, body = pipe._parse_frontmatter(path.read_text("utf-8"))
    except OSError:
        return ""
    return body.strip()


def _prev_chapter_tail(project_id: str, items: list[dict[str, Any]], no: int, limit: int = 800) -> str:
    prev = next((x for x in items if int(x["no"]) == no - 1), None)
    if prev is None:
        return ""
    for sid in ("finalize", "draft"):
        raw = _read_artifact_raw(project_id, prev, sid)
        if raw and raw["content"].strip():
            return _tail(raw["content"], limit)
    return ""


def _record_usage(project_id: str, prep: dict[str, Any], usage: dict[str, Any], elapsed_ms: int, finish_reason: str, wc: int) -> None:
    path = projects_svc.project_dir(project_id) / ".mocore" / "usage.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": _now(),
        "project_id": project_id,
        "stage": prep["stage"],
        "chapter": prep["no"],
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


def prepare_generate(project_id: str, no: int, stage: str, action: str, message: str) -> dict[str, Any]:
    try:
        project = projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in CHAPTER_STAGES:
        raise ChapterError(404, "章节环节不存在")
    items = get_index(project_id)
    item = _find_item(project_id, no)
    state = _load_state(project_id)
    cs = _chapter_state(state, no)
    cur = cs[stage]

    key = f"{project_id}:{no}:{stage}"
    if key in _active or cur.get("status") == "generating":
        raise ChapterError(409, "该环节正在生成中，请稍候")
    if cur.get("status") == "confirmed":
        raise ChapterError(409, "该环节已确认；如需重做，请等待回退功能开放")
    if cur.get("status") == "needs_human":
        gate_id = ((cur.get("gate") or {}).get("id")) or "门控"
        raise ChapterError(409, f"本章该环节连续 3 次未通过 {gate_id}，已熔断待人工处理；请手动编辑补齐，或等待回退 / 旁路功能开放")

    # 前置校验：章目录已确认；前一个章节环节已确认
    if state["stages"].get("plan_chapters", {}).get("status") != "confirmed":
        raise ChapterError(409, "请先确认「章目录」环节，再开始写章框架")
    idx = CHAPTER_STAGES.index(stage)
    for prev in reversed(CHAPTER_STAGES[:idx]):
        if (cs.get(prev) or {}).get("status") != "confirmed":
            raise ChapterError(409, f"请先确认本章「{CHAPTER_FILES[prev][1]}」环节，再开始{CHAPTER_FILES[stage][1]}")

    # G03 初稿前置硬门：没有合格的已确认框架不调用写作模型
    frame_raw = _read_artifact_raw(project_id, item, "chapter_frame")
    if stage == "draft":
        if frame_raw is None or not frame_raw["content"].strip():
            raise ChapterError(409, "G03 初稿前置硬门：本章还没有章框架，不能写初稿", code="GATE_G03")
        fg = _check_frame_gate(frame_raw["content"], no)
        if not fg.get("ok"):
            raise ChapterError(409, f"G03 初稿前置硬门：{fg['message']}", code="GATE_G03")

    message = (message or "").strip()
    if action == "revise" and not message:
        raise ChapterError(422, "请先写下修改意见，再让模型重做")
    act = "revise" if message else "next"
    prev_raw = _read_artifact_raw(project_id, item, stage)
    if act == "revise" and prev_raw is None:
        act = "next"

    try:
        provider, model_id, model_meta = model_store.resolve_task_route(stage)
    except ModelConfigError as exc:
        raise ChapterError(409, exc.message, code=exc.code) from exc

    genre_line = str(project.get("genre_line") or "shuang-gan")
    line_name = GENRE_LINES.get(genre_line, {}).get("name", genre_line)
    rules_text, rule_names = load_rules(stage, genre_line)
    system = rules_text or "你是墨核 MoCore 的长篇网文写作助手，负责按已确认的规划逐章写作。"

    user_parts: list[str] = [
        "## 本书信息",
        f"- 书名：{project.get('name') or '未定'}",
        f"- 线路：{line_name}（{genre_line}）",
        f"- 一句话脑洞：{project.get('idea') or '（未填写）'}",
        "",
        "## 本章信息",
        f"- 章节：第 {no} 章《{item.get('title') or ''}》",
        f"- 所在卷：第 {item.get('volume') or 1} 卷",
        f"- 规划看点：{item.get('point') or '（未填写）'}",
        f"- 规划钩子：{item.get('hook') or '（未填写）'}",
    ]
    prev_item = next((x for x in items if int(x["no"]) == no - 1), None)
    next_item = next((x for x in items if int(x["no"]) == no + 1), None)
    if prev_item:
        user_parts.append(f"- 上一章：第 {prev_item['no']} 章《{prev_item.get('title') or ''}》")
    if next_item:
        user_parts.append(f"- 下一章：第 {next_item['no']} 章《{next_item.get('title') or ''}》")

    anchors = [
        ("style", "文风锚定卡（不可违反）"),
        ("characters", "人物基准（不可违反）"),
        ("mainline", "主线方向"),
        ("foreshadow", "伏笔边界"),
    ]
    for kind, label in anchors:
        body = _anchor_text(project_id, kind)
        if body:
            user_parts += ["", f"## {label}", body]

    # 记忆库（四本账）：只注入已确认、且来自本章之前的条目；待确认 / 驳回的不进上下文
    ledger_text, ledger_counts = ledger_svc.context_block(project_id, no)
    if ledger_text:
        user_parts += ["", ledger_text]

    if stage == "chapter_frame":
        tail = _prev_chapter_tail(project_id, items, no, 600)
        if tail:
            user_parts += ["", "## 上一章结尾（承接参考）", tail]
    elif stage == "draft":
        if frame_raw:
            user_parts += ["", f"## 已确认的本章框架（{CHAPTER_FILES['chapter_frame'][0].removesuffix('.md')}）", frame_raw["content"].strip()]
        tail = _prev_chapter_tail(project_id, items, no, 800)
        if tail:
            user_parts += ["", "## 上一章结尾（承接参考）", tail]
    elif stage == "review":
        if frame_raw:
            user_parts += ["", "## 已确认的本章框架", frame_raw["content"].strip()]
        draft_raw = _read_artifact_raw(project_id, item, "draft")
        if draft_raw:
            user_parts += ["", "## 本章初稿（待审查）", draft_raw["content"].strip()]
    elif stage == "finalize":
        draft_raw = _read_artifact_raw(project_id, item, "draft")
        if draft_raw:
            user_parts += ["", "## 本章初稿（底稿）", draft_raw["content"].strip()]
        review_raw = _read_artifact_raw(project_id, item, "review")
        if review_raw:
            user_parts += ["", "## 审查报告（按定稿建议修订）", review_raw["content"].strip()]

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
        if _is_failing(gate) and gate.get("missing"):
            user_parts += ["", f"注意：上一版未通过 {gate.get('id')} {gate.get('name')}：{'、'.join(gate['missing'])}。这次务必修正。"]

    user_parts += ["", f"请开始「{CHAPTER_FILES[stage][1]}」环节，直接输出 Markdown 正文。"]

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(user_parts)},
    ]
    max_tokens = min(int(model_meta.get("max_output") or 8192), MAX_TOKENS.get(stage, 8192))

    _active.add(key)
    return {
        "project_id": project_id,
        "no": no,
        "stage": stage,
        "action": act,
        "message": message,
        "item": item,
        "items": items,
        "genre_line": genre_line,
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
        "ledger_counts": ledger_counts,
    }


def _restore_after_failure(project_id: str, no: int, stage: str, prev_snapshot: dict[str, Any], error_msg: str | None) -> None:
    try:
        state = _load_state(project_id)
        cs = _chapter_state(state, no)
        restored = copy.deepcopy(prev_snapshot)
        restored["error"] = error_msg
        cs[stage] = restored
        pipe._save_state(project_id, state)
    except Exception:  # noqa: BLE001 — 回滚失败不掩盖原始错误
        pass


async def run_generation(prep: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    project_id: str = prep["project_id"]
    no: int = prep["no"]
    stage: str = prep["stage"]
    item: dict[str, Any] = prep["item"]
    key = f"{project_id}:{no}:{stage}"
    next_rev = prep["prev_rev"] + 1
    state = prep["state"]
    cs = _chapter_state(state, no)
    prev_snapshot = copy.deepcopy(cs[stage])
    cur = cs[stage]
    model_ref = {"provider": prep["provider"].get("id"), "model": prep["model_id"]}
    cur.update({"status": "generating", "rev": next_rev, "model": model_ref, "updated_at": _now(), "error": None})
    try:
        pipe._save_state(project_id, state)
    except OSError:
        _active.discard(key)
        raise

    yield {
        "event": "meta",
        "data": {
            "stage": stage,
            "no": no,
            "chapter_title": item.get("title") or "",
            "title": STAGE_NAMES.get(stage, CHAPTER_FILES[stage][1]),
            "rev": next_rev,
            "action": prep["action"],
            "provider": prep["provider"].get("id"),
            "provider_name": prep["provider"].get("name"),
            "model": prep["model_id"],
            "rules": prep["rule_names"],
            "ledger": prep.get("ledger_counts") or {},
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
            raise llm.LLMError("模型没有返回任何正文，请重试或换一个模型", code="EMPTY_OUTPUT")

        gate = _check_gate(project_id, item, stage, content, prep["genre_line"], prep["items"])
        status = "awaiting_confirm"
        gauge: dict[str, Any] | None = None
        if _is_failing(gate):
            prev_fail = cur.get("gate_fail") or {}
            count = int(prev_fail.get("count") or 0) + 1 if prev_fail.get("gate") == gate["id"] else 1
            gate = {**gate, "fail_count": count}
            gauge = {"gate": gate["id"], "count": count}
            if count >= 3:
                gate = {**gate, "fused": True}
                status = "needs_human"
                gate["message"] = gate["message"] + f"（同章同闸已连续 {count} 次未通过，触发 G08 熔断，需人工处理）"
            else:
                status = "blocked"

        done_at = _now()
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
        _write_artifact(project_id, item, stage, content, meta)

        cur.update(
            {
                "status": status,
                "rev": next_rev,
                "model": model_ref,
                "updated_at": done_at,
                "gate": gate,
                "gate_fail": gauge,
                "error": None,
                "confirmed_at": None,
            }
        )
        pipe._save_state(project_id, state)
        _write_meta_yaml(project_id, item, state)
        _record_usage(project_id, prep, usage, int((time.monotonic() - started) * 1000), finish_reason, wc)
        try:
            project = projects_svc.load_project(project_id)
            project["updated_at"] = done_at
            projects_svc.save_project(project_id, project)
        except _ProjectError:
            pass

        if gate:
            yield {"event": "gate", "data": gate}
        yield {"event": "done", "data": {"artifact": get_chapter_artifact(project_id, no, stage), "chapter": get_chapter_detail(project_id, no)}}
    except asyncio.CancelledError:
        _restore_after_failure(project_id, no, stage, prev_snapshot, "已停止生成")
        raise
    except llm.LLMError as exc:
        _restore_after_failure(project_id, no, stage, prev_snapshot, exc.message)
        yield {"event": "error", "data": {"code": exc.code, "message": exc.message}}
    except Exception as exc:  # noqa: BLE001
        _restore_after_failure(project_id, no, stage, prev_snapshot, str(exc))
        yield {"event": "error", "data": {"code": "INTERNAL_ERROR", "message": f"生成失败：{exc}"}}
    finally:
        _active.discard(key)


# ------------------------------------------------------------ confirm / edit


def confirm_stage(project_id: str, no: int, stage: str) -> dict[str, Any]:
    try:
        project = projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in CHAPTER_STAGES:
        raise ChapterError(404, "章节环节不存在")
    item = _find_item(project_id, no)
    state = _load_state(project_id)
    cs = _chapter_state(state, no)
    cur = cs[stage]
    if f"{project_id}:{no}:{stage}" in _active or cur.get("status") == "generating":
        raise ChapterError(409, "正在生成中，请稍候")
    if cur.get("status") != "awaiting_confirm":
        raise ChapterError(409, "只有「待确认」的环节可以确认")
    raw = _read_artifact_raw(project_id, item, stage)
    if raw is None:
        raise ChapterError(409, "环节产物不存在，请先生成")

    now = _now()
    meta = {k: v for k, v in raw["meta"].items() if k not in ("stage", "chapter_no", "title")}
    meta.update({"status": "confirmed", "confirmed_at": now})
    _write_artifact(project_id, item, stage, raw["content"], meta)

    cur.update({"status": "confirmed", "confirmed_at": now, "updated_at": now, "error": None})
    pipe._save_state(project_id, state)
    _write_meta_yaml(project_id, item, state)

    if project.get("status") in ("ideating", "", None):
        project["status"] = "writing"
    if stage == "finalize":
        finalized, total_words = 0, 0
        for it in get_index(project_id):
            cs2 = state.get("chapters", {}).get(str(it["no"]), {})
            if (cs2.get("finalize") or {}).get("status") == "confirmed":
                finalized += 1
                rawf = _read_artifact_raw(project_id, it, "finalize")
                if rawf:
                    total_words += _word_count(rawf["content"])
        project["chapter_count"] = finalized
        project["word_count"] = total_words
    project["updated_at"] = now
    projects_svc.save_project(project_id, project)
    return {
        "project": projects_svc.get_project(project_id),
        "chapter": get_chapter_detail(project_id, no),
        "artifact": get_chapter_artifact(project_id, no, stage),
    }


def save_manual_edit(project_id: str, no: int, stage: str, content: str, rev: int | None = None) -> dict[str, Any]:
    try:
        project = projects_svc.load_project(project_id)
    except _ProjectError as exc:
        raise _wrap(exc) from exc
    if stage not in CHAPTER_STAGES:
        raise ChapterError(404, "章节环节不存在")
    item = _find_item(project_id, no)
    state = _load_state(project_id)
    cs = _chapter_state(state, no)
    cur = cs[stage]
    if f"{project_id}:{no}:{stage}" in _active or cur.get("status") == "generating":
        raise ChapterError(409, "正在生成中，暂不能编辑")
    raw = _read_artifact_raw(project_id, item, stage)
    if raw is None:
        raise ChapterError(404, "环节产物不存在，请先生成")
    cur_rev = int(raw["meta"].get("rev") or cur.get("rev") or 1)
    if rev is not None and int(rev) != cur_rev:
        raise ChapterError(409, "产物已被更新，请刷新后再编辑")

    content = (content or "").strip()
    if not content:
        raise ChapterError(422, "内容不能为空")

    now = _now()
    new_rev = cur_rev + 1
    genre_line = str(project.get("genre_line") or "shuang-gan")
    items = get_index(project_id)
    gate = _check_gate(project_id, item, stage, content, genre_line, items)
    status = cur.get("status")
    if status != "confirmed":
        status = "blocked" if _is_failing(gate) else "awaiting_confirm"
    meta = {k: v for k, v in raw["meta"].items() if k not in ("stage", "chapter_no", "title")}
    meta.update({"status": status, "rev": new_rev, "updated_at": now, "word_count": _word_count(content), "edited": "manual"})
    _write_artifact(project_id, item, stage, content, meta)

    cur.update({"status": status, "rev": new_rev, "updated_at": now, "gate": gate, "gate_fail": None, "error": None})
    pipe._save_state(project_id, state)
    _write_meta_yaml(project_id, item, state)
    return get_chapter_artifact(project_id, no, stage)
