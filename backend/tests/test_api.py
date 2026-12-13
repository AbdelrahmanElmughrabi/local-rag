import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localrag.app import create_app
from localrag.config import Config
from localrag.llm import LLMUnavailable
from localrag.llm.fake import FakeChat, FakeEmbedder

HOST = "http://127.0.0.1:8765"


def make_vault(root: Path) -> Path:
    (root / ".obsidian").mkdir(parents=True)
    (root / "Garden.md").write_text(
        "# Garden\n## Tomatoes\nTomatoes need full sun and deep watering.\n", encoding="utf-8"
    )
    return root


def sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


@pytest.fixture
def client(tmp_path):
    chat = FakeChat(["Tomatoes need full sun [1]."])
    app = create_app(
        Config(data_dir=tmp_path / "data", not_found_threshold=0.1),
        chat=chat,
        embedder=FakeEmbedder(),
    )
    c = TestClient(app, base_url=HOST)
    c.chat = chat
    c.tmp = tmp_path
    return c


@pytest.fixture
def synced(client):
    v = client.post("/api/vaults", json={"path": str(make_vault(client.tmp / "V"))}).json()
    client.post(f"/api/vaults/{v['id']}/sync", json={})
    return client, v


# --- vaults ------------------------------------------------------------------------


def test_add_list_sync_remove_vault(client):
    root = make_vault(client.tmp / "V")
    r = client.post("/api/vaults", json={"path": str(root)})
    assert r.status_code == 201
    assert r.json()["description"] == ""
    vid = r.json()["id"]
    listed = client.get("/api/vaults").json()
    assert [v["id"] for v in listed] == [vid]
    assert listed[0]["description"] == ""

    report = client.post(f"/api/vaults/{vid}/sync", json={}).json()
    assert report["added"] == ["Garden.md"] and report["errors"] == []
    assert client.get("/api/vaults").json()[0]["note_count"] == 1

    assert client.delete(f"/api/vaults/{vid}").status_code == 204
    assert client.get("/api/vaults").json() == []


