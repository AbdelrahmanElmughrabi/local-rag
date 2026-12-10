"""App configuration: defaults in code, personal overrides in a TOML file outside the repo."""

from __future__ import annotations

import json
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class ConfigError(Exception):
    """The config file exists but can't be used (bad TOML, unknown key, bad value)."""


def default_data_dir() -> Path:
    """Where the Index, Conversations and config live. Never inside a Vault or the repo."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "LocalRAG"
    # linux-port: XDG data dir
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "localrag"


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    data_dir: Path = Field(default_factory=default_data_dir)
    host: str = "127.0.0.1"
    port: int = 8765
    ollama_url: str = "http://127.0.0.1:11434"
    chat_model: str = "qwen3:4b-instruct"
    chat_context: int = Field(default=8192, ge=0, le=131072)  # Ollama num_ctx; 0 = Ollama's
    embed_context: int = Field(default=2048, ge=0, le=32768)  # Ollama num_ctx; 0 = Ollama's
    chat_temperature: float = Field(default=0.0, ge=0.0, le=2.0)  # 0 = repeatable Answers
    embed_model: str = "qwen3-embedding:0.6b"
    not_found_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    top_k: int = Field(default=8, ge=1, le=50)
    max_chunks_per_note: int = Field(default=3, ge=0, le=50)  # 0 = no cap
    app_window: bool = False
    find_candidates: int = Field(default=20, ge=1, le=100)  # Notes judged per "find" Question
    auto_sync_minutes: int = Field(default=10, ge=0)  # 0 = off

    @field_validator("chat_context", "embed_context")
    @classmethod
    def _context_size(cls, v: int) -> int:
        if v and v < 512:
            raise ValueError("must be 0 (use Ollama's own setting) or at least 512 tokens")
        return v

    @field_validator("host")
    @classmethod
    def _loopback_only(cls, v: str) -> str:
        if v not in LOOPBACK_HOSTS:
            allowed = ", ".join(sorted(LOOPBACK_HOSTS))
            raise ValueError(f"host must be a loopback address ({allowed})")
        return v


def default_config_path() -> Path:
    env = os.environ.get("LOCALRAG_CONFIG")
    return Path(env) if env else default_data_dir() / "config.toml"


def load_config(path: Path | None = None) -> Config:
    """Load config from `path` (default: LOCALRAG_CONFIG or <data_dir>/config.toml).

    A missing file means defaults. A broken file raises ConfigError naming the problem.
    """
    path = path or default_config_path()
    if not path.exists():
        return Config()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: invalid TOML: {e}") from e
    try:
        return Config(**raw)
    except ValidationError as e:
        problems = "; ".join(
            f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()
        )
        raise ConfigError(f"{path}: {problems}") from e


def load_settings(data_dir: Path) -> dict[str, Any]:
    """Read persisted runtime settings from `<data_dir>/settings.json`."""
    path = data_dir / "settings.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(data_dir: Path, settings: dict[str, Any]) -> None:
    """Persist runtime settings to `<data_dir>/settings.json`."""
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "settings.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
