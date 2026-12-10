# Local RAG — project notes for Claude

## Notes repo
Design notes, dev log, retros, open questions, research, private eval notes and handoffs live in the separate private notes repo **`local-rag-notes`** at `~/dev/local-rag-notes` (an Obsidian vault). Never put notes in this repo.

Keep it current while developing:
- **New open question** → `02 Decisions/Open Questions.md` (notes repo). Don't present undecided things as decided.
- **Option research** → `04 Research/` (notes repo).
- **End of a working session** → add/append `05 Dev Log/YYYY-MM-DD.md` (notes repo): done, open, next, naming both repos. Commit in both repos; remind the user to push both.
- **Private eval sets and kept eval results** → `eval/` (notes repo). Run them from here with `--questions ~/dev/local-rag-notes/eval/<set>.yaml`; this repo only has the demo set.
- Tag Windows-only things `#linux-port`. Use `[[wikilinks]]` between notes.

## In this repo
- **Decisions** → ADRs in `docs/adr/` (`NNNN-slug.md`), the only home for decisions. Then add a row to `02 Decisions/Decision Log.md` in the notes repo (link, don't copy) and tick it in `Open Questions.md`.
- **Specs and tickets** → `docs/specs/` or GitHub issues. **Terms** → `GLOSSARY.md`.
- **Module context** → `backend/CONTEXT.md`, `web/CONTEXT.md`.
- Keep it sanitized: this repo is meant to go public (no personal details, real vault paths or private eval content).
