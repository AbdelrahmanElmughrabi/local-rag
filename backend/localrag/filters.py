"""Filters: narrow a search inside its Scope by tag, folder and date. Plain data.

Fields narrow together (AND); several tags or several folders widen (any of them).
A tag matches its nested tags, a folder its subfolders. Dates are inclusive ISO days.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date


class InvalidFilters(ValueError):
    """A filter value can't be used (bad date, reversed range)."""


class FiltersNotReady(Exception):
    """Some Notes in Scope have no tags/folders/date stored yet (Index from an older version)."""


@dataclass(frozen=True)
class Filters:
    tags: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()
    date_from: str | None = None  # YYYY-MM-DD, inclusive
    date_to: str | None = None  # YYYY-MM-DD, inclusive

    @property
    def active(self) -> bool:
        return bool(self.tags or self.folders or self.date_from or self.date_to)

    @classmethod
    def build(
        cls,
        tags: Iterable[str] | None = None,
        folders: Iterable[str] | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> Filters:
        """Clean up raw input. Raises InvalidFilters."""
        start, end = _day(date_from), _day(date_to)
        if start and end and start > end:
            raise InvalidFilters(f"The start date {start} is after the end date {end}.")
        clean_tags = {t.strip().lstrip("#").strip("/").lower() for t in tags or ()}
        clean_folders = {f.strip().replace("\\", "/").strip("/") for f in folders or ()}
        return cls(
            tags=tuple(sorted(clean_tags - {""})),
            folders=tuple(sorted(clean_folders - {""})),
            date_from=start,
            date_to=end,
        )


def _day(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as e:
        raise InvalidFilters(f"'{text}' is not a date (use YYYY-MM-DD).") from e


def with_parents(path: str) -> list[str]:
    """'a/b/c' -> ['a', 'a/b', 'a/b/c']: what a nested tag or folder is stored as."""
    parts = [p for p in path.split("/") if p]
    return ["/".join(parts[: i + 1]) for i in range(len(parts))]
