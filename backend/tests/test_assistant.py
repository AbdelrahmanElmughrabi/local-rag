import pytest

from localrag.assistant import Assistant, Citations, Done, Error, NotFound, Token
from localrag.conversations import ConversationNotFound, Conversations
from localrag.filters import Filters, FiltersNotReady
from localrag.index import Index
from localrag.llm import LLMUnavailable
from localrag.llm.fake import FakeChat, FakeEmbedder
from localrag.notes import parse_note

GARDEN = """# Garden
## Tomatoes
Tomatoes need full sun, deep watering and a sturdy cage for support.
## Basil
Basil grows well next to tomatoes and hates cold nights.
"""
TAXES = "# Taxes\nKeep receipts for deductions and file the yearly return before the deadline.\n"


class Pieces(FakeChat):
    """Streams exactly the given pieces, to test how replies split across chunks."""

    def __init__(self, pieces):
        super().__init__([""])
        self.pieces = pieces

    def stream(self, messages):
        self.calls.append(list(messages))
        yield from self.pieces


def is_rewrite(msgs):
    return "standalone question" in msgs[0].content.lower()


@pytest.fixture
def world(tmp_path):
    index = Index(tmp_path / "idx", FakeEmbedder())
    index.put_note("v1", "Garden.md", "h", parse_note(GARDEN, "Garden.md"))
    index.put_note("v2", "Taxes.md", "h", parse_note(TAXES, "Taxes.md"))
    convs = Conversations(tmp_path / "data")
    vaults = {"v1", "v2"}
    return index, convs, vaults


def make(world, chat, threshold=0.1):
    index, convs, vaults = world
    return Assistant(index, convs, chat, lambda: set(vaults), threshold=threshold)


def run(assistant, cid, q, mode="grounded"):
    return list(assistant.ask(cid, q, mode))


def answer_text(events):
    return "".join(e.text for e in events if isinstance(e, Token))


def test_grounded_answer_streams_and_cites(world):
    chat = FakeChat(["Tomatoes need full sun [1]."])
    a = make(world, chat)
    cid = world[1].create().id
    events = run(a, cid, "How much sun do tomatoes need?")

    assert answer_text(events) == "Tomatoes need full sun [1]."
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert cites[0].path == "Garden.md" and cites[0].heading_path == ["Garden", "Tomatoes"]
    assert cites[0].number == 1
    assert isinstance(events[-1], Done)

    prompt = chat.calls[0]
    last = prompt[-1].content
    assert "[1]" in last and "full sun" in last  # numbered sources
    assert last.index("full sun") < last.index("using only the excerpts")  # rules after sources
    assert "NOT_FOUND" in last
    assert '"you"' in prompt[0].content and '"you"' in last
    assert "alone" in last

    saved = world[1].messages(cid)
    assert [m.role for m in saved] == ["user", "assistant"]
    assert saved[1].mode == "grounded" and saved[1].citations[0]["path"] == "Garden.md"
    assert saved[1].id == events[-1].message_id


def test_only_cited_sources_are_returned(world):
    a = make(world, FakeChat(["Basil likes warmth [2]."]))
    cid = world[1].create().id
    events = run(a, cid, "tomatoes basil garden")
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert [c.number for c in cites] == [2]


def test_uncited_answer_falls_back_to_all_sources(world):
    a = make(world, FakeChat(["Full sun."]))
    cid = world[1].create().id
    events = run(a, cid, "How much sun do tomatoes need?")
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert cites  # grounded answers always carry Citations


def test_threshold_gates_but_does_not_filter_sources(world):
    index, convs, vaults = world
    chat = FakeChat(["Answer [1]."])
    a = Assistant(index, convs, chat, lambda: set(vaults), threshold=0.0)
    cid = convs.create().id
    run(a, cid, "How much sun do tomatoes need?")
    assert "Taxes" in chat.calls[0][-1].content  # weak match still shown to the model


def test_nothing_relevant_is_not_found_without_calling_the_model(world):
    chat = FakeChat(["should not be used"])
    a = make(world, chat, threshold=0.99)
    cid = world[1].create().id
    events = run(a, cid, "What is my car's license plate?")
    assert any(isinstance(e, NotFound) for e in events)
    assert not any(isinstance(e, Token) for e in events)
    assert chat.calls == []
    assert world[1].messages(cid)[-1].not_found


