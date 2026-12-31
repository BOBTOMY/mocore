"""局部打磨：选中片段的讨论、局部改写与应用回写。

解决「整版重做」的痛点：长文里只改一处，不必让模型重写整篇。
- 讨论 / 改写都是 SSE 流式，复用现有任务路由：讨论走「审查」线路，改写走「定稿」线路（不新增任务，避免影响路由表与既有测试）。
- 应用改写时在原始 Markdown 里定位选区（带 Markdown 标记的容错映射），只替换那一小段，
  再复用 ``pipeline.save_manual_edit`` / ``chapters.save_manual_edit`` 落盘（rev 乐观锁 + 重过门控 + 版本号 +1）。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

from . import chapters as chapters_svc
from . import llm, model_store
from . import pipeline as pipe
from . import projects as projects_svc
from .chapters import ChapterError
from .model_store import ModelConfigError
from .pipeline import PipelineError
from .projects import ProjectError

TARGET_STAGE = "stage"
TARGET_CHAPTER = "chapter"
DISCUSS_TASK = "review"
REWRITE_TASK = "finalize"

MAX_SELECTION = 4000
MAX_INSTRUCTION = 800
MAX_HISTORY = 12
CONTEXT_LIMIT = 12000
CTX_BEFORE = 3000
CTX_AFTER = 7000


class PolishError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def _wrap(exc: PipelineError | ChapterError | ProjectError) -> PolishError:
    return PolishError(exc.status_code, exc.detail)


# ------------------------------------------------------------ Markdown 选区定位

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_BLOCK_PREFIX_RE = re.compile(r"(?:#{1,6}\s+|>\s?|[-*+]\s+|\d+[.)]\s+)")
_MD_FENCE_RE = re.compile(r"(?:`{3,}|~{3,})")
_MD_HR_RE = re.compile(r"(?:[-*_]\s*){3,}")
_MD_TABLE_SEP_RE = re.compile(r"\|?[\s:|-]*-[\s:|-]*\|?")


def _plain_with_map(raw: str) -> tuple[str, list[int]]:
    """把 Markdown 正文压成「渲染后可见文本」，并记录每个字符回指原文的下标。

    用于把前端渲染文本里的选区反查回原始 Markdown 位置：选区通常不含 ``**``、``#`` 等标记，
    而正文原文里有；压平后两侧可比，再用映射找回原文下标。
    """
    out: list[str] = []
    pos_map: list[int] = []
    i, n = 0, len(raw)
    line_start = True
    table_row = False

    def push(ch: str, pos: int) -> None:
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                pos_map.append(pos)
        else:
            out.append(ch)
            pos_map.append(pos)

    while i < n:
        ch = raw[i]
        if ch == "\n":
            push(" ", i)
            i += 1
            line_start = True
            table_row = False
            continue
        if line_start:
            j = i
            while j < n and raw[j] in " \t":
                j += 1
            rest = raw[j:]
            line = rest.split("\n", 1)[0]
            if _MD_TABLE_SEP_RE.fullmatch(line.strip()) and "-" in line:
                nl = raw.find("\n", j)
                i = n if nl == -1 else nl
                continue
            if _MD_FENCE_RE.match(rest):
                nl = raw.find("\n", j)
                i = n if nl == -1 else nl
                continue
            if _MD_HR_RE.fullmatch(line.strip()):
                nl = raw.find("\n", j)
                i = n if nl == -1 else nl
                continue
            m = _MD_BLOCK_PREFIX_RE.match(rest)
            if m:
                i = j + m.end()
                line_start = False
                table_row = rest.startswith("|")
                continue
            if j > i:
                i = j
            line_start = False
            table_row = rest.startswith("|")
        if ch == "!" and raw.startswith("![", i):
            m = _MD_IMAGE_RE.match(raw, i)
            if m:
                i = m.end()
                continue
        if ch == "[":
            m = _MD_LINK_RE.match(raw, i)
            if m:
                label_start = i + 1
                for k, lch in enumerate(m.group(1)):
                    if lch in "*_`~":
                        continue
                    push(lch, label_start + k)
                i = m.end()
                continue
        if ch == "|" and table_row:
            push(" ", i)
            i += 1
            continue
        if ch in "*`~":
            i += 1
            continue
        if ch == "_":
            prev = raw[i - 1] if i > 0 else ""
            nxt = raw[i + 1] if i + 1 < n else ""
            if not (prev.isalnum() and nxt.isalnum()):
                i += 1
                continue
        if ch == "\\" and i + 1 < n and not raw[i + 1].isalnum():
            push(raw[i + 1], i + 1)
            i += 2
            continue
        push(ch, i)
        i += 1
    while out and out[-1] == " ":
        out.pop()
        pos_map.pop()
    return "".join(out), pos_map


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\r\n", "\n")).strip()


def locate_selection(raw: str, selected: str, start_at: int = 0) -> tuple[int, int] | None:
    """在当前 Markdown 正文里定位选区，返回原文 ``[start, end)`` 下标；找不到返回 None。

    ``start_at`` 用于多处修改：从指定原文下标之后开始找，让相同文字的两处选区分别落到各自的位置。
    """
    sel = (selected or "").replace("\r\n", "\n").strip()
    if not sel or not raw:
        return None
    start_at = max(0, int(start_at or 0))
    # 1) 原文精确匹配（选区直接来自 Markdown 或没跨格式标记）
    pos = raw.find(sel, start_at)
    if pos != -1:
        return pos, pos + len(sel)
    plain, mapping = _plain_with_map(raw)
    norm_sel = _norm_space(sel)
    if not plain or not norm_sel:
        return None
    # 2) 渲染文本里空白归一后匹配（选区跨行 / 多空格）
    p = plain.find(norm_sel)
    while p != -1 and mapping[p] < start_at:
        p = plain.find(norm_sel, p + 1)
    if p != -1:
        return mapping[p], mapping[p + len(norm_sel) - 1] + 1
    # 3) 去掉全部空白再匹配（渲染表格 / 换行处选区带 \t 或多空格）
    compact_sel = re.sub(r"\s+", "", sel)
    if not compact_sel:
        return None
    c_chars: list[str] = []
    c_map: list[int] = []
    for k, ch in enumerate(plain):
        if ch != " ":
            c_chars.append(ch)
            c_map.append(k)
    compact_plain = "".join(c_chars)
    cp = compact_plain.find(compact_sel)
    while cp != -1 and mapping[c_map[cp]] < start_at:
        cp = compact_plain.find(compact_sel, cp + 1)
    if cp == -1:
        return None
    start_p = c_map[cp]
    end_p = c_map[cp + len(compact_sel) - 1]
    return mapping[start_p], mapping[end_p] + 1


def _balance_markers(raw: str, start: int, end: int) -> tuple[int, int]:
    """选区边界切在成对 Markdown 标记中间时，把范围扩到整对标记，避免替换后留下半个 ``**``。"""
    for marker in ("**", "~~", "`"):
        guard = 0
        while guard < 4 and raw[start:end].count(marker) % 2 == 1 and start < end:
            guard += 1
            after = raw.find(marker, end)
            if after != -1 and "\n\n" not in raw[end:after]:
                end = after + len(marker)
                continue
            before = raw.rfind(marker, 0, start)
            if before != -1:
                start = before
                continue
            break
    return start, end


# ---------------------------------------------------------------- 读取与上下文


def _load_artifact(project_id: str, target: str, stage: str, chapter_no: int | None) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except ProjectError as exc:
        raise _wrap(exc) from exc
    try:
        if target == TARGET_STAGE:
            art = pipe.get_artifact(project_id, stage)
        elif target == TARGET_CHAPTER:
            if chapter_no is None:
                raise PolishError(422, "缺少章节号")
            art = chapters_svc.get_chapter_artifact(project_id, int(chapter_no), stage)
        else:
            raise PolishError(422, "目标类型不正确（应为 stage 或 chapter）")
    except PolishError:
        raise
    except (PipelineError, ChapterError, ProjectError) as exc:
        raise _wrap(exc) from exc
    if not art.get("exists") or not (art.get("content") or "").strip():
        raise PolishError(404, "环节产物不存在，请先生成后再局部打磨")
    return art


def _artifact_label(art: dict[str, Any], target: str, stage: str, chapter_no: int | None) -> str:
    if target == TARGET_CHAPTER:
        name = art.get("name") or art.get("title") or stage
        ch_title = art.get("chapter_title") or ""
        title = f"《{ch_title}》" if ch_title else ""
        return f"第 {chapter_no} 章{title} · {name}"
    return f"开书环节「{art.get('title') or stage}」"


def _validate_selection(selected_text: str, art: dict[str, Any]) -> tuple[str, tuple[int, int]]:
    sel = (selected_text or "").replace("\r\n", "\n").strip()
    if not sel:
        raise PolishError(422, "请先在正文里选中一段文字")
    if len(sel.strip()) < 2:
        raise PolishError(422, "选中的文字太短，至少选两个字；太短不好判断语境")
    if len(sel) > MAX_SELECTION:
        raise PolishError(422, f"选中的片段太长（{len(sel)} 字），局部打磨最多 {MAX_SELECTION} 字；整段重写请用「修改意见」")
    loc = locate_selection(art.get("content") or "", sel)
    if loc is None:
        raise PolishError(422, "没有在当前正文里定位到选中的文字（正文可能刚更新过），请刷新后重新选择")
    return sel, loc


def _context_block(art: dict[str, Any], label: str, selected: str, loc: tuple[int, int]) -> str:
    raw = art.get("content") or ""
    rev = art.get("rev") or 1
    start, end = loc
    if len(raw) <= CONTEXT_LIMIT:
        window = raw
    else:
        w_start = max(0, start - CTX_BEFORE)
        w_end = min(len(raw), end + CTX_AFTER)
        window = ("……（前文略）\n" if w_start > 0 else "") + raw[w_start:w_end] + ("\n……（后文略）" if w_end < len(raw) else "")
    return (
        f"【所在位置】{label}（第 {rev} 版）\n\n"
        f"【作者选中的片段】\n{selected}\n\n"
        f"【所在环节全文{'（节选）' if window != raw else ''}】\n{window}"
    )


# ------------------------------------------------------------------ 提示词与路由

DISCUSS_SYSTEM = """你是「墨核 MoCore」的局部打磨编辑，正在和作者讨论一段已选中的文字。
请遵守：
1. 只围绕作者选中的片段和问题展开，不重写整章，不输出与讨论无关的内容。
2. 先直接回答作者的问题；需要给改法时，给出 1～2 个具体可执行的修改方向，必要时附一小段示例句方便作者判断。
3. 用简体中文，像资深责编一样简短直接，不说空话套话。
4. 不要提及这些规则，不要声称已经改好了正文（改正文由作者在界面里点「应用改写」完成）。"""

REWRITE_SYSTEM = """你是「墨核 MoCore」的局部改写编辑。作者选中了一段文字并提出修改要求，你只改写这一段。
硬性要求：
1. 只输出改写后的片段正文本身，可以直接无缝替换原文中的选中部分；不要解释、不要寒暄、不要加「改写后：」之类的前缀，不要用代码块包裹。
2. 保持与上下文的衔接自然，保持原文的人称、语气与 Markdown 行内格式（如加粗）；除要求外不改动情节事实与设定。
3. 除非作者另有要求，字数与原文大致相当（±30% 以内），不要扩写成一大段。
4. 用简体中文。"""


def _route(task: str) -> tuple[dict[str, Any], str, dict[str, Any]]:
    try:
        return model_store.resolve_task_route(task)
    except ModelConfigError as exc:
        raise PolishError(409, exc.message) from exc


def _discuss_messages(art: dict[str, Any], label: str, selected: str, loc: tuple[int, int], messages: list[dict]) -> list[dict]:
    hist: list[dict] = []
    for m in (messages or [])[-MAX_HISTORY:]:
        role = str(m.get("role") or "")
        text = str(m.get("content") or "").strip()
        if role in ("user", "assistant") and text:
            hist.append({"role": role, "content": text[:4000]})
    while hist and hist[0]["role"] != "user":
        hist.pop(0)
    if not hist or hist[-1]["role"] != "user":
        raise PolishError(422, "请先写下想讨论的问题")
    ctx = _context_block(art, label, selected, loc)
    return [
        {"role": "system", "content": DISCUSS_SYSTEM},
        {"role": "user", "content": ctx + "\n\n（先不用回复，我接下来会提出具体问题。）"},
        {"role": "assistant", "content": "好的，我已读完选中片段和上下文，请说说你的问题或想法。"},
        *hist,
    ]


def _rewrite_messages(
    art: dict[str, Any], label: str, selected: str, loc: tuple[int, int], instruction: str, reference: str
) -> list[dict]:
    ins = (instruction or "").strip()
    if not ins:
        raise PolishError(422, "请写下改写要求")
    ins = ins[:MAX_INSTRUCTION]
    user = _context_block(art, label, selected, loc) + f"\n\n【改写要求】\n{ins}"
    ref = (reference or "").strip()
    if ref:
        user += f"\n\n【可参考的讨论结论】\n{ref[:2000]}"
    user += "\n\n请直接输出改写后的片段正文。"
    return [{"role": "system", "content": REWRITE_SYSTEM}, {"role": "user", "content": user}]


def _max_tokens(provider: dict[str, Any], meta: dict[str, Any]) -> int:
    return llm.completion_max_tokens(provider, meta, cap=8192, unknown=4096)


def prepare_discuss(
    project_id: str, target: str, stage: str, chapter_no: int | None, selected_text: str, messages: list[dict]
) -> dict[str, Any]:
    art = _load_artifact(project_id, target, stage, chapter_no)
    selected, loc = _validate_selection(selected_text, art)
    label = _artifact_label(art, target, stage, chapter_no)
    provider, model_id, meta = _route(DISCUSS_TASK)
    return {
        "kind": "discuss",
        "task": DISCUSS_TASK,
        "project_id": project_id,
        "target": target,
        "stage": stage,
        "chapter_no": chapter_no,
        "provider": provider,
        "model_id": model_id,
        "model_meta": meta,
        "messages": _discuss_messages(art, label, selected, loc, messages),
        "temperature": 0.7,
        "max_tokens": _max_tokens(provider, meta),
    }


def prepare_rewrite(
    project_id: str,
    target: str,
    stage: str,
    chapter_no: int | None,
    selected_text: str,
    instruction: str,
    reference: str = "",
) -> dict[str, Any]:
    art = _load_artifact(project_id, target, stage, chapter_no)
    selected, loc = _validate_selection(selected_text, art)
    label = _artifact_label(art, target, stage, chapter_no)
    provider, model_id, meta = _route(REWRITE_TASK)
    return {
        "kind": "rewrite",
        "task": REWRITE_TASK,
        "project_id": project_id,
        "target": target,
        "stage": stage,
        "chapter_no": chapter_no,
        "provider": provider,
        "model_id": model_id,
        "model_meta": meta,
        "messages": _rewrite_messages(art, label, selected, loc, instruction, reference),
        "temperature": 0.8,
        "max_tokens": _max_tokens(provider, meta),
    }


# ------------------------------------------------------------------ 应用与回写


def _clean_rewrite(text: str) -> str:
    """清理模型偶尔自作主张加的代码围栏与「改写后：」前缀（不动正文里的中文引号）。"""
    t = (text or "").strip()
    m = re.match(r"^```[a-zA-Z0-9_-]*\n(.*)\n```$", t, re.S)
    if m:
        t = m.group(1).strip()
    t = re.sub(r"^(?:改写后|改写结果|修改后|润色后|修订后|改写为)\s*[:：]\s*", "", t)
    if len(t) >= 2 and t.startswith('"') and t.endswith('"') and '"' not in t[1:-1]:
        t = t[1:-1].strip()
    return t.strip()


def _locate_free(raw: str, selected: str, occupied: list[tuple[int, int]]) -> tuple[int, int] | None:
    """多点修改时定位一处不与已占用区间重叠的位置；相同文字的两处选区会依次落到不同出现位置。"""
    cursor = 0
    for _ in range(64):
        loc = locate_selection(raw, selected, cursor)
        if loc is None:
            return None
        s, e = _balance_markers(raw, *loc)
        conflict: tuple[int, int] | None = None
        for os_, oe in occupied:
            if s < oe and os_ < e:
                conflict = (os_, oe)
                break
        if conflict is None:
            return s, e
        cursor = max(e, conflict[1])
    return None


MAX_EDITS = 100


def apply_edits(
    project_id: str,
    target: str,
    stage: str,
    chapter_no: int | None,
    edits: list[dict[str, Any]],
    base_rev: int | None = None,
) -> dict[str, Any]:
    """把修改清单里的多处改写一次性替换回当前产物并落盘。

    - 每条都按 ``selected_text`` 在当前版本原文上定位（相同文字的多处按出现顺序依次占用）；
    - 任一条定位失败 / 内容相同 / 区间重叠 → 整批 422，不写盘，并指明是第几条；
    - 全部通过后倒序替换，只调一次 ``save_manual_edit``：版本号只 +1、门控只重跑一次。
    """
    art = _load_artifact(project_id, target, stage, chapter_no)
    if base_rev is not None and int(base_rev) != int(art.get("rev") or 0):
        raise PolishError(409, "产物已被更新，请刷新后再应用改写")
    if not edits:
        raise PolishError(422, "修改清单是空的，没有可应用的修改")
    if len(edits) > MAX_EDITS:
        raise PolishError(422, f"一次最多应用 {MAX_EDITS} 处修改，请分批应用")

    raw = art.get("content") or ""
    occupied: list[tuple[int, int]] = []
    resolved: list[dict[str, Any]] = []
    for idx, item in enumerate(edits, 1):
        sel = (item.get("selected_text") or "").replace("\r\n", "\n").strip()
        revised = _clean_rewrite(item.get("revised_text") or "")
        if not sel:
            raise PolishError(422, f"第 {idx} 条修改缺少选中的原文")
        if not revised:
            raise PolishError(422, f"第 {idx} 条修改的改写结果不能为空")
        if len(revised) > 20000:
            raise PolishError(422, f"第 {idx} 条修改的改写结果过长（超过 20000 字），请缩小选区或分段改写")
        loc = _locate_free(raw, sel, occupied)
        if loc is None:
            raise PolishError(
                422,
                f"第 {idx} 条修改没能在当前正文里定位到选中的片段（可能正文刚更新过，或与前一条修改重叠），请撤销这一条后重试",
            )
        start, end = loc
        old = raw[start:end]
        if old == revised:
            raise PolishError(422, f"第 {idx} 条修改与原文相同，无需替换")
        occupied.append((start, end))
        resolved.append({"start": start, "end": end, "old": old, "new": revised})

    new_content = raw
    for r in sorted(resolved, key=lambda x: int(x["start"]), reverse=True):
        s, e = int(r["start"]), int(r["end"])
        new_content = new_content[:s] + str(r["new"]) + new_content[e:]
    if new_content == raw:
        raise PolishError(422, "改写结果与原文相同，无需替换")

    try:
        if target == TARGET_STAGE:
            updated = pipe.save_manual_edit(project_id, stage, new_content, base_rev)
        else:
            updated = chapters_svc.save_manual_edit(project_id, int(chapter_no or 0), stage, new_content, base_rev)
    except (PipelineError, ChapterError, ProjectError) as exc:
        raise _wrap(exc) from exc
    return {"artifact": updated, "applied": len(resolved), "replaced": resolved}


def apply_rewrite(
    project_id: str,
    target: str,
    stage: str,
    chapter_no: int | None,
    selected_text: str,
    revised_text: str,
    base_rev: int | None = None,
) -> dict[str, Any]:
    """单条改写回写（兼容旧调用）：等价于只有一条的修改清单。"""
    return apply_edits(
        project_id,
        target,
        stage,
        chapter_no,
        [{"selected_text": selected_text, "revised_text": revised_text}],
        base_rev,
    )


# ------------------------------------------------------------------ 流式调用


def _record_usage(
    prep: dict[str, Any], usage: dict[str, Any], elapsed_ms: int, finish_reason: str, word_count: int
) -> None:
    path = projects_svc.project_dir(prep["project_id"]) / ".mocore" / "usage.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "ts": projects_svc._now(),
        "project_id": prep["project_id"],
        "stage": prep["stage"],
        "action": f"polish_{prep['kind']}",
        "provider": prep["provider"].get("id"),
        "model": prep["model_id"],
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "elapsed_ms": elapsed_ms,
        "finish_reason": finish_reason,
        "word_count": word_count,
    }
    if prep.get("chapter_no") is not None:
        record["chapter"] = int(prep["chapter_no"])
    try:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


async def run_stream(prep: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    provider = prep["provider"]
    meta = prep["model_meta"]
    started = time.monotonic()
    buf: list[str] = []
    thinking_chars = 0
    usage: dict[str, Any] = {}
    finish_reason = "stop"
    yield {
        "event": "meta",
        "data": {
            "provider_name": provider.get("name"),
            "model": prep["model_id"],
            "task": prep["task"],
            "thinking": meta.get("thinking") or "",
            "target": prep["target"],
            "stage": prep["stage"],
        },
    }
    try:
        async for ev in llm.stream_chat(
            provider,
            meta,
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

        full = "".join(buf).strip()
        if prep["kind"] == "rewrite":
            full = _clean_rewrite(full)
        if not full:
            raise llm.LLMError(llm.empty_output_message(finish_reason, thinking_chars, noun="内容"), code="EMPTY_OUTPUT")
        _record_usage(prep, usage, int((time.monotonic() - started) * 1000), finish_reason, len(re.sub(r"\s+", "", full)))
        yield {"event": "done", "data": {"text": full, "finish_reason": finish_reason, "usage": usage}}
    except asyncio.CancelledError:
        raise
    except llm.LLMError as exc:
        yield {"event": "error", "data": {"code": exc.code, "message": exc.message}}
    except Exception as exc:  # noqa: BLE001 — 流已开始，只能以 error 事件收尾
        yield {"event": "error", "data": {"code": "INTERNAL_ERROR", "message": f"调用模型失败：{exc}"}}
