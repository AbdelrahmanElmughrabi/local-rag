"""Index: stores Chunks with embeddings in LanceDB and searches them (keyword + vector).

Ranking fuses vector and keyword (full-text) results with reciprocal rank fusion. `Hit.score`
is the cosine similarity between the Question and the Chunk (0..1), useful for thresholds.
Records which embedding model built it and refuses to mix models (IndexNeedsRebuild).
"""

from __future__ import annotations

import json
import math
import threading
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import lancedb
import pyarrow as pa
from lancedb.index import FTS

from localrag.embed_cache import EmbedCache, text_hash
from localrag.filters import Filters, FiltersNotReady, with_parents
from localrag.llm import Embedder
from localrag.notes import Chunk, ParsedNote

RRF_K = 60  # standard reciprocal-rank-fusion constant
CANDIDATES_PER_METHOD = 3  # fetch limit * this from each method before fusing

_META_FIELDS = [
    pa.field("tags", pa.list_(pa.string())),
    pa.field("folders", pa.list_(pa.string())),
    pa.field("date", pa.string()),
]

NOTES_SCHEMA = pa.schema(
    [
        ("vault_id", pa.string()),
        ("path", pa.string()),
        ("content_hash", pa.string()),
        ("title", pa.string()),
        *_META_FIELDS,
    ]
)


class IndexNeedsRebuild(Exception):
    """The Index was built with a different embedding model than the one configured."""


@dataclass(frozen=True)
class Hit:
    vault_id: str
    path: str
    title: str
    heading_path: list[str]
    text: str
    score: float  # cosine similarity to the Question, 0..1


def _q(value: str) -> str:
    """Quote a string literal for a LanceDB filter."""
    return "'" + value.replace("'", "''") + "'"


def _expand_tags(tags: Iterable[str]) -> list[str]:
    out: set[str] = set()
    for tag in tags:
        clean = tag.strip().lstrip("#").strip("/").lower()
        if clean:
            out.update(with_parents(clean))
    return sorted(out)


def _expand_folders(path: str) -> list[str]:
    parent = PurePosixPath(path.replace("\\", "/")).parent.as_posix().strip("/")
    return [] if parent in ("", ".") else with_parents(parent)


def _filter_clauses(filters: Filters) -> list[str]:
    clauses: list[str] = []
    if filters.tags:
        vals = ", ".join(_q(t) for t in filters.tags)
        clauses.append(f"array_has_any(tags, [{vals}])")
    if filters.folders:
        vals = ", ".join(_q(f) for f in filters.folders)
        clauses.append(f"array_has_any(folders, [{vals}])")
    if filters.date_from:
        clauses.append(f"date >= {_q(filters.date_from)}")
    if filters.date_to:
        clauses.append(f"date <= {_q(filters.date_to)}")
    return clauses


def _embed_text(title: str, chunk: Chunk) -> str:
    context = " > ".join(chunk.heading_path)
    return f"{title}\n{context}\n\n{chunk.text}" if context else f"{title}\n\n{chunk.text}"


def _cosine(a: Iterable[float], b: Iterable[float]) -> float:
    a, b = list(a), list(b)
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb) if na and nb else 0.0


def _cap_per_note(ranked: list[tuple], limit: int, per_note: int | None) -> list[tuple]:
    """Top `limit` keys (vault_id, path, ordinal), at most `per_note` per Note while other
    Notes remain; then the best skipped ones fill any empty slots. Rank order is kept."""
    if not per_note:
        return ranked[:limit]
    taken: dict[tuple, int] = {}
    chosen: list[tuple] = []
    for key in ranked:
        note = key[:2]
        if taken.get(note, 0) < per_note:
            taken[note] = taken.get(note, 0) + 1
            chosen.append(key)
            if len(chosen) == limit:
                return chosen
    picked = set(chosen)
    chosen += [k for k in ranked if k not in picked][: limit - len(chosen)]
    return sorted(chosen, key=ranked.index)