def test_model_saying_not_found_becomes_not_found(world):
    a = make(world, FakeChat(["NOT_FOUND"]))
    cid = world[1].create().id
    events = run(a, cid, "tomatoes?")
    assert any(isinstance(e, NotFound) for e in events)
    assert answer_text(events) == ""
    assert world[1].messages(cid)[-1].not_found


def test_follow_up_is_rewritten_before_search(world):
    def reply(msgs):
        if is_rewrite(msgs):
            return "How much sun do tomatoes need?"
        return "Full sun [1]."

    chat = FakeChat(reply)
    a = make(world, chat)
    cid = world[1].create().id
    run(a, cid, "Tell me about my garden")
    events = run(a, cid, "and how much of it do they need?")
    rewrite_call = chat.calls[-2]
    assert is_rewrite(rewrite_call)
    assert rewrite_call[-1].content == (
        "Conversation:\n"
        "User: Tell me about my garden\n"
        "Assistant: Full sun [1].\n"
        "Follow-up: and how much of it do they need?\n"
        "Standalone question:"
    )
    assert "How much sun do tomatoes need?" in chat.calls[-1][-1].content
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert cites[0].path == "Garden.md"


@pytest.mark.parametrize(
    "reply_text",
    [
        "Standalone question: How much sun do tomatoes need?",
        'standalone question: "How much sun do tomatoes need?"',
    ],
)
def test_rewrite_strips_echoed_label(world, reply_text):
    def reply(msgs):
        return reply_text if is_rewrite(msgs) else "Full sun [1]."

    chat = FakeChat(reply)
    a = make(world, chat)
    cid = world[1].create().id
    run(a, cid, "Tell me about my garden")
    run(a, cid, "and how much of it do they need?")
    assert "Question: How much sun do tomatoes need?\n" in chat.calls[-1][-1].content


@pytest.mark.parametrize("reply_text", ["Standalone question:", "standalone question:   "])
def test_rewrite_label_only_falls_back_to_original_question(world, reply_text):
    def reply(msgs):
        return reply_text if is_rewrite(msgs) else "Full sun [1]."

    chat = FakeChat(reply)
    a = make(world, chat)
    cid = world[1].create().id
    run(a, cid, "Tell me about my garden")
    run(a, cid, "Do tomatoes need full sun?")
    assert "Question: Do tomatoes need full sun?\n" in chat.calls[-1][-1].content


def test_general_mode_skips_notes_and_is_labelled(world):
    chat = FakeChat(["Paris."])
    a = make(world, chat)
    cid = world[1].create().id
    events = run(a, cid, "Capital of France?", mode="general")
    assert answer_text(events) == "Paris."
    assert not any(isinstance(e, Citations) for e in events)
    assert "general knowledge" in chat.calls[0][0].content.lower()
    saved = world[1].messages(cid)[-1]
    assert saved.mode == "general" and saved.citations == []


def test_conversation_scope_is_respected(world):
    a = make(world, FakeChat(["Answer [1]."]))
    cid = world[1].create(scope={"v2"}).id
    events = run(a, cid, "tomatoes receipts")
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert {c.vault_id for c in cites} == {"v2"}


def test_no_vaults_in_scope_is_an_error(world):
    a = make(world, FakeChat(["x"]))
    cid = world[1].create(scope={"removed-vault"}).id
    events = run(a, cid, "tomatoes")
    assert isinstance(events[-1], Error) and events[-1].kind == "no_vaults"


def test_model_down_is_an_error_and_no_answer_saved(world):
    class Down(FakeChat):
        def stream(self, messages):
            raise LLMUnavailable("Can't reach Ollama")

    a = make(world, Down([]))
    cid = world[1].create().id
    events = run(a, cid, "How much sun do tomatoes need?")
    assert isinstance(events[-1], Error) and events[-1].kind == "llm_unavailable"
    assert "Ollama" in events[-1].message
    assert world[1].messages(cid) == []  # no unanswered Question left behind for the retry
    assert world[1].get(cid).title == "New conversation"


