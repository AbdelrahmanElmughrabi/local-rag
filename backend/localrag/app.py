"""Builds the app and wires its dependencies. No module creates its own dependencies."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from localrag import __version__, folder_picker
from localrag.api import build_router
from localrag.assistant import Assistant
from localrag.autosync import AutoSync
from localrag.config import Config, load_settings, save_settings
from localrag.conversations import ConversationNotFound, Conversations
from localrag.filters import FiltersNotReady, InvalidFilters
from localrag.folder_picker import FolderPickerUnavailable
from localrag.index import Index, IndexNeedsRebuild
from localrag.library import Library, VaultError, VaultNotFound
from localrag.llm import ChatModel, Embedder, LLMError, Message, ModelNotFound
from localrag.llm.ollama import (
    OllamaChat,
    OllamaEmbedder,
    ollama_models,
    ollama_preload,
    ollama_unload,
)

WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
LOCAL_HOSTNAMES = {"127.0.0.1", "localhost", "::1", "[::1]"}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class InvalidModel(Exception):
    """The requested chat model is not installed or cannot be used for chat."""


class _ChatSlot:
    """Swappable ChatModel holder: an in-flight stream finishes on the old model object."""

    def __init__(self, chat: ChatModel):
        self._chat = chat

    @property
    def name(self) -> str:
        return self._chat.name

    def set(self, chat: ChatModel) -> None:
        self._chat = chat

    def stream(self, messages: Sequence[Message]) -> Iterator[str]:
        chat = self._chat
        return chat.stream(messages)


def _hostname(value: str) -> str:
    return (urlsplit(f"//{value}").hostname or "").lower()


def create_app(
    config: Config,
    *,
    chat: ChatModel | None = None,
    embedder: Embedder | None = None,
    chat_factory: Callable[[str], ChatModel] | None = None,
    installed_models: Callable[[], list[str]] | None = None,
    pick_folder: Callable[[], str | None] = folder_picker.pick_folder,
) -> FastAPI:
    """Production: Ollama adapters from config. Tests: pass fakes for `chat` / `embedder`."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    using_ollama = (
        chat is None and embedder is None and chat_factory is None and installed_models is None
    )
    saved = load_settings(config.data_dir).get("chat_model")
    initial_model = saved if isinstance(saved, str) and saved.strip() else config.chat_model

    make_chat = chat_factory or (
        lambda name: OllamaChat(
            config.ollama_url, name, config.chat_context or None, config.chat_temperature
        )
    )
    chat_slot = _ChatSlot(chat if chat is not None else make_chat(initial_model))
    embedder = embedder or OllamaEmbedder(
        config.ollama_url, config.embed_model, config.embed_context or None
    )
    switch_lock = threading.Lock()

    index = Index(config.data_dir / "index", embedder)
    library = Library(config.data_dir, index)
    auto_sync = AutoSync(library.sync_all, config.auto_sync_minutes)
    conversations = Conversations(config.data_dir)
    assistant = Assistant(
        index,
        conversations,
        chat_slot,
        library.vault_ids,
        threshold=config.not_found_threshold,
        k=config.top_k,
        per_note=config.max_chunks_per_note or None,
        find_candidates=config.find_candidates,
    )

    def available_chat_models() -> list[str]:
        if installed_models is not None:
            raw = installed_models()
        elif using_ollama:
            raw = ollama_models(config.ollama_url)
        else:
            raw = [chat_slot.name]
        return [m for m in raw if "embed" not in m.lower()]

    def list_models() -> dict:
        return {"chat_model": chat_slot.name, "installed": available_chat_models()}

    def set_chat_model(name: str) -> dict:
        installed = available_chat_models()
        if name not in installed:
            raise InvalidModel(
                f"Model '{name}' is not installed for chat. "
                f"Installed: {', '.join(installed) or 'none'}."
            )
        with switch_lock:
            old = chat_slot.name
            if using_ollama:
                if old != name:
                    with contextlib.suppress(ModelNotFound):
                        ollama_unload(config.ollama_url, old)
                ollama_preload(config.ollama_url, name)
            new_chat = make_chat(name) if (chat is None or chat_factory is not None) else chat
            chat_slot.set(new_chat)
            save_settings(config.data_dir, {"chat_model": name})
        return {"chat_model": chat_slot.name}

    def status() -> dict:
        info = {
            "chat_model": chat_slot.name,
            "chat_context": config.chat_context,
            "chat_temperature": config.chat_temperature,
            "embed_model": embedder.name,
            "auto_sync": auto_sync.status(),
        }
        if not using_ollama:
            return {**info, "ollama": {"reachable": None, "models": []}}
        try:
            models = ollama_models(config.ollama_url)
            return {**info, "ollama": {"reachable": True, "models": models}}
        except LLMError:
            return {**info, "ollama": {"reachable": False, "models": []}}

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        auto_sync.start()
        try:
            yield
        finally:
            auto_sync.stop()

    app = FastAPI(title="Local RAG", version=__version__, lifespan=lifespan)
    app.state.config = config
    app.state.auto_sync = auto_sync

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Block DNS rebinding (foreign Host) and cross-site writes (foreign Origin, non-JSON).
        if _hostname(request.headers.get("host", "")) not in LOCAL_HOSTNAMES:
            return JSONResponse({"error": "forbidden", "message": "Local access only."}, 403)
        if request.method in UNSAFE_METHODS:
            origin = request.headers.get("origin")
            if origin and _hostname(urlsplit(origin).netloc) not in LOCAL_HOSTNAMES:
                return JSONResponse({"error": "forbidden", "message": "Cross-site request."}, 403)
            ctype = request.headers.get("content-type", "")
            has_body = request.headers.get("content-length", "0") != "0" or (
                "transfer-encoding" in request.headers
            )
            if has_body and not ctype.startswith("application/json"):
                return JSONResponse(
                    {"error": "unsupported_media_type", "message": "Send JSON."}, 415
                )
        return await call_next(request)

    def handler(status_code: int, kind: str):
        async def handle(_: Request, exc: Exception) -> JSONResponse:
            return JSONResponse({"error": kind, "message": str(exc)}, status_code)

        return handle

    # Most specific first: subclasses must be registered before their bases.
    app.add_exception_handler(VaultNotFound, handler(404, "not_found"))
    app.add_exception_handler(ConversationNotFound, handler(404, "not_found"))
    app.add_exception_handler(VaultError, handler(400, "vault_error"))
    app.add_exception_handler(InvalidModel, handler(400, "invalid_model"))
    app.add_exception_handler(InvalidFilters, handler(400, "invalid_filters"))
    app.add_exception_handler(IndexNeedsRebuild, handler(409, "index_needs_rebuild"))
    app.add_exception_handler(FiltersNotReady, handler(409, "filters_not_ready"))
    app.add_exception_handler(ModelNotFound, handler(503, "model_not_found"))
    app.add_exception_handler(LLMError, handler(503, "llm_unavailable"))
    app.add_exception_handler(FolderPickerUnavailable, handler(503, "folder_picker_unavailable"))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    app.include_router(
        build_router(
            library,
            conversations,
            assistant,
            index,
            status,
            list_models,
            set_chat_model,
            pick_folder,
        )
    )

    if WEB_DIST.is_dir():  # built Main view (T10); absent during backend-only development
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")

    return app
