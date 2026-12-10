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
    vid = r.json()["id"]
    assert [v["id"] for v in client.get("/api/vaults").json()] == [vid]

    report = client.post(f"/api/vaults/{vid}/sync", json={}).json()
    assert report["added"] == ["Garden.md"] and report["errors"] == []
    assert client.get("/api/vaults").json()[0]["note_count"] == 1

    assert client.delete(f"/api/vaults/{vid}").status_code == 204
    assert client.get("/api/vaults").json() == []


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
    assert s["index_needs_rebuild"] is False and "ollama" in s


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
