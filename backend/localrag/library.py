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
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from localrag.index import Index, IndexNeedsRebuild
from localrag.llm import LLMError
from localrag.loaders import LOADABLE_SUFFIXES, LoaderError, load_note
from localrag.notes import note_date
from localrag.sqlite import connect

ALWAYS_SKIP_DIRS = {".obsidian", ".trash", ".git"}
MAX_VAULT_NAME = 80
MAX_VAULT_DESCRIPTION = 300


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
    description: str = ""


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
        self._locks_guard = threading.Lock()
        self._sync_locks: dict[str, threading.Lock] = {}
        self._progress_lock = threading.Lock()
        self._progress: dict[str, tuple[int, int]] = {}
        with self._db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS vaults ("
                " id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,"
                " norm_path TEXT NOT NULL UNIQUE, added_at TEXT NOT NULL, last_sync TEXT,"
                " description TEXT NOT NULL DEFAULT '')"
            )
            cols = {r["name"] for r in db.execute("PRAGMA table_info(vaults)")}
            if "description" not in cols:
                db.execute("ALTER TABLE vaults ADD COLUMN description TEXT NOT NULL DEFAULT ''")

    def _db(self):
        return connect(self._db_path)

    def _vault_lock(self, vault_id: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._sync_locks.get(vault_id)
            if lock is None:
                lock = threading.Lock()
                self._sync_locks[vault_id] = lock
            return lock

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

    def update_vault(
        self, vault_id: str, *, name: str | None = None, description: str | None = None
    ) -> Vault:
        self._get(vault_id)
        updates: list[str] = []
        params: list[str] = []
        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise VaultError("Vault name must not be empty.")
            if len(clean_name) > MAX_VAULT_NAME:
                raise VaultError(f"Vault name must be at most {MAX_VAULT_NAME} characters.")
            updates.append("name = ?")
            params.append(clean_name)
        if description is not None:
            clean_desc = (
                description.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").strip()
            )
            if len(clean_desc) > MAX_VAULT_DESCRIPTION:
                raise VaultError(
                    f"Vault description must be at most {MAX_VAULT_DESCRIPTION} characters."
                )
            updates.append("description = ?")
            params.append(clean_desc)
        if updates:
            params.append(vault_id)
            with self._db() as db:
                db.execute(f"UPDATE vaults SET {', '.join(updates)} WHERE id = ?", params)
        return self._get(vault_id)

    def remove_vault(self, vault_id: str) -> None:
        with self._vault_lock(vault_id):
            self._get(vault_id)
            self._index.remove_vault(vault_id)
            with self._db() as db:
                db.execute("DELETE FROM vaults WHERE id = ?", (vault_id,))

    def vaults(self) -> list[Vault]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM vaults ORDER BY added_at, name").fetchall()
        return [self._vault(r) for r in rows]

    def vault_ids(self) -> set[str]:
        """Ids of all registered Vaults (cheap: no Note counts)."""
        with self._db() as db:
            return {r["id"] for r in db.execute("SELECT id FROM vaults")}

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
            note_count=self._index.note_count(row["id"]),
            description=row["description"],
        )

    # --- sync -------------------------------------------------------------------

    def progress(self, vault_id: str) -> dict[str, int] | None:
        with self._progress_lock:
            entry = self._progress.get(vault_id)
        if entry is None:
            return None
        return {"done": entry[0], "total": entry[1]}

    def _set_progress(self, vault_id: str, done: int, total: int) -> None:
        with self._progress_lock:
            self._progress[vault_id] = (done, total)

    def _clear_progress(self, vault_id: str) -> None:
        with self._progress_lock:
            self._progress.pop(vault_id, None)

    def sync_all(self) -> list[SyncReport]:
        reports = []
        for v in self.vaults():
            try:
                reports.append(self.sync(v.id))
            except VaultError as e:
                reports.append(SyncReport(vault_id=v.id, errors=[("", str(e))]))
        return reports

    def sync(self, vault_id: str) -> SyncReport:
        with self._vault_lock(vault_id):
            return self._sync_locked(vault_id)

    def _sync_locked(self, vault_id: str) -> SyncReport:
        vault = self._get(vault_id)
        root = Path(vault.path)
        if not (root / ".obsidian").is_dir():
            raise VaultError(
                f"Vault '{vault.name}' can't be found at '{root}'. Nothing was removed; "
                "reconnect the drive or remove the vault."
            )
        self._index.check_model()  # even if nothing changed, a stale index must not pass
        started = time.monotonic()
        report = SyncReport(vault_id=vault_id)
        known = self._index.note_hashes(vault_id)
        seen: set[str] = set()
        aborted = False
        files = list(self._note_files(root))
        total = len(files)
        self._set_progress(vault_id, 0, total)
        try:
            for done, (rel, file) in enumerate(files, start=1):
                seen.add(rel)
                try:
                    raw = file.read_bytes()
                    digest = hashlib.sha256(raw).hexdigest()
                    if known.get(rel) == digest:
                        report.unchanged += 1
                        continue
                    parsed = load_note(raw, rel)
                    self._index.put_note(
                        vault_id,
                        rel,
                        digest,
                        parsed,
                        date=note_date(parsed.frontmatter, rel, file.stat().st_mtime),
                    )
                    if parsed.warning:
                        report.errors.append((rel, parsed.warning))
                    (report.updated if rel in known else report.added).append(rel)
                except IndexNeedsRebuild:
                    raise  # systemic: stop, the user has to rebuild first
                except LLMError as e:
                    if not report.added and not report.updated:
                        raise  # model down from the start: abort so caller sees 503
                    report.errors.append((rel, str(e)))
                    aborted = True
                    break
                except LoaderError as e:
                    report.errors.append((rel, str(e)))
                    self._fallback_metadata(vault_id, rel, file, known)
                except Exception as e:
                    report.errors.append((rel, _readable(e)))
                    self._fallback_metadata(vault_id, rel, file, known)
                finally:
                    self._set_progress(vault_id, done, total)

            if not aborted:
                for rel in sorted(set(known) - seen):
                    self._index.remove_note(vault_id, rel)
                    report.removed.append(rel)

            if report.added or report.updated or report.removed:
                self._index.optimize()
            if not aborted:
                with self._db() as db:
                    db.execute("UPDATE vaults SET last_sync = ? WHERE id = ?", (_now(), vault_id))
        finally:
            self._clear_progress(vault_id)
        report.seconds = round(time.monotonic() - started, 2)
        return report

    def _fallback_metadata(
        self, vault_id: str, rel: str, file: Path, known: dict[str, str]
    ) -> None:
        """Unblock filters when an upgraded Note fails to read; next sync will retry it."""
        if known.get(rel) != "":
            return
        try:
            mtime: float | None = file.stat().st_mtime
        except OSError:
            mtime = None
        self._index.set_path_metadata(vault_id, rel, date=note_date({}, rel, mtime))

    def _note_files(self, root: Path):
        """Yield (relative posix path, file) for every Note, in a stable order."""
        skip = self._templates_folder(root)
        skip_rel = os.path.normcase(skip) if skip else None
        for dirpath, dirnames, filenames in os.walk(root):
            current = Path(dirpath)
            keep = []
            for d in sorted(dirnames):
                sub = current / d
                rel = sub.relative_to(root).as_posix()
                if d.startswith(".") or d in ALWAYS_SKIP_DIRS:
                    continue
                if skip_rel and os.path.normcase(rel) == skip_rel:
                    continue
                if (sub / ".obsidian").is_dir():  # nested vault: register it on its own
                    continue
                keep.append(d)
            dirnames[:] = keep
            for name in sorted(filenames):
                if name.lower().endswith(LOADABLE_SUFFIXES):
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
        if not isinstance(folder, str):
            return None
        return folder.replace("\\", "/").strip("/") or None


def _readable(e: Exception) -> str:
    """A per-note sync error a person can act on."""
    if isinstance(e, OSError):
        return f"Couldn't read this file ({e.strerror or e}). Check that it opens in Obsidian."
    return f"Couldn't index this note ({type(e).__name__}: {e})."
