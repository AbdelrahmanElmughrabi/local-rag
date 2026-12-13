"""parse_note: one Obsidian Markdown Note -> title, frontmatter, tags, links and Chunks.

Pure and deterministic. Never raises: on anything unexpected it falls back to plain-text Chunks.
Chunk text is the section body only; callers add title/heading context when they need it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Any

import yaml

MAX_CHARS = 2400  # ~600 tokens: upper bound for one Chunk
MIN_CHARS = 50  # sibling sections shorter than this are merged under their parent

ATTACHMENT_EXTS = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "bmp", "pdf",
    "mp3", "wav", "ogg", "m4a", "mp4", "webm", "mov", "excalidraw", "canvas",
}  # fmt: skip

_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?\S)[ \t]*#*[ \t]*$")
_EMBED = re.compile(r"!\[\[([^\]|#]*)(#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_WIKILINK = re.compile(r"\[\[([^\]|#]*)(#[^\]|]*)?(?:\|([^\]]*))?\]\]")
_TAG = re.compile(r"(?<![\w/#&])#([\w\-/]*[A-Za-z_\-/][\w\-/]*)")
_INLINE_CODE = re.compile(r"`[^`]*`")
_BLANKS = re.compile(r"\n{3,}")
_HRULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_DATE_START = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:$|[T \t])")
_NAME_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:$|[^0-9])")


@dataclass(frozen=True)
class Chunk:
    heading_path: list[str]
    text: str
    ordinal: int


@dataclass(frozen=True)
class ParsedNote:
    title: str
    frontmatter: dict[str, Any] = field(default_factory=dict)
    tags: set[str] = field(default_factory=set)
    links: set[str] = field(default_factory=set)
    chunks: list[Chunk] = field(default_factory=list)
    warning: str | None = None


def parse_note(text: str, path: str) -> ParsedNote:
    stem = PurePosixPath(path.replace("\\", "/")).stem
    try:
        return _parse(text, stem)
    except Exception:  # pragma: no cover - safety net; tests try hard to never get here
        plain = _normalize(text)
        pieces = split_long(plain.strip()) if plain.strip() else []
        return ParsedNote(title=stem, chunks=[Chunk([], p, i) for i, p in enumerate(pieces)])


def note_date(frontmatter: dict[str, Any], path: str, modified: float | None) -> str | None:
    """Best-guess calendar day (YYYY-MM-DD) for a Note. Pure; never raises."""
    try:
        if isinstance(frontmatter, dict):
            for key in ("date", "created"):
                for k, v in frontmatter.items():
                    if isinstance(k, str) and k.lower() == key:
                        parsed = _parse_date(v)
                        if parsed:
                            return parsed
        stem = PurePosixPath(str(path).replace("\\", "/")).stem
        m = _NAME_DATE.match(stem)
        if m:
            try:
                return date.fromisoformat(m.group(1)).isoformat()
            except ValueError:
                pass
        if isinstance(modified, (int, float)) and not isinstance(modified, bool):
            try:
                return datetime.fromtimestamp(modified).date().isoformat()
            except (OSError, OverflowError, ValueError):
                pass
    except Exception:  # pragma: no cover - defensive safety net
        return None
    return None


def _parse_date(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    text = value.strip().strip("\"'").strip()
    if text.startswith("[[") and text.endswith("]]"):
        text = text[2:-2].split("|", 1)[0].strip()
    m = _DATE_START.match(text)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1)).isoformat()
    except ValueError:
        return None


# --- pipeline ----------------------------------------------------------------


def _normalize(text: str) -> str:
    return text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")


def _parse(text: str, stem: str) -> ParsedNote:
    text = _normalize(text)
    frontmatter, body = _split_frontmatter(text)
    body = _strip_comments(body)

    tags = _frontmatter_tags(frontmatter)
    links: set[str] = set()
    sections = _sections(body, tags, links)
    chunks = _build_chunks(sections)

    title = frontmatter.get("title")
    return ParsedNote(
        title=title.strip() if isinstance(title, str) and title.strip() else stem,
        frontmatter=frontmatter,
        tags=tags,
        links=links,
        chunks=chunks,
    )


def _strip_comments(body: str) -> str:
    """Remove Obsidian %%comments%% (may span lines). Inside code fences %% is literal text."""
    out: list[str] = []
    in_code, fence, in_comment = False, "", False
    for line in body.split("\n"):
        if not in_comment:
            m = _FENCE.match(line)
            if in_code:
                if m and m.group(1) == fence:
                    in_code = False
                out.append(line)
                continue
            if m:
                in_code, fence = True, m.group(1)
                out.append(line)
                continue
        kept, rest = [], line
        while True:
            pos = rest.find("%%")
            if pos < 0:
                if not in_comment:
                    kept.append(rest)
                break
            if not in_comment:
                kept.append(rest[:pos])
            in_comment = not in_comment
            rest = rest[pos + 2 :]
        if not in_comment or kept:
            out.append("".join(kept))
    return "\n".join(out)


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        return {}, text
    lines = text.split("\n")
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            raw, rest = "\n".join(lines[1:i]), "\n".join(lines[i + 1 :])
            try:
                data = yaml.safe_load(raw)
            except yaml.YAMLError:
                data = None
            return (data if isinstance(data, dict) else {}), rest
    return {}, text


def _frontmatter_tags(fm: dict[str, Any]) -> set[str]:
    raw = fm.get("tags", fm.get("tag"))
    if isinstance(raw, str):
        items = re.split(r"[,\s]+", raw)
    elif isinstance(raw, list):
        items = [str(x) for x in raw if x is not None]
    else:
        items = []
    return {t.strip().lstrip("#").lower() for t in items if t.strip().lstrip("#")}


def _rewrite_links(line: str, links: set[str]) -> str:
    def embed(m: re.Match) -> str:
        target = m.group(1).strip()
        if not target or target.rsplit(".", 1)[-1].lower() in ATTACHMENT_EXTS:
            return ""
        links.add(target)
        return f"(embedded: {target})"

    def wikilink(m: re.Match) -> str:
        target, heading, alias = m.group(1).strip(), m.group(2), m.group(3)
        if target:
            links.add(target)
        if alias and alias.strip():
            return alias.strip()
        heading = (heading or "").lstrip("#").strip()
        if heading.startswith("^"):  # block reference
            heading = ""
        return " > ".join(p for p in (target, heading) if p)

    line = _EMBED.sub(embed, line)
    line = _WIKILINK.sub(wikilink, line)
    indent = line[: len(line) - len(line.lstrip())]
    return indent + re.sub(r"[ \t]{2,}", " ", line.lstrip()).rstrip()


def _sections(body: str, tags: set[str], links: set[str]) -> list[tuple[list[str], str]]:
    """Split into (heading_path, body_text) in document order. Code fences are opaque."""
    sections: list[tuple[list[str], list[str]]] = [([], [])]
    stack: list[tuple[int, str]] = []
    in_code, fence = False, ""

    for line in body.split("\n"):
        m_fence = _FENCE.match(line)
        if in_code:
            sections[-1][1].append(line)
            if m_fence and m_fence.group(1) == fence:
                in_code = False
            continue
        if m_fence:
            in_code, fence = True, m_fence.group(1)
            sections[-1][1].append(line)
            continue

        m_head = _HEADING.match(line)
        if m_head:
            level, title = len(m_head.group(1)), _rewrite_links(m_head.group(2), links).strip()
            stack = [(lv, t) for lv, t in stack if lv < level] + [(level, title)]
            sections.append(([t for _, t in stack], []))
            continue

        if _HRULE.match(line):
            continue
        tags.update(t.lower() for t in _TAG.findall(_INLINE_CODE.sub("", line)))
        sections[-1][1].append(_rewrite_links(line, links))

    return [(path, _BLANKS.sub("\n\n", "\n".join(lines)).strip()) for path, lines in sections]


def _build_chunks(sections: list[tuple[list[str], str]]) -> list[Chunk]:
    # 1) drop empty sections, 2) merge tiny siblings under their parent, 3) split long ones
    merged: list[dict[str, Any]] = []
    for path, text in sections:
        if not text:
            continue
        prev = merged[-1] if merged else None
        can_merge = (
            prev is not None
            and bool(path)  # the preamble never merges
            and (prev["merged"] or (bool(prev["path"]) and len(prev["text"]) < MIN_CHARS))
            and len(text) < MIN_CHARS
            and prev["parent"] == path[:-1]  # siblings only
            and len(prev["text"]) + len(text) + len(path[-1]) + 3 <= MAX_CHARS
        )
        if can_merge:
            if not prev["merged"]:
                prev["text"] = f"{prev['path'][-1]}\n{prev['text']}"
                prev["path"], prev["merged"] = prev["parent"], True
            prev["text"] += f"\n\n{path[-1]}\n{text}"
            continue
        merged.append({"path": path, "parent": path[:-1], "text": text, "merged": False})

    chunks: list[Chunk] = []
    for item in merged:
        for piece in split_long(item["text"]):
            chunks.append(Chunk(list(item["path"]), piece, len(chunks)))
    return chunks


def _blocks(text: str) -> list[str]:
    """Paragraph blocks; a fenced code block stays one block."""
    blocks, cur, in_code, fence = [], [], False, ""
    for line in text.split("\n"):
        m = _FENCE.match(line)
        if in_code:
            cur.append(line)
            if m and m.group(1) == fence:
                in_code = False
            continue
        if m:
            in_code, fence = True, m.group(1)
            cur.append(line)
        elif not line.strip():
            if cur:
                blocks.append("\n".join(cur))
                cur = []
        else:
            cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _hard_split(block: str) -> list[str]:
    out, cur = [], ""
    for line in block.split("\n"):
        while len(line) > MAX_CHARS:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:MAX_CHARS])
            line = line[MAX_CHARS:]
        if cur and len(cur) + 1 + len(line) > MAX_CHARS:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return [p for p in out if p.strip()]


def split_long(text: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    out, cur = [], ""
    for block in _blocks(text):
        if len(block) > MAX_CHARS:
            if cur:
                out.append(cur)
                cur = ""
            out.extend(_hard_split(block))
        elif cur and len(cur) + 2 + len(block) > MAX_CHARS:
            out.append(cur)
            cur = block
        else:
            cur = f"{cur}\n\n{block}" if cur else block
    if cur:
        out.append(cur)
    return out
