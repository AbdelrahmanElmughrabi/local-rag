"""Contract every ChatModel / Embedder adapter must meet. Ollama runs only if it's up."""

import math

import pytest

from localrag.config import Config
from localrag.llm import Message
from localrag.llm.fake import FakeChat, FakeEmbedder
from localrag.llm.ollama import OllamaChat, OllamaEmbedder, ollama_models

CFG = Config()


def _ollama_has(model: str) -> bool:
    try:
        names = ollama_models(CFG.ollama_url)
    except Exception:
        return False
    return any(n == model or n.split(":")[0] == model for n in names)


needs_chat = pytest.mark.skipif(
    not _ollama_has(CFG.chat_model), reason=f"Ollama or {CFG.chat_model} not available"
)
needs_embed = pytest.mark.skipif(
    not _ollama_has(CFG.embed_model), reason=f"Ollama or {CFG.embed_model} not available"
)

chat_adapters = [
    pytest.param(lambda: FakeChat(["Paris is the capital."]), id="fake"),
    pytest.param(
        lambda: OllamaChat(CFG.ollama_url, CFG.chat_model),
        id="ollama",
        marks=[pytest.mark.ollama, needs_chat],
    ),
]
embed_adapters = [
    pytest.param(lambda: FakeEmbedder(), id="fake"),
    pytest.param(
        lambda: OllamaEmbedder(CFG.ollama_url, CFG.embed_model),
        id="ollama",
        marks=[pytest.mark.ollama, needs_embed],
    ),
]


@pytest.mark.parametrize("make", chat_adapters)
def test_chat_streams_text(make):
    model = make()
    assert model.name
    pieces = list(
        model.stream(
            [Message("user", "Reply with one short sentence: what is the capital of France?")]
        )
    )
    assert pieces and all(isinstance(p, str) for p in pieces)
    assert "".join(pieces).strip()


@pytest.mark.parametrize("make", embed_adapters)
def test_embed_shapes(make):
    emb = make()
    assert emb.name
    vecs = emb.embed(["first text", "second, different text", "first text"])
    assert len(vecs) == 3
    dim = len(vecs[0])
    assert dim > 0 and all(len(v) == dim for v in vecs)
    assert all(isinstance(x, float) and math.isfinite(x) for v in vecs for x in v)
    assert vecs[0] == pytest.approx(vecs[2], abs=1e-4)  # same text, same vector


@pytest.mark.parametrize("make", embed_adapters)
def test_embed_empty_list(make):
    assert make().embed([]) == []
