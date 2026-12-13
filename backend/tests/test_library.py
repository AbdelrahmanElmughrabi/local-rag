import json
import os
import sys
from datetime import datetime
from pathlib import Path

import lancedb
import pyarrow as pa
import pytest

from localrag.filters import Filters, FiltersNotReady
from localrag.index import Index
from localrag.library import Library, VaultError, VaultNotFound
from localrag.llm import LLMUnavailable
from localrag.llm.fake import FakeEmbedder


def make_vault(root: Path, files: dict[str, str], templates: str | None = None) -> Path:
    (root / ".obsidian").mkdir(parents=True)
    if templates:
        (root / ".obsidian" / "templates.json").write_text(json.dumps({"folder": templates}))
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def env(tmp_path):
    index = Index(tmp_path / "data" / "index", FakeEmbedder())
    lib = Library(tmp_path / "data", index)
    return lib, index, tmp_path


# --- registry ----------------------------------------------------------------


def test_add_and_list_vault(env):
    lib, _, tmp = env
    root = make_vault(tmp / "My Vault", {"a.md": "# A\nhello"})
    v = lib.add_vault(root)
    assert v.name == "My Vault" and v.description == "" and Path(v.path) == root.resolve()
    assert [x.id for x in lib.vaults()] == [v.id]
    assert lib.vaults()[0].note_count == 0 and lib.vaults()[0].last_sync is None


def test_registry_persists(env):
    lib, index, tmp = env
    v = lib.add_vault(make_vault(tmp / "V", {}))
    assert [x.id for x in Library(tmp / "data", index).vaults()] == [v.id]


@pytest.mark.parametrize(
    "setup,msg",
    [
        (lambda t: t / "missing", "does not exist"),
        (lambda t: (t / "plain").mkdir() or (t / "plain"), "not an Obsidian vault"),
    ],
)
def test_add_rejects_bad_paths(env, setup, msg):
    lib, _, tmp = env
    with pytest.raises(VaultError, match=msg):
        lib.add_vault(setup(tmp))


def test_add_rejects_duplicates(env):
    lib, _, tmp = env
    root = make_vault(tmp / "V", {})
    lib.add_vault(root)
    with pytest.raises(VaultError, match="already registered"):
        lib.add_vault(tmp / "V" / ".." / "V")


def test_remove_vault_drops_its_notes(env):
    lib, index, tmp = env
    v = lib.add_vault(make_vault(tmp / "V", {"a.md": "tomatoes"}))
    lib.sync(v.id)
    lib.remove_vault(v.id)
    assert lib.vaults() == []
    assert index.note_hashes(v.id) == {}
    with pytest.raises(VaultNotFound):
        lib.remove_vault(v.id)


def test_update_vault_name_and_description(env):
    lib, index, tmp = env
    root = make_vault(tmp / "V", {"a.md": "tomatoes"})
    v = lib.add_vault(root)

    updated = lib.update_vault(v.id, name="  Garden  ", description="  Line 1\nLine 2\r\nLine 3  ")
    assert updated.name == "Garden"
    assert updated.description == "Line 1 Line 2 Line 3"
    assert updated.path == v.path

    # Partial updates leave the other field intact
    only_name = lib.update_vault(v.id, name="Herbs")
    assert only_name.name == "Herbs" and only_name.description == "Line 1 Line 2 Line 3"

    only_desc = lib.update_vault(v.id, description="")
    assert only_desc.name == "Herbs" and only_desc.description == ""

    # Persists across reloads
    reloaded = Library(tmp / "data", index).vaults()[0]
    assert reloaded.name == "Herbs" and reloaded.description == ""

    # Exact length limits succeed
    exact = lib.update_vault(v.id, name="n" * 80, description="d" * 300)
    assert len(exact.name) == 80 and len(exact.description) == 300


def test_update_vault_validation_and_not_found(env):
    lib, _, tmp = env
    v = lib.add_vault(make_vault(tmp / "V", {}))

    with pytest.raises(VaultNotFound):
        lib.update_vault("nope", name="Garden")

    with pytest.raises(VaultError, match="empty"):
        lib.update_vault(v.id, name="   ")

    with pytest.raises(VaultError, match="80"):
        lib.update_vault(v.id, name="x" * 81)

    with pytest.raises(VaultError, match="300"):
        lib.update_vault(v.id, description="x" * 301)


