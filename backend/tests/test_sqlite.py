from concurrent.futures import ThreadPoolExecutor

import pytest

from localrag.sqlite import connect


def test_commits_and_rolls_back(tmp_path):
    db_path = tmp_path / "t.db"
    with connect(db_path) as db:
        db.execute("CREATE TABLE t (n INTEGER)")
        db.execute("INSERT INTO t VALUES (1)")
    with pytest.raises(RuntimeError), connect(db_path) as db:
        db.execute("INSERT INTO t VALUES (2)")
        raise RuntimeError("boom")
    with connect(db_path) as db:
        assert [r[0] for r in db.execute("SELECT n FROM t")] == [1]


def test_concurrent_read_then_write_transactions_queue_up(tmp_path):
    db_path = tmp_path / "t.db"
    with connect(db_path) as db:
        db.execute("CREATE TABLE t (n INTEGER)")

    def work(i):  # read then write in one transaction: the pattern that used to deadlock
        with connect(db_path) as db:
            db.execute("SELECT COUNT(*) FROM t").fetchone()
            db.execute("INSERT INTO t VALUES (?)", (i,))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(work, range(40)))
    with connect(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 40
