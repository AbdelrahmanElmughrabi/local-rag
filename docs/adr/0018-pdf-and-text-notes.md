---
status: accepted
date: 2026-12-10
---
# PDF and plain-text files as Notes, behind a Loader seam

ADR-0006 started with Markdown only and left other formats for later behind a `Loader` interface. Vaults also hold PDFs (papers, exported docs) and `.txt` files whose text is worth searching. A Vault now indexes `.md`, `.pdf` and `.txt` files: `load_note(raw, path)` picks the loader by file suffix and returns the same `ParsedNote`, so the Index, search and answers don't change.

- PDFs: text read with `pypdf` (BSD licence, pure Python). The title is the file name (PDF metadata titles are often junk). Each page becomes one or more Chunks under the heading "Page N", and a source link opens the PDF at that page in Obsidian (`#page=N`).
- Text files: split into Chunks with the same size rules as long Markdown sections.
- PDFs without a text layer (scans) are not read: no OCR. They are recorded with no Chunks, so the sync report names them once ("no text layer") and later syncs skip them.

## Considered Options

- PyMuPDF: faster and better layout, but AGPL, which would force that licence on the whole app once it is published (no licence chosen yet).
- OCR (Tesseract or a vision model) for scans: heavy setup on Windows and slow; no scanned PDFs seen in practice yet.
- DOCX and Obsidian canvas files: rare in the Vaults today; can be added later as further loaders.

## Consequences

- New backend dependency `pypdf`.
- "Note" in the Glossary now means any indexed file in a Vault, not only Markdown.
- PDF text order can be off for multi-column layouts; retrieval still works on the words.