def test_update_vault_and_validation(synced):
    client, v = synced
    r = client.patch(
        f"/api/vaults/{v['id']}",
        json={"name": "  Garden notes ", "description": "Vegetables\nand herbs"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Garden notes"
    assert body["description"] == "Vegetables and herbs"
    assert body["path"] == v["path"]
    assert body["sync_progress"] is None
    assert client.get("/api/vaults").json()[0]["description"] == "Vegetables and herbs"

    bad_name = client.patch(f"/api/vaults/{v['id']}", json={"name": "   "})
    assert bad_name.status_code == 400 and bad_name.json()["error"] == "vault_error"

    long_desc = client.patch(f"/api/vaults/{v['id']}", json={"description": "x" * 301})
    assert long_desc.status_code == 400 and long_desc.json()["error"] == "vault_error"

    assert client.patch("/api/vaults/nope", json={"name": "X"}).status_code == 404


def test_add_bad_vault_is_400_with_message(client):
    r = client.post("/api/vaults", json={"path": str(client.tmp / "nope")})
    assert r.status_code == 400
    assert r.json()["error"] == "vault_error" and "does not exist" in r.json()["message"]


def test_unknown_ids_are_404(client):
    assert client.post("/api/vaults/nope/sync", json={}).status_code == 404
    assert client.delete("/api/vaults/nope").status_code == 404
    assert client.get("/api/conversations/nope").status_code == 404
    assert client.post("/api/conversations/nope/ask", json={"question": "x"}).status_code == 404


def test_sync_all(synced):
    client, v = synced
    reports = client.post("/api/vaults/sync", json={}).json()
    assert reports[0]["vault_id"] == v["id"] and reports[0]["unchanged"] == 1


def test_sync_with_model_down_is_503(tmp_path):
    class Down(FakeEmbedder):
        def embed(self, texts):
            raise LLMUnavailable("Can't reach Ollama")

    app = create_app(Config(data_dir=tmp_path / "d"), chat=FakeChat(["x"]), embedder=Down())
    c = TestClient(app, base_url=HOST)
    v = c.post("/api/vaults", json={"path": str(make_vault(tmp_path / "V"))}).json()
    r = c.post(f"/api/vaults/{v['id']}/sync", json={})
    assert r.status_code == 503 and "Ollama" in r.json()["message"]


def test_list_vaults_reports_sync_progress(tmp_path):
    seen: list[dict | None] = []
    client_ref: list[TestClient] = []

    class SpyEmbedder(FakeEmbedder):
        def embed(self, texts):
            seen.append(client_ref[0].get("/api/vaults").json()[0]["sync_progress"])
            return super().embed(texts)

    app = create_app(Config(data_dir=tmp_path / "d"), chat=FakeChat(["x"]), embedder=SpyEmbedder())
    c = TestClient(app, base_url=HOST)
    client_ref.append(c)

    root = make_vault(tmp_path / "V")
    (root / "Second.md").write_text("# Second\nMore notes.\n", encoding="utf-8")
    v = c.post("/api/vaults", json={"path": str(root)}).json()

    assert c.get("/api/vaults").json()[0]["sync_progress"] is None
    assert c.post(f"/api/vaults/{v['id']}/sync", json={}).status_code == 200
    assert seen == [{"done": 0, "total": 2}, {"done": 1, "total": 2}]
    assert c.get("/api/vaults").json()[0]["sync_progress"] is None


# --- conversations -----------------------------------------------------------------


def test_conversation_crud(client):
    c = client.post("/api/conversations", json={}).json()
    assert c["title"] == "New conversation" and c["scope"] is None
    cid = c["id"]
    r = client.patch(f"/api/conversations/{cid}", json={"title": "Garden", "scope": ["v1"]})
    assert r.json()["title"] == "Garden" and r.json()["scope"] == ["v1"]
    r = client.patch(f"/api/conversations/{cid}", json={"scope": None})
    assert r.json()["scope"] is None and r.json()["title"] == "Garden"
    assert [x["id"] for x in client.get("/api/conversations").json()] == [cid]
    assert client.delete(f"/api/conversations/{cid}").status_code == 204
    assert client.get("/api/conversations").json() == []


def test_ask_streams_tokens_citations_done_and_saves(synced):
    client, v = synced
    cid = client.post("/api/conversations", json={}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/ask", json={"question": "How much sun?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = sse(r.text)
    names = [n for n, _ in events]
    assert names[0] == "token" and names[-2:] == ["citations", "done"]
    assert "".join(d["text"] for n, d in events if n == "token") == "Tomatoes need full sun [1]."
    cite = events[-2][1]["citations"][0]
    assert cite["path"] == "Garden.md" and cite["heading_path"] == ["Garden", "Tomatoes"]

    full = client.get(f"/api/conversations/{cid}").json()
    assert [m["role"] for m in full["messages"]] == ["user", "assistant"]
    assert full["messages"][1]["citations"][0]["path"] == "Garden.md"
    assert full["title"] == "How much sun?"


def test_ask_not_found_and_general_mode(synced, tmp_path):
    client, _ = synced
    client.chat._replies = ["NOT_FOUND"]
    cid = client.post("/api/conversations", json={}).json()["id"]
    names = [
        n
        for n, _ in sse(
            client.post(f"/api/conversations/{cid}/ask", json={"question": "car plate?"}).text
        )
    ]
    assert names == ["not_found", "done"]

    client.chat._replies = ["Lisbon."]
    events = sse(
        client.post(
            f"/api/conversations/{cid}/ask", json={"question": "Capital?", "mode": "general"}
        ).text
    )
    assert [n for n, _ in events] == ["token", "done"]


def test_ask_find_mode_lists_notes(synced):
    client, _ = synced
    client.chat._replies = ["YES, sun for tomatoes."]
    cid = client.post("/api/conversations", json={}).json()["id"]
    r = client.post(
        f"/api/conversations/{cid}/ask", json={"question": "Which notes cover sun?", "mode": "find"}
    )
    events = sse(r.text)
    assert r.status_code == 200 and events[-2][0] == "citations" and events[-1][0] == "done"
    assert "".join(d["text"] for n, d in events if n == "token").startswith("- ")
    full = client.get(f"/api/conversations/{cid}").json()
    assert full["messages"][1]["mode"] == "find"


def test_ask_validates_input(client):
    cid = client.post("/api/conversations", json={}).json()["id"]
    assert client.post(f"/api/conversations/{cid}/ask", json={"question": "  "}).status_code == 422
    r = client.post(f"/api/conversations/{cid}/ask", json={"question": "x", "mode": "weird"})
    assert r.status_code == 422


def test_ask_without_vaults_streams_an_error_event(client):
    cid = client.post("/api/conversations", json={}).json()["id"]
    events = sse(client.post(f"/api/conversations/{cid}/ask", json={"question": "hi"}).text)
    assert events[-1][0] == "error" and events[-1][1]["kind"] == "no_vaults"


# --- status & safety ---------------------------------------------------------------


def test_status_reports_models_and_index(client):
    s = client.get("/api/status").json()
    assert s["chat_model"] == "fake-chat" and s["embed_model"] == "fake-embed"
    assert s["chat_context"] == 8192 and s["chat_temperature"] == 0.0
    assert s["index_needs_rebuild"] is False and "ollama" in s


# --- models ------------------------------------------------------------------------


def test_list_models_excludes_embed_models(tmp_path):
    app = create_app(
        Config(data_dir=tmp_path / "data", chat_model="llama3.2:latest"),
        embedder=FakeEmbedder(),
        chat_factory=lambda name: FakeChat([f"from {name}"], name=name),
        installed_models=lambda: [
            "llama3.2:latest",
            "qwen3:4b-instruct",
            "qwen3-embedding:0.6b",
            "nomic-embed-text:latest",
        ],
    )
    c = TestClient(app, base_url=HOST)
    r = c.get("/api/models")
    assert r.status_code == 200
    assert r.json() == {
        "chat_model": "llama3.2:latest",
        "installed": ["llama3.2:latest", "qwen3:4b-instruct"],
    }


def test_list_models_when_ollama_down_is_503(tmp_path):
    def down():
        raise LLMUnavailable("Can't reach Ollama")

    app = create_app(
        Config(data_dir=tmp_path / "data"),
        chat=FakeChat(["x"]),
        embedder=FakeEmbedder(),
        installed_models=down,
    )
    c = TestClient(app, base_url=HOST)
    r = c.get("/api/models")
    assert r.status_code == 503 and r.json()["error"] == "llm_unavailable"


def test_switch_chat_model_updates_assistant_status_and_persists(tmp_path):
    data_dir = tmp_path / "data"
    installed = ["llama3.2:latest", "qwen3:4b-instruct", "qwen3-embedding:0.6b"]
    factory = lambda name: FakeChat([f"reply from {name}"], name=name)  # noqa: E731

    app1 = create_app(
        Config(
            data_dir=data_dir,
            chat_model="llama3.2:latest",
            chat_context=4096,
            chat_temperature=0.2,
        ),
        embedder=FakeEmbedder(),
        chat_factory=factory,
        installed_models=lambda: installed,
    )
    c1 = TestClient(app1, base_url=HOST)

    bad = c1.put("/api/models/chat", json={"name": "not-installed"})
    assert bad.status_code == 400 and "not-installed" in bad.json()["message"]

    embed = c1.put("/api/models/chat", json={"name": "qwen3-embedding:0.6b"})
    assert embed.status_code == 400

    ok = c1.put("/api/models/chat", json={"name": "qwen3:4b-instruct"})
    assert ok.status_code == 200 and ok.json() == {"chat_model": "qwen3:4b-instruct"}
    assert c1.get("/api/status").json()["chat_model"] == "qwen3:4b-instruct"
    assert c1.get("/api/status").json()["chat_context"] == 4096
    assert c1.get("/api/status").json()["chat_temperature"] == 0.2

    cid = c1.post("/api/conversations", json={}).json()["id"]
    events = sse(
        c1.post(f"/api/conversations/{cid}/ask", json={"question": "hi", "mode": "general"}).text
    )
    assert "".join(d["text"] for n, d in events if n == "token") == "reply from qwen3:4b-instruct"

    # Restart with the same data_dir: settings.json overrides config.chat_model.
    app2 = create_app(
        Config(data_dir=data_dir, chat_model="llama3.2:latest"),
        embedder=FakeEmbedder(),
        chat_factory=factory,
        installed_models=lambda: installed,
    )
    c2 = TestClient(app2, base_url=HOST)
    assert c2.get("/api/models").json()["chat_model"] == "qwen3:4b-instruct"
    assert c2.get("/api/status").json()["chat_model"] == "qwen3:4b-instruct"


def test_other_hosts_are_rejected(client):
    r = client.get("/api/vaults", headers={"host": "evil.example.com"})
    assert r.status_code == 403


def test_cross_site_writes_are_rejected(client):
    r = client.post("/api/conversations", json={}, headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403
    ok = client.post("/api/conversations", json={}, headers={"origin": HOST})
    assert ok.status_code == 201


def test_writes_require_json(client):
    r = client.post("/api/conversations", content="{}", headers={"content-type": "text/plain"})
    assert r.status_code == 415


def test_bodyless_action_posts_are_allowed(synced):
    client, v = synced
    assert client.post(f"/api/vaults/{v['id']}/sync").status_code == 200
    r = client.post(f"/api/vaults/{v['id']}/sync", headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403


# --- search ------------------------------------------------------------------------


def test_search_returns_hits_and_filters_by_vault(synced):
    client, v1 = synced
    v2_root = client.tmp / "V2"
    (v2_root / ".obsidian").mkdir(parents=True)
    (v2_root / "Cooking.md").write_text(
        "# Cooking\n## Soup\nTomato soup simmers for twenty minutes.\n", encoding="utf-8"
    )
    v2 = client.post("/api/vaults", json={"path": str(v2_root)}).json()
    client.post(f"/api/vaults/{v2['id']}/sync", json={})

    all_hits = client.get("/api/search", params={"q": "tomatoes", "limit": 5}).json()
    assert len(all_hits) >= 1
    assert {"vault_id", "path", "title", "heading_path", "text", "score"} <= set(all_hits[0])

    v1_hits = client.get("/api/search", params={"q": "tomatoes", "vault_id": v1["id"]}).json()
    assert v1_hits and all(h["vault_id"] == v1["id"] for h in v1_hits)

    v2_hits = client.get("/api/search", params={"q": "soup", "vault_id": v2["id"]}).json()
    assert v2_hits and all(h["vault_id"] == v2["id"] for h in v2_hits)


def test_search_validation_and_guards(synced):
    client, _ = synced
    assert client.get("/api/search", params={"q": "   "}).status_code == 422
    assert client.get("/api/search", params={"q": "sun", "limit": 0}).status_code == 422
    assert client.get("/api/search", params={"q": "sun", "vault_id": "nope"}).status_code == 404
    assert (
        client.get(
            "/api/search", params={"q": "sun"}, headers={"host": "evil.example.com"}
        ).status_code
        == 403
    )


def test_search_empty_when_no_vaults(client):
    r = client.get("/api/search", params={"q": "sun"})
    assert r.status_code == 200 and r.json() == []


# --- filters -----------------------------------------------------------------------


def test_conversation_filters_crud_and_validation(client):
    f = {"tags": ["garden"], "folders": ["Plants"], "date_from": "2026-01-01", "date_to": None}
    c = client.post("/api/conversations", json={"title": "Garden", "filters": f})
    assert c.status_code == 201
    cid = c.json()["id"]
    assert c.json()["filters"] == f

    # PATCH title only leaves filters alone.
    r = client.patch(f"/api/conversations/{cid}", json={"title": "Renamed"})
    assert r.status_code == 200
    assert r.json()["title"] == "Renamed"
    assert r.json()["filters"] == f

    # Bad filter in a PATCH changes nothing else.
    bad = client.patch(
        f"/api/conversations/{cid}",
        json={"title": "Should not stick", "filters": {"date_from": "not-a-date"}},
    )
    assert bad.status_code == 400 and bad.json()["error"] == "invalid_filters"
    assert client.get(f"/api/conversations/{cid}").json()["title"] == "Renamed"
    assert client.get(f"/api/conversations/{cid}").json()["filters"] == f

    # Reversed range -> 400.
    rev = client.patch(
        f"/api/conversations/{cid}",
        json={"filters": {"date_from": "2026-06-01", "date_to": "2026-01-01"}},
    )
    assert rev.status_code == 400 and rev.json()["error"] == "invalid_filters"

    # Extra key in filters -> 422.
    extra = client.patch(f"/api/conversations/{cid}", json={"filters": {"bogus": 1}})
    assert extra.status_code == 422

    # PATCH null clears filters.
    cleared = client.patch(f"/api/conversations/{cid}", json={"filters": None})
    assert cleared.status_code == 200 and cleared.json()["filters"] is None


def test_search_and_filter_options_endpoints(client):
    root1 = client.tmp / "V1"
    (root1 / ".obsidian").mkdir(parents=True)
    (root1 / "Plants").mkdir()
    (root1 / "Plants" / "Tomatoes.md").write_text(
        "---\ntags: [garden]\ndate: 2026-05-01\n---\n# Tomatoes\nTomatoes need full sun.\n",
        encoding="utf-8",
    )
    (root1 / "Archive").mkdir()
    (root1 / "Archive" / "Old.md").write_text(
        "---\ntags: [old]\ndate: 2020-01-01\n---\n# Old\nTomatoes in 2020.\n",
        encoding="utf-8",
    )
    v1 = client.post("/api/vaults", json={"path": str(root1)}).json()
    client.post(f"/api/vaults/{v1['id']}/sync")

    root2 = client.tmp / "V2"
    (root2 / ".obsidian").mkdir(parents=True)
    (root2 / "Kitchen").mkdir()
    (root2 / "Kitchen" / "Soup.md").write_text(
        "---\ntags: [cooking]\ndate: 2026-06-01\n---\n# Soup\nTomatoes make great soup.\n",
        encoding="utf-8",
    )
    v2 = client.post("/api/vaults", json={"path": str(root2)}).json()
    client.post(f"/api/vaults/{v2['id']}/sync")

    # Filtered search with repeated tag/folder and dates.
    hits = client.get(
        "/api/search",
        params=[
            ("q", "tomatoes"),
            ("tag", "garden"),
            ("tag", "cooking"),
            ("folder", "Plants"),
            ("date_from", "2026-01-01"),
            ("date_to", "2026-12-31"),
        ],
    )
    assert hits.status_code == 200
    assert [h["path"] for h in hits.json()] == ["Plants/Tomatoes.md"]

    # Bad date / reversed range on search -> 400.
    bad = client.get("/api/search", params={"q": "tomatoes", "date_from": "2026-99-99"})
    assert bad.status_code == 400 and bad.json()["error"] == "invalid_filters"
    rev = client.get(
        "/api/search",
        params={"q": "tomatoes", "date_from": "2026-06-01", "date_to": "2026-01-01"},
    )
    assert rev.status_code == 400 and rev.json()["error"] == "invalid_filters"

    # GET /api/filters across all vaults, one vault, repeated vaults, and unknown vault.
    all_opts = client.get("/api/filters")
    assert all_opts.status_code == 200
    assert all_opts.json()["ready"] is True
    assert {t["name"] for t in all_opts.json()["tags"]} == {"garden", "old", "cooking"}

    v1_opts = client.get("/api/filters", params={"vault_id": v1["id"]})
    assert v1_opts.status_code == 200
    assert {t["name"] for t in v1_opts.json()["tags"]} == {"garden", "old"}

    both = client.get("/api/filters", params=[("vault_id", v1["id"]), ("vault_id", v2["id"])])
    assert both.status_code == 200
    assert {t["name"] for t in both.json()["tags"]} == {"garden", "old", "cooking"}

    assert client.get("/api/filters", params={"vault_id": "nope"}).status_code == 404


def test_search_filters_not_ready_returns_409(tmp_path):
    from localrag.filters import FiltersNotReady

    app = create_app(Config(data_dir=tmp_path / "d"), chat=FakeChat(["x"]), embedder=FakeEmbedder())
    c = TestClient(app, base_url=HOST)
    v = c.post("/api/vaults", json={"path": str(make_vault(tmp_path / "V"))}).json()
    c.post(f"/api/vaults/{v['id']}/sync")

    # Simulate an older index where filter metadata hasn't been populated yet.
    from localrag.index import Index

    orig = Index.search

    def not_ready(self, *a, **k):
        raise FiltersNotReady("sync needed")

    Index.search = not_ready
    try:
        r = c.get("/api/search", params={"q": "sun", "tag": "garden"})
        assert r.status_code == 409 and r.json()["error"] == "filters_not_ready"
    finally:
        Index.search = orig
