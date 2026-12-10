from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localrag.api import _sse
from localrag.app import create_app
from localrag.assistant import Assistant, Done, Error, Token
from localrag.config import Config
from localrag.conversations import Conversations
from localrag.index import Index, IndexNeedsRebuild
from localrag.library import Library
from localrag.llm import LLMUnavailable
from localrag.llm.fake import FakeChat, FakeEmbedder
from localrag.notes import parse_note

HOST = "http://127.0.0.1:8765"

GARDEN = (
    "# Garden\n"
    "## Tomatoes\n"
    "Tomatoes need full sun, deep watering and a sturdy cage for support.\n"
)


def make_vault(root: Path, notes: dict[str, str] | None = None) -> Path:
    (root / ".obsidian").mkdir(parents=True, exist_ok=True)
    for name, content in (notes or {"Garden.md": GARDEN}).items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


# --- 1. Chat model fails mid-stream ---------------------------------------------------


def test_chat_fails_mid_stream_sse_and_next_question_works(tmp_path):
    class FailOnceMidStream(FakeChat):
        def __init__(self):
            super().__init__([""])
            self.attempts = 0

        def stream(self, messages):
            self.calls.append(list(messages))
            self.attempts += 1
            if self.attempts == 1:
                yield "Tomatoes need "
                yield "full sun "
                raise LLMUnavailable("Lost the connection to Ollama mid-reply")
            yield "Tomatoes need full sun [1]."

    app = create_app(
        Config(data_dir=tmp_path / "data", not_found_threshold=0.1),
        chat=FailOnceMidStream(),
        embedder=FakeEmbedder(),
    )
    client = TestClient(app, base_url=HOST)
    v = client.post("/api/vaults", json={"path": str(make_vault(tmp_path / "V"))}).json()
    client.post(f"/api/vaults/{v['id']}/sync", json={})
    cid = client.post("/api/conversations", json={}).json()["id"]

    r1 = client.post(f"/api/conversations/{cid}/ask", json={"question": "How much sun?"})
    assert r1.status_code == 200
    events1 = parse_sse(r1.text)
    names1 = [n for n, _ in events1]
    assert "token" in names1
    assert names1[-1] == "error"
    assert events1[-1][1]["kind"] == "llm_unavailable"
    assert "done" not in names1

    conv_after_fail = client.get(f"/api/conversations/{cid}").json()
    assert conv_after_fail["messages"] == []
    assert conv_after_fail["title"] == "New conversation"

    r2 = client.post(f"/api/conversations/{cid}/ask", json={"question": "How much sun?"})
    events2 = parse_sse(r2.text)
    assert [n for n, _ in events2][-2:] == ["citations", "done"]
    conv_after_ok = client.get(f"/api/conversations/{cid}").json()
    assert [m["role"] for m in conv_after_ok["messages"]] == ["user", "assistant"]


def test_chat_fails_mid_stream_general_mode(tmp_path):
    class FailOnce(FakeChat):
        def __init__(self):
            super().__init__([""])
            self.attempts = 0

        def stream(self, messages):
            self.attempts += 1
            if self.attempts == 1:
                yield "Partial "
                raise LLMUnavailable("Ollama died")
            yield "Complete answer."

    index = Index(tmp_path / "idx", FakeEmbedder())
    convs = Conversations(tmp_path / "data")
    a = Assistant(index, convs, FailOnce(), lambda: set())
    cid = convs.create().id

    events1 = list(a.ask(cid, "Capital of France?", mode="general"))
    assert isinstance(events1[0], Token)
    assert isinstance(events1[-1], Error) and events1[-1].kind == "llm_unavailable"
    assert convs.messages(cid) == []

    events2 = list(a.ask(cid, "Capital of France?", mode="general"))
    assert isinstance(events2[-1], Done)
    assert [m.role for m in convs.messages(cid)] == ["user", "assistant"]


# --- 2. Client disconnects mid-stream -------------------------------------------------


