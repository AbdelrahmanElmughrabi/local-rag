---
status: accepted
date: 2026-12-09
---
# Obsidian Markdown is the first document type

Only Obsidian vaults / Markdown files are ingested at first; PDF, DOCX and others come later behind the same `Loader` interface. Markdown is clean text with no OCR or layout problems, which keeps the focus on retrieval quality.

## Consequences

Ingestion is Obsidian-aware:

- Chunk by heading structure and keep the heading path (`Note > Section > Subsection`).
- Frontmatter and `#tags` become metadata; `[[wikilinks]]` resolve to plain text, with targets kept as metadata.
- `.obsidian/`, `.trash/` and the templates folder are skipped.
- Citations point to Note + heading.
- Re-indexing is incremental (by content hash), since vaults change daily.