def test_unknown_conversation_raises_before_streaming(world):
    a = make(world, FakeChat(["x"]))
    with pytest.raises(ConversationNotFound):
        a.ask("nope", "hi")


def test_first_question_names_the_conversation(world):
    a = make(world, FakeChat(["Full sun [1]."]))
    cid = world[1].create().id
    run(a, cid, "How much sun do tomatoes need?")
    assert world[1].get(cid).title == "How much sun do tomatoes need?"
    run(a, cid, "Another question about basil")
    assert world[1].get(cid).title == "How much sun do tomatoes need?"


@pytest.mark.parametrize(
    "pieces,expect_not_found",
    [
        (["NOT", "_FOU", "ND"], True),
        (["  NOT_FOUND\n"], True),
        (["not_found"], True),
        (["Not_Found."], True),
        (["not", "_found", "!"], True),
        (["NOT_FOUND: The excerpts do not say."], True),
        ([], True),
        (["NOT", "E: tomatoes need sun [1]."], False),  # starts like the marker, isn't
        (["NOT_FOUND_OK is the flag [1]."], False),  # identifier, not the marker
        (["Tomatoes ", "need sun [1]."], False),
    ],
)
def test_not_found_marker_detection_across_pieces(world, pieces, expect_not_found):
    a = make(world, Pieces(pieces))
    cid = world[1].create().id
    events = run(a, cid, "How much sun do tomatoes need?")
    assert any(isinstance(e, NotFound) for e in events) == expect_not_found
    if not expect_not_found:
        assert answer_text(events) == "".join(pieces)


@pytest.mark.parametrize(
    "pieces",
    [
        ["Full sun [1].\n\nNOT_FOUND"],
        ["Full sun", " [1].", "\n", "NOT_", "FOUND"],
        ["Full sun [1].", " N", "OT", "_FO", "UND", "\n"],
    ],
)
def test_trailing_not_found_marker_never_reaches_the_screen(world, pieces):
    a = make(world, Pieces(pieces))
    cid = world[1].create().id
    events = run(a, cid, "How much sun do tomatoes need?")
    assert answer_text(events) == "Full sun [1]."
    assert world[1].messages(cid)[-1].content == "Full sun [1]."


def test_text_that_merely_starts_like_the_marker_is_kept(world):
    a = make(world, Pieces(["Use ", "NOT_", "FOUND_OK as the flag [1]."]))
    cid = world[1].create().id
    assert answer_text(run(a, cid, "Which flag?")) == "Use NOT_FOUND_OK as the flag [1]."


def test_gate_uses_best_score_not_first_rank(world, monkeypatch):
    from localrag.index import Hit

    weak_first = [
        Hit("v1", "A.md", "A", ["A"], "weak", 0.1),
        Hit("v1", "Garden.md", "Garden", ["Garden"], "strong", 0.9),
    ]
    index, convs, vaults = world
    monkeypatch.setattr(index, "search", lambda *a, **k: weak_first)
    a = Assistant(index, convs, FakeChat(["Answer [2]."]), lambda: set(vaults), threshold=0.5)
    cid = convs.create().id
    events = run(a, cid, "anything")
    assert not any(isinstance(e, NotFound) for e in events)


def test_per_note_cap_reaches_the_index(world):
    index, convs, vaults = world
    long_note = "# Sun\n" + "".join(
        f"## Part {i}\nTomatoes and full sun, detail number {i}, for the garden beds.\n"
        for i in range(5)
    )
    index.put_note("v1", "Sun.md", "h", parse_note(long_note, "Sun.md"))
    seen = []
    chat = FakeChat(lambda msgs: seen.append(msgs[-1].content) or "Sun [1].")
    a = Assistant(index, convs, chat, lambda: set(vaults), threshold=0.0, k=3, per_note=1)
    run(a, convs.create().id, "tomatoes full sun detail number garden")
    titles = [
        ln.split("]")[1].split(">")[0].strip()
        for ln in seen[0].splitlines()
        if ln.startswith("[") and "]" in ln
    ]
    assert len(titles) == 3 and len(set(titles)) == 3  # one Chunk per Note


