"""Test adapters: scripted chat and deterministic embeddings. No network."""

from __future__ import annotations

import math
import re
import zlib
from collections.abc import Callable, Iterator, Sequence

from localrag.llm.base import Message

Reply = str | Callable[[Sequence[Message]], str]


class FakeChat:
    """Replies from a script: a list (used in order, last one repeats) or a function of the
    messages. Records every call in `calls`. Streams word by word, like a real model."""

    def __init__(self, replies: list[str] | Callable[[Sequence[Message]], str], name="fake-chat"):
        self.name = name
        self._replies = replies
        self.calls: list[list[Message]] = []

    def stream(self, messages: Sequence[Message]) -> Iterator[str]:
        self.calls.append(list(messages))
        if callable(self._replies):
            text = self._replies(messages)
        else:
            i = min(len(self.calls) - 1, len(self._replies) - 1)
            text = self._replies[i]
        yield from re.findall(r"\S+\s*", text) or [text]


class FakeEmbedder:
    """Hashed bag-of-words vectors, L2-normalised: texts sharing words score higher on cosine
    similarity, so retrieval tests behave sensibly without a real model."""

    def __init__(self, dim: int = 256, name: str = "fake-embed"):
        self.dim = dim
        self.name = name

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower()):
            v[zlib.crc32(word.encode()) % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in v))
        return [x / norm for x in v] if norm else v
