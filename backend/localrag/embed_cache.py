"""Embedding cache: stores Chunk vectors by (model, text_hash) in SQLite.

Vectors are packed as little-endian float32 bytes. Each call opens its own connection via
`localrag.sqlite.connect`, so several threads can share one cache safely.
"""

from __future__ import annotations

import hashlib
import sys
from array import array
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from localrag.sqlite import connect

# Stay within 500 SQL parameters per query (1 param is used for `model`).
_MAX_HASHES_PER_QUERY = 499


def text_hash(text: str) -> str:
    """SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pack(vector: Sequence[float]) -> bytes:
    arr = array("f", vector)
    if sys.byteorder != "little":
        arr.byteswap()
    return arr.tobytes()


def _unpack(blob: bytes, dim: int) -> list[float]:
    arr = array("f")
    arr.frombytes(blob)
    if sys.byteorder != "little":
        arr.byteswap()
    if len(arr) != dim:
        raise ValueError(f"Corrupt cached vector: expected dim {dim}, got {len(arr)}")
    return arr.tolist()


class EmbedCache:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        with connect(self._path) as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS vectors (
                    model TEXT NOT NULL,
                    hash TEXT NOT NULL,
                    dim INTEGER NOT NULL,
                    vector BLOB NOT NULL,
                    PRIMARY KEY (model, hash)
                )
                """
            )

    def get_many(self, model: str, hashes: Iterable[str]) -> dict[str, list[float]]:
        unique = list(dict.fromkeys(hashes))
        if not unique:
            return {}
        found: dict[str, list[float]] = {}
        with connect(self._path) as db:
            for i in range(0, len(unique), _MAX_HASHES_PER_QUERY):
                batch = unique[i : i + _MAX_HASHES_PER_QUERY]
                placeholders = ",".join("?" * len(batch))
                rows = db.execute(
                    f"SELECT hash, dim, vector FROM vectors "
                    f"WHERE model = ? AND hash IN ({placeholders})",
                    [model, *batch],
                ).fetchall()
                for row in rows:
                    found[row["hash"]] = _unpack(row["vector"], row["dim"])
        return found

    def put_many(self, model: str, items: Mapping[str, Sequence[float]]) -> None:
        if not items:
            return
        rows = [(model, h, len(v), _pack(v)) for h, v in items.items()]
        with connect(self._path) as db:
            db.executemany(
                "INSERT OR REPLACE INTO vectors (model, hash, dim, vector) VALUES (?, ?, ?, ?)",
                rows,
            )

    def keep_only(self, model: str) -> None:
        with connect(self._path) as db:
            db.execute("DELETE FROM vectors WHERE model != ?", (model,))
