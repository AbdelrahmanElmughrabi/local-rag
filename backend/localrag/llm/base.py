"""Interfaces and errors for chat and embedding models."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


class ChatModel(Protocol):
    """Streams a reply to a list of Messages.

    `stream` yields non-empty text pieces in order; joined, they are the full reply.
    Raises LLMUnavailable or ModelNotFound (possibly on first iteration, since it's lazy).
    """

    name: str

    def stream(self, messages: Sequence[Message]) -> Iterator[str]: ...


class Embedder(Protocol):
    """Turns texts into vectors: one vector per text, all the same length, same text -> same vector.

    `embed([])` returns `[]`. Raises LLMUnavailable or ModelNotFound.
    """

    name: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class LLMError(Exception):
    """Base for model-runtime errors. Messages are written for the user."""


class LLMUnavailable(LLMError):
    """The model runtime can't be reached (not running, wrong URL, timed out)."""


class ModelNotFound(LLMError):
    """The runtime is up but doesn't have the requested model."""
