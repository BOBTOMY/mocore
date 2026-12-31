"""四本账（记忆库）：人物库 / 事实库 / 伏笔台账 / 章节摘要。

真源约定：
- 账本文件：``ledger/{characters,facts,foreshadows,summaries}.jsonl``（每行一条，只追加；更新用 supersedes 新行）
- 章节摘要：确认摘要条目时另写 ``chapters/NNNN-标题/summary.yaml``
- 待确认机制：定稿确认后调用「章节摘要」模型从定稿正文归纳 Delta → 全部条目 ``confirm: "pending"``；
  作者确认（``confirmed``）后才注入后续章节上下文，驳回（``rejected``）不采用；也可手动新增 / 编辑
- 上下文注入：``context_block(project_id, no)`` 只返回「第 no 章之前、已确认、未被取代」的条目
"""
from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path
from typing import Any

import yaml

from . import llm, model_store
from . import projects as projects_svc
from .model_store import ModelConfigError
from .projects import GENRE_LINES
from .rules import load_rules

KINDS: tuple[str, ...] = ("characters", "facts", "foreshadows", "summaries")
KIND_LABEL: dict[str, str] = {"characters": "人物", "facts": "事实", "foreshadows": "伏笔", "summaries": "摘要"}
ID_PREFIX: dict[str, str] = {"characters": "ch", "facts": "ft", "foreshadows": "fs", "summaries": "sm"}
CONFIRM_STATES: tuple[str, ...] = ("pending", "confirmed", "rejected")
CHARACTER_STATUS = ("active", "dead", "missing")
FACT_STATUS = ("active", "invalidated")
FORESHADOW_STATUS = ("hidden", "pending", "paid", "abandoned")
FORESHADOW_STATUS_LABEL = {"hidden": "未埋", "pending": "待收", "paid": "已收", "abandoned": "已废弃"}

_META_KEYS = ("id", "confirm", "origin", "source_chapter", "created_at", "updated_at", "confirmed_at", "supersedes", "superseded_by")

# 正在归纳账本的 (project_id, chapter_no)
_extract_active: set[str] = set()


class LedgerError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "LEDGER_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _now() -> str:
    return projects_svc._now()


def _wrap(exc: Exception) -> LedgerError:
    status = getattr(exc, "status_code", 500)
    detail = getattr(exc, "detail", str(exc))
    return LedgerError(int(status), str(detail))


def _project(project_id: str) -> dict[str, Any]:
    try:
        return projects_svc.load_project(project_id)
    except Exception as exc:  # ProjectError
        raise _wrap(exc) from exc


def _validate_kind(kind: str) -> None:
    if kind not in KINDS:
        raise LedgerError(404, "账本类型不存在（可选：characters / facts / foreshadows / summaries）")


# ------------------------------------------------------------------ storage


def _ledger_dir(project_id: str) -> Path:
    return projects_svc.project_dir(project_id) / "ledger"


def _path(project_id: str, kind: str) -> Path:
    return _ledger_dir(project_id) / f"{kind}.jsonl"