def test_migrates_old_vaults_table_without_description(tmp_path):
    from localrag.sqlite import connect

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    root = make_vault(tmp_path / "OldVault", {})
    with connect(data_dir / "library.db") as db:
        db.execute(
            "CREATE TABLE vaults ("
            " id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,"
            " norm_path TEXT NOT NULL UNIQUE, added_at TEXT NOT NULL, last_sync TEXT)"
        )
        db.execute(
            "INSERT INTO vaults (id, name, path, norm_path, added_at, last_sync)"
            " VALUES (?,?,?,?,?,?)",
            ("v_old", "OldVault", str(root), str(root).lower(), "2026-01-01T00:00:00+00:00", None),
        )

    index = Index(data_dir / "index", FakeEmbedder())
    lib = Library(data_dir, index)
    vaults = lib.vaults()
    assert len(vaults) == 1
    assert vaults[0].id == "v_old" and vaults[0].description == ""

    updated = lib.update_vault("v_old", description="Migrated vault")
    assert updated.description == "Migrated vault"

    # Re-opening is idempotent
    assert Library(data_dir, index).vaults()[0].description == "Migrated vault"


# --- sync ----------------------------------------------------------------------


def test_first_sync_adds_loadable_notes_only(env):
    lib, index, tmp = env
    root = make_vault(
        tmp / "V",
        {
            "a.md": "# A\ntomatoes",
            "sub/b.md": "basil",
            "image.png": "not text",
            "notes.txt": "plain text note",
        },
    )
    v = lib.add_vault(root)
    r = lib.sync(v.id)
    assert sorted(r.added) == ["a.md", "notes.txt", "sub/b.md"]
    assert r.updated == [] and r.removed == [] and r.errors == []
    assert set(index.note_hashes(v.id)) == {"a.md", "notes.txt", "sub/b.md"}
    info = lib.vaults()[0]
    assert info.note_count == 3 and info.last_sync is not None


def test_skip_rules(env):
    lib, index, tmp = env
    root = make_vault(
        tmp / "V",
        {
            "keep.md": "x",
            ".trash/old.md": "x",
            ".hidden/h.md": "x",
            "Templates/daily.md": "x",
            "Inner/.obsidian/app.json": "{}",
            "Inner/inner-note.md": "x",
        },
        templates="Templates",
    )
    v = lib.add_vault(root)
    r = lib.sync(v.id)
    assert r.added == ["keep.md"]
    assert set(index.note_hashes(v.id)) == {"keep.md"}


def test_nested_vault_can_be_registered_separately(env):
    lib, index, tmp = env
    outer = make_vault(tmp / "Outer", {"o.md": "x"})
    inner = make_vault(outer / "Inner", {"i.md": "x"})
    vo, vi = lib.add_vault(outer), lib.add_vault(inner)
    lib.sync(vo.id), lib.sync(vi.id)
    assert set(index.note_hashes(vo.id)) == {"o.md"}
    assert set(index.note_hashes(vi.id)) == {"i.md"}


def test_resync_detects_unchanged_changed_renamed_deleted(env):
    lib, index, tmp = env
    root = make_vault(
        tmp / "V", {"keep.md": "same", "edit.md": "v1", "old.md": "x", "gone.md": "y"}
    )
    v = lib.add_vault(root)
    lib.sync(v.id)
    (root / "edit.md").write_text("v2", encoding="utf-8")
    (root / "old.md").rename(root / "new.md")
    (root / "gone.md").unlink()
    r = lib.sync(v.id)
    assert r.added == ["new.md"]
    assert r.updated == ["edit.md"]
    assert sorted(r.removed) == ["gone.md", "old.md"]
    assert r.unchanged == 1
    assert set(index.note_hashes(v.id)) == {"keep.md", "edit.md", "new.md"}


def test_unchanged_sync_does_no_work(env):
    lib, _, tmp = env
    v = lib.add_vault(make_vault(tmp / "V", {"a.md": "x"}))
    lib.sync(v.id)
    r = lib.sync(v.id)
    assert (r.added, r.updated, r.removed, r.unchanged) == ([], [], [], 1)


def test_bad_file_is_reported_and_others_still_sync(env, monkeypatch):
    lib, index, tmp = env
    root = make_vault(tmp / "V", {"good.md": "x", "bad.md": "y"})
    v = lib.add_vault(root)
    real = Path.read_bytes

    def flaky(self):
        if self.name == "bad.md":
            raise PermissionError("locked")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", flaky)
    r = lib.sync(v.id)
    assert r.added == ["good.md"]
    assert [p for p, _ in r.errors] == ["bad.md"]
    assert "locked" in r.errors[0][1]


