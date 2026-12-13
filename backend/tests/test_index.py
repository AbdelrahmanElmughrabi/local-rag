import lancedb
import pyarrow as pa
import pytest

from localrag.embed_cache import EmbedCache, text_hash
from localrag.filters import Filters, FiltersNotReady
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


def put(index, vault, path, text, h="h1", date=None):
    index.put_note(vault, path, h, parse_note(text, path), date=date)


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


# --- filters and metadata ----------------------------------------------------


def test_filter_nested_tags_and_folders(index):
    put(
        index, "v1", "A/B/Deep.md", "---\ntags: [project/ai]\n---\n# Deep\nTomatoes in deep folder."
    )
    put(index, "v1", "Proj/One.md", "---\ntags: [project]\n---\n# One\nTomatoes in Proj.")
    put(index, "v1", "Projects/Two.md", "---\ntags: [other]\n---\n# Two\nTomatoes in Projects.")
    put(index, "v1", "Root.md", "# Root\nTomatoes at the vault root.")

    # Nested tag matches parent and exact tag, not leaf alone
    assert {
        h.path for h in index.search("tomatoes", {"v1"}, filters=Filters.build(tags=["project"]))
    } == {"A/B/Deep.md", "Proj/One.md"}
    assert {
        h.path for h in index.search("tomatoes", {"v1"}, filters=Filters.build(tags=["project/ai"]))
    } == {"A/B/Deep.md"}
    assert index.search("tomatoes", {"v1"}, filters=Filters.build(tags=["ai"])) == []

    # Nested folder matches parent and exact folder; "Proj" must not match "Projects"
    assert {
        h.path for h in index.search("tomatoes", {"v1"}, filters=Filters.build(folders=["A"]))
    } == {"A/B/Deep.md"}
    assert {
        h.path for h in index.search("tomatoes", {"v1"}, filters=Filters.build(folders=["A/B"]))
    } == {"A/B/Deep.md"}
    assert {
        h.path for h in index.search("tomatoes", {"v1"}, filters=Filters.build(folders=["Proj"]))
    } == {"Proj/One.md"}


def test_filter_apostrophe_in_names(index):
    put(
        index,
        "v1",
        "O'Brien's/Sub/Note.md",
        '---\ntags: ["o\'reilly/books"]\n---\n# Note\nTomatoes and basil.',
    )
    put(index, "v1", "Other/Note.md", "---\ntags: [garden]\n---\n# Other\nTomatoes and basil.")

    by_folder = index.search("tomatoes", {"v1"}, filters=Filters.build(folders=["O'Brien's"]))
    assert [h.path for h in by_folder] == ["O'Brien's/Sub/Note.md"]

    by_tag = index.search("tomatoes", {"v1"}, filters=Filters.build(tags=["o'reilly"]))
    assert [h.path for h in by_tag] == ["O'Brien's/Sub/Note.md"]


def test_filter_tags_folder_date_combined_and_widening(index):
    put(
        index,
        "v1",
        "Work/A.md",
        "---\ntags: [alpha]\n---\n# A\nTomatoes note A.",
        date="2026-03-01",
    )
    put(
        index, "v1", "Work/B.md", "---\ntags: [beta]\n---\n# B\nTomatoes note B.", date="2026-03-15"
    )
    put(
        index,
        "v1",
        "Home/C.md",
        "---\ntags: [alpha]\n---\n# C\nTomatoes note C.",
        date="2026-03-15",
    )
    put(
        index,
        "v1",
        "Work/D.md",
        "---\ntags: [alpha]\n---\n# D\nTomatoes note D.",
        date="2026-04-01",
    )
    put(index, "v1", "Work/NoDate.md", "---\ntags: [alpha]\n---\n# N\nTomatoes undated.", date=None)

    # tags AND folder AND date together
    f = Filters.build(
        tags=["alpha"], folders=["Work"], date_from="2026-03-01", date_to="2026-03-31"
    )
    assert [h.path for h in index.search("tomatoes", {"v1"}, filters=f)] == ["Work/A.md"]

    # Several tags widen (OR)
    wide = Filters.build(tags=["alpha", "beta"], folders=["Work"])
    assert {h.path for h in index.search("tomatoes", {"v1"}, filters=wide)} == {
        "Work/A.md",
        "Work/B.md",
        "Work/D.md",
        "Work/NoDate.md",
    }

    # Date bounds are inclusive and NULL date never matches
    exact = Filters.build(date_from="2026-03-15", date_to="2026-03-15")
    assert {h.path for h in index.search("tomatoes", {"v1"}, filters=exact)} == {
        "Work/B.md",
        "Home/C.md",
    }
    after = Filters.build(date_from="2026-01-01")
    assert "Work/NoDate.md" not in {h.path for h in index.search("tomatoes", {"v1"}, filters=after)}

    # Inactive filters match everything including undated notes
    all_hits = index.search("tomatoes", {"v1"}, filters=Filters())
    assert "Work/NoDate.md" in {h.path for h in all_hits}