@pytest.mark.parametrize("mode", ["grounded", "general"])
def test_client_disconnect_mid_stream_closes_model_stream(tmp_path, mode):
    class TrackedChat(FakeChat):
        def __init__(self):
            super().__init__([""])
            self.closed = False

        def stream(self, messages):
            self.calls.append(list(messages))
            try:
                yield from ["Tomatoes ", "need ", "full ", "sun [1]."]
            finally:
                self.closed = True

    index = Index(tmp_path / "idx", FakeEmbedder())
    index.put_note("v1", "Garden.md", "h", parse_note(GARDEN, "Garden.md"))
    convs = Conversations(tmp_path / "data")
    chat = TrackedChat()
    a = Assistant(index, convs, chat, lambda: {"v1"}, threshold=0.1)
    cid = convs.create().id

    # Exercise both the SSE wrapper (as Starlette closes on disconnect) and Assistant.ask.
    sse_gen = _sse(a.ask(cid, "How much sun do tomatoes need?", mode=mode))
    first = next(sse_gen)
    assert first.startswith("event: token\n")
    assert not chat.closed

    sse_gen.close()

    assert chat.closed
    assert convs.messages(cid) == []


# --- 3. Two Questions in the same Conversation at the same time -----------------------


def test_concurrent_questions_same_conversation_stay_paired(tmp_path):
    barrier = threading.Barrier(2, timeout=2.0)

    class ConcurrentChat(FakeChat):
        def __init__(self):
            super().__init__([""])

        def stream(self, messages):
            prompt = messages[-1].content
            barrier.wait()
            if "ALPHA" in prompt:
                yield "Answer for ALPHA."
            else:
                yield "Answer for BETA."

    index = Index(tmp_path / "idx", FakeEmbedder())
    convs = Conversations(tmp_path / "data")
    a = Assistant(index, convs, ConcurrentChat(), lambda: set())
    cid = convs.create().id

    results: dict[str, list] = {}
    errors: list[BaseException] = []

    def ask_one(key: str, question: str) -> None:
        try:
            results[key] = list(a.ask(cid, question, mode="general"))
        except BaseException as e:
            errors.append(e)

    t1 = threading.Thread(target=ask_one, args=("a", "Question ALPHA"))
    t2 = threading.Thread(target=ask_one, args=("b", "Question BETA"))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert not errors
    assert isinstance(results["a"][-1], Done)
    assert isinstance(results["b"][-1], Done)

    msgs = convs.messages(cid)
    assert [m.role for m in msgs] == ["user", "assistant", "user", "assistant"]
    for i in (0, 2):
        q, ans = msgs[i].content, msgs[i + 1].content
        tag = "ALPHA" if "ALPHA" in q else "BETA"
        assert tag in ans


# --- 4. Sync during Question & two concurrent syncs of same Vault ---------------------


def test_sync_running_while_question_is_asked(tmp_path):
    sync_entered = threading.Event()
    ask_finished = threading.Event()

    class CoordinatedEmbedder(FakeEmbedder):
        def __init__(self):
            super().__init__()
            self.gate_active = False

        def embed(self, texts):
            if self.gate_active and not sync_entered.is_set():
                sync_entered.set()
                ask_finished.wait(timeout=2.0)
            return super().embed(texts)

    embedder = CoordinatedEmbedder()
    index = Index(tmp_path / "idx", embedder)
    lib = Library(tmp_path / "data", index)
    convs = Conversations(tmp_path / "data")
    a = Assistant(
        index, convs, FakeChat(["Tomatoes need full sun [1]."]), lib.vault_ids, threshold=0.1
    )

    vault_dir = make_vault(tmp_path / "V", {"Garden.md": GARDEN})
    v = lib.add_vault(vault_dir)
    lib.sync(v.id)

    # Add more notes to force indexing work during the second sync.
    for i in range(4):
        (vault_dir / f"Extra{i}.md").write_text(
            f"# Extra {i}\nNotes about plants {i}.\n", encoding="utf-8"
        )
    embedder.gate_active = True

    cid = convs.create().id
    sync_out: list = []
    ask_out: list = []
    errors: list[BaseException] = []

    def do_sync():
        try:
            sync_out.append(lib.sync(v.id))
        except BaseException as e:
            errors.append(e)

    def do_ask():
        try:
            assert sync_entered.wait(timeout=2.0)
            ask_out.extend(a.ask(cid, "How much sun do tomatoes need?"))
        except BaseException as e:
            errors.append(e)
        finally:
            ask_finished.set()

    ts = threading.Thread(target=do_sync)
    ta = threading.Thread(target=do_ask)
    ts.start()
    ta.start()
    ts.join(timeout=5)
    ta.join(timeout=5)

    assert not errors
    assert isinstance(ask_out[-1], Done)
    assert sync_out[0].errors == []
    assert index.note_count(v.id) == 5


