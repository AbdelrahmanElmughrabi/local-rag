"""Assistant: a Question in a Conversation -> a streamed Answer with Citations.

Grounded mode (default): rewrite follow-ups into a standalone Question, search the
Conversation's Scope, drop weak matches, answer only from the numbered sources and cite them.
Nothing relevant -> NotFound (never a guess). General mode: model-only, labelled as such.
Every Question and Answer is saved in Conversations.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from itertools import chain
from typing import Literal

from localrag.conversations import Conversations
from localrag.conversations import Message as SavedMessage
from localrag.index import Hit, Index, IndexNeedsRebuild
from localrag.llm import ChatModel, LLMError, Message, ModelNotFound

Mode = Literal["grounded", "general"]
NOT_FOUND_MARK = "NOT_FOUND"
TITLE_MAX = 60

# Small local models follow instructions best when they come right after the sources,
# inside the user message, with a short system prompt (tested on llama3.2 3B, T8).
GROUNDED_SYSTEM = (
    "You are a careful assistant answering the reader's questions from their personal notes. "
    'Address the reader as "you", never "the user".'
)

GROUNDED_INSTRUCTIONS = f"""Answer in 1-3 sentences using only the excerpts above. Address the
reader as "you" (never "the user"). Put the excerpt number in square brackets after each fact,
for example [2]. If the excerpts do not answer the question, reply with {NOT_FOUND_MARK} alone
and nothing else."""

REWRITE_SYSTEM = """Rewrite the user's latest follow-up into a standalone question that can be
understood without the conversation. Keep names and specifics. Reply with the standalone question
only. If it is already standalone, repeat it unchanged."""

GENERAL_SYSTEM = """You are a helpful assistant. You are answering from general knowledge, not from
the user's notes. Be concise."""


# --- events ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Citation:
    number: int  # the [n] used in the Answer text
    vault_id: str
    path: str
    title: str
    heading_path: list[str]


@dataclass(frozen=True)
class Token:
    text: str


@dataclass(frozen=True)
class Citations:
    citations: list[Citation]


@dataclass(frozen=True)
class NotFound:
    pass


@dataclass(frozen=True)
class Done:
    message_id: int


@dataclass(frozen=True)
class Error:
    kind: str  # llm_unavailable | model_not_found | index_needs_rebuild | no_vaults
    message: str


AnswerEvent = Token | Citations | NotFound | Done | Error


class Assistant:
    def __init__(
        self,
        index: Index,
        conversations: Conversations,
        chat: ChatModel,
        all_vaults: Callable[[], set[str]],
        *,
        threshold: float = 0.5,
        k: int = 8,
        per_note: int | None = None,
        history_messages: int = 6,
    ):
        self._index = index
        self._convs = conversations
        self._chat = chat
        self._all_vaults = all_vaults
        self.threshold = threshold
        self.k = k
        self.per_note = per_note
        self.history_messages = history_messages

    def ask(
        self, conversation_id: str, question: str, mode: Mode = "grounded"
    ) -> Iterator[AnswerEvent]:
        """Raises ConversationNotFound right away; everything else arrives as events.

        The Question and its Answer are saved together once the Answer is complete, so a failed
        attempt (Ollama down, no vaults, ...) leaves no unanswered Question in the history.
        """
        conversation = self._convs.get(conversation_id)
        history = self._convs.messages(conversation_id, last=self.history_messages)

        def save(content: str, **fields) -> int:
            return self._convs.add_exchange(
                conversation_id,
                question,
                content,
                title=_title_from(question) if not history else None,
                **fields,
            ).id

        return self._run(save, conversation.scope, question, history, mode)

    # --- flow -------------------------------------------------------------------------

    def _run(self, save, scope, question, history, mode) -> Iterator[AnswerEvent]:
        try:
            if mode == "general":
                yield from self._general(save, question, history)
            else:
                yield from self._grounded(save, scope, question, history)
        except ModelNotFound as e:
            yield Error("model_not_found", str(e))
        except LLMError as e:
            yield Error("llm_unavailable", str(e))
        except IndexNeedsRebuild as e:
            yield Error("index_needs_rebuild", str(e))

    def _general(self, save, question, history) -> Iterator[AnswerEvent]:
        messages = [
            Message("system", GENERAL_SYSTEM),
            *_as_chat(history),
            Message("user", question),
        ]
        parts = []
        with _closing_stream(self._chat.stream(messages)) as stream:
            for piece in stream:
                parts.append(piece)
                yield Token(piece)
        yield Done(save("".join(parts), mode="general"))

    def _grounded(self, save, scope, question, history) -> Iterator[AnswerEvent]:
        registered = self._all_vaults()
        search_scope = registered if scope is None else set(scope) & registered
        if not search_scope:
            yield Error(
                "no_vaults", "No vaults to search. Add a vault or change this chat's vaults."
            )
            return

        standalone = self._standalone(question, history)
        hits = self._index.search(standalone, search_scope, self.k, self.per_note)
        # The threshold decides whether anything relevant exists; once it does, the model
        # sees every top-k source (a weaker-scoring Chunk may hold the answer).
        if not hits or max(h.score for h in hits) < self.threshold:  # ranked by RRF, not score
            yield from self._not_found(save)
            return

        messages = [
            Message("system", GROUNDED_SYSTEM),
            Message("user", _sources_prompt(hits, standalone)),
        ]
        with _closing_stream(self._chat.stream(messages)) as stream:
            pieces = _unless_not_found(stream)
            if pieces is None:
                yield from self._not_found(save)
                return
            parts: list[str] = []
            for piece in _without_trailing_mark(pieces):
                parts.append(piece)
                yield Token(piece)

        answer = "".join(parts)
        citations = _citations(answer, hits)
        yield Citations(citations)
        yield Done(save(answer, mode="grounded", citations=[asdict(c) for c in citations]))

    def _not_found(self, save) -> Iterator[AnswerEvent]:
        yield NotFound()
        yield Done(save("", mode="grounded", not_found=True))

    def _standalone(self, question: str, history: list[SavedMessage]) -> str:
        if not history:
            return question
        transcript = "\n".join(
            f"{m.role.capitalize()}: {m.content or '(no answer found)'}" for m in history
        )
        with _closing_stream(
            self._chat.stream(
                [
                    Message("system", REWRITE_SYSTEM),
                    Message("user", f"Conversation:\n{transcript}\n\nFollow-up: {question}"),
                ]
            )
        ) as stream:
            reply = "".join(stream)
        line = next((ln.strip() for ln in reply.splitlines() if ln.strip()), "")
        return line.strip('"').strip() or question


