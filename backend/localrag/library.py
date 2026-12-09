"""Library: the registered Vaults, kept in sync with the Index.

Reads Vaults, never writes to them. Sync is incremental (content hash per Note): new and
changed Notes are parsed and indexed, deleted ones removed, a rename is a delete + add.
Per-Note problems are reported and skipped; a model-runtime failure aborts the sync.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from localrag.index import Index, IndexNeedsRebuild
from localrag.llm import LLMError
from localrag.notes import parse_note

ALWAYS_SKIP_DIRS = {".obsidian", ".trash", ".git"}


class VaultError(Exception):
    """A Vault can't be added or synced (bad path, duplicate, folder missing)."""


class VaultNotFound(VaultError):
    """No registered Vault has this id."""


@dataclass(frozen=True)
class Vault:
    id: str
    name: str
    path: str
    added_at: str
    last_sync: str | None
    note_count: int


@dataclass
class SyncReport:
    vault_id: str
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)  # (note path, message)
    seconds: float = 0.0


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _norm(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


class Library:
    def __init__(self, data_dir: Path, index: Index):
        data_dir.mkdir(parents=True, exist_ok=True)
        self._db_path = data_dir / "library.db"
        self._index = index
        with self._db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS vaults ("
                " id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,"
                " norm_path TEXT NOT NULL UNIQUE, added_at TEXT NOT NULL, last_sync TEXT)"
            )

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        """A connection that commits on success, rolls back on error, and always closes."""
        db = sqlite3.connect(self._db_path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # --- registry ---------------------------------------------------------------

    def add_vault(self, path: Path | str) -> Vault:
        root = Path(path).expanduser()
        if not root.is_dir():
            raise VaultError(f"'{root}' does not exist or is not a folder.")
        if not (root / ".obsidian").is_dir():
            raise VaultError(f"'{root}' is not an Obsidian vault (no .obsidian folder).")
        root = root.resolve()
        vault_id = uuid.uuid4().hex[:12]
        try:
            with self._db() as db:
                db.execute(
                    "INSERT INTO vaults (id, name, path, norm_path, added_at) VALUES (?,?,?,?,?)",
                    (vault_id, root.name, str(root), _norm(root), _now()),
                )
        except sqlite3.IntegrityError as e:
            raise VaultError(f"'{root}' is already registered.") from e
        return self._get(vault_id)

    def remove_vault(self, vault_id: str) -> None:
        self._get(vault_id)
        for path in self._index.note_hashes(vault_id):
            self._index.remove_note(vault_id, path)
        with self._db() as db:
            db.execute("DELETE FROM vaults WHERE id = ?", (vault_id,))

    def vaults(self) -> list[Vault]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM vaults ORDER BY added_at, name").fetchall()
        return [self._vault(r) for r in rows]

    def _get(self, vault_id: str) -> Vault:
        with self._db() as db:
            row = db.execute("SELECT * FROM vaults WHERE id = ?", (vault_id,)).fetchone()
        if row is None:
            raise VaultNotFound(f"No vault with id '{vault_id}'.")
        return self._vault(row)

    def _vault(self, row: sqlite3.Row) -> Vault:
        return Vault(
            id=row["id"],
            name=row["name"],
            path=row["path"],
            added_at=row["added_at"],
            last_sync=row["last_sync"],
            note_count=len(self._index.note_hashes(row["id"])),
        )

    # --- sync -------------------------------------------------------------------

    def sync_all(self) -> list[SyncReport]:
        reports = []
        for v in self.vaults():
            try:
                reports.append(self.sync(v.id))
            except VaultError as e:
                reports.append(SyncReport(vault_id=v.id, errors=[("", str(e))]))
        return reports

    def sync(self, vault_id: str) -> SyncReport:
        vault = self._get(vault_id)
        root = Path(vault.path)
        if not (root / ".obsidian").is_dir():
            raise VaultError(
                f"Vault '{vault.name}' can't be found at '{root}'. Nothing was removed; "
                "reconnect the drive or remove the vault."
            )
        started = time.monotonic()
        report = SyncReport(vault_id=vault_id)
        known = self._index.note_hashes(vault_id)
        seen: set[str] = set()

        for rel, file in self._note_files(root):
            seen.add(rel)
            try:
                raw = file.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                if known.get(rel) == digest:
                    report.unchanged += 1
                    continue
                parsed = parse_note(raw.decode("utf-8", errors="replace"), rel)
                self._index.put_note(vault_id, rel, digest, parsed)
                (report.updated if rel in known else report.added).append(rel)
            except (LLMError, IndexNeedsRebuild):
                raise  # systemic: stop, the user has to fix something first
            except Exception as e:
                report.errors.append((rel, f"{type(e).__name__}: {e}"))

        for rel in sorted(set(known) - seen):
            self._index.remove_note(vault_id, rel)
            report.removed.append(rel)

        if report.added or report.updated or report.removed:
            self._index.optimize()
        with self._db() as db:
            db.execute("UPDATE vaults SET last_sync = ? WHERE id = ?", (_now(), vault_id))
        report.seconds = round(time.monotonic() - started, 2)
        return report

    def _note_files(self, root: Path):
        """Yield (relative posix path, file) for every Note, in a stable order."""
        skip_rel = self._templates_folder(root)
        for dirpath, dirnames, filenames in os.walk(root):
            current = Path(dirpath)
            keep = []
            for d in sorted(dirnames):
                sub = current / d
                rel = sub.relative_to(root).as_posix()
                if d.startswith(".") or d in ALWAYS_SKIP_DIRS:
                    continue
                if skip_rel and rel == skip_rel:
                    continue
                if (sub / ".obsidian").is_dir():  # nested vault: register it on its own
                    continue
                keep.append(d)
            dirnames[:] = keep
            for name in sorted(filenames):
                if name.lower().endswith(".md"):
                    file = current / name
                    yield file.relative_to(root).as_posix(), file

    @staticmethod
    def _templates_folder(root: Path) -> str | None:
        """Obsidian's configured templates folder (core Templates plugin), if any."""
        cfg = root / ".obsidian" / "templates.json"
        try:
            folder = json.loads(cfg.read_text(encoding="utf-8")).get("folder")
        except (OSError, ValueError, AttributeError):
            return None
        return folder.strip("/").replace("\\", "/") if isinstance(folder, str) and folder else None