def test_model_runtime_down_aborts_sync(tmp_path):
    class Down(FakeEmbedder):
        def embed(self, texts):
            raise LLMUnavailable("Ollama is down")

    lib = Library(tmp_path / "data", Index(tmp_path / "data" / "index", Down()))
    v = lib.add_vault(make_vault(tmp_path / "V", {"a.md": "x"}))
    with pytest.raises(LLMUnavailable):
        lib.sync(v.id)


def test_missing_vault_folder_does_not_wipe_index(env):
    lib, index, tmp = env
    root = make_vault(tmp / "V", {"a.md": "x"})
    v = lib.add_vault(root)
    lib.sync(v.id)
    root.rename(tmp / "Unplugged")
    with pytest.raises(VaultError, match="can't be found"):
        lib.sync(v.id)
    assert set(index.note_hashes(v.id)) == {"a.md"}


def test_sync_unknown_vault(env):
    with pytest.raises(VaultNotFound):
        env[0].sync("nope")


def test_sync_all(env):
    lib, _, tmp = env
    a = lib.add_vault(make_vault(tmp / "A", {"a.md": "x"}))
    b = lib.add_vault(make_vault(tmp / "B", {"b.md": "x"}))
    reports = lib.sync_all()
    assert {r.vault_id: r.added for r in reports} == {a.id: ["a.md"], b.id: ["b.md"]}


def test_sync_refuses_a_stale_index_even_when_nothing_changed(tmp_path):
    from localrag.index import Index, IndexNeedsRebuild
    from localrag.llm.fake import FakeEmbedder

    data = tmp_path / "data"
    root = tmp_path / "V"
    (root / ".obsidian").mkdir(parents=True)
    (root / "A.md").write_text("# A\nsome text about apples", encoding="utf-8")
    lib = Library(data, Index(data / "index", FakeEmbedder(name="old")))
    vid = lib.add_vault(root).id
    lib.sync(vid)

    lib2 = Library(data, Index(data / "index", FakeEmbedder(name="new")))
    with pytest.raises(IndexNeedsRebuild):
        lib2.sync(vid)


@pytest.mark.parametrize(
    "folder",
    [
        "Templates\\",
        "/Templates/",
        pytest.param(
            "templates",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="case-insensitive on Windows"),
        ),
    ],
)
def test_templates_folder_matching_is_forgiving(tmp_path, folder):
    from localrag.index import Index
    from localrag.llm.fake import FakeEmbedder

    root = tmp_path / "V"
    (root / ".obsidian").mkdir(parents=True)
    (root / ".obsidian" / "templates.json").write_text(json.dumps({"folder": folder}))
    (root / "Templates").mkdir()
    (root / "Templates" / "Daily.md").write_text("# Daily\ntemplate body text", encoding="utf-8")
    (root / "Real.md").write_text("# Real\nan actual note with text", encoding="utf-8")
    lib = Library(tmp_path / "d", Index(tmp_path / "d" / "index", FakeEmbedder()))
    assert lib.sync(lib.add_vault(root).id).added == ["Real.md"]


def test_vault_ids_and_note_count(tmp_path):
    from localrag.index import Index
    from localrag.llm.fake import FakeEmbedder

    root = tmp_path / "V"
    (root / ".obsidian").mkdir(parents=True)
    (root / "A.md").write_text("# A\nsome text about apples", encoding="utf-8")
    lib = Library(tmp_path / "d", Index(tmp_path / "d" / "index", FakeEmbedder()))
    vid = lib.add_vault(root).id
    lib.sync(vid)
    assert lib.vault_ids() == {vid}
    assert lib.vaults()[0].note_count == 1


def test_sync_progress_tracks_notes_and_clears_after_success(tmp_path):
    seen: list[dict[str, int] | None] = []
    lib_ref: list[Library] = []
    vid_ref: list[str] = []

    class SpyEmbedder(FakeEmbedder):
        def embed(self, texts):
            seen.append(lib_ref[0].progress(vid_ref[0]))
            return super().embed(texts)

    lib = Library(tmp_path / "data", Index(tmp_path / "data" / "index", SpyEmbedder()))
    lib_ref.append(lib)
    root = make_vault(tmp_path / "V", {"a.md": "one", "b.md": "two", "c.md": "three"})
    v = lib.add_vault(root)
    vid_ref.append(v.id)

    assert lib.progress(v.id) is None
    assert lib.progress("unknown") is None

    lib.sync(v.id)
    assert seen == [
        {"done": 0, "total": 3},
        {"done": 1, "total": 3},
        {"done": 2, "total": 3},
    ]
    assert lib.progress(v.id) is None


