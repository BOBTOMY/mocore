"""TXT 旧稿导入：按「第 N 章 / 序章 / 番外」等章节标题行切分，作为一本新作品导入并直接标记为已定稿，可继续往下写。"""
from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path
from typing import Any

from . import chapters as ch_svc
from . import pipeline as pipe
from . import projects as projects_svc

MAX_TXT_BYTES = 20 * 1024 * 1024
MAX_CHAPTERS = 3000
PREAMBLE_KEEP_WORDS = 50

_CN_NUM = "0-9０-９零一二三四五六七八九十百千万两〇"
_CHAPTER_LINE_RE = re.compile(rf"^第\s*([{_CN_NUM}]+)\s*章(?:\s*[：:、．.·\-—]?\s*(.*))?$")
_SPECIAL_LINE_RE = re.compile(r"^(序章|序言|楔子|引子|序幕|尾声|后记|终章)(?:\s*[：:、．.·\-—]?\s*(.*))?$")
_FANWAI_LINE_RE = re.compile(r"^(番外(?:\s*[0-9０-９一二三四五六七八九十]+)?)(?:\s*[：:、．.·\-—]?\s*(.*))?$")
_HEAD_MAX_LEN = 40
_TRAILING_PUNCT = "。！？!?，,；;…、\"”’」』）)"
_PREFACE_RE = re.compile(r"^(序章|序言|楔子|引子|序幕)")


