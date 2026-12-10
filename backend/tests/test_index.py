import pytest

from localrag.index import Index, IndexNeedsRebuild
from localrag.llm import LLMUnavailable
from localrag.llm.fake import FakeEmbedder
from localrag.notes import parse_note

GARDEN = """# Garden
## Tomatoes
Tomatoes need full sun, deep watering and a sturdy cage for support.
## Basil
Basil grows well next to tomatoes and hates cold nights.
"""
TAXES = """# Taxes
Keep receipts for deductions and file the yearly return before the deadline.
"""


@pytest.fixture
def index(tmp_path):
    return Index(tmp_path / "idx", FakeEmbedder())


def put(index, vault, path, text, h="h1"):
    index.put_note(vault, path, h, parse_note(text, path))


def test_search_finds_relevant_chunk_with_context(index):
    put(index, "v1", "Garden.md", GARDEN)
    put(index, "v1", "Taxes.md", TAXES)
    hits = index.search("how much sun do tomatoes need", {"v1"})
    top = hits[0]
    assert (top.vault_id, top.path, top.title) == ("v1", "Garden.md", "Garden")
    assert top.heading_path == ["Garden", "Tomatoes"]
    assert "full sun" in top.text
    assert 0.0 <= top.score <= 1.0


def test_keyword_search_catches_rare_exact_terms(index):
    put(index, "v1", "Garden.md", GARDEN)
    put(index, "v1", "Codes.md", "# Codes\nThe router admin code is ZX-4417 for the office.")
    assert index.search("ZX-4417", {"v1"})[0].path == "Codes.md"


def test_limit(index):
    put(index, "v1", "Garden.md", GARDEN)
    put(index, "v1", "Taxes.md", TAXES)
    assert len(index.search("tomatoes", {"v1"}, limit=1)) == 1


def test_put_note_replaces_previous_chunks(index):
    put(index, "v1", "Garden.md", GARDEN, h="old")
    put(index, "v1", "Garden.md", "# Garden\nNow only cucumbers live here.", h="new")
    texts = [h.text for h in index.search("tomatoes cucumbers", {"v1"}, limit=10)]
    assert texts == ["Now only cucumbers live here."]
    assert index.note_hashes("v1") == {"Garden.md": "new"}


def test_remove_note(index):
    put(index, "v1", "Garden.md", GARDEN)
    put(index, "v1", "Taxes.md", TAXES)
    index.remove_note("v1", "Garden.md")
    assert {h.path for h in index.search("tomatoes", {"v1"}, limit=10)} == {"Taxes.md"}
    assert set(index.note_hashes("v1")) == {"Taxes.md"}


def test_note_hashes_per_vault_and_empty_notes_recorded(index):
    put(index, "v1", "Garden.md", GARDEN, h="a")
    put(index, "v2", "Empty.md", "---\ntitle: nothing\n---\n", h="b")
    assert index.note_hashes("v1") == {"Garden.md": "a"}
    assert index.note_hashes("v2") == {"Empty.md": "b"}
    assert index.note_hashes("nope") == {}


def test_scope_is_respected(index):
    put(index, "v1", "Garden.md", GARDEN)
    put(index, "v2", "Garden.md", GARDEN.replace("Tomatoes", "Peppers"))
    assert {h.vault_id for h in index.search("garden", {"v2"}, limit=10)} == {"v2"}
    assert index.search("garden", set()) == []


def test_quotes_in_ids_are_safe(index):
    put(index, "it's", "O'Brien's notes.md", "# O'Brien\nTomatoes everywhere.")
    assert index.search("tomatoes", {"it's"})[0].path == "O'Brien's notes.md"
    index.remove_note("it's", "O'Brien's notes.md")
    assert index.note_hashes("it's") == {}


def test_search_on_empty_index(index):
    assert index.search("anything", {"v1"}) == []


def test_data_persists_across_instances(tmp_path):
    a = Index(tmp_path / "idx", FakeEmbedder())
    put(a, "v1", "Garden.md", GARDEN)
    b = Index(tmp_path / "idx", FakeEmbedder())
    assert b.search("tomatoes", {"v1"})[0].path == "Garden.md"


