"""Builds the app and wires its dependencies. No module creates its own dependencies."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from localrag import __version__
from localrag.api import build_router
from localrag.assistant import Assistant
from localrag.config import Config
from localrag.conversations import ConversationNotFound, Conversations
from localrag.index import Index, IndexNeedsRebuild
from localrag.library import Library, VaultError, VaultNotFound
from localrag.llm import ChatModel, Embedder, LLMError, ModelNotFound
from localrag.llm.ollama import OllamaChat, OllamaEmbedder, ollama_models

WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
LOCAL_HOSTNAMES = {"127.0.0.1", "localhost", "::1", "[::1]"}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _hostname(value: str) -> str:
    return (urlsplit(f"//{value}").hostname or "").lower()


def create_app(
    config: Config,
    *,
    chat: ChatModel | None = None,
    embedder: Embedder | None = None,
) -> FastAPI:
    """Production: Ollama adapters from config. Tests: pass fakes for `chat` / `embedder`."""
    config.data_dir.mkdir(parents=True, exist_ok=True)
    using_ollama = chat is None and embedder is None
    chat = chat or OllamaChat(
        config.ollama_url, config.chat_model, config.chat_context, config.chat_temperature
    )
    embedder = embedder or OllamaEmbedder(config.ollama_url, config.embed_model)

    index = Index(config.data_dir / "index", embedder)
    library = Library(config.data_dir, index)
    conversations = Conversations(config.data_dir)
    assistant = Assistant(
        index,
        conversations,
        chat,
        library.vault_ids,
        threshold=config.not_found_threshold,
        k=config.top_k,
        per_note=config.max_chunks_per_note or None,
    )

    def status() -> dict:
        info = {"chat_model": chat.name, "embed_model": embedder.name}
        if not using_ollama:
            return {**info, "ollama": {"reachable": None, "models": []}}
        try:
            models = ollama_models(config.ollama_url)
            return {**info, "ollama": {"reachable": True, "models": models}}
        except LLMError:
            return {**info, "ollama": {"reachable": False, "models": []}}

    app = FastAPI(title="Local RAG", version=__version__)
    app.state.config = config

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
    app.add_exception_handler(IndexNeedsRebuild, handler(409, "index_needs_rebuild"))
    app.add_exception_handler(ModelNotFound, handler(503, "model_not_found"))
    app.add_exception_handler(LLMError, handler(503, "llm_unavailable"))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    app.include_router(build_router(library, conversations, assistant, index, status))

    if WEB_DIST.is_dir():  # built Main view (T10); absent during backend-only development
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")

    return app