def test_two_syncs_of_same_vault_concurrently(tmp_path):
    first_in_embed = threading.Event()
    release_first = threading.Event()

    class PausingEmbedder(FakeEmbedder):
        def embed(self, texts):
            if not first_in_embed.is_set():
                first_in_embed.set()
                release_first.wait(timeout=0.15)
            return super().embed(texts)

    index = Index(tmp_path / "idx", PausingEmbedder())
    lib = Library(tmp_path / "data", index)
    notes = {f"Note{i}.md": f"# Note {i}\nBody text for note {i}.\n" for i in range(4)}
    v = lib.add_vault(make_vault(tmp_path / "V", notes))

    reports: list = []
    errors: list[BaseException] = []

    def run_sync():
        try:
            reports.append(lib.sync(v.id))
        except BaseException as e:
            errors.append(e)

    t1 = threading.Thread(target=run_sync)
    t1.start()
    assert first_in_embed.wait(timeout=2.0)

    t2 = threading.Thread(target=run_sync)
    t2.start()
    # Let t2 enter sync() and wait on the per-vault lock before releasing t1.
    t2.join(timeout=0.05)
    release_first.set()

    t1.join(timeout=5)
    t2.join(timeout=5)

    assert not errors
    assert len(reports) == 2
    assert all(r.errors == [] for r in reports)
    assert index.note_count(v.id) == 4
    added_counts = sorted(len(r.added) for r in reports)
    unchanged_counts = sorted(r.unchanged for r in reports)
    assert added_counts == [0, 4]
    assert unchanged_counts == [0, 4]


# --- 5. Ollama down at startup then back ----------------------------------------------