def test_changed_embedding_model_needs_rebuild(tmp_path):
    put(Index(tmp_path / "idx", FakeEmbedder(name="model-a")), "v1", "Garden.md", GARDEN)
    b = Index(tmp_path / "idx", FakeEmbedder(name="model-b"))
    assert b.needs_rebuild
    with pytest.raises(IndexNeedsRebuild, match="model-a"):
        b.search("tomatoes", {"v1"})
    with pytest.raises(IndexNeedsRebuild):
        put(b, "v1", "Taxes.md", TAXES)
    b.reset()
    assert not b.needs_rebuild
    assert b.note_hashes("v1") == {}
    put(b, "v1", "Taxes.md", TAXES)
    assert b.search("receipts", {"v1"})[0].path == "Taxes.md"


class BrokenEmbedder(FakeEmbedder):
    def embed(self, texts):
        raise LLMUnavailable("down")


def test_embedder_failure_leaves_old_note_intact(tmp_path):
    put(Index(tmp_path / "idx", FakeEmbedder()), "v1", "Garden.md", GARDEN, h="old")
    broken = Index(tmp_path / "idx", BrokenEmbedder())
    with pytest.raises(LLMUnavailable):
        put(broken, "v1", "Garden.md", "# New\ncontent", h="new")
    fresh = Index(tmp_path / "idx", FakeEmbedder())
    assert fresh.note_hashes("v1") == {"Garden.md": "old"}
    assert fresh.search("tomatoes", {"v1"})[0].path == "Garden.md"


def test_optimize_keeps_results(index):
    put(index, "v1", "Garden.md", GARDEN)
    put(index, "v1", "Taxes.md", TAXES)
    before = [(h.path, h.text) for h in index.search("tomatoes receipts", {"v1"}, limit=5)]
    index.optimize()
    assert [(h.path, h.text) for h in index.search("tomatoes receipts", {"v1"}, limit=5)] == before
    Index.optimize(Index(index._meta_path.parent / "empty", FakeEmbedder()))  # empty: no error


def test_remove_vault_removes_only_that_vault(index):
    put(index, "v1", "Garden.md", GARDEN)
    put(index, "v1", "Taxes.md", TAXES)
    put(index, "v2", "Garden.md", GARDEN)
    index.remove_vault("v1")
    assert index.note_hashes("v1") == {}
    assert set(index.note_hashes("v2")) == {"Garden.md"}
    assert {h.vault_id for h in index.search("tomatoes", {"v1", "v2"}, limit=10)} == {"v2"}


def test_concurrent_writes_and_searches(index):
    from concurrent.futures import ThreadPoolExecutor

    put(index, "v1", "Garden.md", GARDEN)

    def work(i):
        put(index, "v1", f"Note{i}.md", f"# N{i}\ntomatoes number {i}", h=str(i))
        return index.search("tomatoes", {"v1"}, limit=3)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(work, range(12)))
    assert all(results)
    assert len(index.note_hashes("v1")) == 13


SOLAR = "# Solar\n" + "".join(
    f"## Part {i}\nThe solar panel and battery setup, detail number {i}, keeps the pump running.\n"
    for i in range(6)
)
PUMP = "# Pump\nThe garden pump runs from a small solar panel and a battery.\n"


def test_per_note_cap_lets_other_notes_in(index):
    put(index, "v1", "Solar.md", SOLAR)
    put(index, "v1", "Pump.md", PUMP)
    query = "solar panel and battery setup detail number keeps running"
    uncapped = [h.path for h in index.search(query, {"v1"}, limit=4)]
    assert uncapped == ["Solar.md"] * 4  # one long Note fills every slot

    capped = [h.path for h in index.search(query, {"v1"}, limit=4, per_note=2)]
    assert len(capped) == 4
    assert "Pump.md" in capped
    assert capped.count("Solar.md") == 3  # cap 2, then fills the empty slot (no other Notes)


def test_per_note_cap_keeps_rank_order(index):
    put(index, "v1", "Solar.md", SOLAR)
    put(index, "v1", "Pump.md", PUMP)
    query = "solar panel battery pump"
    full = index.search(query, {"v1"}, limit=20)
    capped = index.search(query, {"v1"}, limit=3, per_note=1)
    assert len(capped) == 3
    order = [(h.path, h.text) for h in full]
    positions = [order.index((h.path, h.text)) for h in capped]
    assert positions == sorted(positions)
    assert {h.path for h in capped[:2]} == {"Solar.md", "Pump.md"}
