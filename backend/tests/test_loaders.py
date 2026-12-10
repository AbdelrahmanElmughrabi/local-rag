import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from localrag.loaders import LOADABLE_SUFFIXES, NO_TEXT_WARNING, LoaderError, load_note
from localrag.notes import MAX_CHARS, parse_note


def make_pdf(
    pages: list[str],
    *,
    title: str | None = None,
    password: str | None = None,
) -> bytes:
    """Build a small valid PDF in memory with optional text per page, title and encryption."""
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        if text:
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
            )
            ops = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
            for i, line in enumerate(text.split("\n")):
                escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                ops.append(f"({escaped}) Tj" if i == 0 else f"T* ({escaped}) Tj")
            ops.append("ET")
            stream = DecodedStreamObject()
            stream.set_data("\n".join(ops).encode("latin-1"))
            page[NameObject("/Contents")] = writer._add_object(stream)
    if title is not None:
        writer.add_metadata({"/Title": title})
    if password is not None:
        writer.encrypt(password, algorithm="RC4-128")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_loadable_suffixes():
    assert LOADABLE_SUFFIXES == (".md", ".pdf", ".txt")


def test_markdown_delegates_unchanged():
    raw = b"---\ntitle: Real Title\ntags: [ai]\n---\n# Section\nHello [[Link]].\n"
    assert load_note(raw, "dir/file.md") == parse_note(raw.decode("utf-8"), "dir/file.md")


def test_txt_basic_and_long_split():
    note = load_note(b"Hello plain text.\r\nSecond line.\r\n", "notes/readme.txt")
    assert note.title == "readme"
    assert note.tags == set() and note.links == set() and note.warning is None
    assert len(note.chunks) == 1
    assert note.chunks[0].heading_path == ["readme"]
    assert note.chunks[0].text == "Hello plain text.\nSecond line."

    para = ("word " * 150).strip()  # ~750 chars
    long_raw = "\n\n".join([para] * 8).encode("utf-8")
    long_note = load_note(long_raw, "long.TXT")
    assert len(long_note.chunks) > 1
    assert all(len(c.text) <= MAX_CHARS for c in long_note.chunks)
    assert all(c.heading_path == ["long"] for c in long_note.chunks)
    assert [c.ordinal for c in long_note.chunks] == list(range(len(long_note.chunks)))


def test_pdf_single_and_multipage_with_page_headings():
    raw = make_pdf(["First page content.", "", "Third page content."])
    note = load_note(raw, "papers/study.pdf")
    assert note.title == "study"
    assert note.warning is None
    assert [(c.heading_path, c.ordinal) for c in note.chunks] == [
        (["study", "Page 1"], 0),
        (["study", "Page 3"], 1),
    ]
    assert "First page content." in note.chunks[0].text
    assert "Third page content." in note.chunks[1].text


def test_pdf_title_is_file_name_not_metadata():
    # PDF metadata titles are often junk ("Microsoft Word - doc1.docx"); file names aren't.
    raw = make_pdf(["Page one text."], title="Microsoft Word - doc1.docx")
    note = load_note(raw, "docs/Annual Report.pdf")
    assert note.title == "Annual Report"
    assert note.chunks[0].heading_path == ["Annual Report", "Page 1"]


def test_pdf_long_page_is_split():
    lines = ["sentence " * 12 for _ in range(40)]  # > MAX_CHARS
    raw = make_pdf(["\n".join(lines)])
    note = load_note(raw, "dense.pdf")
    assert len(note.chunks) > 1
    assert all(len(c.text) <= MAX_CHARS for c in note.chunks)
    assert all(c.heading_path == ["dense", "Page 1"] for c in note.chunks)


def test_pdf_without_text_returns_warning_and_no_chunks():
    raw = make_pdf(["", ""])
    note = load_note(raw, "scans/receipt.pdf")
    assert note.title == "receipt"
    assert note.chunks == []
    assert note.warning == NO_TEXT_WARNING


def test_encrypted_pdf_raises_loader_error():
    raw = make_pdf(["secret"], password="open-sesame")
    with pytest.raises(LoaderError, match="password-protected"):
        load_note(raw, "locked.pdf")


def test_corrupt_pdf_raises_loader_error():
    with pytest.raises(LoaderError, match="PDF can't be read:"):
        load_note(b"not a pdf at all", "broken.pdf")
