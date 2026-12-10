"""Ollama adapter against a stub HTTP server: parsing and error mapping, no real Ollama."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from localrag.llm import LLMUnavailable, Message, ModelNotFound
from localrag.llm.ollama import (
    OllamaChat,
    OllamaEmbedder,
    ollama_models,
    ollama_preload,
    ollama_unload,
)


class _Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send(200, json.dumps({"models": [{"name": "llama3.2:latest"}]}))

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).last_path = self.path
        type(self).last_request = req
        if req["model"] == "missing":
            self._send(404, json.dumps({"error": "model 'missing' not found"}))
        elif req["model"] == "oom":
            self._send(500, json.dumps({"error": "model requires more system memory"}))
        elif req["model"] == "garbage":
            self._send(200, "not json at all")
        elif req["model"] == "cut":  # promises more bytes than it sends, then hangs up
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b'{"embeddings": [[0.1,')
            self.wfile.flush()
            self.close_connection = True
        elif self.path == "/api/chat":
            lines = [
                {"message": {"role": "assistant", "content": "Hel"}, "done": False},
                {"message": {"role": "assistant", "content": "lo"}, "done": False},
                {"message": {"role": "assistant", "content": ""}, "done": True},
            ]
            self._send(200, "\n".join(json.dumps(x) for x in lines) + "\n", "application/x-ndjson")
        elif self.path == "/api/embed":
            self._send(200, json.dumps({"embeddings": [[0.1, 0.2] for _ in req["input"]]}))
        elif self.path == "/api/generate":
            self._send(200, json.dumps({"model": req["model"], "done": True}))


@pytest.fixture
def stub_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_chat_joins_streamed_chunks_and_sends_messages(stub_url):
    chat = OllamaChat(stub_url, "llama3.2")
    assert list(chat.stream([Message("system", "s"), Message("user", "u")])) == ["Hel", "lo"]
    assert _Stub.last_request["messages"] == [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
    ]
    assert _Stub.last_request["stream"] is True
    assert "options" not in _Stub.last_request  # Ollama's default context


def test_chat_context_and_temperature_are_sent_as_options(stub_url):
    list(OllamaChat(stub_url, "llama3.2", context=8192).stream([Message("user", "u")]))
    assert _Stub.last_request["options"] == {"num_ctx": 8192}
    list(OllamaChat(stub_url, "m", 4096, temperature=0.0).stream([Message("user", "u")]))
    assert _Stub.last_request["options"] == {"num_ctx": 4096, "temperature": 0.0}


def test_embed_returns_vectors(stub_url):
    assert OllamaEmbedder(stub_url, "e").embed(["a", "b"]) == [[0.1, 0.2], [0.1, 0.2]]
    assert "options" not in _Stub.last_request  # Ollama's default context


def test_embed_context_is_sent_as_option(stub_url):
    OllamaEmbedder(stub_url, "e", context=2048).embed(["a"])
    assert _Stub.last_request["options"] == {"num_ctx": 2048}


def test_list_models(stub_url):
    assert ollama_models(stub_url) == ["llama3.2:latest"]


def test_unload_and_preload_send_generate_requests(stub_url):
    ollama_unload(stub_url, "llama3.2:latest")
    assert _Stub.last_path == "/api/generate"
    assert _Stub.last_request == {"model": "llama3.2:latest", "keep_alive": 0}

    ollama_preload(stub_url, "qwen3:4b-instruct")
    assert _Stub.last_path == "/api/generate"
    assert _Stub.last_request == {"model": "qwen3:4b-instruct"}


def test_unload_and_preload_map_errors(stub_url):
    with pytest.raises(ModelNotFound, match="ollama pull missing"):
        ollama_preload(stub_url, "missing")
    with pytest.raises(LLMUnavailable, match="Ollama"):
        ollama_unload("http://127.0.0.1:1", "m")


def test_missing_model_says_how_to_fix(stub_url):
    with pytest.raises(ModelNotFound, match="ollama pull missing"):
        list(OllamaChat(stub_url, "missing").stream([Message("user", "x")]))
    with pytest.raises(ModelNotFound):
        OllamaEmbedder(stub_url, "missing").embed(["x"])


def test_unreachable_server_is_llm_unavailable():
    with pytest.raises(LLMUnavailable, match="Ollama"):
        list(OllamaChat("http://127.0.0.1:1", "m").stream([Message("user", "x")]))
    with pytest.raises(LLMUnavailable):
        ollama_models("http://127.0.0.1:1")


def test_server_error_is_readable_with_a_fix(stub_url):
    with pytest.raises(LLMUnavailable, match="more system memory.*restart Ollama"):
        OllamaEmbedder(stub_url, "oom").embed(["x"])


@pytest.mark.parametrize("model", ["garbage", "cut"])
def test_broken_replies_are_llm_unavailable(stub_url, model):
    with pytest.raises(LLMUnavailable, match="Lost the connection"):
        OllamaEmbedder(stub_url, model).embed(["x"])
    with pytest.raises(LLMUnavailable, match="Lost the connection"):
        list(OllamaChat(stub_url, model).stream([Message("user", "hi")]))
