"""Small SQLite helper shared by modules that keep their own database file."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

BUSY_TIMEOUT_S = 10


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """One transaction: commits on success, rolls back on error, always closes.

    Takes the write lock up front (BEGIN IMMEDIATE) and waits up to BUSY_TIMEOUT_S for it, so two
    requests touching the same file queue up instead of failing with "database is locked".
    """
    db = sqlite3.connect(path, timeout=BUSY_TIMEOUT_S, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        if db.in_transaction:  # executescript() commits on its own
            db.execute("COMMIT")
    finally:
        db.close()
