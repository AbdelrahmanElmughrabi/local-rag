import sqlite3

import pytest

from localrag.conversations import ConversationNotFound, Conversations
from localrag.filters import Filters


@pytest.fixture
def convs(tmp_path):
    return Conversations(tmp_path / "data")


def test_create_defaults(convs):
    c = convs.create()
    assert c.title == "New conversation"
    assert c.scope is None  # None = all registered Vaults, including ones added later
    assert c.filters is None
    assert convs.get(c.id) == c


def test_create_with_scope_and_title(convs):
    c = convs.create(scope={"v2", "v1"}, title="Garden")
    assert c.scope == frozenset({"v1", "v2"}) and c.title == "Garden"


def test_list_newest_activity_first(convs):
    a = convs.create(title="a")
    b = convs.create(title="b")
    assert [c.id for c in convs.list()] == [b.id, a.id]
    convs.add_message(a.id, "user", "hello")
    assert [c.id for c in convs.list()] == [a.id, b.id]


def test_rename_and_set_scope(convs):
    c = convs.create()
    convs.rename(c.id, "  Taxes 2026  ")
    convs.set_scope(c.id, {"v1"})
    got = convs.get(c.id)
    assert got.title == "Taxes 2026" and got.scope == frozenset({"v1"})
    convs.set_scope(c.id, None)
    assert convs.get(c.id).scope is None


def test_rename_rejects_empty_title(convs):
    c = convs.create()
    with pytest.raises(ValueError):
        convs.rename(c.id, "   ")


def test_messages_round_trip_in_order(convs):
    c = convs.create()
    convs.add_message(c.id, "user", "What sensor?")
    cites = [{"vault_id": "v1", "path": "W.md", "heading_path": ["Weather", "Hardware"]}]
    m = convs.add_message(c.id, "assistant", "A BME280.", mode="grounded", citations=cites)
    convs.add_message(c.id, "user", "Anything else?")
    convs.add_message(c.id, "assistant", "", mode="grounded", not_found=True)
    msgs = convs.messages(c.id)
    assert [x.role for x in msgs] == ["user", "assistant", "user", "assistant"]
    assert msgs[1] == m and m.citations == cites and m.mode == "grounded"
    assert msgs[3].not_found and msgs[0].mode is None
    assert [x.content for x in convs.messages(c.id, last=2)] == ["Anything else?", ""]


def test_bad_role_rejected(convs):
    c = convs.create()
    with pytest.raises(ValueError):
        convs.add_message(c.id, "system", "x")


def test_delete_removes_conversation_and_messages(convs, tmp_path):
    c = convs.create()
    convs.add_message(c.id, "user", "hi")
    convs.delete(c.id)
    assert convs.list() == []
    with pytest.raises(ConversationNotFound):
        convs.messages(c.id)


@pytest.mark.parametrize(
    "op",
    [
        lambda c: c.get("nope"),
        lambda c: c.rename("nope", "x"),
        lambda c: c.delete("nope"),
        lambda c: c.set_scope("nope", None),
        lambda c: c.set_filters("nope", None),
        lambda c: c.add_message("nope", "user", "x"),
        lambda c: c.messages("nope"),
    ],
)
def test_unknown_id(convs, op):
    with pytest.raises(ConversationNotFound):
        op(convs)


def test_persists_across_instances(tmp_path):
    a = Conversations(tmp_path / "data")
    c = a.create(title="kept")
    a.add_message(c.id, "user", "hi")
    b = Conversations(tmp_path / "data")
    assert b.get(c.id).title == "kept"
    assert [m.content for m in b.messages(c.id)] == ["hi"]


def test_blank_title_on_create_falls_back_to_default(convs):
    assert convs.create(title="   ").title == "New conversation"


def test_filters_create_update_clear_and_reopen(tmp_path):
    data_dir = tmp_path / "data"
    convs = Conversations(data_dir)
    f = Filters.build(tags=["garden"], folders=["Plants"], date_from="2026-01-01")
    c = convs.create(title="Filtered", filters=f)
    assert c.filters == f

    # Inactive filters are stored as NULL / None.
    empty = convs.create(filters=Filters())
    assert empty.filters is None

    reopened = Conversations(data_dir)
    assert reopened.get(c.id).filters == f

    reopened.set_filters(c.id, None)
    assert reopened.get(c.id).filters is None
    reopened.set_filters(c.id, f)
    assert reopened.get(c.id).filters == f
    reopened.set_filters(c.id, Filters())
    assert reopened.get(c.id).filters is None


def test_old_database_without_filters_column_migrates_in_place(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    db_path = data_dir / "conversations.db"
    with sqlite3.connect(db_path) as db:
        db.executescript(
            """
            CREATE TABLE conversations (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, scope TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                activity INTEGER NOT NULL);
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL, content TEXT NOT NULL, mode TEXT,
                citations TEXT NOT NULL DEFAULT '[]', not_found INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL);
            INSERT INTO conversations VALUES ('old1', 'Existing', '["v1"]',
                '2026-01-01T00:00:00.000+00:00', '2026-01-01T00:00:00.000+00:00', 1);
            """
        )

    convs = Conversations(data_dir)
    old = convs.get("old1")
    assert old.title == "Existing"
    assert old.scope == frozenset({"v1"})
    assert old.filters is None

    f = Filters.build(tags=["garden"])
    convs.set_filters("old1", f)
    assert convs.get("old1").filters == f