def test_sync_progress_clears_on_llm_error_abort(tmp_path):
    calls = 0
    seen: list[dict[str, int] | None] = []
    lib_ref: list[Library] = []
    vid_ref: list[str] = []

    class FlakyEmbedder(FakeEmbedder):
        def embed(self, texts):
            nonlocal calls
            calls += 1
            seen.append(lib_ref[0].progress(vid_ref[0]))
            if calls == 1:
                raise LLMUnavailable("Ollama is down")
            if calls == 3:
                raise LLMUnavailable("Ollama stopped")
            return super().embed(texts)

    lib = Library(tmp_path / "data", Index(tmp_path / "data" / "index", FlakyEmbedder()))
    lib_ref.append(lib)
    v = lib.add_vault(make_vault(tmp_path / "V", {"a.md": "one", "b.md": "two"}))
    vid_ref.append(v.id)

    # First sync fails immediately on note 1 (raises LLMUnavailable)
    with pytest.raises(LLMUnavailable):
        lib.sync(v.id)
    assert seen == [{"done": 0, "total": 2}]
    assert lib.progress(v.id) is None

    # Second sync indexes note 1, then aborts on note 2
    seen.clear()
    report = lib.sync(v.id)
    assert report.added == ["a.md"] and len(report.errors) == 1
    assert seen == [{"done": 0, "total": 2}, {"done": 1, "total": 2}]
    assert lib.progress(v.id) is None


def test_sync_indexes_md_pdf_txt_and_reports_scanned_pdf_once(env):
    from test_loaders import make_pdf

    lib, index, tmp = env
    root = make_vault(
        tmp / "V",
        {
            "note.md": "# Note\nmarkdown tomatoes",
            "plain.txt": "plain text basil",
            ".trash/ignored.pdf": "ignored",
            "Templates/template.txt": "ignored",
        },
        templates="Templates",
    )
    (root / "paper.pdf").write_bytes(make_pdf(["pdf oregano"], title="Herb Paper"))
    (root / "UPPER.PDF").write_bytes(make_pdf(["upper case rosemary"]))
    (root / "scanned.pdf").write_bytes(make_pdf([""]))

    v = lib.add_vault(root)
    r1 = lib.sync(v.id)
    assert sorted(r1.added) == ["UPPER.PDF", "note.md", "paper.pdf", "plain.txt", "scanned.pdf"]
    assert [p for p, _ in r1.errors] == ["scanned.pdf"]
    assert "no text layer" in r1.errors[0][1]
    assert set(index.note_hashes(v.id)) == {
        "UPPER.PDF",
        "note.md",
        "paper.pdf",
        "plain.txt",
        "scanned.pdf",
    }

    # Second sync skips everything quietly, including the scanned PDF
    r2 = lib.sync(v.id)
    assert r2.added == [] and r2.updated == [] and r2.removed == []
    assert r2.unchanged == 5
    assert r2.errors == []


def test_sync_stores_note_date_and_preserves_date_on_mtime_touch(env):
    lib, index, tmp = env
    root = make_vault(
        tmp / "V",
        {
            "Work/Front.md": "---\ndate: 2026-04-10\ntags: [work]\n---\n# Front\nTomatoes front.",
            "Journal/2026-05-02 Daily.md": "# Daily\nTomatoes daily.",
            "Plain.md": "# Plain\nTomatoes plain.",
        },
    )
    old_ts = datetime(2025, 11, 20, 10, 0).timestamp()
    os.utime(root / "Plain.md", (old_ts, old_ts))

    v = lib.add_vault(root)
    lib.sync(v.id)

    assert [
        h.path
        for h in index.search(
            "tomatoes", {v.id}, filters=Filters.build(date_from="2026-04-10", date_to="2026-04-10")
        )
    ] == ["Work/Front.md"]
    assert [
        h.path
        for h in index.search(
            "tomatoes", {v.id}, filters=Filters.build(date_from="2026-05-02", date_to="2026-05-02")
        )
    ] == ["Journal/2026-05-02 Daily.md"]
    assert [
        h.path
        for h in index.search(
            "tomatoes", {v.id}, filters=Filters.build(date_from="2025-11-20", date_to="2025-11-20")
        )
    ] == ["Plain.md"]

    # Touch mtime without changing content: sync skips it and stored date stays 2025-11-20
    new_ts = datetime(2026, 8, 1, 12, 0).timestamp()
    os.utime(root / "Plain.md", (new_ts, new_ts))
    r2 = lib.sync(v.id)
    assert r2.unchanged == 3 and r2.updated == []
    assert [
        h.path
        for h in index.search(
            "tomatoes", {v.id}, filters=Filters.build(date_from="2025-11-20", date_to="2025-11-20")
        )
    ] == ["Plain.md"]


