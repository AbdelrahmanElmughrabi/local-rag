from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from localrag.app import create_app
from localrag.autosync import AutoSync
from localrag.config import Config
from localrag.index import Index
from localrag.library import Library
from localrag.llm import LLMUnavailable
from localrag.llm.fake import FakeChat, FakeEmbedder

HOST = "http://127.0.0.1:8765"


def make_vault(root: Path, notes: dict[str, str]) -> Path:
    (root / ".obsidian").mkdir(parents=True)
    for name, text in notes.items():
        (root / name).write_text(text, encoding="utf-8")
    return root


def test_zero_disables_scheduler():
    calls = 0

    def sync_fn():
        nonlocal calls
        calls += 1

    sched = AutoSync(sync_fn, 0, initial_delay_seconds=0)
    assert sched.enabled is False
    assert sched.status() == {
        "enabled": False,
        "interval_minutes": 0,
        "last_run": None,
        "last_error": None,
    }
    sched.start()
    assert sched.running is False
    sched.stop()
    assert calls == 0


def test_run_once_syncs_all_vaults(tmp_path: Path):
    index = Index(tmp_path / "data" / "index", FakeEmbedder())
    library = Library(tmp_path / "data", index)
    v1 = library.add_vault(make_vault(tmp_path / "V1", {"One.md": "# One\nFirst note.\n"}))
    v2 = library.add_vault(make_vault(tmp_path / "V2", {"Two.md": "# Two\nSecond note.\n"}))

    fixed_now = datetime(2026, 1, 2, 14, 30, 0, tzinfo=UTC)
    sched = AutoSync(library.sync_all, 10, now=lambda: fixed_now)

    assert sched.run_once() is True
    vaults = {v.id: v for v in library.vaults()}
    assert vaults[v1.id].note_count == 1
    assert vaults[v2.id].note_count == 1
    assert vaults[v1.id].last_sync is not None
    assert vaults[v2.id].last_sync is not None
    assert sched.status() == {
        "enabled": True,
        "interval_minutes": 10,
        "last_run": "2026-01-02T14:30:00+00:00",
        "last_error": None,
    }


def test_error_recorded_logged_once_per_streak_and_next_run_continues(tmp_path: Path, caplog):
    class FlakyEmbedder(FakeEmbedder):
        def __init__(self):
            super().__init__()
            self.down = False

        def embed(self, texts):
            if self.down:
                raise LLMUnavailable("Can't reach Ollama")
            return super().embed(texts)

    embedder = FlakyEmbedder()
    index = Index(tmp_path / "data" / "index", embedder)
    library = Library(tmp_path / "data", index)
    vault_dir = make_vault(tmp_path / "V", {"A.md": "# A\nOriginal note.\n"})
    v = library.add_vault(vault_dir)

    clock = [datetime(2026, 1, 2, 10, 0, 0, tzinfo=UTC)]

    def tick() -> datetime:
        t = clock[0]
        clock[0] = t + timedelta(minutes=10)
        return t

    sched = AutoSync(library.sync_all, 10, now=tick)

    # First run succeeds and indexes A.md
    assert sched.run_once() is True
    assert index.note_count(v.id) == 1

    # Add a new note while embedder is down
    (vault_dir / "B.md").write_text("# B\nNew note.\n", encoding="utf-8")
    embedder.down = True

    with caplog.at_level(logging.WARNING, logger="localrag.autosync"):
        assert sched.run_once() is False
        assert sched.run_once() is False

    # Logged only once for the failure streak, error recorded, index NOT wiped
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "Can't reach Ollama" in (sched.status()["last_error"] or "")
    assert index.note_count(v.id) == 1

    # Embedder recovers: next run succeeds and clears last_error
    embedder.down = False
    assert sched.run_once() is True
    assert sched.status()["last_error"] is None
    assert index.note_count(v.id) == 2

    # A later failure starts a new streak and logs again
    (vault_dir / "C.md").write_text("# C\nAnother note.\n", encoding="utf-8")
    embedder.down = True
    with caplog.at_level(logging.WARNING, logger="localrag.autosync"):
        assert sched.run_once() is False
    warnings_after = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings_after) == 2


