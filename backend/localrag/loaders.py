"""Loader seam: raw bytes + Vault-relative path -> ParsedNote.

Dispatches by lower-cased file suffix (.md, .pdf, .txt). Markdown stays in notes.py;
plain-text and PDF files reuse its long-section splitting rules.
"""

from __future__ import annotations

import io
from pathlib import PurePosixPath

from pypdf import PdfReader
from pypdf.errors import DependencyError, FileNotDecryptedError

from localrag.notes import Chunk, ParsedNote, parse_note, split_long

LOADABLE_SUFFIXES = (".md", ".pdf", ".txt")
NO_TEXT_WARNING = "no text layer (scanned PDF?); not indexed"


class LoaderError(Exception):
    """A Note file couldn't be read or decoded by its loader."""


def load_note(raw: bytes, path: str) -> ParsedNote:
    p = PurePosixPath(path.replace("\\", "/"))
    suffix = p.suffix.lower()
    if suffix == ".md":
        return parse_note(raw.decode("utf-8", errors="replace"), path)
    if suffix == ".txt":
        return _load_txt(raw, p.stem)
    if suffix == ".pdf":
        return _load_pdf(raw, p.stem)
    raise LoaderError(f"Unsupported file type: {suffix or '(none)'}")


def _load_txt(raw: bytes, stem: str) -> ParsedNote:
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    pieces = split_long(text) if text else []
    chunks = [Chunk([stem], piece, i) for i, piece in enumerate(pieces)]
    return ParsedNote(title=stem, chunks=chunks)


def _load_pdf(raw: bytes, stem: str) -> ParsedNote:
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except (FileNotDecryptedError, DependencyError) as e:
                raise LoaderError("PDF is password-protected") from e
            if not ok:
                raise LoaderError("PDF is password-protected")

        title = stem  # metadata titles are often junk ("Microsoft Word - doc1.docx")
        chunks: list[Chunk] = []
        for n, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            if not text:
                continue
            for piece in split_long(text):
                chunks.append(Chunk([title, f"Page {n}"], piece, len(chunks)))
    except LoaderError:
        raise
    except FileNotDecryptedError as e:
        raise LoaderError("PDF is password-protected") from e
    except Exception as e:
        reason = str(e).strip() or type(e).__name__
        raise LoaderError(f"PDF can't be read: {reason}") from e

    if not chunks:
        return ParsedNote(title=title, chunks=[], warning=NO_TEXT_WARNING)
    return ParsedNote(title=title, chunks=chunks)
