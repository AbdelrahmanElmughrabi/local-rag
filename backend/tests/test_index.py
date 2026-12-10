import pytest

from localrag.embed_cache import EmbedCache, text_hash
from localrag.index import Index, IndexNeedsRebuild, _embed_text
from localrag.llm import LLMError, LLMUnavailable
from localrag.llm.fake import FakeEmbedder
from localrag.notes import Chunk, ParsedNote, parse_note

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


class CountingEmbedder:
    def __init__(self, inner: FakeEmbedder | None = None):
        self._inner = inner or FakeEmbedder()
        self.name = self._inner.name
        self.calls: list[list[str]] = []

    @property
    def total_embedded(self) -> int:
        return sum(len(batch) for batch in self.calls)

    def embed(self, texts):
        batch = list(texts)
        self.calls.append(batch)
        return self._inner.embed(batch)


def test_put_note_twice_uses_cache(tmp_path):
    embedder = CountingEmbedder()
    idx = Index(tmp_path / "idx", embedder)
    put(idx, "v1", "Garden.md", GARDEN)
    first_count = embedder.total_embedded
    assert first_count == 2

    put(idx, "v1", "Garden.md", GARDEN)
    assert embedder.total_embedded == first_count


def test_edit_one_chunk_embeds_only_changed_chunk(tmp_path):
    embedder = CountingEmbedder()
    idx = Index(tmp_path / "idx", embedder)
    note_v1 = (
        "# Guide\n"
        "## One\nFirst chunk body with plenty of detail so it stays its own separate chunk.\n"
        "## Two\nSecond chunk body with plenty of detail so it stays its own separate chunk.\n"
        "## Three\nThird chunk body with plenty of detail so it stays its own separate chunk.\n"
    )
    note_v2 = (
        "# Guide\n"
        "## One\nFirst chunk body with plenty of detail so it stays its own separate chunk.\n"
        "## Two\nUpdated second chunk body with plenty of detail so it stays its own chunk.\n"
        "## Three\nThird chunk body with plenty of detail so it stays its own separate chunk.\n"
    )
    put(idx, "v1", "Guide.md", note_v1, h="v1")
    assert embedder.total_embedded == 3
    embedder.calls.clear()

    put(idx, "v1", "Guide.md", note_v2, h="v2")
    assert embedder.total_embedded == 1
    assert len(embedder.calls) == 1
    assert "Updated second chunk body" in embedder.calls[0][0]


def test_reset_keeps_cache_and_search_works(tmp_path):
    embedder = CountingEmbedder()
    idx = Index(tmp_path / "idx", embedder)
    put(idx, "v1", "Garden.md", GARDEN)
    assert embedder.total_embedded == 2
    embedder.calls.clear()

    idx.reset()
    put(idx, "v1", "Garden.md", GARDEN)
    assert embedder.total_embedded == 0
    assert idx.search("tomatoes full sun", {"v1"})[0].path == "Garden.md"
    assert embedder.total_embedded == 1  # search query stays uncached


def test_embedder_llm_error_leaves_note_untouched_and_caches_nothing(tmp_path):
    class FailingEmbedder(FakeEmbedder):
        def embed(self, texts):
            raise LLMError("boom")

    idx_dir = tmp_path / "idx"
    put(Index(idx_dir, FakeEmbedder()), "v1", "Garden.md", GARDEN, h="old")

    new_note = parse_note("# New\nBrand new uncached text.", "Garden.md")
    broken = Index(idx_dir, FailingEmbedder())
    with pytest.raises(LLMError):
        broken.put_note("v1", "Garden.md", "new", new_note)

    fresh = Index(idx_dir, FakeEmbedder())
    assert fresh.note_hashes("v1") == {"Garden.md": "old"}
    assert fresh.search("tomatoes", {"v1"})[0].path == "Garden.md"

    cache = EmbedCache(idx_dir / "embed_cache.db")
    new_hashes = [text_hash(_embed_text(new_note.title, c)) for c in new_note.chunks]
    assert cache.get_many("fake-embed", new_hashes) == {}


def test_duplicate_chunk_text_in_one_note_embedded_once(tmp_path):
    embedder = CountingEmbedder()
    idx = Index(tmp_path / "idx", embedder)
    dup_note = ParsedNote(
        title="Dup",
        chunks=[
            Chunk(heading_path=["Sec"], text="Same text repeated.", ordinal=0),
            Chunk(heading_path=["Sec"], text="Same text repeated.", ordinal=1),
            Chunk(heading_path=["Other"], text="Different text.", ordinal=2),
        ],
    )
    idx.put_note("v1", "Dup.md", "h1", dup_note)
    assert len(embedder.calls) == 1
    assert len(embedder.calls[0]) == 2


def test_model_change_after_reset_prunes_old_model_rows(tmp_path):
    idx_dir = tmp_path / "idx"
    garden_parsed = parse_note(GARDEN, "Garden.md")
    garden_hashes = [text_hash(_embed_text(garden_parsed.title, c)) for c in garden_parsed.chunks]

    idx_a = Index(idx_dir, FakeEmbedder(name="model-a"))
    idx_a.put_note("v1", "Garden.md", "h1", garden_parsed)
    idx_a.reset()

    cache = EmbedCache(idx_dir / "embed_cache.db")
    assert len(cache.get_many("model-a", garden_hashes)) == 2

    idx_b = Index(idx_dir, FakeEmbedder(name="model-b"))
    assert len(cache.get_many("model-a", garden_hashes)) == 2  # not pruned until a Note is written

    put(idx_b, "v1", "Taxes.md", TAXES)
    assert cache.get_many("model-a", garden_hashes) == {}
    taxes_parsed = parse_note(TAXES, "Taxes.md")
    taxes_hashes = [text_hash(_embed_text(taxes_parsed.title, c)) for c in taxes_parsed.chunks]
    assert len(cache.get_many("model-b", taxes_hashes)) == 1