def test_report_errors_record_last_error_and_streak_then_clear(tmp_path: Path, caplog):
    index = Index(tmp_path / "data" / "index", FakeEmbedder())
    library = Library(tmp_path / "data", index)
    vault_dir = make_vault(tmp_path / "V", {"A.md": "# A\nHello.\n"})
    library.add_vault(vault_dir)
    sched = AutoSync(library.sync_all, 10)

    moved = tmp_path / "V_moved"
    vault_dir.rename(moved)

    with caplog.at_level(logging.WARNING, logger="localrag.autosync"):
        assert sched.run_once() is False
        assert sched.run_once() is False

    err = sched.status()["last_error"] or ""
    assert err.startswith("1 Vault had sync errors:")
    assert "can't be found" in err
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1

    moved.rename(vault_dir)
    assert sched.run_once() is True
    assert sched.status()["last_error"] is None


def test_no_parallel_run_with_manual_sync(tmp_path: Path):
    entered = threading.Event()
    release = threading.Event()
    guard = threading.Lock()
    active = 0
    max_active = 0

    class BlockingEmbedder(FakeEmbedder):
        def embed(self, texts):
            nonlocal active, max_active
            with guard:
                active += 1
                max_active = max(max_active, active)
            entered.set()
            release.wait(timeout=5.0)
            try:
                return super().embed(texts)
            finally:
                with guard:
                    active -= 1

    index = Index(tmp_path / "data" / "index", BlockingEmbedder())
    library = Library(tmp_path / "data", index)
    v = library.add_vault(make_vault(tmp_path / "V", {"A.md": "# A\nHello.\n"}))
    sched = AutoSync(library.sync_all, 10)

    manual_done = threading.Event()
    auto_done = threading.Event()

    def run_manual():
        library.sync(v.id)
        manual_done.set()

    def run_auto():
        sched.run_once()
        auto_done.set()

    t_manual = threading.Thread(target=run_manual)
    t_manual.start()
    assert entered.wait(timeout=5.0)

    t_auto = threading.Thread(target=run_auto)
    t_auto.start()
    # Auto-sync must not finish while manual sync holds the vault lock
    assert not auto_done.wait(timeout=0.05)

    release.set()
    t_manual.join(timeout=5.0)
    t_auto.join(timeout=5.0)

    assert manual_done.is_set()
    assert auto_done.is_set()
    assert max_active == 1


def test_status_endpoint_shape_and_updates(tmp_path: Path):
    app = create_app(
        Config(data_dir=tmp_path / "data", auto_sync_minutes=15),
        chat=FakeChat(["ok"]),
        embedder=FakeEmbedder(),
    )
    client = TestClient(app, base_url=HOST)
    s = client.get("/api/status").json()
    assert s["auto_sync"] == {
        "enabled": True,
        "interval_minutes": 15,
        "last_run": None,
        "last_error": None,
    }

    assert app.state.auto_sync.run_once() is True
    s2 = client.get("/api/status").json()
    assert s2["auto_sync"]["enabled"] is True
    assert s2["auto_sync"]["interval_minutes"] == 15
    assert isinstance(s2["auto_sync"]["last_run"], str)
    assert s2["auto_sync"]["last_error"] is None

    app_off = create_app(
        Config(data_dir=tmp_path / "data_off", auto_sync_minutes=0),
        chat=FakeChat(["ok"]),
        embedder=FakeEmbedder(),
    )
    s_off = TestClient(app_off, base_url=HOST).get("/api/status").json()
    assert s_off["auto_sync"] == {
        "enabled": False,
        "interval_minutes": 0,
        "last_run": None,
        "last_error": None,
    }


def test_thread_stops_cleanly_on_shutdown(tmp_path: Path):
    ran = threading.Event()
    sched = AutoSync(ran.set, 10, initial_delay_seconds=0)
    sched.start()
    assert ran.wait(timeout=5.0)
    assert sched.running is True
    sched.stop(timeout=2.0)
    assert sched.running is False

    app = create_app(
        Config(data_dir=tmp_path / "data", auto_sync_minutes=10),
        chat=FakeChat(["ok"]),
        embedder=FakeEmbedder(),
    )
    with TestClient(app, base_url=HOST) as client:
        assert app.state.auto_sync.running is True
        assert client.get("/health").status_code == 200
    assert app.state.auto_sync.running is False