# --- helpers ------------------------------------------------------------------------------


@contextmanager
def _closing_stream(stream: Iterator[str]) -> Iterator[Iterator[str]]:
    try:
        yield stream
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()


def _unless_not_found(stream: Iterator[str]) -> Iterator[str] | None:
    """Hold back the start of the reply until it's clearly an answer. Returns None (and drains
    the stream) if the model said NOT_FOUND (any case, optional punctuation) or said nothing;
    otherwise all pieces, in order."""
    head = ""
    mark_len = len(NOT_FOUND_MARK)
    for piece in stream:
        head += piece
        start = head.lstrip()
        up = start.upper()
        if not up:
            continue
        if len(up) < mark_len:
            if not NOT_FOUND_MARK.startswith(up):
                return chain([head], stream)
            continue
        if up.startswith(NOT_FOUND_MARK):
            if len(up) == mark_len:
                continue  # wait to see if the next char continues an identifier (e.g. NOT_FOUND_OK)
            nxt = up[mark_len]
            if not nxt.isalnum() and nxt != "_":
                for _ in stream:
                    pass
                return None
        return chain([head], stream)
    return None  # ended empty, or with exact NOT_FOUND / partial marker


def _without_trailing_mark(pieces: Iterator[str]) -> Iterator[str]:
    """Pass pieces through, but hold back any tail that could still become a trailing NOT_FOUND
    (small models sometimes answer and then append it), so the marker never reaches the screen."""
    pending = ""
    for piece in pieces:
        pending += piece
        cut = _safe_cut(pending)
        if cut:
            yield pending[:cut]
            pending = pending[cut:]
    rest = _strip_trailing_mark(pending)
    if rest:
        yield rest


def _safe_cut(text: str) -> int:
    """Length of the part of `text` that can't belong to a trailing `NOT_FOUND` (+ spaces)."""
    head = text.rstrip()
    for j in range(min(len(NOT_FOUND_MARK), len(head)), 0, -1):
        if head.endswith(NOT_FOUND_MARK[:j]):
            head = head[:-j]
            break
    return len(head.rstrip())


def _strip_trailing_mark(answer: str) -> str:
    """Small models sometimes answer and then append the NOT_FOUND marker; drop it."""
    trimmed = answer.rstrip()
    if trimmed.endswith(NOT_FOUND_MARK):
        return trimmed[: -len(NOT_FOUND_MARK)].rstrip()
    return answer


def _title_from(question: str) -> str:
    q = " ".join(question.split())
    return q if len(q) <= TITLE_MAX else q[: TITLE_MAX - 1].rstrip() + "…"


def _as_chat(history: list[SavedMessage]) -> list[Message]:
    return [Message(m.role, m.content) for m in history if m.content]


def _sources_prompt(hits: list[Hit], question: str) -> str:
    blocks = []
    for n, h in enumerate(hits, start=1):
        sections = h.heading_path[1:] if h.heading_path[:1] == [h.title] else h.heading_path
        blocks.append(f"[{n}] {' > '.join([h.title, *sections])}\n{h.text}")
    sources = "\n\n".join(blocks)
    return (
        f"Here are excerpts from my notes:\n\n{sources}\n\n---\n"
        f"Question: {question}\n\n{GROUNDED_INSTRUCTIONS}"
    )


CITATION_MARK = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")  # [2] or [2, 6] (same as the web UI)


def cited_numbers(answer: str) -> set[int]:
    """Source numbers the Answer cites, from [n] and grouped [n, m] markers."""
    return {int(n) for group in CITATION_MARK.findall(answer) for n in group.split(",")}


def _citations(answer: str, hits: list[Hit]) -> list[Citation]:
    numbers = sorted(n for n in cited_numbers(answer) if 1 <= n <= len(hits))
    chosen = numbers or list(range(1, len(hits) + 1))  # uncited answer: show every source used
    return [
        Citation(
            n, hits[n - 1].vault_id, hits[n - 1].path, hits[n - 1].title, hits[n - 1].heading_path
        )
        for n in chosen
    ]