class Index:
    def __init__(self, data_dir: Path, embedder: Embedder):
        data_dir.mkdir(parents=True, exist_ok=True)
        self._db = lancedb.connect(str(data_dir))
        self._meta_path = data_dir / "index_meta.json"
        self._cache = EmbedCache(data_dir / "embed_cache.db")
        self._embedder = embedder
        meta = json.loads(self._meta_path.read_text("utf-8")) if self._meta_path.exists() else {}
        self._built_with: str | None = meta.get("embed_model")
        self._fts_ready = False
        self._migrated: set[str] = set()
        self._generation = 0
        # Serialises LanceDB table access (writes, reset, reads); slow embed() runs outside it.
        self._write_lock = threading.RLock()

    # --- state ---------------------------------------------------------------

    @property
    def needs_rebuild(self) -> bool:
        return self._built_with is not None and self._built_with != self._embedder.name

    def reset(self) -> None:
        """Delete everything (use when the embedding model changed, then re-sync Vaults)."""
        with self._write_lock:
            self._reset()

    def _reset(self) -> None:
        for name in ("chunks", "notes"):
            if self._exists(name):
                self._db.drop_table(name)
        self._meta_path.unlink(missing_ok=True)
        self._built_with = None
        self._fts_ready = False
        self._migrated.clear()
        self._generation += 1

    def check_model(self) -> None:
        """Raise IndexNeedsRebuild if the index was built with another embedding model."""
        if self.needs_rebuild:
            raise IndexNeedsRebuild(
                f"The index was built with embedding model '{self._built_with}', but the config "
                f"now uses '{self._embedder.name}'. Rebuild the index (re-sync your vaults)."
            )

    def _record_model(self) -> None:
        if self._built_with is None:
            self._built_with = self._embedder.name
            self._meta_path.write_text(json.dumps({"embed_model": self._built_with}), "utf-8")
            self._cache.keep_only(self._built_with)

    # --- tables ----------------------------------------------------------------

    def _exists(self, name: str) -> bool:
        return self._db.table_exists([name])  # this LanceDB API takes a namespace path

    def _ensure_meta_columns(self, name: str, table):
        """Add tags/folders/date columns once to tables created by an older version."""
        if name in self._migrated:
            return table
        existing = set(table.schema.names)
        missing = [f for f in _META_FIELDS if f.name not in existing]
        if missing:
            table.add_columns(missing)
        self._migrated.add(name)
        return table

    def _notes(self):
        if self._exists("notes"):
            return self._ensure_meta_columns("notes", self._db.open_table("notes"))
        self._migrated.add("notes")
        return self._db.create_table("notes", schema=NOTES_SCHEMA)

    def _chunks(self, dim: int | None = None):
        if self._exists("chunks"):
            return self._ensure_meta_columns("chunks", self._db.open_table("chunks"))
        if dim is None:
            return None
        schema = pa.schema(
            [
                ("vault_id", pa.string()),
                ("path", pa.string()),
                ("title", pa.string()),
                ("heading_path", pa.list_(pa.string())),
                ("text", pa.string()),
                ("ordinal", pa.int32()),
                ("vector", pa.list_(pa.float32(), dim)),
                *_META_FIELDS,
            ]
        )
        self._migrated.add("chunks")
        return self._db.create_table("chunks", schema=schema)

    # --- writes ----------------------------------------------------------------

    def put_note(
        self,
        vault_id: str,
        path: str,
        content_hash: str,
        parsed: ParsedNote,
        date: str | None = None,
    ) -> None:
        """Replace everything stored for this Note. Embeds first, so a failing embedder
        leaves the previous version untouched."""
        self.check_model()
        texts = [_embed_text(parsed.title, c) for c in parsed.chunks]
        vectors = self._embed_chunks(texts) if texts else []

        with self._write_lock:
            self._write_note(vault_id, path, content_hash, parsed, vectors, date)

    def _embed_chunks(self, texts: list[str]) -> list[list[float]]:
        model = self._embedder.name
        hashes = [text_hash(t) for t in texts]
        cached = self._cache.get_many(model, hashes)

        missing_hashes: list[str] = []
        missing_texts: list[str] = []
        seen_missing: set[str] = set()
        for h, t in zip(hashes, texts, strict=True):
            if h not in cached and h not in seen_missing:
                seen_missing.add(h)
                missing_hashes.append(h)
                missing_texts.append(t)

        if missing_texts:
            new_vectors = self._embedder.embed(missing_texts)
            fresh = dict(zip(missing_hashes, new_vectors, strict=True))
            self._cache.put_many(model, fresh)
            cached.update(fresh)

        return [cached[h] for h in hashes]

    def _write_note(self, vault_id, path, content_hash, parsed, vectors, date) -> None:
        key = f"vault_id = {_q(vault_id)} AND path = {_q(path)}"
        tags = _expand_tags(parsed.tags)
        folders = _expand_folders(path)
        notes = self._notes()
        notes.delete(key)  # note row last in, first out: a crash mid-way means "re-sync me"
        chunks = self._chunks(len(vectors[0]) if vectors else None)
        if chunks is not None:
            chunks.delete(key)
        if vectors:
            chunks.add(
                [
                    {
                        "vault_id": vault_id,
                        "path": path,
                        "title": parsed.title,
                        "heading_path": c.heading_path,
                        "text": c.text,
                        "ordinal": c.ordinal,
                        "vector": v,
                        "tags": tags,
                        "folders": folders,
                        "date": date,
                    }
                    for c, v in zip(parsed.chunks, vectors, strict=True)
                ]
            )
        notes.add(
            [
                {
                    "vault_id": vault_id,
                    "path": path,
                    "content_hash": content_hash,
                    "title": parsed.title,
                    "tags": tags,
                    "folders": folders,
                    "date": date,
                }
            ]
        )
        self._record_model()

    def optimize(self) -> None:
        """Merge small data files and refresh the keyword index. Call after a batch of writes
        (e.g. at the end of a sync); search results don't change, search speed does."""
        with self._write_lock:
            for name in ("notes", "chunks"):
                if self._exists(name):
                    self._db.open_table(name).optimize()

    def set_path_metadata(self, vault_id: str, path: str, date: str | None = None) -> None:
        """Store path-derived metadata (folders, date, empty tags) for an unreadable Note.

        Leaves content_hash as "" in `notes` so every later sync tries the file again.
        """
        self.check_model()
        key = f"vault_id = {_q(vault_id)} AND path = {_q(path)}"
        folders = _expand_folders(path)
        with self._write_lock:
            chunks = self._chunks()
            if chunks is not None:
                self._rewrite_meta(chunks, key, {"tags": [], "folders": folders, "date": date})
            self._rewrite_meta(
                self._notes(),
                key,
                {"tags": [], "folders": folders, "date": date, "content_hash": ""},
            )

    @staticmethod
    def _rewrite_meta(table, where: str, patch: dict) -> None:
        """Update metadata columns by rewriting matching rows (handles empty list columns)."""
        n = table.count_rows(where)
        if not n:
            return
        rows = table.search().where(where).limit(n).to_list()
        for row in rows:
            row.update(patch)
        table.delete(where)
        table.add(rows)

    def remove_note(self, vault_id: str, path: str) -> None:
        self._delete(f"vault_id = {_q(vault_id)} AND path = {_q(path)}")

    def remove_vault(self, vault_id: str) -> None:
        """Remove every Note of a Vault in one step."""
        self._delete(f"vault_id = {_q(vault_id)}")
        self.optimize()

    def _delete(self, where: str) -> None:
        with self._write_lock:
            self._notes().delete(where)
            chunks = self._chunks()
            if chunks is not None:
                chunks.delete(where)

    # --- reads -----------------------------------------------------------------

    def note_count(self, vault_id: str) -> int:
        with self._write_lock:
            return self._notes().count_rows(f"vault_id = {_q(vault_id)}")

    def note_hashes(self, vault_id: str) -> dict[str, str]:
        with self._write_lock:
            notes = self._notes()
            n = notes.count_rows()
            if not n:
                return {}
            rows = (
                notes.search()
                .where(f"vault_id = {_q(vault_id)}")
                .select(["path", "content_hash", "tags"])
                .limit(n)
                .to_list()
            )
            return {r["path"]: "" if r["tags"] is None else r["content_hash"] for r in rows}

    def filter_options(self, scope: set[str]) -> dict:
        """Available tags and folders in `scope`, counted per Note."""
        if not scope:
            return {"ready": True, "tags": [], "folders": []}
        with self._write_lock:
            if not self._exists("notes"):
                return {"ready": True, "tags": [], "folders": []}
            notes = self._notes()
            n = notes.count_rows()
            if not n:
                return {"ready": True, "tags": [], "folders": []}
            scope_where = f"vault_id IN ({', '.join(_q(v) for v in sorted(scope))})"
            rows = notes.search().where(scope_where).select(["tags", "folders"]).limit(n).to_list()
        ready = True
        tag_counts: Counter[str] = Counter()
        folder_counts: Counter[str] = Counter()
        for r in rows:
            if r["tags"] is None or r["folders"] is None:
                ready = False
                continue
            tag_counts.update(set(r["tags"]))
            folder_counts.update(set(r["folders"]))
        tags = [
            {"name": name, "count": count}
            for name, count in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        folders = [
            {"name": name, "count": count}
            for name, count in sorted(folder_counts.items(), key=lambda kv: kv[0])
        ]
        return {"ready": ready, "tags": tags, "folders": folders}

    def search(
        self,
        text: str,
        scope: set[str],
        limit: int = 8,
        per_note: int | None = None,
        filters: Filters | None = None,
    ) -> list[Hit]:
        """Best `limit` Chunks for `text` within `scope`, ranked by RRF of vector + keyword.

        `per_note` caps how many Chunks one Note may contribute, so a long Note can't fill
        every slot (questions spanning several Notes need the others). Slots the cap leaves
        empty are filled with the best skipped Chunks, so the result size doesn't shrink.
        """
        self.check_model()
        if not scope:
            return []
        scope_where = f"vault_id IN ({', '.join(_q(v) for v in sorted(scope))})"
        active = filters if filters and filters.active else None
        with self._write_lock:
            gen = self._generation
            if active:
                unready = self._notes().count_rows(f"{scope_where} AND tags IS NULL")
                if unready:
                    noun = "note" if unready == 1 else "notes"
                    verb = "hasn't" if unready == 1 else "haven't"
                    raise FiltersNotReady(
                        f"Filters need a sync first: {unready} {noun} {verb} been read for "
                        "tags and dates yet. Sync your vaults and try again."
                    )
            chunks = self._chunks()
            if chunks is None or not chunks.count_rows():
                return []
        where = " AND ".join([scope_where, *_filter_clauses(active)]) if active else scope_where
        n = limit * CANDIDATES_PER_METHOD
        query_vec = self._embedder.embed([text])[0]

        with self._write_lock:
            self.check_model()
            if self._generation != gen:
                raise IndexNeedsRebuild("The index was rebuilt while searching. Try again.")
            chunks = self._chunks()
            if chunks is None or not chunks.count_rows():
                return []
            try:
                by_vector = (
                    chunks.search(query_vec)
                    .distance_type("cosine")
                    .where(where, prefilter=True)
                    .limit(n)
                ).to_list()
            except Exception as e:
                raise IndexNeedsRebuild(
                    "The index is being rebuilt or unavailable. Try again."
                ) from e
            by_keyword = self._keyword_search(chunks, text, where, n)

        rows: dict[tuple, dict] = {}
        fused: dict[tuple, float] = {}
        for ranked in (by_vector, by_keyword):
            for rank, row in enumerate(ranked):
                key = (row["vault_id"], row["path"], row["ordinal"])
                rows.setdefault(key, row)
                fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)

        ranked = sorted(fused, key=fused.get, reverse=True)
        best = _cap_per_note(ranked, limit, per_note)
        return [self._hit(rows[k], query_vec) for k in best]

    def _keyword_search(self, chunks, text: str, where: str, n: int) -> list[dict]:
        try:
            if not self._fts_ready:
                with self._write_lock:
                    if not any(i.index_type == "FTS" for i in chunks.list_indices()):
                        chunks.create_index("text", config=FTS(), replace=True)
                    self._fts_ready = True  # later rows are still searched, just unindexed
            query = chunks.search(text, query_type="fts").where(where, prefilter=True)
            return query.limit(n).to_list()
        except Exception:  # odd query syntax or index trouble: vector-only rather than fail
            return []

    @staticmethod
    def _hit(row: dict, query_vec: list[float]) -> Hit:
        if "_distance" in row:
            cos = 1.0 - float(row["_distance"])
        else:
            cos = _cosine(row["vector"], query_vec)
        return Hit(
            vault_id=row["vault_id"],
            path=row["path"],
            title=row["title"],
            heading_path=list(row["heading_path"] or []),
            text=row["text"],
            score=min(1.0, max(0.0, cos)),
        )