class TxtImportError(Exception):
    def __init__(self, status_code: int, detail: str, code: str = "IMPORT_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


def _stem(filename: str) -> str:
    name = Path(filename or "").name
    name = re.sub(r"\.(txt|text)$", "", name, flags=re.I)
    return name.strip() or "未命名作品"


def decode_b64(content_b64: str) -> bytes:
    s = (content_b64 or "").strip()
    if not s:
        raise TxtImportError(422, "没有收到文件内容")
    if s.startswith("data:") and "," in s:
        s = s.split(",", 1)[1]
    s = re.sub(r"\s+", "", s)
    try:
        raw = base64.b64decode(s + "=" * (-len(s) % 4), validate=True)
    except (binascii.Error, ValueError):
        raise TxtImportError(422, "文件内容不是合法的 Base64 编码") from None
    if not raw:
        raise TxtImportError(422, "TXT 文件是空的")
    if len(raw) > MAX_TXT_BYTES:
        raise TxtImportError(422, f"TXT 太大（上限 20 MB），当前 {len(raw) / 1048576:.1f} MB")
    return raw


def decode_txt(raw: bytes) -> tuple[str, str]:
    """按 UTF-16（带 BOM）→ UTF-8 → GB18030 的顺序解码，兼容 Windows 下常见的中文 TXT 编码。"""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    for enc, label in (("utf-8-sig", "utf-8"), ("gb18030", "gb18030")):
        try:
            return raw.decode(enc), label
        except UnicodeDecodeError:
            continue
    raise TxtImportError(422, "无法识别文件编码（支持 UTF-8 / UTF-16 / GB18030）")


def _match_heading(line: str) -> str | None:
    """识别章节标题行，返回标题；不是标题返回 None。普通章只取「第 N 章」后面的标题文字。"""
    s = (line or "").strip()
    if not s or len(s) > _HEAD_MAX_LEN:
        return None
    if s[-1] in _TRAILING_PUNCT:
        return None
    m = _CHAPTER_LINE_RE.match(s)
    if m:
        return (m.group(2) or "").strip() or "无题"
    for rx in (_SPECIAL_LINE_RE, _FANWAI_LINE_RE):
        m = rx.match(s)
        if m:
            head, rest = m.group(1), (m.group(2) or "").strip()
            return f"{head} {rest}".strip() if rest else head
    return None


def split_chapters(text: str) -> dict[str, Any]:
    """把整本 TXT 切成章节：[{no, title, content, word_count}]，按出现顺序从 1 连续编号。"""
    text = (text or "").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    raw_chapters: list[dict[str, Any]] = []
    preamble: list[str] = []
    cur: dict[str, Any] | None = None
    for raw_line in text.split("\n"):
        line = raw_line.rstrip()
        title = _match_heading(line)
        if title is not None:
            cur = {"title": title, "lines": []}
            raw_chapters.append(cur)
        elif cur is None:
            preamble.append(line)
        else:
            cur["lines"].append(line)

    preamble_text = "\n".join(preamble).strip()
    preamble_wc = pipe._word_count(preamble_text)
    warnings: list[str] = []

    out: list[dict[str, Any]] = []
    for ch in raw_chapters:
        body = "\n".join(ch["lines"])
        body = re.sub(r"[ \t]+\n", "\n", body)
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        if not body:
            warnings.append(f"「{ch['title']}」只有标题没有正文，已跳过")
            continue
        out.append({"title": ch["title"], "content": body, "word_count": pipe._word_count(body)})

    if preamble_wc >= PREAMBLE_KEEP_WORDS:
        has_preface = bool(out) and bool(_PREFACE_RE.match(out[0]["title"]))
        if has_preface:
            warnings.append(f"开头 {preamble_wc} 字的非章节文字已忽略")
        else:
            body = re.sub(r"\n{3,}", "\n\n", preamble_text)
            out.insert(0, {"title": "序章", "content": body, "word_count": pipe._word_count(body)})
            warnings.append(f"开头 {preamble_wc} 字的非章节文字已作为「序章」导入")
    elif preamble_wc > 0:
        warnings.append(f"开头 {preamble_wc} 字的书名 / 简介信息已忽略")

    if len(out) > MAX_CHAPTERS:
        raise TxtImportError(422, f"章节太多（{len(out)} 章，本版本上限 {MAX_CHAPTERS} 章）")
    for i, ch in enumerate(out, start=1):
        ch["no"] = i
    return {"chapters": out, "preamble_chars": preamble_wc, "warnings": warnings}


def preview(filename: str, content_b64: str) -> dict[str, Any]:
    raw = decode_b64(content_b64)
    text, encoding = decode_txt(raw)
    parsed = split_chapters(text)
    chapters = parsed["chapters"]
    total_words = sum(int(c["word_count"]) for c in chapters)
    if not chapters:
        raise TxtImportError(422, "没有识别到「第 N 章 标题」这样的章节标题行，或每个章节都没有正文；请确认 TXT 是按章导出的旧稿")
    return {
        "filename": (filename or "").strip()[:120],
        "suggest_name": _stem(filename)[: projects_svc.NAME_MAX],
        "encoding": encoding,
        "size": len(raw),
        "chapter_count": len(chapters),
        "word_count": total_words,
        "chapters": [{"no": c["no"], "title": c["title"], "word_count": c["word_count"]} for c in chapters[:12]],
        "more_chapters": max(0, len(chapters) - 12),
        "preamble_chars": parsed["preamble_chars"],
        "warnings": parsed["warnings"],
    }


def import_txt(filename: str, content_b64: str, name: str, genre_line: str, idea: str = "") -> dict[str, Any]:
    raw = decode_b64(content_b64)
    text, encoding = decode_txt(raw)
    parsed = split_chapters(text)
    chapters = parsed["chapters"]
    if not chapters:
        raise TxtImportError(422, "没有识别到「第 N 章 标题」这样的章节标题行，或每个章节都没有正文；请确认 TXT 是按章导出的旧稿")

    book_name = (name or "").strip() or _stem(filename)
    idea_text = (idea or "").strip() or f"导入自旧稿《{book_name}》，共 {len(chapters)} 章，继续往下写。"
    project = projects_svc.create_project(book_name, idea_text, genre_line)
    pid = project["id"]
    now = projects_svc._now()

    items: list[dict[str, Any]] = []
    total_words = 0
    state = pipe._default_state()
    for ch in chapters:
        no, title, content, wc = int(ch["no"]), ch["title"], ch["content"], int(ch["word_count"])
        item: dict[str, Any] = {"no": no, "title": title, "volume": 1, "point": "", "hook": "", "dir": f"{no:04d}-{ch_svc._slug(title)}"}
        ch_svc._write_artifact(
            pid,
            item,
            "finalize",
            f"# 第 {no} 章 {title}\n\n{content}",
            {"status": "confirmed", "rev": 1, "updated_at": now, "confirmed_at": now, "word_count": wc, "edited": "manual", "source": "txt-import"},
        )
        items.append(item)
        total_words += wc
    ch_svc._save_index(pid, items)

    # 开书五环节与每章四环节都标为已确认（导入章节视为已定稿、跳过框架 / 初稿 / 审查）
    for sid in pipe.STAGE_FILES:
        state["stages"][sid] = {"status": "confirmed", "rev": 1, "updated_at": now, "confirmed_at": now, "model": None, "gate": None, "error": None, "skipped": "imported"}
    for it in items:
        state["chapters"][str(it["no"])] = {
            sid: {"status": "confirmed", "rev": 1, "updated_at": now, "confirmed_at": now, "model": None} for sid in ch_svc.CHAPTER_STAGES
        }
        ch_svc._write_meta_yaml(pid, it, state)
    plan_lines = ["# 章目录（导入自旧稿）", "", f"> 由 TXT 导入自动生成，共 {len(items)} 章；之后新增的章节会追加在文末。", ""]
    plan_lines += [f"第 {it['no']} 章 {it['title']}" for it in items]
    plan_body = "\n".join(plan_lines)
    pipe._write_artifact(
        pid,
        "plan_chapters",
        plan_body,
        {"status": "confirmed", "rev": 1, "updated_at": now, "confirmed_at": now, "model": None, "word_count": pipe._word_count(plan_body), "edited": "manual", "source": "txt-import"},
    )
    pipe._save_state(pid, state)

    full = projects_svc.load_project(pid)
    full.update(
        {
            "status": "writing",
            "current_stage": "chapter_frame",
            "chapter_count": len(items),
            "word_count": total_words,
            "updated_at": now,
            "imported_from": {
                "filename": (filename or "").strip()[:120],
                "encoding": encoding,
                "chapters": len(items),
                "word_count": total_words,
                "imported_at": now,
            },
        }
    )
    projects_svc.save_project(pid, full)

    return {
        "project": projects_svc.get_project(pid),
        "imported": {
            "filename": (filename or "").strip()[:120],
            "encoding": encoding,
            "chapters": len(items),
            "word_count": total_words,
            "warnings": parsed["warnings"],
            "chapter_titles": [f"第 {it['no']} 章 {it['title']}" for it in items[:5]],
        },
    }
