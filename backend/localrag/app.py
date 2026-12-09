"""Builds the app and wires its dependencies. No module creates its own dependencies."""

from __future__ import annotations

from fastapi import FastAPI

from localrag import __version__
from localrag.config import Config


def create_app(config: Config) -> FastAPI:
    config.data_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="Local RAG", version=__version__)
    app.state.config = config

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