def test_old_schema_sync_backfills_metadata_without_re_embedding(tmp_path):
    class CountingEmbedder(FakeEmbedder):
        def __init__(self):
            super().__init__()
            self.calls: list[list[str]] = []

        def embed(self, texts):
            batch = list(texts)
            self.calls.append(batch)
            return super().embed(batch)

    data = tmp_path / "data"
    idx_dir = data / "index"
    root = make_vault(
        tmp_path / "V",
        {
            "Work/A.md": "---\ntags: [project/ai]\ndate: 2026-06-01\n---\n# A\nTomatoes grow well.",
            "Home/B.md": "---\ntags: [garden]\n---\n# B\nBasil likes warm soil.",
        },
    )

    # First sync populates library.db and embed_cache.db
    initial_idx = Index(idx_dir, FakeEmbedder())
    lib = Library(data, initial_idx)
    v = lib.add_vault(root)
    lib.sync(v.id)

    # Replace LanceDB tables with OLD schema (no tags/folders/date columns)
    db = lancedb.connect(str(idx_dir))
    old_notes = [
        {k: r[k] for k in ("vault_id", "path", "content_hash", "title")}
        for r in db.open_table("notes").to_arrow().to_pylist()
    ]
    old_chunks = [
        {
            k: r[k]
            for k in ("vault_id", "path", "title", "heading_path", "text", "ordinal", "vector")
        }
        for r in db.open_table("chunks").to_arrow().to_pylist()
    ]
    dim = len(old_chunks[0]["vector"])
    db.drop_table("notes")
    db.drop_table("chunks")
    db.create_table(
        "notes",
        data=old_notes,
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
        data=old_chunks,
        schema=pa.schema(
            [
                ("vault_id", pa.string()),
                ("path", pa.string()),
                ("title", pa.string()),
                ("heading_path", pa.list_(pa.string())),
                ("text", pa.string()),
                ("ordinal", pa.int32()),
                ("vector", pa.list_(pa.float32(), dim)),
            ]
        ),
    )

    # Reopen Index + Library with a CountingEmbedder
    embedder = CountingEmbedder()
    idx = Index(idx_dir, embedder)
    lib2 = Library(data, idx)

    # Unfiltered search works straight away
    assert idx.search("tomatoes", {v.id})[0].path == "Work/A.md"

    # Filtered search raises FiltersNotReady before embedding
    embedder.calls.clear()
    with pytest.raises(FiltersNotReady):
        idx.search("tomatoes", {v.id}, filters=Filters.build(tags=["project"]))
    assert embedder.calls == []

    # Sync backfills metadata WITHOUT new embedder calls (vectors come from cache)
    r1 = lib2.sync(v.id)
    assert sorted(r1.updated) == ["Home/B.md", "Work/A.md"]
    assert r1.added == [] and r1.removed == []
    assert embedder.calls == []

    # Filters now work
    hits = idx.search(
        "tomatoes",
        {v.id},
        filters=Filters.build(tags=["project"], folders=["Work"], date_from="2026-06-01"),
    )
    assert [h.path for h in hits] == ["Work/A.md"]
    assert idx.filter_options({v.id})["ready"] is True

    # Second sync reports everything unchanged
    r2 = lib2.sync(v.id)
    assert (r2.added, r2.updated, r2.removed, r2.unchanged) == ([], [], [], 2)


