"""Assistant: a Question in a Conversation -> a streamed Answer with Citations.

Grounded mode (default): rewrite follow-ups into a standalone Question, search the
Conversation's Scope, drop weak matches, answer only from the numbered sources and cite them.
Nothing relevant -> NotFound (never a guess). General mode: model-only, labelled as such.
Every Question and Answer is saved in Conversations.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from itertools import chain
from typing import Literal

from localrag.conversations import DEFAULT_TITLE, Conversations
from localrag.conversations import Message as SavedMessage
from localrag.index import Hit, Index, IndexNeedsRebuild
from localrag.llm import ChatModel, LLMError, Message, ModelNotFound

Mode = Literal["grounded", "general"]
NOT_FOUND_MARK = "NOT_FOUND"
TITLE_MAX = 60

# Small local models follow instructions best when they come right after the sources,
# inside the user message, with a short system prompt (tested on llama3.2 3B, T8).
GROUNDED_SYSTEM = (
    "You are a careful assistant that answers questions about the user's personal notes."
)

GROUNDED_INSTRUCTIONS = f"""Answer in 1-3 sentences using only the excerpts above. Put the excerpt
number in square brackets after each fact, for example [2]. If the excerpts do not answer the
question, reply exactly: {NOT_FOUND_MARK}"""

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
        history_messages: int = 6,
    ):
        self._index = index
        self._convs = conversations
        self._chat = chat
        self._all_vaults = all_vaults
        self.threshold = threshold
        self.k = k
        self.history_messages = history_messages

    def ask(
        self, conversation_id: str, question: str, mode: Mode = "grounded"
    ) -> Iterator[AnswerEvent]:
        """Raises ConversationNotFound right away; everything else arrives as events."""
        conversation = self._convs.get(conversation_id)
        history = self._convs.messages(conversation_id, last=self.history_messages)
        self._convs.add_message(conversation_id, "user", question)
        if conversation.title == DEFAULT_TITLE and not history:
            self._convs.rename(conversation_id, _title_from(question))
        return self._run(conversation_id, conversation.scope, question, history, mode)

    # --- flow -------------------------------------------------------------------------

    def _run(self, cid, scope, question, history, mode) -> Iterator[AnswerEvent]:
        try:
            if mode == "general":
                yield from self._general(cid, question, history)
            else:
                yield from self._grounded(cid, scope, question, history)
        except ModelNotFound as e:
            yield Error("model_not_found", str(e))
        except LLMError as e:
            yield Error("llm_unavailable", str(e))
        except IndexNeedsRebuild as e:
            yield Error("index_needs_rebuild", str(e))

    def _general(self, cid, question, history) -> Iterator[AnswerEvent]:
        messages = [
            Message("system", GENERAL_SYSTEM),
            *_as_chat(history),
            Message("user", question),
        ]
        parts = []
        for piece in self._chat.stream(messages):
            parts.append(piece)
            yield Token(piece)
        saved = self._convs.add_message(cid, "assistant", "".join(parts), mode="general")
        yield Done(saved.id)

    def _grounded(self, cid, scope, question, history) -> Iterator[AnswerEvent]:
        registered = self._all_vaults()
        search_scope = registered if scope is None else set(scope) & registered
        if not search_scope:
            yield Error(
                "no_vaults", "No vaults to search. Add a vault or change this chat's vaults."
            )
            return

        standalone = self._standalone(question, history)
        hits = self._index.search(standalone, search_scope, self.k)
        # The threshold decides whether anything relevant exists; once it does, the model
        # sees every top-k source (a weaker-scoring Chunk may hold the answer).
        if not hits or max(h.score for h in hits) < self.threshold:  # ranked by RRF, not score
            yield from self._not_found(cid)
            return

        messages = [
            Message("system", GROUNDED_SYSTEM),
            Message("user", _sources_prompt(hits, standalone)),
        ]
        pieces = _unless_not_found(self._chat.stream(messages))
        if pieces is None:
            yield from self._not_found(cid)
            return
        parts: list[str] = []
        for piece in pieces:
            parts.append(piece)
            yield Token(piece)

        answer = _strip_trailing_mark("".join(parts))
        citations = _citations(answer, hits)
        yield Citations(citations)
        saved = self._convs.add_message(
            cid, "assistant", answer, mode="grounded", citations=[asdict(c) for c in citations]
        )
        yield Done(saved.id)

    def _not_found(self, cid) -> Iterator[AnswerEvent]:
        yield NotFound()
        saved = self._convs.add_message(cid, "assistant", "", mode="grounded", not_found=True)
        yield Done(saved.id)

    def _standalone(self, question: str, history: list[SavedMessage]) -> str:
        if not history:
            return question
        transcript = "\n".join(
            f"{m.role.capitalize()}: {m.content or '(no answer found)'}" for m in history
        )
        reply = "".join(
            self._chat.stream(
                [
                    Message("system", REWRITE_SYSTEM),
                    Message("user", f"Conversation:\n{transcript}\n\nFollow-up: {question}"),
                ]
            )
        )
        line = next((ln.strip() for ln in reply.splitlines() if ln.strip()), "")
        return line.strip('"').strip() or question


# --- helpers ------------------------------------------------------------------------------


def _unless_not_found(stream: Iterator[str]) -> Iterator[str] | None:
    """Hold back the start of the reply until it's clearly an answer. Returns None (and drains
    the stream) if the model said NOT_FOUND or said nothing; otherwise all pieces, in order."""
    head = ""
    for piece in stream:
        head += piece
        start = head.lstrip()
        if start.startswith(NOT_FOUND_MARK):
            for _ in stream:
                pass
            return None
        if start and not NOT_FOUND_MARK.startswith(start):
            return chain([head], stream)
    return None  # ended empty, or with only part of the marker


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


def _citations(answer: str, hits: list[Hit]) -> list[Citation]:
    numbers = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if 1 <= int(n) <= len(hits)})
    chosen = numbers or list(range(1, len(hits) + 1))  # uncited answer: show every source used
    return [
        Citation(
            n, hits[n - 1].vault_id, hits[n - 1].path, hits[n - 1].title, hits[n - 1].heading_path
        )
        for n in chosen
    ]
