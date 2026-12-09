from localrag.llm import Message
from localrag.llm.fake import FakeChat, FakeEmbedder


def _cos(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_fake_chat_replays_in_order_and_records_calls():
    chat = FakeChat(["one", "two"])
    assert "".join(chat.stream([Message("user", "a")])) == "one"
    assert "".join(chat.stream([Message("user", "b")])) == "two"
    assert [m[-1].content for m in chat.calls] == ["a", "b"]


def test_fake_chat_reply_can_depend_on_messages():
    chat = FakeChat(lambda msgs: msgs[-1].content.upper())
    assert "".join(chat.stream([Message("user", "hi there")])) == "HI THERE"


def test_fake_embedder_similar_texts_score_higher():
    e = FakeEmbedder()
    q, near, far = e.embed(["obsidian vault notes", "notes in my obsidian vault", "tax forms 2024"])
    assert _cos(q, near) > _cos(q, far)
