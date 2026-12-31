"""滚动分章规划（30 章一批，对齐糖糖写作的「分章」粒度）。

真源约定：
- 当前批产物：``stages/05-plan-chapters.md``（frontmatter 带 batch_no / start_chapter / end_chapter）；
- 每批存档：``stages/chapter-plans/batch-NNN_SSSS-EEEE.md``（生成 / 修改 / 确认时同步写入）；
- 批次清单：``.mocore/chapter_batches.json``（每批范围、状态、版本号、模型）；
- 章节索引：``.mocore/chapters.json`` 只含「已确认批次」与手动新增章节，未确认批次不进目录。

兼容：旧项目 / TXT 导入作品的 ``05-plan-chapters.md`` 没有 ``start_chapter`` 字段，
``detect_mode`` 识别为 ``legacy``（全书静态目录），继续走 pipeline 旧逻辑，不做迁移。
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
from . import pipeline as pipe
from . import projects as projects_svc
from .model_store import ModelConfigError
from .projects import GENRE_LINES, STAGES
from .rules import load_rules

BATCH_SIZE = 30
HOOK_TYPES: tuple[str, ...] = ("悬念", "悬置", "反转", "情绪", "期待", "危机")
_CHAPTER_RE = re.compile(r"^(?:[-*]\s*)?第\s*(\d+)\s*章[\s：:·\-]*(.*)$")
_VOLUME_RE = re.compile(r"^[#*\s]*第\s*([一二三四五六七八九十百零两\d]+)\s*卷")
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


class _BatchError(pipe.PipelineError):
    pass


# ------------------------------------------------------------------ manifest


def _manifest_path(project_id: str) -> Path:
    return projects_svc.project_dir(project_id) / ".mocore" / "chapter_batches.json"


def _default_manifest() -> dict[str, Any]:
    return {"version": 1, "batch_size": BATCH_SIZE, "batches": []}


def _load_manifest(project_id: str) -> dict[str, Any]:
    path = _manifest_path(project_id)
    data = _default_manifest()
    if path.is_file():
        try:
            raw = json.loads(path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("batches"), list):
            data["batch_size"] = int(raw.get("batch_size") or BATCH_SIZE)
            data["batches"] = [b for b in raw["batches"] if isinstance(b, dict) and isinstance(b.get("no"), int)]
    return data


def _save_manifest(project_id: str, manifest: dict[str, Any]) -> None:
    path = _manifest_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def range_label(start: int, end: int) -> str:
    return f"第 {start}–{end} 章"


def _artifact_rel_file(batch_no: int, start: int, end: int) -> str:
    return f"stages/chapter-plans/batch-{batch_no:03d}_{start:04d}-{end:04d}.md"


def _archive_path(project_id: str, rel_file: str) -> Path:
    return projects_svc.project_dir(project_id) / rel_file


def detect_mode(project_id: str) -> str:
    """rolling（滚动分章）/ legacy（旧版全书目录或 TXT 导入）。"""
    manifest = _load_manifest(project_id)
    if manifest["batches"]:
        return "rolling"
    raw = pipe._read_artifact_raw(project_id, "plan_chapters")
    if raw is not None and raw["meta"].get("start_chapter") is None:
        return "legacy"
    return "rolling"


def _batch_brief(batch: dict[str, Any]) -> dict[str, Any]:
    return {
        "no": int(batch["no"]),
        "start": int(batch["start"]),
        "end": int(batch["end"]),
        "range_label": range_label(int(batch["start"]), int(batch["end"])),
        "status": batch.get("status") or "awaiting_confirm",
        "rev": int(batch.get("rev") or 1),
        "file": batch.get("file"),
        "model": batch.get("model"),
        "word_count": int(batch.get("word_count") or 0),
        "created_at": batch.get("created_at"),
        "confirmed_at": batch.get("confirmed_at"),
    }


def _active_pending(manifest: dict[str, Any]) -> dict[str, Any] | None:
    for batch in manifest["batches"]:
        if batch.get("status") != "confirmed":
            return batch
    return None


def next_range_info(project_id: str) -> dict[str, Any] | None:
    """下一批范围；legacy 模式返回 None。有待确认 / 被拦截的活跃批次时返回该批并标 pending。"""
    if detect_mode(project_id) == "legacy":
        return None
    manifest = _load_manifest(project_id)
    active = _active_pending(manifest)
    if active is not None:
        return {
            "batch_no": int(active["no"]),
            "start": int(active["start"]),
            "end": int(active["end"]),
            "range_label": range_label(int(active["start"]), int(active["end"])),
            "pending": True,
        }
    from . import chapters as ch_svc

    max_batch_end = max((int(b.get("end") or 0) for b in manifest["batches"]), default=0)
    max_index_no = max((int(it.get("no") or 0) for it in ch_svc.get_index(project_id)), default=0)
    start = max(max_batch_end, max_index_no) + 1
    end = start + int(manifest.get("batch_size") or BATCH_SIZE) - 1
    return {
        "batch_no": len(manifest["batches"]) + 1,
        "start": start,
        "end": end,
        "range_label": range_label(start, end),
        "pending": False,
    }


def list_batches(project_id: str) -> dict[str, Any]:
    """批次清单视图（前端工作台 / 章节页用）。"""
    from . import chapters as ch_svc

    mode = detect_mode(project_id)
    manifest = _load_manifest(project_id)
    planned_total = len(ch_svc.get_index(project_id))
    active = _active_pending(manifest)
    return {
        "mode": mode,
        "batch_size": int(manifest.get("batch_size") or BATCH_SIZE),
        "batches": [_batch_brief(b) for b in manifest["batches"]],
        "active": _batch_brief(active) if active else None,
        "next_range": next_range_info(project_id),
        "planned_total": planned_total,
    }


def current_brief(project_id: str) -> dict[str, Any] | None:
    """当前活跃产物（05-plan-chapters.md）对应的批次信息；旧版 / 不存在返回 None。"""
    raw = pipe._read_artifact_raw(project_id, "plan_chapters")
    if raw is None:
        return None
    meta = raw["meta"]
    if meta.get("start_chapter") is None:
        return None
    try:
        start = int(meta["start_chapter"])
        end = int(meta["end_chapter"])
        no = int(meta.get("batch_no") or 1)
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "no": no,
        "start": start,
        "end": end,
        "range_label": meta.get("range_label") or range_label(start, end),
        "status": meta.get("status"),
        "rev": int(meta.get("rev") or 1),
    }


# ------------------------------------------------------------- batch parsing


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


def _h2_sections(content: str) -> dict[str, str]:
    """按二级标题（## ）切分正文；### 归属当前二级小节。"""
    out: dict[str, list[str]] = {}
    cur: str | None = None
    for raw in (content or "").splitlines():
        line = raw.rstrip()
        if line.startswith("## ") and not line.startswith("### "):
            cur = line[3:].strip()
            out.setdefault(cur, [])
        elif cur is not None:
            out[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def _find_section(sections: dict[str, str], *keywords: str) -> str:
    for title, body in sections.items():
        if any(k in title for k in keywords):
            return body
    return ""


def _extract_chapter_lines(section: str) -> list[dict[str, Any]]:
    """解析小节里的章目录行：第 N 章 标题｜看点｜钩子；记录 ### 卷标题。"""
    items: list[dict[str, Any]] = []
    volume = 1
    for raw in (section or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        vm = _VOLUME_RE.match(line)
        if vm and line.startswith("#"):
            vol = _cn_to_int(vm.group(1))
            if vol > 0:
                volume = vol
            continue
        m = _CHAPTER_RE.match(line)
        if not m:
            continue
        no = int(m.group(1))
        rest = m.group(2).strip().strip("*").strip()
        parts = [p.strip().strip("*").strip() for p in re.split(r"[｜|]", rest)]
        title = (parts[0] if parts else "").strip()
        point = parts[1] if len(parts) > 1 else ""
        hook_raw = parts[2] if len(parts) > 2 else ""
        hook = re.sub(r"[（(].*?[）)]", "", hook_raw).strip()
        items.append({"no": no, "title": title, "volume": volume, "point": point, "hook": hook})
    return items


def _norm_hook(hook: str) -> str:
    h = (hook or "").strip().strip("。；;，,")
    h = re.sub(r"^(钩子类型|章末钩子|钩子)[:：]\s*", "", h)
    h = re.sub(r"[（(].*?[）)]", "", h).strip()
    return h


def parse_batch_items(content: str, start: int, end: int) -> list[dict[str, Any]]:
    sections = _h2_sections(content)
    section = _find_section(sections, "分章规划")
    items = _extract_chapter_lines(section)
    for it in items:
        it["hook"] = _norm_hook(it.get("hook") or "")
    return [it for it in items if start <= int(it["no"]) <= end]


def check_gate(content: str, start: int, end: int) -> dict[str, Any]:
    """G02 批次门控：四个必填二级小节 + 章节编号连续覆盖 start–end + 每章三段齐全 + 钩子合规。"""
    sections = _h2_sections(content)
    missing: list[str] = []
    for label, kws in (
        ("本批目标", ("本批目标", "批次目标")),
        ("分章规划", ("分章规划", "章目录", "章节规划")),
        ("看点分布", ("看点分布", "看点")),
        ("批次交接", ("批次交接", "交接")),
    ):
        if not _find_section(sections, *kws):
            missing.append(label)

    section = _find_section(sections, "分章规划", "章目录", "章节规划")
    raw_items = _extract_chapter_lines(section)
    seen: dict[int, int] = {}
    for it in raw_items:
        no = int(it["no"])
        seen[no] = seen.get(no, 0) + 1

    expected = list(range(start, end + 1))
    missing_nos = [n for n in expected if n not in seen]
    extra_nos = sorted(n for n in seen if n < start or n > end)
    dup_nos = sorted(n for n, c in seen.items() if c > 1)
    if missing_nos:
        head = "、".join(str(n) for n in missing_nos[:6])
        tail = " 等" if len(missing_nos) > 6 else ""
        missing.append(f"分章规划缺第 {head}{tail} 章（共缺 {len(missing_nos)} 章，本批应覆盖第 {start}–{end} 章）")
    if extra_nos:
        head = "、".join(str(n) for n in extra_nos[:6])
        missing.append(f"分章规划出现本批范围之外的章节：第 {head} 章")
    if dup_nos:
        head = "、".join(str(n) for n in dup_nos[:6])
        missing.append(f"分章规划章节编号重复：第 {head} 章")

    bad_lines: list[str] = []
    bad_hooks: list[str] = []
    for it in raw_items:
        no = int(it["no"])
        if no < start or no > end:
            continue
        if not str(it.get("title") or "").strip() or not str(it.get("point") or "").strip() or not str(it.get("hook") or "").strip():
            bad_lines.append(str(no))
        elif _norm_hook(str(it.get("hook"))) not in HOOK_TYPES:
            bad_hooks.append(f"第 {no} 章「{it.get('hook')}」")
    if bad_lines:
        missing.append(f"分章规划缺少标题 / 看点 / 钩子：第 {'、'.join(bad_lines[:6])} 章")
    if bad_hooks:
        missing.append(f"钩子类型不合法（只能是 {' / '.join(HOOK_TYPES)}）：{'、'.join(bad_hooks[:4])}")

    wc = pipe._word_count(content)
    if wc < 600:
        missing.append(f"内容过短（不足 600 字，当前 {wc} 字）")

    if missing:
        return {
            "id": "G02",
            "name": "规划缺项",
            "ok": False,
            "missing": missing,
            "message": f"分章规划未通过 G02：{'；'.join(missing)}。已停留在本批，可以补全后重新生成或手动编辑。",
        }
    return {
        "id": "G02",
        "name": "规划缺项",
        "ok": True,
        "missing": [],
        "message": f"G02 通过：第 {start}–{end} 章分章规划完整，四个必填小节齐全，钩子类型合规",
    }


# -------------------------------------------------------------- file writing


def _artifact_text(meta: dict[str, Any], body: str) -> str:
    fm: dict[str, Any] = {"stage": "plan_chapters", "title": "分章规划"}
    for key, value in meta.items():
        if key not in fm:
            fm[key] = value
    return "---\n" + yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, width=1000) + "---\n\n" + body.strip() + "\n"


def _write_archive(project_id: str, rel_file: str, body: str, meta: dict[str, Any]) -> None:
    path = _archive_path(project_id, rel_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(_artifact_text(meta, body), encoding="utf-8")
    tmp.replace(path)


def _read_archive(project_id: str, rel_file: str) -> dict[str, Any] | None:
    path = _archive_path(project_id, rel_file)
    if not path.is_file():
        return None
    try:
        meta, body = pipe._parse_frontmatter(path.read_text("utf-8"))
    except OSError:
        return None
    return {"meta": meta, "content": body.rstrip("\n")}


# ------------------------------------------------------------------ context


def _section_by_keyword(content: str, keyword: str) -> str:
    sections = _h2_sections(content)
    return _find_section(sections, keyword)


def _prev_batch_context(project_id: str, batch_no: int, start_chapter: int) -> list[str]:
    """第 2 批起的上下文：上一批交接 + 上一批最后 5 章 + 最近定稿章结尾 + 四本账已确认条目。"""
    from . import chapters as ch_svc
    from . import ledger as ledger_svc

    manifest = _load_manifest(project_id)
    prev = next((b for b in manifest["batches"] if int(b["no"]) == batch_no - 1), None)
    if prev is None:
        prevs = [b for b in manifest["batches"] if int(b["no"]) < batch_no]
        prev = prevs[-1] if prevs else None
    parts: list[str] = []
    if prev is not None:
        raw = _read_archive(project_id, str(prev.get("file") or "")) or pipe._read_artifact_raw(project_id, "plan_chapters")
        if raw is not None:
            handoff = _section_by_keyword(raw["content"], "交接")
            parts += [
                "",
                f"## 上一批交接（第 {prev['start']}–{prev['end']} 章）",
                handoff or "（上一批未写「批次交接」小节，请根据上一批分章规划自行衔接）",
            ]
            items = parse_batch_items(raw["content"], int(prev["start"]), int(prev["end"]))
            lines = [
                f"第 {it['no']} 章 {it.get('title') or ''}｜{it.get('point') or ''}｜{it.get('hook') or ''}"
                for it in items[-5:]
            ]
            if lines:
                parts += ["", "## 上一批最后 5 章", *lines]

    index = sorted(ch_svc.get_index(project_id), key=lambda x: int(x["no"]))
    state = pipe._load_state(project_id)
    finalized = [
        it
        for it in index
        if ((state.get("chapters", {}).get(str(it["no"]), {}).get("finalize") or {}).get("status") == "confirmed")
    ]
    if finalized:
        last = finalized[-1]
        tail = ""
        raw_final = ch_svc._read_artifact_raw(project_id, last, "finalize")
        if raw_final and raw_final["content"].strip():
            tail = raw_final["content"].strip()[-800:]
        parts += [
            "",
            f"## 已定稿章节最新状态（共 {len(finalized)} 章已定稿）",
            f"最近定稿：第 {last['no']} 章《{last.get('title') or ''}》",
        ]
        if tail:
            parts += ["上一章结尾（承接参考）：", tail]

    try:
        led_text, _counts = ledger_svc.context_block(project_id, start_chapter)
    except Exception:  # noqa: BLE001 — 账本读取失败不阻断分章规划
        led_text = ""
    if led_text:
        parts += ["", led_text]
    return parts


# ------------------------------------------------------------------ prepare


def prepare_generate(project_id: str, action: str, message: str) -> dict[str, Any]:
    """滚动分章生成前校验与上下文装配（同步；成功后占住 pipeline._active 锁）。"""
    try:
        project = projects_svc.load_project(project_id)
    except projects_svc.ProjectError as exc:
        raise _BatchError(exc.status_code, exc.detail) from exc
    if detect_mode(project_id) == "legacy":
        raise _BatchError(409, "旧版全书章目录不支持滚动分章；请继续按现有目录写作或新建作品")

    manifest = _load_manifest(project_id)
    batches = manifest["batches"]
    key = f"{project_id}:plan_chapters"
    state = pipe._load_state(project_id)
    cur = state["stages"]["plan_chapters"]
    if key in pipe._active or cur.get("status") == "generating":
        raise _BatchError(409, "该环节正在生成中，请稍候")
    if state["stages"]["plan_volumes"].get("status") != "confirmed":
        raise _BatchError(409, "请先确认「分卷架构」环节，再开始章目录")

    message = (message or "").strip()
    if action == "revise" and not message:
        raise _BatchError(422, "请先写下修改意见，再让模型重做")

    active = _active_pending(manifest)
    prev_raw: dict[str, Any] | None = None
    is_new = False
    batch_no: int
    start: int
    end: int
    prev_status: str
    prev_rev: int

    if action == "revise":
        if active is None:
            raise _BatchError(409, "当前没有可修改的分章规划；如需调整已确认批次，请使用局部打磨或手动编辑")
        batch_no = int(active["no"])
        start = int(active["start"])
        end = int(active["end"])
        prev_raw = pipe._read_artifact_raw(project_id, "plan_chapters")
        prev_status = str(active.get("status") or cur.get("status") or "awaiting_confirm")
        prev_rev = int((prev_raw or {}).get("meta", {}).get("rev") or active.get("rev") or 1)
    else:
        if active is not None:
            if active.get("status") == "blocked" and action == "next":
                # 被 G02 拦截后的「重新生成」：重做同一批
                batch_no = int(active["no"])
                start = int(active["start"])
                end = int(active["end"])
                prev_raw = pipe._read_artifact_raw(project_id, "plan_chapters")
                prev_status = "blocked"
                prev_rev = int((prev_raw or {}).get("meta", {}).get("rev") or active.get("rev") or 1)
            else:
                raise _BatchError(
                    409,
                    f"第 {active['no']} 批分章规划（第 {active['start']}–{active['end']} 章）还待确认，请先确认、提修改意见或处理后再排下一批",
                )
        else:
            if action == "next_batch" and not batches:
                raise _BatchError(409, "还没有第 1 批分章规划，请先生成第 1 批")
            rng = next_range_info(project_id)
            assert rng is not None
            batch_no = int(rng["batch_no"])
            start = int(rng["start"])
            end = int(rng["end"])
            is_new = True
            prev_status = str(cur.get("status") or "pending")
            prev_rev = 0

    try:
        provider, model_id, model_meta = model_store.resolve_task_route("plan_chapters")
    except ModelConfigError as exc:
        raise _BatchError(409, exc.message, code=exc.code) from exc

    genre_line = str(project.get("genre_line") or "shuang-gan")
    line_name = GENRE_LINES.get(genre_line, {}).get("name", genre_line)
    rules_text, rule_names = load_rules("plan_chapters", genre_line)
    system = rules_text or "你是墨核 MoCore 的长篇网文策划编辑，负责按已确认的分卷架构排出每一批 30 章的逐章规划。"

    user_parts: list[str] = [
        "## 本书信息",
        f"- 书名：{project.get('name') or '未定'}",
        f"- 线路：{line_name}（{genre_line}）",
        f"- 一句话脑洞：{project.get('idea') or '（未填写）'}",
        "",
        "## 本批任务",
        f"- 本批是第 {batch_no} 批分章规划，范围：第 {start}–{end} 章（共 {end - start + 1} 章）",
        f"- 只排第 {start}–{end} 章，不要输出该范围之外的章节；不要输出全书「卷级期待清单」（已在分卷架构里）",
        f"- 「分章规划」下必须恰好列出第 {start} 章到第 {end} 章，每行格式：第 N 章 标题｜一句话看点｜章末钩子类型；进入或位于某一卷时先写一行 `### 第 X 卷 卷名`",
    ]

    for src, label in (
        ("concept", "已确认的深化构思（02-concept）"),
        ("character_seed", "已确认的人物种子（03-seeds）"),
        ("plan_volumes", "已确认的分卷架构（04-plan-volumes）"),
    ):
        src_raw = pipe._read_artifact_raw(project_id, src)
        if src_raw:
            user_parts += ["", f"## {label}", src_raw["content"].strip()]

    if is_new and batch_no > 1:
        user_parts += _prev_batch_context(project_id, batch_no, start)

    if action == "revise" and prev_raw is not None:
        user_parts += [
            "",
            "## 当前批次产物（上一版）",
            prev_raw["content"].strip(),
            "",
            "## 作者修改意见",
            message,
            "",
            f"请按修改意见重做本批分章规划：保持本批范围第 {start}–{end} 章不变（仍为第 {batch_no} 批），直接输出完整的新版 Markdown 正文（不要输出 diff，不要解释你改了什么）。",
        ]
    elif prev_raw is not None and prev_status == "blocked":
        gate = cur.get("gate") or {}
        missing = gate.get("missing") or []
        hint = f"上一版缺少：{'；'.join(missing)}。" if missing else "上一版未通过 G02 门控。"
        user_parts += ["", f"注意：{hint}这次务必按输出格式补齐 4 个必填小节，并完整覆盖第 {start}–{end} 章。"]
        user_parts += ["", "请重新生成本批分章规划，直接输出 Markdown 正文。"]
    else:
        user_parts += ["", f"请开始本批分章规划（第 {start}–{end} 章），直接输出 Markdown 正文。"]

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(user_parts)},
    ]
    max_tokens = llm.completion_max_tokens(provider, model_meta, cap=8192, unknown=8192)

    pipe._active.add(key)
    return {
        "project_id": project_id,
        "stage": "plan_chapters",
        "kind": "chapter_batch",
        "action": "revise" if action == "revise" else ("batch_1" if batch_no == 1 else "batch_next"),
        "message": message,
        "project": project,
        "state": state,
        "prev_status": prev_status,
        "prev_rev": prev_rev,
        "batch": {
            "no": batch_no,
            "start": start,
            "end": end,
            "range_label": range_label(start, end),
        },
        "is_new": is_new,
        "provider": provider,
        "model_id": model_id,
        "model_meta": model_meta,
        "messages": messages,
        "temperature": pipe.TEMPERATURES.get("plan_chapters", 0.6),
        "max_tokens": max_tokens,
        "rule_names": rule_names,
    }