def test_ollama_down_at_startup_then_back_sync_works_without_restart(tmp_path):
    state = {"up": False}
    fake_embedder = FakeEmbedder(dim=16)

    class StubOllama(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send(self, code: int, payload: dict):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not state["up"]:
                self._send(503, {"error": "ollama down"})
                return
            if self.path == "/api/tags":
                self._send(200, {"models": [{"name": "nomic-embed-text:latest"}]})
                return
            self._send(404, {"error": "not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            if not state["up"]:
                self._send(503, {"error": "ollama down"})
                return
            if self.path == "/api/embed":
                texts = json.loads(raw).get("input", [])
                self._send(200, {"embeddings": fake_embedder.embed(texts)})
                return
            self._send(404, {"error": "not found"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), StubOllama)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        app = create_app(
            Config(data_dir=tmp_path / "data", ollama_url=f"http://127.0.0.1:{port}"),
        )
        client = TestClient(app, base_url=HOST)

        s_down = client.get("/api/status").json()
        assert s_down["ollama"]["reachable"] is False

        v = client.post("/api/vaults", json={"path": str(make_vault(tmp_path / "V"))}).json()
        assert client.post(f"/api/vaults/{v['id']}/sync", json={}).status_code == 503

        state["up"] = True

        s_up = client.get("/api/status").json()
        assert s_up["ollama"]["reachable"] is True
        assert "nomic-embed-text:latest" in s_up["ollama"]["models"]

        r_sync = client.post(f"/api/vaults/{v['id']}/sync", json={})
        assert r_sync.status_code == 200
        assert r_sync.json()["added"] == ["Garden.md"]
    finally:
        server.shutdown()
        server.server_close()


# --- 6. Rebuild of the Index while a search runs --------------------------------------


def test_rebuild_while_search_runs_returns_clean_error_not_raw_exception(tmp_path):
    in_embed = threading.Event()
    rebuild_done = threading.Event()

    class CoordinatedEmbedder(FakeEmbedder):
        def __init__(self):
            super().__init__()
            self.pause_on_search = False

        def embed(self, texts):
            if self.pause_on_search:
                self.pause_on_search = False
                in_embed.set()
                rebuild_done.wait(timeout=2.0)
            return super().embed(texts)

    embedder = CoordinatedEmbedder()
    index = Index(tmp_path / "idx", embedder)
    index.put_note("v1", "Garden.md", "h", parse_note(GARDEN, "Garden.md"))
    embedder.pause_on_search = True

    outcome: list = []

    def do_search():
        try:
            outcome.append(("ok", index.search("tomatoes full sun", {"v1"})))
        except IndexNeedsRebuild as e:
            outcome.append(("rebuild", e))
        except BaseException as e:
            outcome.append(("raw", e))

    t = threading.Thread(target=do_search)
    t.start()
    assert in_embed.wait(timeout=2.0)
    index.reset()
    rebuild_done.set()
    t.join(timeout=5)

    assert len(outcome) == 1
    assert outcome[0][0] in ("ok", "rebuild")
    assert outcome[0][0] == "rebuild"

    # Through Assistant, the same race produces an index_needs_rebuild Error event, never a crash.
    index.put_note("v1", "Garden.md", "h", parse_note(GARDEN, "Garden.md"))
    convs = Conversations(tmp_path / "data")
    a = Assistant(index, convs, FakeChat(["Sun [1]."]), lambda: {"v1"}, threshold=0.1)
    cid = convs.create().id

    in_embed.clear()
    rebuild_done.clear()
    embedder.pause_on_search = True
    events: list = []

    def do_ask():
        events.extend(a.ask(cid, "tomatoes full sun"))

    t2 = threading.Thread(target=do_ask)
    t2.start()
    assert in_embed.wait(timeout=2.0)
    index.reset()
    rebuild_done.set()
    t2.join(timeout=5)

    assert isinstance(events[-1], Error)
    assert events[-1].kind == "index_needs_rebuild"
    assert convs.messages(cid) == []


# --- 7. Embedder fails halfway through a sync -----------------------------------------


def test_embedder_fails_halfway_through_sync_keeps_progress_and_resync_completes(tmp_path):
    class HalfwayFailEmbedder(FakeEmbedder):
        def __init__(self):
            super().__init__()
            self.calls = 0
            self.fail_after: int | None = 2

        def embed(self, texts):
            self.calls += 1
            if self.fail_after is not None and self.calls > self.fail_after:
                raise LLMUnavailable("Ollama stopped mid-sync")
            return super().embed(texts)

    embedder = HalfwayFailEmbedder()
    index = Index(tmp_path / "idx", embedder)
    lib = Library(tmp_path / "data", index)
    notes = {
        "A.md": "# A\nAlpha note content.\n",
        "B.md": "# B\nBeta note content.\n",
        "C.md": "# C\nGamma note content.\n",
        "D.md": "# D\nDelta note content.\n",
    }
    v = lib.add_vault(make_vault(tmp_path / "V", notes))

    rep1 = lib.sync(v.id)
    assert rep1.added == ["A.md", "B.md"]
    assert len(rep1.errors) == 1
    assert rep1.errors[0][0] == "C.md"
    assert "Ollama" in rep1.errors[0][1]
    assert index.note_count(v.id) == 2

    embedder.fail_after = None
    rep2 = lib.sync(v.id)
    assert rep2.unchanged == 2
    assert rep2.added == ["C.md", "D.md"]
    assert rep2.errors == []
    assert index.note_count(v.id) == 4
