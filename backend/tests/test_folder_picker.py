"""Tests for folder_picker and POST /api/vaults/pick-folder (never opens a real dialog)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localrag import folder_picker
from localrag.app import create_app
from localrag.config import Config
from localrag.folder_picker import FolderPickerUnavailable
from localrag.llm.fake import FakeChat, FakeEmbedder

HOST = "http://127.0.0.1:8765"


def _make_client(tmp_path: Path, picker) -> TestClient:
    app = create_app(
        Config(data_dir=tmp_path / "data"),
        chat=FakeChat(["ok"]),
        embedder=FakeEmbedder(),
        pick_folder=picker,
    )
    return TestClient(app, base_url=HOST)


# --- HTTP route --------------------------------------------------------------------


def test_pick_folder_route_returns_chosen_path(tmp_path: Path) -> None:
    c = _make_client(tmp_path, lambda: "/vaults/garden")
    r = c.post("/api/vaults/pick-folder")
    assert r.status_code == 200
    assert r.json() == {"path": "/vaults/garden"}


def test_pick_folder_route_returns_null_on_cancel(tmp_path: Path) -> None:
    c = _make_client(tmp_path, lambda: None)
    r = c.post("/api/vaults/pick-folder")
    assert r.status_code == 200
    assert r.json() == {"path": None}


def test_pick_folder_route_returns_503_when_unavailable(tmp_path: Path) -> None:
    def fail() -> str | None:
        raise FolderPickerUnavailable("No display available.")

    c = _make_client(tmp_path, fail)
    r = c.post("/api/vaults/pick-folder")
    assert r.status_code == 503
    assert r.json() == {
        "error": "folder_picker_unavailable",
        "message": "No display available.",
    }


def test_pick_folder_route_rejects_cross_site_origin(tmp_path: Path) -> None:
    c = _make_client(tmp_path, lambda: "/vaults/garden")
    r = c.post("/api/vaults/pick-folder", headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403


# --- folder_picker.pick_folder unit tests ------------------------------------------


def test_pick_folder_normalizes_chosen_path(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], dict]] = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="/tmp/my/../vault/\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = folder_picker.pick_folder()
    assert result == os.path.normpath("/tmp/my/../vault/")
    assert calls[0][1]["timeout"] == 600
    assert calls[0][1]["capture_output"] is True
    assert calls[0][1]["text"] is True


def test_pick_folder_empty_output_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout="  \n", stderr=""),
    )
    assert folder_picker.pick_folder() is None


def test_pick_folder_nonzero_exit_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd, 1, stdout="", stderr="ModuleNotFoundError: No module named 'tkinter'\n"
        ),
    )
    with pytest.raises(FolderPickerUnavailable, match="tkinter"):
        folder_picker.pick_folder()


def test_pick_folder_timeout_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, timeout=600)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(FolderPickerUnavailable, match="timed out"):
        folder_picker.pick_folder()