def test_grouped_citation_markers_are_read(world):
    chat = FakeChat(["Sun and basil [1, 2], also [3]."])
    a = make(world, chat, threshold=0.0)
    events = run(a, world[1].create().id, "tomatoes basil receipts")
    numbers = [c.number for c in next(e for e in events if isinstance(e, Citations)).citations]
    assert numbers == [1, 2, 3]


# --- find mode ----------------------------------------------------------------------------


def judge(yes):
    """Fake model for find mode: YES for Notes whose title is in `yes`, NO for the rest."""

    def reply(msgs):
        note = msgs[-1].content.split("Note: ", 1)[1].split("\n", 1)[0]
        return f"YES, it mentions {note.lower()}." if note in yes else "NO. Unrelated."

    return reply


def test_find_lists_matching_notes_with_citations(world):
    chat = FakeChat(judge({"Garden"}))
    a = make(world, chat, threshold=0.0)
    cid = world[1].create().id
    events = run(a, cid, "Which notes mention tomatoes or receipts?", mode="find")

    assert answer_text(events) == "- Garden — it mentions garden. [1]\n"
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert [(c.number, c.path) for c in cites] == [(1, "Garden.md")]  # Taxes judged NO
    assert len(chat.calls) == 2  # one judgement per Note, not per Chunk
    assert all("YES or NO" in c[-1].content for c in chat.calls)

    saved = world[1].messages(cid)[-1]
    assert saved.mode == "find" and saved.citations[0]["path"] == "Garden.md"
    assert saved.content == "- Garden — it mentions garden. [1]"


def test_find_with_no_matches_is_not_found(world):
    a = make(world, FakeChat(judge(set())), threshold=0.0)
    cid = world[1].create().id
    events = run(a, cid, "Which notes mention tomatoes?", mode="find")
    assert any(isinstance(e, NotFound) for e in events)
    assert not any(isinstance(e, Citations) for e in events)
    saved = world[1].messages(cid)[-1]
    assert saved.not_found and saved.mode == "find"


def test_find_below_threshold_is_not_found_without_judging(world):
    chat = FakeChat(judge({"Garden", "Taxes"}))
    a = make(world, chat, threshold=0.99)
    events = run(a, world[1].create().id, "license plate?", mode="find")
    assert any(isinstance(e, NotFound) for e in events)
    assert chat.calls == []


def test_find_respects_scope(world):
    chat = FakeChat(judge({"Garden", "Taxes"}))
    a = make(world, chat, threshold=0.0)
    cid = world[1].create(scope={"v2"}).id
    events = run(a, cid, "tomatoes receipts", mode="find")
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert [c.path for c in cites] == ["Taxes.md"]
    assert len(chat.calls) == 1


def test_find_caps_the_candidates(world):
    index, convs, vaults = world
    chat = FakeChat(judge({"Garden", "Taxes"}))
    a = Assistant(index, convs, chat, lambda: set(vaults), threshold=0.0, find_candidates=1)
    events = run(a, convs.create().id, "tomatoes basil", mode="find")
    assert len(chat.calls) == 1
    assert len(next(e for e in events if isinstance(e, Citations)).citations) == 1


@pytest.mark.parametrize(
    "reply,expected",
    [
        ("YES", (True, "")),
        ("yes - uses PyTorch for training.", (True, "uses PyTorch for training.")),
        ("**YES**: it does", (True, "it does")),
        ("NO, it doesn't.", (False, "")),
        ("Maybe", (False, "")),
        ("", (False, "")),
    ],
)
def test_find_verdict_parsing(reply, expected):
    from localrag.assistant import _verdict

    assert _verdict(reply) == expected


# --- filters ------------------------------------------------------------------------------


