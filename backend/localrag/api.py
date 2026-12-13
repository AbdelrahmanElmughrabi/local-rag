"""HTTP API: thin routes over Library, Conversations and Assistant. No logic of its own."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import asdict
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, StringConstraints

from localrag import __version__, folder_picker
from localrag.assistant import Assistant, Citations, Done, Error, NotFound, Token
from localrag.conversations import Conversation, Conversations
from localrag.filters import Filters
from localrag.index import Index
from localrag.library import Library, VaultNotFound

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class AddVault(BaseModel):
    path: NonEmpty


class UpdateVault(BaseModel):
    name: str | None = None
    description: str | None = None


class FiltersBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[str] = []
    folders: list[str] = []
    date_from: str | None = None
    date_to: str | None = None

    def to_filters(self) -> Filters | None:
        f = Filters.build(
            tags=self.tags,
            folders=self.folders,
            date_from=self.date_from,
            date_to=self.date_to,
        )
        return f if f.active else None


class NewConversation(BaseModel):
    scope: list[str] | None = None
    title: NonEmpty | None = None
    filters: FiltersBody | None = None


class EditConversation(BaseModel):
    title: NonEmpty | None = None
    scope: list[str] | None = None
    filters: FiltersBody | None = None


class Ask(BaseModel):
    question: NonEmpty
    mode: Literal["grounded", "general", "find"] = "grounded"


class SetChatModel(BaseModel):
    name: NonEmpty


def _filters_dict(f: Filters | None) -> dict[str, Any] | None:
    if f is None or not f.active:
        return None
    return {
        "tags": list(f.tags),
        "folders": list(f.folders),
        "date_from": f.date_from,
        "date_to": f.date_to,
    }


def _conversation(c: Conversation) -> dict[str, Any]:
    d = asdict(c)
    d["scope"] = None if c.scope is None else sorted(c.scope)
    d["filters"] = _filters_dict(c.filters)
    return d


def _sse(events: Iterator) -> Iterator[str]:
    try:
        for e in events:
            if isinstance(e, Token):
                name, data = "token", {"text": e.text}
            elif isinstance(e, Citations):
                name, data = "citations", {"citations": [asdict(c) for c in e.citations]}
            elif isinstance(e, NotFound):
                name, data = "not_found", {}
            elif isinstance(e, Error):
                name, data = "error", {"kind": e.kind, "message": e.message}
            elif isinstance(e, Done):
                name, data = "done", {"message_id": e.message_id}
            else:  # pragma: no cover - new event types must be mapped here
                continue
            yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
    finally:
        close = getattr(events, "close", None)
        if callable(close):
            close()


def build_router(
    library: Library,
    conversations: Conversations,
    assistant: Assistant,
    index: Index,
    status: Callable[[], dict[str, Any]],
    list_models: Callable[[], dict[str, Any]],
    set_chat_model: Callable[[str], dict[str, Any]],
    pick_folder: Callable[[], str | None] = folder_picker.pick_folder,
) -> APIRouter:
    r = APIRouter(prefix="/api")

    @r.get("/status")
    def get_status() -> dict[str, Any]:
        return {"version": __version__, "index_needs_rebuild": index.needs_rebuild, **status()}

    # --- models ---------------------------------------------------------------------

    @r.get("/models")
    def get_models() -> dict[str, Any]:
        return list_models()

    @r.put("/models/chat")
    def put_chat_model(body: SetChatModel) -> dict[str, Any]:
        return set_chat_model(body.name)

    # --- vaults ---------------------------------------------------------------------

    @r.get("/vaults")
    def list_vaults() -> list[dict]:
        return [{**asdict(v), "sync_progress": library.progress(v.id)} for v in library.vaults()]

    @r.post("/vaults", status_code=201)
    def add_vault(body: AddVault) -> dict:
        return asdict(library.add_vault(body.path))

    @r.post("/vaults/pick-folder")
    def pick_vault_folder() -> dict[str, str | None]:
        return {"path": pick_folder()}

    @r.patch("/vaults/{vault_id}")
    def update_vault(vault_id: str, body: UpdateVault) -> dict:
        v = library.update_vault(vault_id, name=body.name, description=body.description)
        return {**asdict(v), "sync_progress": library.progress(v.id)}

    @r.delete("/vaults/{vault_id}", status_code=204)
    def remove_vault(vault_id: str) -> Response:
        library.remove_vault(vault_id)
        return Response(status_code=204)

    @r.post("/vaults/sync")
    def sync_all() -> list[dict]:
        return [asdict(rep) for rep in library.sync_all()]

    @r.post("/vaults/{vault_id}/sync")
    def sync_vault(vault_id: str) -> dict:
        return asdict(library.sync(vault_id))

    @r.post("/index/rebuild")
    def rebuild_index() -> list[dict]:
        index.reset()
        return [asdict(rep) for rep in library.sync_all()]

    # --- search ---------------------------------------------------------------------

    @r.get("/search")
    def search(
        q: Annotated[NonEmpty, Query()],
        vault_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 8,
        tag: Annotated[list[str] | None, Query()] = None,
        folder: Annotated[list[str] | None, Query()] = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict]:
        all_ids = library.vault_ids()
        vid = (vault_id or "").strip() or None
        if vid is not None:
            if vid not in all_ids:
                raise VaultNotFound(f"No vault with id '{vid}'.")
            scope = {vid}
        else:
            scope = all_ids
        filters = Filters.build(tags=tag, folders=folder, date_from=date_from, date_to=date_to)
        return [asdict(h) for h in index.search(q, scope, limit=limit, filters=filters)]

    @r.get("/filters")
    def filter_options(
        vault_id: Annotated[list[str] | None, Query()] = None,
    ) -> dict[str, Any]:
        all_ids = library.vault_ids()
        ids = [v.strip() for v in (vault_id or []) if v.strip()]
        if ids:
            for vid in ids:
                if vid not in all_ids:
                    raise VaultNotFound(f"No vault with id '{vid}'.")
            scope = set(ids)
        else:
            scope = all_ids
        return index.filter_options(scope)

    # --- conversations --------------------------------------------------------------

    @r.get("/conversations")
    def list_conversations() -> list[dict]:
        return [_conversation(c) for c in conversations.list()]

    @r.post("/conversations", status_code=201)
    def create_conversation(body: NewConversation) -> dict:
        scope = None if body.scope is None else set(body.scope)
        filters = body.filters.to_filters() if body.filters is not None else None
        return _conversation(conversations.create(scope=scope, title=body.title, filters=filters))

    @r.get("/conversations/{conversation_id}")
    def get_conversation(conversation_id: str) -> dict:
        d = _conversation(conversations.get(conversation_id))
        d["messages"] = [asdict(m) for m in conversations.messages(conversation_id)]
        return d

    @r.patch("/conversations/{conversation_id}")
    def edit_conversation(conversation_id: str, body: EditConversation) -> dict:
        # Validate before writing so a bad filter leaves title and scope unchanged.
        filters_set = "filters" in body.model_fields_set
        new_filters = (
            body.filters.to_filters() if filters_set and body.filters is not None else None
        )
        if body.title is not None:
            conversations.rename(conversation_id, body.title)
        if "scope" in body.model_fields_set:
            conversations.set_scope(
                conversation_id, None if body.scope is None else set(body.scope)
            )
        if filters_set:
            conversations.set_filters(conversation_id, new_filters)
        return _conversation(conversations.get(conversation_id))

    @r.delete("/conversations/{conversation_id}", status_code=204)
    def delete_conversation(conversation_id: str) -> Response:
        conversations.delete(conversation_id)
        return Response(status_code=204)

    @r.post("/conversations/{conversation_id}/ask")
    def ask(conversation_id: str, body: Ask) -> StreamingResponse:
        events = assistant.ask(conversation_id, body.question, body.mode)  # 404 raised here
        return StreamingResponse(
            _sse(events),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return r