def _load(project_id: str, kind: str) -> list[dict[str, Any]]:
    path = _path(project_id, kind)
    if not path.is_file():
        return []
    items: list[dict[str, Any]] = []
    try:
        for line in path.read_text("utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                items.append(obj)
    except OSError:
        return []
    return items


def _save(project_id: str, kind: str, items: list[dict[str, Any]]) -> None:
    path = _path(project_id, kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(it, ensure_ascii=False) for it in items)
    text = body + ("\n" if body else "")
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _all(project_id: str) -> dict[str, list[dict[str, Any]]]:
    return {kind: _load(project_id, kind) for kind in KINDS}


def _new_id(kind: str) -> str:
    return f"{ID_PREFIX[kind]}_{secrets.token_hex(3)}"


# ---------------------------------------------------------------- normalize


def _s(v: Any, limit: int = 200) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = "；".join(str(x) for x in v if x not in (None, ""))
    return " ".join(str(v).split())[:limit]


def _int_or_none(v: Any) -> int | None:
    if v in (None, ""):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _str_list(v: Any, limit_each: int = 80, max_n: int = 12) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        parts = re.split(r"[\n;；]+", v)
    elif isinstance(v, (list, tuple)):
        parts = [str(x) for x in v]
    else:
        parts = [str(v)]
    out: list[str] = []
    for p in parts:
        t = " ".join(p.split()).strip(" -·•")
        if t and t not in out:
            out.append(t[:limit_each])
        if len(out) >= max_n:
            break
    return out


def _relations(v: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not isinstance(v, (list, tuple)):
        return out
    for raw in v[:10]:
        if isinstance(raw, dict):
            target = _s(raw.get("target"), 40)
            rel = _s(raw.get("relation"), 40)
            note = _s(raw.get("note"), 120)
        elif isinstance(raw, str):
            parts = re.split(r"[｜|]", raw)
            target = _s(parts[0] if parts else "", 40)
            rel = _s(parts[1] if len(parts) > 1 else "", 40)
            note = _s(parts[2] if len(parts) > 2 else "", 120)
        else:
            continue
        if target:
            out.append({"target": target, "relation": rel, "note": note})
    return out


def _normalize(kind: str, raw: dict[str, Any]) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    if kind == "characters":
        status = str(raw.get("status") or "active")
        return {
            "name": _s(raw.get("name"), 40),
            "aliases": _str_list(raw.get("aliases"), 30),
            "role": _s(raw.get("role"), 60),
            "faction": _s(raw.get("faction"), 60),
            "immutable_traits": _str_list(raw.get("immutable_traits")),
            "mutable_traits": _str_list(raw.get("mutable_traits")),
            "current_state": _s(raw.get("current_state"), 300),
            "relations": _relations(raw.get("relations")),
            "first_chapter": _int_or_none(raw.get("first_chapter")),
            "last_seen_chapter": _int_or_none(raw.get("last_seen_chapter")),
            "status": status if status in CHARACTER_STATUS else "active",
        }
    if kind == "facts":
        status = str(raw.get("status") or "active")
        return {
            "subject": _s(raw.get("subject"), 40),
            "predicate": _s(raw.get("predicate"), 40),
            "object": _s(raw.get("object"), 120),
            "chapter": _int_or_none(raw.get("chapter")),
            "status": status if status in FACT_STATUS else "active",
            "tags": _str_list(raw.get("tags"), 20),
            "note": _s(raw.get("note"), 200),
        }
    if kind == "foreshadows":
        status = str(raw.get("status") or "pending")
        return {
            "name": _s(raw.get("name"), 60),
            "planted_chapter": _int_or_none(raw.get("planted_chapter")),
            "status": status if status in FORESHADOW_STATUS else "pending",
            "due_chapter": _int_or_none(raw.get("due_chapter")),
            "payoff_direction": _s(raw.get("payoff_direction"), 300),
            "forbidden_reveal": _s(raw.get("forbidden_reveal"), 300),
            "payoff_chapter": _int_or_none(raw.get("payoff_chapter")),
        }
    # summaries
    return {
        "chapter": _int_or_none(raw.get("chapter")),
        "title": _s(raw.get("title"), 60),
        "events": _str_list(raw.get("events"), 160, 10),
        "character_changes": _str_list(raw.get("character_changes"), 120, 10),
        "mainline_progress": _s(raw.get("mainline_progress"), 400),
        "foreshadow_handled": _str_list(raw.get("foreshadow_handled"), 80, 10),
        "hook": _s(raw.get("hook"), 200),
        "word_count": _int_or_none(raw.get("word_count")) or 0,
    }


def _missing_fields(kind: str, data: dict[str, Any]) -> str:
    if kind == "characters" and not data.get("name"):
        return "人物需要填写姓名"
    if kind == "facts":
        if not data.get("subject") or not data.get("predicate") or not data.get("object"):
            return "事实需要填写「主体 / 谓语 / 客体」三项"
    if kind == "foreshadows" and not data.get("name"):
        return "伏笔需要填写名称"
    if kind == "summaries" and not data.get("chapter"):
        return "章节摘要需要填写章号"
    return ""


def _view(item: dict[str, Any]) -> dict[str, Any]:
    out = dict(item)
    out["effective"] = item.get("confirm") == "confirmed" and not item.get("superseded_by")
    return out


def _counts(items: list[dict[str, Any]]) -> dict[str, int]:
    c = {"total": len(items), "pending": 0, "confirmed": 0, "rejected": 0}
    for it in items:
        state = it.get("confirm")
        if state in ("pending", "confirmed", "rejected"):
            c[state] += 1
    return c


def _sort_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    prio = {"pending": 0, "confirmed": 1, "rejected": 2}
    return sorted(items, key=lambda it: prio.get(it.get("confirm") or "", 3))


# ------------------------------------------------------------------- public


def summary(project_id: str) -> dict[str, Any]:
    _project(project_id)
    items = _all(project_id)
    counts = {kind: _counts(items[kind]) for kind in KINDS}
    pending_total = sum(c["pending"] for c in counts.values())
    return {"counts": counts, "pending_total": pending_total}


def list_items(
    project_id: str,
    kind: str,
    *,
    confirm: str | None = None,
    q: str | None = None,
    chapter: int | None = None,
) -> dict[str, Any]:
    _validate_kind(kind)
    _project(project_id)
    items = _load(project_id, kind)
    counts = _counts(items)
    out = items
    if confirm:
        out = [it for it in out if it.get("confirm") == confirm]
    if q:
        needle = q.strip().lower()
        if needle:
            out = [it for it in out if needle in json.dumps(it, ensure_ascii=False).lower()]
    if chapter is not None:
        if kind == "summaries":
            out = [it for it in out if _int_or_none(it.get("chapter")) == chapter]
        else:
            out = [it for it in out if _int_or_none(it.get("source_chapter")) == chapter]
    pending_total = sum(_counts(_load(project_id, k))["pending"] for k in KINDS)
    return {
        "kind": kind,
        "label": KIND_LABEL[kind],
        "items": [_view(it) for it in _sort_items(out)],
        "counts": counts,
        "pending_total": pending_total,
    }


def _find(items: list[dict[str, Any]], item_id: str) -> tuple[int, dict[str, Any]]:
    for idx, it in enumerate(items):
        if it.get("id") == item_id:
            return idx, it
    raise LedgerError(404, "账本条目不存在（可能已被删除）")


def _auto_supersede(kind: str, items: list[dict[str, Any]], new_item: dict[str, Any], new_idx: int | None = None) -> None:
    """同名（或同章摘要）已有生效条目时，旧条目挂上 superseded_by，新条目记录 supersedes。"""
    now = _now()
    if kind in ("characters", "foreshadows"):
        name = new_item.get("name")
        for idx, old in enumerate(items):
            if idx == new_idx or old.get("id") == new_item.get("id"):
                continue
            if old.get("confirm") == "confirmed" and not old.get("superseded_by") and old.get("name") == name:
                old["superseded_by"] = new_item["id"]
                old["updated_at"] = now
                new_item["supersedes"] = old["id"]
    elif kind == "summaries":
        chapter = _int_or_none(new_item.get("chapter"))
        for idx, old in enumerate(items):
            if idx == new_idx or old.get("id") == new_item.get("id"):
                continue
            if (
                old.get("confirm") == "confirmed"
                and not old.get("superseded_by")
                and _int_or_none(old.get("chapter")) == chapter
            ):
                old["superseded_by"] = new_item["id"]
                old["updated_at"] = now
                new_item["supersedes"] = old["id"]


def create_item(project_id: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    _validate_kind(kind)
    _project(project_id)
    data = _normalize(kind, payload)
    missing = _missing_fields(kind, data)
    if missing:
        raise LedgerError(422, missing)
    now = _now()
    items = _load(project_id, kind)
    item: dict[str, Any] = {
        "id": _new_id(kind),
        **data,
        "confirm": "confirmed",
        "origin": "manual",
        "source_chapter": _int_or_none(payload.get("source_chapter")),
        "created_at": now,
        "updated_at": now,
        "confirmed_at": now,
    }
    items.append(item)
    _auto_supersede(kind, items, item)
    _save(project_id, kind, items)
    if kind == "summaries":
        _write_summary_yaml(project_id, item)
    return {"item": _view(item), "summary": summary(project_id)}


def update_item(project_id: str, kind: str, item_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    _validate_kind(kind)
    _project(project_id)
    items = _load(project_id, kind)
    idx, old = _find(items, item_id)
    merged = {k: v for k, v in old.items() if k not in _META_KEYS}
    if isinstance(patch, dict):
        for key, value in patch.items():
            if key in _META_KEYS:
                continue
            merged[key] = value
    data = _normalize(kind, merged)
    missing = _missing_fields(kind, data)
    if missing:
        raise LedgerError(422, missing)
    now = _now()
    updated = {k: v for k, v in old.items() if k in _META_KEYS}
    updated.update(data)
    updated["updated_at"] = now
    items[idx] = updated
    _save(project_id, kind, items)
    if kind == "summaries" and updated.get("confirm") == "confirmed" and not updated.get("superseded_by"):
        _write_summary_yaml(project_id, updated)
    return {"item": _view(updated), "summary": summary(project_id)}


def confirm_item(project_id: str, kind: str, item_id: str) -> dict[str, Any]:
    _validate_kind(kind)
    _project(project_id)
    items = _load(project_id, kind)
    idx, item = _find(items, item_id)
    if item.get("confirm") == "confirmed" and not item.get("superseded_by"):
        return {"item": _view(item), "summary": summary(project_id)}
    now = _now()
    item["confirm"] = "confirmed"
    item["confirmed_at"] = now
    item["updated_at"] = now
    item.pop("rejected_at", None)
    _auto_supersede(kind, items, item, new_idx=idx)
    _save(project_id, kind, items)
    if kind == "summaries":
        _write_summary_yaml(project_id, item)
    return {"item": _view(item), "summary": summary(project_id)}


def reject_item(project_id: str, kind: str, item_id: str) -> dict[str, Any]:
    _validate_kind(kind)
    _project(project_id)
    items = _load(project_id, kind)
    idx, item = _find(items, item_id)
    now = _now()
    item["confirm"] = "rejected"
    item["updated_at"] = now
    item["confirmed_at"] = None
    items[idx] = item
    _save(project_id, kind, items)
    return {"item": _view(item), "summary": summary(project_id)}


def delete_item(project_id: str, kind: str, item_id: str) -> dict[str, Any]:
    _validate_kind(kind)
    _project(project_id)
    items = _load(project_id, kind)
    idx, item = _find(items, item_id)
    items.pop(idx)
    # 删除「取代别条」的新条目时，把旧条目的 superseded_by 还原，避免历史条目永久失效
    for other in items:
        if other.get("superseded_by") == item_id:
            other.pop("superseded_by", None)
            other["updated_at"] = _now()
    _save(project_id, kind, items)
    return {"deleted": item_id, "summary": summary(project_id)}


def _write_summary_yaml(project_id: str, entry: dict[str, Any]) -> None:
    chapter = _int_or_none(entry.get("chapter"))
    if not chapter:
        return
    try:
        from . import chapters as chapters_svc

        item = chapters_svc._find_item(project_id, chapter)
        directory = chapters_svc._ensure_chapter_dir(project_id, item)
        payload = {
            "chapter": chapter,
            "title": entry.get("title") or item.get("title") or "",
            "events": entry.get("events") or [],
            "character_changes": entry.get("character_changes") or [],
            "mainline_progress": entry.get("mainline_progress") or "",
            "foreshadow_handled": entry.get("foreshadow_handled") or [],
            "hook": entry.get("hook") or "",
            "word_count": int(entry.get("word_count") or 0),
            "source": "ledger",
            "ledger_id": entry.get("id"),
            "confirmed_at": entry.get("confirmed_at"),
        }
        (directory / "summary.yaml").write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    except Exception:  # noqa: BLE001 — 摘要落盘失败不影响账本本身
        pass


# ----------------------------------------------------------- chapter ledger


def chapter_ledger(project_id: str, no: int) -> dict[str, Any]:
    """章节工作区右栏用：全项目计数 + 本章归纳出的条目（四类分开）。"""
    _project(project_id)
    try:
        from . import chapters as chapters_svc

        chapters_svc._find_item(project_id, no)
    except Exception as exc:  # ChapterError
        raise _wrap(exc) from exc

    items = _all(project_id)
    counts = {kind: _counts(items[kind]) for kind in KINDS}
    entries: dict[str, list[dict[str, Any]]] = {}
    extracted = False
    for kind in KINDS:
        if kind == "summaries":
            mine = [it for it in items[kind] if _int_or_none(it.get("chapter")) == no]
        else:
            mine = [it for it in items[kind] if _int_or_none(it.get("source_chapter")) == no]
        if any(it.get("origin") == "extract" for it in mine):
            extracted = True
        entries[kind] = [_view(it) for it in _sort_items(mine)]
    return {
        "counts": counts,
        "pending_total": sum(c["pending"] for c in counts.values()),
        "extracted": extracted,
        "entries": entries,
    }


# ----------------------------------------------------------- context block


def _is_effective(it: dict[str, Any]) -> bool:
    return it.get("confirm") == "confirmed" and not it.get("superseded_by")


def _before_chapter(it: dict[str, Any], no: int) -> bool:
    """只注入第 no 章之前已经发生的条目：按归纳来源章（或摘要章号）判断；手动条目（无章号）视为全书通用。"""
    src = _int_or_none(it.get("source_chapter"))
    if src is None:
        src = _int_or_none(it.get("chapter"))
    return src is None or src < no


def _fmt_character(c: dict[str, Any]) -> str:
    tags = [x for x in (c.get("role"), c.get("faction")) if x]
    head = c.get("name") or "?"
    if tags:
        head += f"（{'｜'.join(tags)}）"
    bits: list[str] = []
    if c.get("aliases"):
        bits.append("别名：" + "、".join(c["aliases"]))
    if c.get("immutable_traits"):
        bits.append("不变特征：" + "；".join(c["immutable_traits"]))
    if c.get("mutable_traits"):
        bits.append("可变表现：" + "；".join(c["mutable_traits"]))
    if c.get("current_state"):
        bits.append("当前状态：" + c["current_state"])
    if c.get("status") == "dead":
        bits.append("状态：已身亡")
    elif c.get("status") == "missing":
        bits.append("状态：失踪")
    relations = c.get("relations") or []
    if relations:
        rel = "、".join(f"{r.get('target')}（{r.get('relation') or '关系'}）" for r in relations[:4])
        bits.append("关系：" + rel)
    return f"- {head}：" + "；".join(bits) if bits else f"- {head}"


def confirmed_characters(project_id: str) -> list[dict[str, Any]]:
    """已确认且未被取代的人物条目（供 G10 人名一致门控做「已登记人物」基准）。"""
    try:
        items = _load(project_id, "characters")
    except Exception:  # noqa: BLE001
        return []
    return [_view(it) for it in items if _is_effective(it)]


def context_block(project_id: str, no: int) -> tuple[str, dict[str, int]]:
    """组装「记忆库（已确认）」上下文块；没有可注入条目时返回 ("", 全 0)。"""
    counts = {kind: 0 for kind in KINDS}
    try:
        items = _all(project_id)
    except Exception:  # noqa: BLE001
        return "", counts

    def pick(kind: str) -> list[dict[str, Any]]:
        return [it for it in items[kind] if _is_effective(it) and _before_chapter(it, no)]

    characters = pick("characters")[:12]
    facts = [f for f in pick("facts") if f.get("status") != "invalidated"][-15:]
    foreshadows = [f for f in pick("foreshadows") if f.get("status") in ("pending", "hidden")][:10]
    summaries = sorted(
        [s for s in pick("summaries") if _int_or_none(s.get("chapter"))],
        key=lambda s: int(s.get("chapter") or 0),
    )[-3:]

    lines: list[str] = []
    if characters:
        lines.append("### 人物卡（已确认）")
        lines += [_fmt_character(c) for c in characters]
    if facts:
        lines.append("### 关键事实（已确认）")
        for f in facts:
            ch = _int_or_none(f.get("chapter"))
            tail = f"（第 {ch} 章）" if ch else ""
            note = f"｜{f['note']}" if f.get("note") else ""
            lines.append(f"- {f.get('subject')}｜{f.get('predicate')}｜{f.get('object')}{tail}{note}")
    if foreshadows:
        lines.append("### 待收伏笔（已确认）")
        for f in foreshadows:
            bits = []
            planted = _int_or_none(f.get("planted_chapter"))
            if planted:
                bits.append(f"第 {planted} 章埋下")
            bits.append(FORESHADOW_STATUS_LABEL.get(str(f.get("status")), "待收"))
            due = _int_or_none(f.get("due_chapter"))
            if due:
                bits.append(f"预计第 {due} 章回收")
            head = f"- {f.get('name')}（{'｜'.join(bits)}）"
            if f.get("payoff_direction"):
                head += f"：回收方向：{f['payoff_direction']}"
            if f.get("forbidden_reveal"):
                head += f"；禁泄：{f['forbidden_reveal']}"
            lines.append(head)
    if summaries:
        lines.append("### 最近章节摘要（已确认）")
        for s in summaries:
            bits = []
            if s.get("events"):
                bits.append("事件：" + "；".join(s["events"]))
            if s.get("character_changes"):
                bits.append("人物变化：" + "；".join(s["character_changes"]))
            if s.get("mainline_progress"):
                bits.append("主线推进：" + s["mainline_progress"])
            if s.get("foreshadow_handled"):
                bits.append("伏笔处理：" + "；".join(s["foreshadow_handled"]))
            if s.get("hook"):
                bits.append("章末钩子：" + s["hook"])
            lines.append(f"- 第 {s.get('chapter')} 章《{s.get('title') or ''}》：" + "｜".join(bits))

    if not lines:
        return "", counts
    counts = {
        "characters": len(characters),
        "facts": len(facts),
        "foreshadows": len(foreshadows),
        "summaries": len(summaries),
    }
    block = "## 记忆库（已确认，仅含第 {} 章之前已生效的条目）\n".format(no) + "\n".join(lines)
    return block, counts


# --------------------------------------------------------- delta extraction


def parse_delta(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S)
    cand = m.group(1) if m else None
    if cand is None:
        i, j = raw.find("{"), raw.rfind("}")
        if i != -1 and j > i:
            cand = raw[i : j + 1]
    if not cand:
        raise LedgerError(422, "模型没有返回账本 JSON，请重试一次", code="LEDGER_PARSE")
    try:
        data = json.loads(cand)
    except json.JSONDecodeError:
        try:
            data = json.loads(re.sub(r",\s*([}\]])", r"\1", cand))
        except json.JSONDecodeError as exc:
            raise LedgerError(422, f"账本 JSON 解析失败（{exc.msg}），请重试一次", code="LEDGER_PARSE") from exc
    if not isinstance(data, dict):
        raise LedgerError(422, "账本 JSON 顶层必须是对象，请重试一次", code="LEDGER_PARSE")
    return data


def _new_entry(kind: str, data: dict[str, Any], chapter: int, now: str) -> dict[str, Any]:
    return {
        "id": _new_id(kind),
        **data,
        "confirm": "pending",
        "origin": "extract",
        "source_chapter": chapter,
        "created_at": now,
        "updated_at": now,
    }


def _apply_delta(project_id: str, no: int, delta: dict[str, Any], chapter_title: str) -> dict[str, int]:
    created = {"characters": 0, "facts": 0, "foreshadows": 0, "summaries": 0}
    now = _now()

    # ---- 摘要：每章一份；已有已确认摘要时不覆盖；重做时先清掉本章旧的待确认摘录
    sums = _load(project_id, "summaries")
    has_any_sum = any(_int_or_none(s.get("chapter")) == no for s in sums)
    sums = [s for s in sums if not (s.get("confirm") == "pending" and s.get("origin") == "extract" and _int_or_none(s.get("source_chapter")) == no)]
    raw_sum = delta.get("summary") if isinstance(delta.get("summary"), dict) else None
    if raw_sum and not has_any_sum:
        data = _normalize("summaries", {**raw_sum, "chapter": no, "title": raw_sum.get("title") or chapter_title})
        if data.get("chapter"):
            sums.append(_new_entry("summaries", data, no, now))
            created["summaries"] = 1
    _save(project_id, "summaries", sums)

    # ---- 人物
    chars = _load(project_id, "characters")
    chars = [c for c in chars if not (c.get("confirm") == "pending" and c.get("origin") == "extract" and _int_or_none(c.get("source_chapter")) == no)]
    effective_chars = [c for c in chars if _is_effective(c)]
    raw_chars = delta.get("characters") if isinstance(delta.get("characters"), list) else []
    seen_names: set[str] = set()
    for raw in raw_chars[:10]:
        data = _normalize("characters", raw)
        name = data.get("name")
        if not name or name in seen_names:
            continue
        seen_names.add(name)
        old = next((c for c in reversed(effective_chars) if c.get("name") == name), None)
        if old is not None:
            same = all(old.get(k) == data.get(k) for k in ("current_state", "immutable_traits", "mutable_traits", "status", "role"))
            if same:
                continue
            entry = _new_entry("characters", data, no, now)
            entry["name"] = name
            entry["first_chapter"] = old.get("first_chapter") or data.get("first_chapter") or no
            entry["last_seen_chapter"] = max(no, _int_or_none(old.get("last_seen_chapter")) or no)
            entry["supersedes"] = old.get("id")
        else:
            # 同一姓名 + 同一状态的条目已存在（待确认或已被驳回）时不重复建议
            if any(c.get("name") == name and c.get("current_state") == data.get("current_state") for c in chars):
                continue
            entry = _new_entry("characters", data, no, now)
            entry["name"] = name
            entry["first_chapter"] = data.get("first_chapter") or no
            entry["last_seen_chapter"] = data.get("last_seen_chapter") or no
        chars.append(entry)
        created["characters"] += 1
    _save(project_id, "characters", chars)

    # ---- 事实
    facts = _load(project_id, "facts")
    facts = [f for f in facts if not (f.get("confirm") == "pending" and f.get("origin") == "extract" and _int_or_none(f.get("source_chapter")) == no)]
    # 任何已存在的同三元组事实（含被驳回的）都不再重复建议；要恢复被驳回的条目可在记忆库里重新确认
    all_keys = {
        (f.get("subject"), f.get("predicate"), f.get("object"), f.get("status") or "active") for f in facts
    }
    raw_facts = delta.get("facts") if isinstance(delta.get("facts"), list) else []
    for raw in raw_facts[:12]:
        data = _normalize("facts", raw)
        if not data.get("subject") or not data.get("predicate") or not data.get("object"):
            continue
        key = (data["subject"], data["predicate"], data["object"], data.get("status") or "active")
        if key in all_keys:
            continue
        entry = _new_entry("facts", data, no, now)
        entry["chapter"] = data.get("chapter") or no
        entry["status"] = data.get("status") or "active"
        facts.append(entry)
        all_keys.add(key)
        created["facts"] += 1
    _save(project_id, "facts", facts)

    # ---- 伏笔
    fores = _load(project_id, "foreshadows")
    fores = [f for f in fores if not (f.get("confirm") == "pending" and f.get("origin") == "extract" and _int_or_none(f.get("source_chapter")) == no)]
    effective_fores = [f for f in fores if _is_effective(f)]
    raw_fores = delta.get("foreshadows") if isinstance(delta.get("foreshadows"), list) else []
    seen_fore: set[str] = set()
    for raw in raw_fores[:10]:
        data = _normalize("foreshadows", raw)
        name = data.get("name")
        if not name or name in seen_fore:
            continue
        seen_fore.add(name)
        old = next((f for f in reversed(effective_fores) if f.get("name") == name), None)
        if old is not None:
            if data.get("status") == "paid":
                if old.get("status") == "paid":
                    continue
                entry = _new_entry("foreshadows", data, no, now)
                entry.update(
                    {
                        "name": name,
                        "status": "paid",
                        "planted_chapter": old.get("planted_chapter") or data.get("planted_chapter") or no,
                        "payoff_chapter": data.get("payoff_chapter") or no,
                        "due_chapter": old.get("due_chapter") or data.get("due_chapter"),
                        "payoff_direction": data.get("payoff_direction") or old.get("payoff_direction") or "",
                        "forbidden_reveal": data.get("forbidden_reveal") or old.get("forbidden_reveal") or "",
                        "supersedes": old.get("id"),
                    }
                )
            else:
                if (
                    old.get("status") == data.get("status")
                    and (old.get("forbidden_reveal") or "") == (data.get("forbidden_reveal") or "")
                    and (old.get("payoff_direction") or "") == (data.get("payoff_direction") or "")
                    and old.get("due_chapter") == data.get("due_chapter")
                ):
                    continue
                entry = _new_entry("foreshadows", data, no, now)
                entry.update(
                    {
                        "name": name,
                        "planted_chapter": old.get("planted_chapter") or data.get("planted_chapter") or no,
                        "supersedes": old.get("id"),
                    }
                )
        else:
            # 同名且同状态的条目已存在（待确认或已被驳回）时不重复建议
            if any(f.get("name") == name and f.get("status") == (data.get("status") or "pending") for f in fores):
                continue
            entry = _new_entry("foreshadows", data, no, now)
            entry["name"] = name
            entry["planted_chapter"] = data.get("planted_chapter") or no
            entry["status"] = data.get("status") or "pending"
        fores.append(entry)
        created["foreshadows"] += 1
    _save(project_id, "foreshadows", fores)

    return created


def _record_usage(project_id: str, no: int, provider: dict[str, Any], model_id: str, usage: dict[str, Any], elapsed_ms: int, finish: str) -> None:
    path = projects_svc.project_dir(project_id) / ".mocore" / "usage.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts": _now(),
        "project_id": project_id,
        "stage": "ledger",
        "chapter": no,
        "action": "extract",
        "provider": provider.get("id"),
        "model": model_id,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "elapsed_ms": elapsed_ms,
        "finish_reason": finish,
        "word_count": 0,
    }
    try:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


async def extract_delta(project_id: str, no: int) -> dict[str, Any]:
    """用「章节摘要」模型从本章定稿正文归纳四本账 Delta，写入待确认条目。"""
    project = _project(project_id)
    try:
        from . import chapters as chapters_svc

        item = chapters_svc._find_item(project_id, no)
        state = chapters_svc._load_state(project_id)
    except Exception as exc:  # ChapterError
        raise _wrap(exc) from exc
    cs = state.get("chapters", {}).get(str(no), {})
    fin = cs.get("finalize") or {}
    if fin.get("status") != "confirmed":
        raise LedgerError(409, "请先确认本章「定稿」环节，再归纳四本账")
    raw = chapters_svc._read_artifact_raw(project_id, item, "finalize")
    if raw is None or not raw["content"].strip():
        raise LedgerError(409, "本章定稿正文不存在，无法归纳账本")
    final_text = raw["content"].strip()

    key = f"{project_id}:{no}"
    if key in _extract_active:
        raise LedgerError(409, "本章账本正在归纳中，请稍候")
    try:
        provider, model_id, model_meta = model_store.resolve_task_route("summary")
    except ModelConfigError as exc:
        raise LedgerError(409, exc.message, code=exc.code) from exc

    genre_line = str(project.get("genre_line") or "shuang-gan")
    line_name = GENRE_LINES.get(genre_line, {}).get("name", genre_line)
    rules_text, _rule_names = load_rules("summary", genre_line)
    system = rules_text or "你是墨核 MoCore 的账本管理员，负责从定稿正文里归纳人物、事实、伏笔与章节摘要。"

    items = _all(project_id)
    known_chars: list[str] = []
    for c in items["characters"]:
        if c.get("confirm") != "rejected" and c.get("name") and c["name"] not in known_chars:
            known_chars.append(str(c["name"]))
    known_fore: list[str] = []
    seen_fore: set[str] = set()
    for f in items["foreshadows"]:
        if f.get("confirm") == "rejected" or not f.get("name") or f["name"] in seen_fore:
            continue
        seen_fore.add(str(f["name"]))
        known_fore.append(
            f"{f.get('name')}（第 {f.get('planted_chapter') or '?'} 章｜{FORESHADOW_STATUS_LABEL.get(str(f.get('status')), '待收')}）"
        )
    done_sums = sorted(
        {
            int(s["chapter"])
            for s in items["summaries"]
            if s.get("confirm") == "confirmed" and _int_or_none(s.get("chapter"))
        }
    )

    user_parts: list[str] = [
        "## 本书信息",
        f"- 书名：{project.get('name') or '未定'}",
        f"- 线路：{line_name}（{genre_line}）",
        "",
        "## 本章信息",
        f"- 章节：第 {no} 章《{item.get('title') or ''}》",
        f"- 规划看点：{item.get('point') or '（未填写）'}",
        f"- 规划钩子：{item.get('hook') or '（未填写）'}",
    ]
    anchor_chars = chapters_svc._anchor_text(project_id, "characters")
    if anchor_chars:
        user_parts += ["", "## 人物基准（人名以此为准）", anchor_chars]
    if known_chars:
        user_parts += ["", "## 已登记人物（同名请直接复用，不要造新名）", "、".join(known_chars[:40])]
    if known_fore:
        user_parts += ["", "## 已有伏笔台账（本章若回收请沿用同名）", "\n".join(f"- {x}" for x in known_fore[:25])]
    if done_sums:
        user_parts += ["", "已有摘要的章节：第 " + "、".join(str(x) for x in done_sums[-15:]) + " 章"]
    user_parts += [
        "",
        "## 本章定稿正文",
        final_text,
        "",
        "请开始「账本回写」：只输出一个 json 代码块（```json … ```），不要输出任何解释。",
    ]
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(user_parts)},
    ]
    max_tokens = llm.completion_max_tokens(provider, model_meta, cap=4096, unknown=4096)

    _extract_active.add(key)
    started = time.monotonic()
    buf: list[str] = []
    thinking_chars = 0
    usage: dict[str, Any] = {}
    finish = "stop"
    try:
        async for ev in llm.stream_chat(
            provider, model_meta, messages, temperature=0.2, max_tokens=max_tokens
        ):
            etype = ev.get("type")
            if etype == "delta":
                buf.append(ev.get("text") or "")
            elif etype == "thinking":
                thinking_chars += len(ev.get("text") or "")
            elif etype == "done":
                usage = ev.get("usage") or {}
                finish = ev.get("finish_reason") or "stop"
    except llm.LLMError as exc:
        raise LedgerError(502, exc.message, code=exc.code) from exc
    finally:
        _extract_active.discard(key)

    text = "".join(buf).strip()
    _record_usage(project_id, no, provider, model_id, usage, int((time.monotonic() - started) * 1000), finish)
    if not text:
        raise LedgerError(422, llm.empty_output_message(finish, thinking_chars, noun="账本内容"), code="LEDGER_PARSE")

    delta = parse_delta(text)
    created = _apply_delta(project_id, no, delta, str(item.get("title") or ""))
    try:
        project["updated_at"] = _now()
        projects_svc.save_project(project_id, project)
    except Exception:  # noqa: BLE001
        pass
    return {"created": created, "ledger": chapter_ledger(project_id, no), "summary": summary(project_id)}