def test_filtered_grounded_answer_only_sees_matching_notes(tmp_path):
    index = Index(tmp_path / "idx", FakeEmbedder())
    index.put_note(
        "v1",
        "Plants/Garden.md",
        "h1",
        parse_note("---\ntags: [garden]\n---\n" + GARDEN, "Plants/Garden.md"),
        date="2026-05-01",
    )
    index.put_note(
        "v1",
        "Finance/Taxes.md",
        "h2",
        parse_note("---\ntags: [finance]\n---\n" + TAXES, "Finance/Taxes.md"),
        date="2025-01-01",
    )
    convs = Conversations(tmp_path / "data")
    chat = FakeChat(["Answer [1]."])
    a = Assistant(index, convs, chat, lambda: {"v1"}, threshold=0.0)

    cid = convs.create(filters=Filters.build(tags=["garden"])).id
    events = run(a, cid, "tomatoes receipts")
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert {c.path for c in cites} == {"Plants/Garden.md"}
    assert "Taxes" not in chat.calls[0][-1].content


def test_filtered_find_only_sees_matching_notes(tmp_path):
    index = Index(tmp_path / "idx", FakeEmbedder())
    index.put_note(
        "v1",
        "Plants/Garden.md",
        "h1",
        parse_note("---\ntags: [garden]\n---\n" + GARDEN, "Plants/Garden.md"),
        date="2026-05-01",
    )
    index.put_note(
        "v1",
        "Finance/Taxes.md",
        "h2",
        parse_note("---\ntags: [finance]\n---\n" + TAXES, "Finance/Taxes.md"),
        date="2025-01-01",
    )
    convs = Conversations(tmp_path / "data")
    chat = FakeChat(judge({"Garden", "Taxes"}))
    a = Assistant(index, convs, chat, lambda: {"v1"}, threshold=0.0)

    cid = convs.create(filters=Filters.build(folders=["Finance"])).id
    events = run(a, cid, "tomatoes receipts", mode="find")
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert [c.path for c in cites] == ["Finance/Taxes.md"]
    assert len(chat.calls) == 1


def test_general_mode_ignores_filters(world, monkeypatch):
    index, convs, vaults = world

    def fail_search(*_a, **_k):
        raise FiltersNotReady("sync needed")

    monkeypatch.setattr(index, "search", fail_search)
    chat = FakeChat(["Paris."])
    a = Assistant(index, convs, chat, lambda: set(vaults), threshold=0.0)
    cid = convs.create(filters=Filters.build(tags=["garden"])).id
    events = run(a, cid, "Capital of France?", mode="general")
    assert answer_text(events) == "Paris."
    assert isinstance(events[-1], Done)


def test_filters_not_ready_is_an_error_and_saves_nothing(world, monkeypatch):
    index, convs, vaults = world

    def not_ready(*_a, **_k):
        raise FiltersNotReady("Filters need a sync first.")

    monkeypatch.setattr(index, "search", not_ready)
    a = Assistant(index, convs, FakeChat(["unused"]), lambda: set(vaults), threshold=0.0)
    cid = convs.create(filters=Filters.build(tags=["garden"])).id
    events = run(a, cid, "tomatoes")
    assert isinstance(events[-1], Error) and events[-1].kind == "filters_not_ready"
    assert "sync" in events[-1].message.lower()
    assert convs.messages(cid) == []
    assert convs.get(cid).title == "New conversation"


def test_find_mode_searches_with_rewritten_follow_up(world, monkeypatch):
    index, convs, _ = world
    searched = []
    real_search = index.search

    def spy_search(query, *args, **kwargs):
        searched.append(query)
        return real_search(query, *args, **kwargs)

    monkeypatch.setattr(index, "search", spy_search)

    def reply(msgs):
        if is_rewrite(msgs):
            return "Standalone question: Which notes mention tomatoes?"
        if "YES or NO" in msgs[-1].content:
            return judge({"Garden"})(msgs)
        return "Keep receipts [1]."

    chat = FakeChat(reply)
    a = make(world, chat, threshold=0.0)
    cid = convs.create().id
    run(a, cid, "Tell me about taxes")
    events = run(a, cid, "what about there?", mode="find")
    assert searched[-1] == "Which notes mention tomatoes?"
    assert "Question: Which notes mention tomatoes?" in chat.calls[-1][-1].content
    cites = next(e for e in events if isinstance(e, Citations)).citations
    assert [c.path for c in cites] == ["Garden.md"]