# ---------------------------------------------------------------- generation


async def run_generation(prep: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    project_id: str = prep["project_id"]
    stage = "plan_chapters"
    key = f"{project_id}:{stage}"
    state = prep["state"]
    prev_snapshot = copy.deepcopy(state["stages"][stage])
    cur = state["stages"][stage]
    batch = prep["batch"]
    batch_no, start, end = int(batch["no"]), int(batch["start"]), int(batch["end"])
    next_rev = int(prep["prev_rev"]) + 1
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
        pipe._save_state(project_id, state)
    except OSError:
        pipe._active.discard(key)
        raise

    yield {
        "event": "meta",
        "data": {
            "stage": stage,
            "title": "分章规划",
            "rev": next_rev,
            "action": prep["action"],
            "provider": prep["provider"].get("id"),
            "provider_name": prep["provider"].get("name"),
            "model": prep["model_id"],
            "rules": prep["rule_names"],
            "batch": batch,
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

        gate = check_gate(content, start, end)
        status = "blocked" if not gate.get("ok") else "awaiting_confirm"
        done_at = projects_svc._now()
        wc = pipe._word_count(content)
        meta: dict[str, Any] = {
            "status": status,
            "rev": next_rev,
            "model": model_ref,
            "updated_at": done_at,
            "word_count": wc,
            "batch_no": batch_no,
            "start_chapter": start,
            "end_chapter": end,
            "range_label": batch["range_label"],
        }
        if finish_reason == "length":
            meta["truncated"] = True
        rel_file = _artifact_rel_file(batch_no, start, end)
        pipe._write_artifact(project_id, "plan_chapters", content, meta)
        _write_archive(project_id, rel_file, content, meta)

        manifest = _load_manifest(project_id)
        existing = next((b for b in manifest["batches"] if int(b["no"]) == batch_no), None)
        entry = {
            "no": batch_no,
            "start": start,
            "end": end,
            "file": rel_file,
            "status": status,
            "rev": next_rev,
            "word_count": wc,
            "model": model_ref,
            "created_at": (existing or {}).get("created_at") or done_at,
            "confirmed_at": None,
        }
        if existing is None:
            manifest["batches"].append(entry)
        else:
            existing.update(entry)
        manifest["batches"].sort(key=lambda b: int(b["no"]))
        _save_manifest(project_id, manifest)

        cur.update(
            {
                "status": status,
                "rev": next_rev,
                "model": model_ref,
                "updated_at": done_at,
                "gate": gate,
                "error": None,
                "confirmed_at": None,
                "batch_no": batch_no,
                "start_chapter": start,
                "end_chapter": end,
            }
        )
        pipe._save_state(project_id, state)
        pipe._record_usage(project_id, prep, usage, int((time.monotonic() - started) * 1000), finish_reason, wc)
        try:
            project = projects_svc.load_project(project_id)
            project["updated_at"] = done_at
            projects_svc.save_project(project_id, project)
        except projects_svc.ProjectError:
            pass
        if gate:
            yield {"event": "gate", "data": gate}
        yield {
            "event": "done",
            "data": {
                "artifact": pipe.get_artifact(project_id, stage),
                "pipeline": pipe.get_pipeline(project_id),
                "batch": _batch_brief(entry),
                "batches": list_batches(project_id),
            },
        }
    except asyncio.CancelledError:
        pipe._restore_after_failure(project_id, stage, prev_snapshot, "已停止生成")
        raise
    except llm.LLMError as exc:
        pipe._restore_after_failure(project_id, stage, prev_snapshot, exc.message)
        yield {"event": "error", "data": {"code": exc.code, "message": exc.message}}
    except Exception as exc:  # noqa: BLE001
        pipe._restore_after_failure(project_id, stage, prev_snapshot, str(exc))
        yield {"event": "error", "data": {"code": "INTERNAL_ERROR", "message": f"生成失败：{exc}"}}
    finally:
        pipe._active.discard(key)


# ------------------------------------------------------------ confirm / edit


def confirm(project_id: str) -> dict[str, Any]:
    try:
        project = projects_svc.load_project(project_id)
    except projects_svc.ProjectError as exc:
        raise _BatchError(exc.status_code, exc.detail) from exc
    if detect_mode(project_id) == "legacy":
        raise _BatchError(409, "旧版全书章目录不支持滚动分章")
    key = f"{project_id}:plan_chapters"
    state = pipe._load_state(project_id)
    cur = state["stages"]["plan_chapters"]
    if key in pipe._active or cur.get("status") == "generating":
        raise _BatchError(409, "正在生成中，请稍候")
    if cur.get("status") != "awaiting_confirm":
        raise _BatchError(409, "只有「待确认」的批次可以确认")
    manifest = _load_manifest(project_id)
    active = _active_pending(manifest)
    if active is None or active.get("status") != "awaiting_confirm":
        raise _BatchError(409, "没有待确认的分章规划批次，请先生成")
    batch_no = int(active["no"])
    start = int(active["start"])
    end = int(active["end"])
    raw = pipe._read_artifact_raw(project_id, "plan_chapters")
    if raw is None or not (raw["content"] or "").strip():
        raise _BatchError(409, "分章规划产物不存在，请先生成")
    gate = check_gate(raw["content"], start, end)
    if not gate.get("ok"):
        raise _BatchError(422, f"分章规划未通过 G02：{'；'.join(gate.get('missing') or [])}")

    items = parse_batch_items(raw["content"], start, end)
    from . import chapters as ch_svc

    existing = {int(x["no"]) for x in ch_svc.get_index(project_id)}
    overlap = sorted(int(it["no"]) for it in items if int(it["no"]) in existing)
    if overlap:
        raise _BatchError(409, f"第 {'、'.join(str(n) for n in overlap[:6])} 章已存在于章节目录，请修改本批章号或内容后重试")

    now = projects_svc._now()
    ch_svc.merge_batch_items(project_id, items, batch_no)

    meta = {k: v for k, v in raw["meta"].items() if k not in ("stage", "title")}
    meta.update({"status": "confirmed", "confirmed_at": now})
    pipe._write_artifact(project_id, "plan_chapters", raw["content"], meta)
    rel_file = str(active.get("file") or _artifact_rel_file(batch_no, start, end))
    _write_archive(project_id, rel_file, raw["content"], meta)

    active.update({"status": "confirmed", "confirmed_at": now, "rev": int(meta.get("rev") or active.get("rev") or 1)})
    _save_manifest(project_id, manifest)

    cur.update(
        {
            "status": "confirmed",
            "confirmed_at": now,
            "updated_at": now,
            "gate": gate,
            "error": None,
        }
    )
    pipe._save_state(project_id, state)

    if batch_no == 1:
        idx = STAGES.index("plan_chapters")
        project["current_stage"] = STAGES[idx + 1] if idx + 1 < len(STAGES) else "plan_chapters"
    elif project.get("current_stage") in (None, "", "plan_volumes", "plan_chapters"):
        project["current_stage"] = "chapter_frame"
    project["updated_at"] = now
    projects_svc.save_project(project_id, project)

    return {
        "project": projects_svc.get_project(project_id),
        "pipeline": pipe.get_pipeline(project_id),
        "artifact": pipe.get_artifact(project_id, "plan_chapters"),
        "batch": _batch_brief(active),
        "batches": list_batches(project_id),
    }


def save_manual_edit(project_id: str, content: str, rev: int | None = None) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except projects_svc.ProjectError as exc:
        raise _BatchError(exc.status_code, exc.detail) from exc
    if detect_mode(project_id) == "legacy":
        raise _BatchError(409, "旧版全书章目录不支持滚动分章")
    key = f"{project_id}:plan_chapters"
    state = pipe._load_state(project_id)
    cur = state["stages"]["plan_chapters"]
    if key in pipe._active or cur.get("status") == "generating":
        raise _BatchError(409, "正在生成中，暂不能编辑")
    manifest = _load_manifest(project_id)
    if not manifest["batches"]:
        raise _BatchError(404, "分章规划产物不存在，请先生成")
    active = _active_pending(manifest) or manifest["batches"][-1]
    batch_no, start, end = int(active["no"]), int(active["start"]), int(active["end"])
    raw = pipe._read_artifact_raw(project_id, "plan_chapters")
    if raw is None:
        raise _BatchError(404, "分章规划产物不存在，请先生成")
    cur_rev = int(raw["meta"].get("rev") or cur.get("rev") or 1)
    if rev is not None and int(rev) != cur_rev:
        raise _BatchError(409, "产物已被更新，请刷新后再编辑")

    content = (content or "").strip()
    if not content:
        raise _BatchError(422, "内容不能为空")

    gate = check_gate(content, start, end)
    was_confirmed = active.get("status") == "confirmed" or cur.get("status") == "confirmed"
    if was_confirmed and not gate.get("ok"):
        raise _BatchError(422, f"分章规划未通过 G02：{'；'.join(gate.get('missing') or [])}")

    now = projects_svc._now()
    new_rev = cur_rev + 1
    status = "confirmed" if was_confirmed else ("blocked" if not gate.get("ok") else "awaiting_confirm")
    meta = {k: v for k, v in raw["meta"].items() if k not in ("stage", "title")}
    meta.update(
        {
            "status": status,
            "rev": new_rev,
            "updated_at": now,
            "word_count": pipe._word_count(content),
            "edited": "manual",
            "batch_no": batch_no,
            "start_chapter": start,
            "end_chapter": end,
            "range_label": range_label(start, end),
        }
    )
    pipe._write_artifact(project_id, "plan_chapters", content, meta)
    rel_file = str(active.get("file") or _artifact_rel_file(batch_no, start, end))
    _write_archive(project_id, rel_file, content, meta)

    active.update({"status": status, "rev": new_rev, "word_count": int(meta["word_count"])})
    _save_manifest(project_id, manifest)

    cur.update(
        {
            "status": status,
            "rev": new_rev,
            "updated_at": now,
            "gate": gate,
            "error": None,
        }
    )
    pipe._save_state(project_id, state)

    if was_confirmed and gate.get("ok"):
        from . import chapters as ch_svc

        items = parse_batch_items(content, start, end)
        ch_svc.replace_batch_items(project_id, batch_no, items)
    return pipe.get_artifact(project_id, "plan_chapters")


def get_batch(project_id: str, batch_no: int) -> dict[str, Any]:
    try:
        projects_svc.load_project(project_id)
    except projects_svc.ProjectError as exc:
        raise _BatchError(exc.status_code, exc.detail) from exc
    manifest = _load_manifest(project_id)
    batch = next((b for b in manifest["batches"] if int(b["no"]) == batch_no), None)
    if batch is None:
        raise _BatchError(404, f"第 {batch_no} 批分章规划不存在")
    raw = _read_archive(project_id, str(batch.get("file") or ""))
    if raw is None:
        raise _BatchError(404, f"第 {batch_no} 批分章规划存档不存在")
    meta = raw["meta"]
    return {
        **_batch_brief(batch),
        "content": raw["content"],
        "word_count": int(meta.get("word_count") or pipe._word_count(raw["content"])),
        "updated_at": meta.get("updated_at"),
        "confirmed_at": meta.get("confirmed_at") or batch.get("confirmed_at"),
    }