def test_filter_and_scope_never_leak_other_vault(index):
    put(
        index, "v1", "Work/A.md", "---\ntags: [alpha]\n---\n# A\nTomatoes in v1.", date="2026-03-10"
    )
    put(
        index, "v2", "Work/B.md", "---\ntags: [alpha]\n---\n# B\nTomatoes in v2.", date="2026-03-10"
    )
    f = Filters.build(tags=["alpha"], folders=["Work"], date_from="2026-03-01")
    hits = index.search("tomatoes", {"v1"}, filters=f)
    assert [(h.vault_id, h.path) for h in hits] == [("v1", "Work/A.md")]


def test_filter_respects_per_note_cap(index):
    put(index, "v1", "Work/Solar.md", "---\ntags: [energy]\n---\n" + SOLAR, date="2026-03-10")
    put(index, "v1", "Work/Pump.md", "---\ntags: [energy]\n---\n" + PUMP, date="2026-03-10")
    put(index, "v1", "Other/Noise.md", "---\ntags: [other]\n---\n" + PUMP, date="2026-03-10")
    f = Filters.build(tags=["energy"], folders=["Work"])
    hits = index.search("solar panel battery pump", {"v1"}, limit=4, per_note=2, filters=f)
    paths = [h.path for h in hits]
    assert len(paths) == 4
    assert "Work/Pump.md" in paths
    assert "Other/Noise.md" not in paths
    assert paths.count("Work/Solar.md") == 3


def test_edited_tags_replace_old_ones(index):
    put(index, "v1", "Note.md", "---\ntags: [oldtag]\n---\n# Note\nTomatoes here.", h="v1")
    assert [
        h.path for h in index.search("tomatoes", {"v1"}, filters=Filters.build(tags=["oldtag"]))
    ] == ["Note.md"]

    put(index, "v1", "Note.md", "---\ntags: [newtag]\n---\n# Note\nTomatoes here.", h="v2")
    assert index.search("tomatoes", {"v1"}, filters=Filters.build(tags=["oldtag"])) == []
    assert [
        h.path for h in index.search("tomatoes", {"v1"}, filters=Filters.build(tags=["newtag"]))
    ] == ["Note.md"]


def test_keyword_search_returns_filtered_hits_directly(index):
    put(
        index,
        "v1",
        "Work/A.md",
        "---\ntags: [ops/net]\n---\n# A\nThe router admin code is ZX-9941.",
        date="2026-05-01",
    )
    put(
        index,
        "v1",
        "Home/B.md",
        "---\ntags: [personal]\n---\n# B\nThe router admin code is ZX-9941.",
        date="2026-05-01",
    )
    # Call _keyword_search directly to prove FTS prefiltering works rather than swallowing errors
    where = (
        "vault_id IN ('v1') AND array_has_any(tags, ['ops']) "
        "AND array_has_any(folders, ['Work']) AND date >= '2026-05-01' AND date <= '2026-05-01'"
    )
    with index._write_lock:
        chunks = index._chunks()
        kw_rows = index._keyword_search(chunks, "ZX-9941", where, 10)
    assert [r["path"] for r in kw_rows] == ["Work/A.md"]


def test_filter_options_counts_sorting_and_scope(index):
    # Empty index / empty scope
    assert index.filter_options(set()) == {"ready": True, "tags": [], "folders": []}
    assert index.filter_options({"v1"}) == {"ready": True, "tags": [], "folders": []}

    # Multi-chunk note counts once per Note, not per Chunk
    put(index, "v1", "Work/Sub/Garden.md", "---\ntags: [project/ai, zeta]\n---\n" + GARDEN)
    put(index, "v1", "Work/Alpha.md", "---\ntags: [project/ml, alpha]\n---\n# Alpha\nText.")
    put(index, "v1", "Root.md", "---\ntags: [alpha]\n---\n# Root\nText.")
    put(index, "v2", "Other/X.md", "---\ntags: [v2only]\n---\n# X\nText.")

    opts = index.filter_options({"v1"})
    assert opts["ready"] is True
    # Tags: count desc, then name asc
    assert opts["tags"] == [
        {"name": "alpha", "count": 2},
        {"name": "project", "count": 2},
        {"name": "project/ai", "count": 1},
        {"name": "project/ml", "count": 1},
        {"name": "zeta", "count": 1},
    ]
    # Folders: sorted by name
    assert opts["folders"] == [
        {"name": "Work", "count": 2},
        {"name": "Work/Sub", "count": 1},
    ]


