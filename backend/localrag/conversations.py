"""Conversations: saved Conversations and their messages (SQLite).

Scope `None` means "all registered Vaults", so Vaults added later are included automatically.
Plain data: the Assistant decides what goes in; this module only stores it.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from localrag.filters import Filters
from localrag.sqlite import connect

DEFAULT_TITLE = "New conversation"
Role = Literal["user", "assistant"]
Mode = Literal["grounded", "general", "find"]


class ConversationNotFound(Exception):
    """No Conversation has this id."""


@dataclass(frozen=True)
class Conversation:
    id: str
    title: str
    scope: frozenset[str] | None  # None = all registered Vaults
    created_at: str
    updated_at: str
    filters: Filters | None = None


@dataclass(frozen=True)
class Message:
    id: int
    conversation_id: str
    role: Role
    content: str
    mode: Mode | None = None  # set on assistant messages
    citations: list[dict[str, Any]] = field(default_factory=list)
    not_found: bool = False
    created_at: str = ""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _scope_json(scope: set[str] | frozenset[str] | None) -> str | None:
    return None if scope is None else json.dumps(sorted(scope))


def _filters_json(filters: Filters | None) -> str | None:
    if filters is None or not filters.active:
        return None
    return json.dumps(
        {
            "tags": list(filters.tags),
            "folders": list(filters.folders),
            "date_from": filters.date_from,
            "date_to": filters.date_to,
        }
    )


def _filters_from_json(raw: str | None) -> Filters | None:
    if raw is None:
        return None
    data = json.loads(raw)
    f = Filters(
        tags=tuple(data.get("tags") or ()),
        folders=tuple(data.get("folders") or ()),
        date_from=data.get("date_from"),
        date_to=data.get("date_to"),
    )
    return f if f.active else None


class Conversations:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self._path = data_dir / "conversations.db"
        with connect(self._path) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, scope TEXT, filters TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    activity INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL, content TEXT NOT NULL, mode TEXT,
                    citations TEXT NOT NULL DEFAULT '[]', not_found INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS messages_by_conversation
                    ON messages(conversation_id, id);
                """
            )
            cols = {r["name"] for r in db.execute("PRAGMA table_info(conversations)")}
            if "filters" not in cols:
                db.execute("ALTER TABLE conversations ADD COLUMN filters TEXT")

    # --- conversations ------------------------------------------------------------

    def create(
        self,
        scope: set[str] | None = None,
        title: str | None = None,
        filters: Filters | None = None,
    ) -> Conversation:
        cid, now = uuid.uuid4().hex[:12], _now()
        with connect(self._path) as db:
            db.execute(
                "INSERT INTO conversations"
                " (id, title, scope, filters, created_at, updated_at, activity)"
                " VALUES (?,?,?,?,?,?,"
                " (SELECT COALESCE(MAX(activity), 0) + 1 FROM conversations))",
                (
                    cid,
                    (title or "").strip() or DEFAULT_TITLE,
                    _scope_json(scope),
                    _filters_json(filters),
                    now,
                    now,
                ),
            )
        return self.get(cid)

    def get(self, conversation_id: str) -> Conversation:
        with connect(self._path) as db:
            row = self._row(db, conversation_id)
        return self._conversation(row)

    def list(self) -> list[Conversation]:
        with connect(self._path) as db:
            rows = db.execute("SELECT * FROM conversations ORDER BY activity DESC").fetchall()
        return [self._conversation(r) for r in rows]

    def rename(self, conversation_id: str, title: str) -> None:
        if not title.strip():
            raise ValueError("Title can't be empty.")
        self._update(conversation_id, "title = ?", title.strip())

    def set_scope(self, conversation_id: str, scope: set[str] | None) -> None:
        self._update(conversation_id, "scope = ?", _scope_json(scope))

    def set_filters(self, conversation_id: str, filters: Filters | None) -> None:
        self._update(conversation_id, "filters = ?", _filters_json(filters))

    def delete(self, conversation_id: str) -> None:
        with connect(self._path) as db:
            self._row(db, conversation_id)
            db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    # --- messages -----------------------------------------------------------------

    def add_message(
        self,
        conversation_id: str,
        role: Role,
        content: str,
        *,
        mode: Mode | None = None,
        citations: list[dict[str, Any]] | None = None,
        not_found: bool = False,
    ) -> Message:
        if role not in ("user", "assistant"):
            raise ValueError(f"Unknown role '{role}'.")
        now = _now()
        with connect(self._path) as db:
            self._row(db, conversation_id)
            cur = db.execute(
                "INSERT INTO messages (conversation_id, role, content, mode, citations, not_found,"
                " created_at) VALUES (?,?,?,?,?,?,?)",
                (conversation_id, role, content, mode, json.dumps(citations or []),
                 int(not_found), now),
            )  # fmt: skip
            self._touch(db, conversation_id, now)
            row = db.execute("SELECT * FROM messages WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._message(row)

    def add_exchange(
        self,
        conversation_id: str,
        question: str,
        answer: str,
        *,
        mode: Mode | None = None,
        citations: list[dict[str, Any]] | None = None,
        not_found: bool = False,
        title: str | None = None,
    ) -> Message:
        """Save a Question and its Answer in one transaction so concurrent asks stay paired."""
        now = _now()
        with connect(self._path) as db:
            conv = self._row(db, conversation_id)
            if title and title.strip() and conv["title"] == DEFAULT_TITLE:
                has_msgs = db.execute(
                    "SELECT 1 FROM messages WHERE conversation_id = ? LIMIT 1",
                    (conversation_id,),
                ).fetchone()
                if has_msgs is None:
                    db.execute(
                        "UPDATE conversations SET title = ? WHERE id = ?",
                        (title.strip(), conversation_id),
                    )
            db.execute(
                "INSERT INTO messages (conversation_id, role, content, mode, citations, not_found,"
                " created_at) VALUES (?,?,?,?,?,?,?)",
                (conversation_id, "user", question, None, "[]", 0, now),
            )
            cur = db.execute(
                "INSERT INTO messages (conversation_id, role, content, mode, citations, not_found,"
                " created_at) VALUES (?,?,?,?,?,?,?)",
                (conversation_id, "assistant", answer, mode, json.dumps(citations or []),
                 int(not_found), now),
            )  # fmt: skip
            self._touch(db, conversation_id, now)
            row = db.execute("SELECT * FROM messages WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._message(row)

    def messages(self, conversation_id: str, last: int | None = None) -> list[Message]:
        """Oldest first. `last=n` returns only the n most recent (still oldest first)."""
        with connect(self._path) as db:
            self._row(db, conversation_id)
            rows = db.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
                (conversation_id, -1 if last is None else last),
            ).fetchall()
        return [self._message(r) for r in reversed(rows)]

    # --- internals ----------------------------------------------------------------

    @staticmethod
    def _row(db: sqlite3.Connection, conversation_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if row is None:
            raise ConversationNotFound(f"No conversation with id '{conversation_id}'.")
        return row

    def _update(self, conversation_id: str, assignment: str, value: Any) -> None:
        with connect(self._path) as db:
            self._row(db, conversation_id)
            db.execute(
                f"UPDATE conversations SET {assignment} WHERE id = ?", (value, conversation_id)
            )
            self._touch(db, conversation_id, _now())

    @staticmethod
    def _touch(db: sqlite3.Connection, conversation_id: str, now: str) -> None:
        db.execute(
            "UPDATE conversations SET updated_at = ?,"
            " activity = (SELECT MAX(activity) + 1 FROM conversations) WHERE id = ?",
            (now, conversation_id),
        )

    @staticmethod
    def _conversation(row: sqlite3.Row) -> Conversation:
        scope = None if row["scope"] is None else frozenset(json.loads(row["scope"]))
        return Conversation(
            row["id"],
            row["title"],
            scope,
            row["created_at"],
            row["updated_at"],
            _filters_from_json(row["filters"]),
        )

    @staticmethod
    def _message(row: sqlite3.Row) -> Message:
        return Message(
            id=row["id"],
            conversation_id=row["conversation_id"],
            role=row["role"],
            content=row["content"],
            mode=row["mode"],
            citations=json.loads(row["citations"]),
            not_found=bool(row["not_found"]),
            created_at=row["created_at"],
        )
