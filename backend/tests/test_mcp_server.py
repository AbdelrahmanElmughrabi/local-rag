"""Tests for the read-only MCP server (no real network, no real Ollama)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from localrag.app import create_app
from localrag.config import Config
from localrag.llm.fake import FakeChat, FakeEmbedder
from localrag.mcp_server import (
    NOT_RUNNING_MESSAGE,
    LocalRagClient,
    Transport,
    base_url_from_config,
    create_mcp_server,
)

HOST = "http://127.0.0.1:8765"


def make_vault(root: Path, name: str = "Garden.md", body: str | None = None) -> Path:
    (root / ".obsidian").mkdir(parents=True)
    text = body or "# Garden\n## Tomatoes\nTomatoes need full sun and deep watering.\n"
    (root / name).write_text(text, encoding="utf-8")
    return root


def _as_transport(tc: TestClient) -> Transport:
    def send(
        method: str,
        path: str,
        body: dict[str, Any] | None,
        headers: dict[str, str],
        _timeout: float,
    ) -> tuple[int, str]:
        kwargs: dict[str, Any] = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        res = tc.request(method, path, **kwargs)
        return res.status_code, res.text

    return send


def make_env(tmp_path: Path, replies: list[str] | None = None):
    chat = FakeChat(replies or ["Tomatoes need full sun [1]."])
    app = create_app(
        Config(data_dir=tmp_path / "data", not_found_threshold=0.1),
        chat=chat,
        embedder=FakeEmbedder(),
    )
    tc = TestClient(app, base_url=HOST)
    rag = LocalRagClient(HOST, transport=_as_transport(tc))
    server = create_mcp_server(client=rag)
    return tc, rag, server


def add_and_sync(tc: TestClient, vault_root: Path) -> dict[str, Any]:
    v = tc.post("/api/vaults", json={"path": str(vault_root)}).json()
    assert tc.post(f"/api/vaults/{v['id']}/sync").status_code == 200
    return v


def test_base_url_from_config():
    assert base_url_from_config(Config()) == "http://127.0.0.1:8765"
    assert base_url_from_config(Config(host="::1", port=9000)) == "http://[::1]:9000"


def test_list_vaults(tmp_path: Path):
    tc, rag, _ = make_env(tmp_path)
    assert rag.list_vaults() == []

    v = add_and_sync(tc, make_vault(tmp_path / "V"))
    vaults = rag.list_vaults()
    assert len(vaults) == 1
    assert vaults[0]["id"] == v["id"]
    assert vaults[0]["name"] == "V"
    assert vaults[0]["description"] == ""
    assert vaults[0]["note_count"] == 1
    assert vaults[0]["last_sync"] is not None
    assert set(vaults[0]) == {"id", "name", "description", "note_count", "last_sync"}

    res = tc.patch(
        f"/api/vaults/{v['id']}",
        json={"name": "Garden", "description": "Planting logs and soil notes"},
    )
    assert res.status_code == 200
    updated = rag.list_vaults()
    assert updated[0]["name"] == "Garden"
    assert updated[0]["description"] == "Planting logs and soil notes"


def test_search_notes_returns_hits_and_respects_vault_and_limit(tmp_path: Path):
    tc, rag, _ = make_env(tmp_path)
    long_text = "# Garden\n## Tomatoes\n" + ("Tomatoes need full sun. " * 30) + "\n"
    v1 = add_and_sync(tc, make_vault(tmp_path / "V1", body=long_text))
    v2 = add_and_sync(
        tc,
        make_vault(tmp_path / "V2", name="Cooking.md", body="# Cooking\n## Soup\nTomato soup.\n"),
    )

    hits = rag.search_notes("Tomatoes", limit=5)
    assert len(hits) >= 1
    first = hits[0]
    assert set(first) == {"rank", "vault_id", "title", "path", "heading", "score", "snippet"}
    assert isinstance(first["score"], float)
    assert len(first["snippet"]) <= 300

    v1_hits = rag.search_notes("Tomatoes", vault_id=v1["id"], limit=1)
    assert len(v1_hits) == 1
    assert v1_hits[0]["vault_id"] == v1["id"]
    assert v1_hits[0]["title"] == "Garden"
    assert v1_hits[0]["path"] == "Garden.md"
    assert v1_hits[0]["heading"] == "Garden > Tomatoes"
    assert v1_hits[0]["snippet"].endswith("…")

    v2_hits = rag.search_notes("soup", vault_id=v2["id"])
    assert v2_hits and all(h["vault_id"] == v2["id"] for h in v2_hits)

    with pytest.raises(ToolError, match="empty"):
        rag.search_notes("   ")


def test_ask_collects_stream_returns_citations_and_cleans_up_conversation(tmp_path: Path):
    tc, rag, _ = make_env(tmp_path, ["Tomatoes need full sun [1]."])
    v = add_and_sync(tc, make_vault(tmp_path / "V"))

    res = rag.ask("How much sun do tomatoes need?", vault_id=v["id"])
    assert res["not_found"] is False
    assert "Tomatoes need full sun" in res["answer"]
    assert len(res["citations"]) == 1
    cite = res["citations"][0]
    assert cite["title"] == "Garden"
    assert cite["path"] == "Garden.md"
    assert cite["heading"] == "Garden > Tomatoes"

    # Temporary conversation must be removed so the UI stays clean.
    assert tc.get("/api/conversations").json() == []


def test_ask_not_found_and_error_still_clean_up(tmp_path: Path):
    tc, rag, _ = make_env(tmp_path, ["NOT_FOUND"])
    add_and_sync(tc, make_vault(tmp_path / "V"))

    res = rag.ask("What is on Mars?")
    assert res["not_found"] is True
    assert res["citations"] == []
    assert tc.get("/api/conversations").json() == []

    # No vaults -> SSE error -> ToolError, and temp conversation still deleted.
    tc2, rag2, _ = make_env(tmp_path / "empty", ["unused"])
    with pytest.raises(ToolError, match="No vaults"):
        rag2.ask("Anything?")
    assert tc2.get("/api/conversations").json() == []


def test_app_not_running_returns_clear_error():
    def offline(*_args: Any) -> tuple[int, str]:
        raise ConnectionRefusedError("refused")

    rag = LocalRagClient(HOST, transport=offline)

    with pytest.raises(ToolError, match=NOT_RUNNING_MESSAGE):
        rag.list_vaults()
    with pytest.raises(ToolError, match=NOT_RUNNING_MESSAGE):
        rag.search_notes("tomatoes")
    with pytest.raises(ToolError, match=NOT_RUNNING_MESSAGE):
        rag.ask("How much sun?")


def test_mcp_server_registers_only_read_only_tools_and_executes(tmp_path: Path):
    tc, _, server = make_env(tmp_path, ["Tomatoes need full sun [1]."])
    add_and_sync(tc, make_vault(tmp_path / "V"))

    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == {"list_vaults", "list_filters", "search_notes", "ask"}
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False

    vaults_res = asyncio.run(server.call_tool("list_vaults", {}))
    assert not vaults_res.is_error
    assert vaults_res.structured_content is not None

    filters_res = asyncio.run(server.call_tool("list_filters", {}))
    assert not filters_res.is_error
    assert filters_res.structured_content is not None

    search_res = asyncio.run(server.call_tool("search_notes", {"query": "tomatoes"}))
    assert not search_res.is_error

    ask_res = asyncio.run(server.call_tool("ask", {"question": "How much sun?"}))
    assert not ask_res.is_error
    assert tc.get("/api/conversations").json() == []


def test_tool_parameters_are_described_for_clients(tmp_path: Path):
    _, _, server = make_env(tmp_path, [])
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    for name, params in {
        "list_filters": ["vault_id"],
        "search_notes": ["query", "vault_id", "limit", "tags", "folders", "date_from", "date_to"],
        "ask": ["question", "vault_id", "tags", "folders", "date_from", "date_to"],
    }.items():
        props = tools[name].input_schema["properties"]
        for p in params:
            assert props[p].get("description"), f"{name}.{p} has no description"
    vault_param = tools["search_notes"].input_schema["properties"]["vault_id"]
    assert "list_vaults" in vault_param["description"]
    assert "best match first" in (tools["search_notes"].description or "")
    list_desc = tools["list_vaults"].description or ""
    assert "description" in list_desc and "vault_id" in list_desc


def test_search_hits_carry_rank_in_order(tmp_path: Path):
    tc, rag, _ = make_env(tmp_path, [])
    add_and_sync(tc, make_vault(tmp_path / "V"))
    hits = rag.search_notes("tomatoes")
    assert [h["rank"] for h in hits] == list(range(1, len(hits) + 1))


def test_server_reports_package_version(tmp_path: Path):
    from localrag import __version__

    _, _, server = make_env(tmp_path, [])
    assert server.version == __version__


def test_list_filters_and_filtered_search_and_ask(tmp_path: Path):
    tc, rag, _ = make_env(tmp_path, ["Tomatoes need full sun [1]."])
    root = tmp_path / "V"
    (root / ".obsidian").mkdir(parents=True)
    special = root / "Research & Notes"
    special.mkdir()
    (special / "Garden.md").write_text(
        "---\ntags: [garden/veggies]\ndate: 2026-05-01\n---\n"
        "# Garden\nTomatoes need full sun and deep watering.\n",
        encoding="utf-8",
    )
    (root / "Other.md").write_text(
        "---\ntags: [archive]\ndate: 2020-01-01\n---\n# Other\nTomatoes in 2020.\n",
        encoding="utf-8",
    )
    v = add_and_sync(tc, root)

    opts = rag.list_filters(vault_id=v["id"])
    assert opts["ready"] is True
    assert any(t["name"] == "garden/veggies" for t in opts["tags"])
    assert any(f["name"] == "Research & Notes" for f in opts["folders"])

    # Folder with spaces and '&' must be URL-encoded and reach the backend intact.
    hits = rag.search_notes(
        "tomatoes",
        tags=["garden"],
        folders=["Research & Notes"],
        date_from="2026-01-01",
        date_to="2026-12-31",
    )
    assert [h["path"] for h in hits] == ["Research & Notes/Garden.md"]

    ans = rag.ask(
        "How much sun?",
        vault_id=v["id"],
        tags=["garden"],
        folders=["Research & Notes"],
        date_from="2026-01-01",
    )
    assert ans["not_found"] is False
    assert [c["path"] for c in ans["citations"]] == ["Research & Notes/Garden.md"]
    assert tc.get("/api/conversations").json() == []