def test_old_schema_index_migrates_in_place_and_guards_filters(tmp_path):
    idx_dir = tmp_path / "idx"
    idx_dir.mkdir(parents=True)
    embedder = CountingEmbedder()
    vec = embedder._inner.embed(["Garden\n\nTomatoes need full sun."])[0]

    # Build old-schema tables directly (no tags, folders, date columns)
    db = lancedb.connect(str(idx_dir))
    db.create_table(
        "notes",
        data=[{"vault_id": "v1", "path": "Garden.md", "content_hash": "h1", "title": "Garden"}],
        schema=pa.schema(
            [
                ("vault_id", pa.string()),
                ("path", pa.string()),
                ("content_hash", pa.string()),
                ("title", pa.string()),
            ]
        ),
    )
    db.create_table(
        "chunks",
        data=[
            {
                "vault_id": "v1",
                "path": "Garden.md",
                "title": "Garden",
                "heading_path": [],
                "text": "Tomatoes need full sun.",
                "ordinal": 0,
                "vector": vec,
            }
        ],
        schema=pa.schema(
            [
                ("vault_id", pa.string()),
                ("path", pa.string()),
                ("title", pa.string()),
                ("heading_path", pa.list_(pa.string())),
                ("text", pa.string()),
                ("ordinal", pa.int32()),
                ("vector", pa.list_(pa.float32(), len(vec))),
            ]
        ),
    )

    idx = Index(idx_dir, embedder)
    # Unfiltered search works right away
    hits = idx.search("tomatoes", {"v1"})
    assert [h.path for h in hits] == ["Garden.md"]

    # note_hashes reports "" for NULL-metadata rows
    assert idx.note_hashes("v1") == {"Garden.md": ""}

    # filter_options reports ready=False for v1, ready=True for empty vault v2
    assert idx.filter_options({"v1"})["ready"] is False
    assert idx.filter_options({"v2"}) == {"ready": True, "tags": [], "folders": []}

    # Filtered search raises FiltersNotReady BEFORE embedding the question
    embedder.calls.clear()
    with pytest.raises(FiltersNotReady, match="sync"):
        idx.search("tomatoes", {"v1"}, filters=Filters.build(tags=["garden"]))
    assert embedder.total_embedded == 0


def test_set_path_metadata_updates_old_schema_rows(tmp_path):
    idx_dir = tmp_path / "idx"
    idx_dir.mkdir(parents=True)
    embedder = FakeEmbedder()
    vec = embedder.embed(["Garden\n\nTomatoes need full sun."])[0]

    db = lancedb.connect(str(idx_dir))
    db.create_table(
        "notes",
        data=[
            {
                "vault_id": "v1",
                "path": "Work/Sub/Garden.md",
                "content_hash": "h1",
                "title": "Garden",
            },
            {
                "vault_id": "v1",
                "path": "Work/Empty.md",
                "content_hash": "h2",
                "title": "Empty",
            },
        ],
        schema=pa.schema(
            [
                ("vault_id", pa.string()),
                ("path", pa.string()),
                ("content_hash", pa.string()),
                ("title", pa.string()),
            ]
        ),
    )
    db.create_table(
        "chunks",
        data=[
            {
                "vault_id": "v1",
                "path": "Work/Sub/Garden.md",
                "title": "Garden",
                "heading_path": [],
                "text": "Tomatoes need full sun.",
                "ordinal": 0,
                "vector": vec,
            }
        ],
        schema=pa.schema(
            [
                ("vault_id", pa.string()),
                ("path", pa.string()),
                ("title", pa.string()),
                ("heading_path", pa.list_(pa.string())),
                ("text", pa.string()),
                ("ordinal", pa.int32()),
                ("vector", pa.list_(pa.float32(), len(vec))),
            ]
        ),
    )

    idx = Index(idx_dir, embedder)
    idx.set_path_metadata("v1", "Work/Sub/Garden.md", date="2026-04-01")
    idx.set_path_metadata("v1", "Work/Empty.md", date=None)

    assert idx.note_hashes("v1") == {"Work/Sub/Garden.md": "", "Work/Empty.md": ""}
    opts = idx.filter_options({"v1"})
    assert opts == {
        "ready": True,
        "tags": [],
        "folders": [
            {"name": "Work", "count": 2},
            {"name": "Work/Sub", "count": 1},
        ],
    }

    assert [
        h.path for h in idx.search("tomatoes", {"v1"}, filters=Filters.build(folders=["Work"]))
    ] == ["Work/Sub/Garden.md"]
    assert [
        h.path
        for h in idx.search(
            "tomatoes",
            {"v1"},
            filters=Filters.build(date_from="2026-04-01", date_to="2026-04-01"),
        )
    ] == ["Work/Sub/Garden.md"]
    assert idx.search("tomatoes", {"v1"}, filters=Filters.build(tags=["garden"])) == []
