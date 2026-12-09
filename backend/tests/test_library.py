import json
from pathlib import Path

import pytest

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
    assert v.name == "My Vault" and Path(v.path) == root.resolve()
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


# --- sync ----------------------------------------------------------------------


def test_first_sync_adds_markdown_notes_only(env):
    lib, index, tmp = env
    root = make_vault(
        tmp / "V",
        {
            "a.md": "# A\ntomatoes",
            "sub/b.md": "basil",
            "image.png": "not text",
            "notes.txt": "not markdown",
        },
    )
    v = lib.add_vault(root)
    r = lib.sync(v.id)
    assert sorted(r.added) == ["a.md", "sub/b.md"]
    assert r.updated == [] and r.removed == [] and r.errors == []
    assert set(index.note_hashes(v.id)) == {"a.md", "sub/b.md"}
    info = lib.vaults()[0]
    assert info.note_count == 2 and info.last_sync is not None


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