def _downgrade_index_to_old_schema(idx_dir: Path) -> None:
    db = lancedb.connect(str(idx_dir))
    old_notes = [
        {k: r[k] for k in ("vault_id", "path", "content_hash", "title")}
        for r in db.open_table("notes").to_arrow().to_pylist()
    ]
    old_chunks = [
        {
            k: r[k]
            for k in ("vault_id", "path", "title", "heading_path", "text", "ordinal", "vector")
        }
        for r in db.open_table("chunks").to_arrow().to_pylist()
    ]
    dim = len(old_chunks[0]["vector"])
    db.drop_table("notes")
    db.drop_table("chunks")
    db.create_table(
        "notes",
        data=old_notes,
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
        data=old_chunks,
        schema=pa.schema(
            [
                ("vault_id", pa.string()),
                ("path", pa.string()),
                ("title", pa.string()),
                ("heading_path", pa.list_(pa.string())),
                ("text", pa.string()),
                ("ordinal", pa.int32()),
                ("vector", pa.list_(pa.float32(), dim)),
            ]
        ),
    )


def test_old_schema_sync_unreadable_note_unblocks_filters_and_recovers(tmp_path, monkeypatch):
    data = tmp_path / "data"
    idx_dir = data / "index"
    root = make_vault(
        tmp_path / "V",
        {
            "Work/2026-04-05 Good.md": "---\ntags: [alpha]\n---\n# Good\nBasil likes warm soil.",
            "Work/2026-04-10 Flaky.md": "---\ntags: [beta]\n---\n# Flaky\nTomatoes need full sun.",
        },
    )

    lib = Library(data, Index(idx_dir, FakeEmbedder()))
    v = lib.add_vault(root)
    lib.sync(v.id)
    _downgrade_index_to_old_schema(idx_dir)

    idx = Index(idx_dir, FakeEmbedder())
    lib2 = Library(data, idx)

    real_read_bytes = Path.read_bytes

    def fail_flaky(self):
        if self.name == "2026-04-10 Flaky.md":
            raise PermissionError("locked")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", fail_flaky)
    r1 = lib2.sync(v.id)
    assert r1.updated == ["Work/2026-04-05 Good.md"]
    assert [p for p, _ in r1.errors] == ["Work/2026-04-10 Flaky.md"]

    # Filters are ready even though Flaky.md couldn't be read; folder/date filters find old Chunks
    assert idx.filter_options({v.id})["ready"] is True
    assert idx.note_hashes(v.id)["Work/2026-04-10 Flaky.md"] == ""
    assert [
        h.path
        for h in idx.search("tomatoes", {v.id}, filters=Filters.build(folders=["Work"]))
        if h.path == "Work/2026-04-10 Flaky.md"
    ] == ["Work/2026-04-10 Flaky.md"]
    assert [
        h.path
        for h in idx.search(
            "tomatoes",
            {v.id},
            filters=Filters.build(date_from="2026-04-10", date_to="2026-04-10"),
        )
    ] == ["Work/2026-04-10 Flaky.md"]
    assert idx.search("tomatoes", {v.id}, filters=Filters.build(tags=["beta"])) == []

    # Once readable again, the next sync stores its real tags
    monkeypatch.setattr(Path, "read_bytes", real_read_bytes)
    r2 = lib2.sync(v.id)
    assert r2.updated == ["Work/2026-04-10 Flaky.md"]
    assert r2.unchanged == 1
    assert r2.errors == []
    assert [
        h.path for h in idx.search("tomatoes", {v.id}, filters=Filters.build(tags=["beta"]))
    ] == ["Work/2026-04-10 Flaky.md"]


def test_old_schema_sync_llm_error_does_not_fill_path_metadata(tmp_path):
    data = tmp_path / "data"
    idx_dir = data / "index"
    root = make_vault(
        tmp_path / "V",
        {
            "Work/A.md": "---\ntags: [alpha]\n---\n# A\nFirst note body.",
            "Work/B.md": "---\ntags: [beta]\n---\n# B\nSecond note body.",
        },
    )

    lib = Library(data, Index(idx_dir, FakeEmbedder()))
    v = lib.add_vault(root)
    lib.sync(v.id)
    _downgrade_index_to_old_schema(idx_dir)
    # Edit B.md so it misses the embed cache and hits the embedder
    (root / "Work/B.md").write_text("---\ntags: [beta]\n---\n# B\nChanged body.", encoding="utf-8")

    class FailOnEmbed(FakeEmbedder):
        def embed(self, texts):
            raise LLMUnavailable("Ollama stopped")

    idx = Index(idx_dir, FailOnEmbed())
    lib2 = Library(data, idx)
    r = lib2.sync(v.id)
    assert r.updated == ["Work/A.md"]
    assert [p for p, _ in r.errors] == ["Work/B.md"]
    # Systemic LLM error must leave B.md unready rather than filling empty tags
    assert idx.filter_options({v.id})["ready"] is False
