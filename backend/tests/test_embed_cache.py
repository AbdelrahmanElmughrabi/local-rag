from concurrent.futures import ThreadPoolExecutor

import pytest

from localrag.embed_cache import EmbedCache, text_hash


def test_put_get_round_trip_and_missing(tmp_path):
    cache = EmbedCache(tmp_path / "embed_cache.db")
    h1, h2 = text_hash("hello"), text_hash("world")
    v1, v2 = [0.1, -0.25, 3.5], [1.0, 2.0, 3.0]
    cache.put_many("model-a", {h1: v1, h2: v2})

    got = cache.get_many("model-a", [h1, text_hash("unknown"), h2])
    assert set(got) == {h1, h2}
    assert got[h1] == pytest.approx(v1, rel=1e-6)
    assert got[h2] == pytest.approx(v2, rel=1e-6)


def test_other_model_rows_not_returned_and_keep_only_prunes(tmp_path):
    cache = EmbedCache(tmp_path / "embed_cache.db")
    h = text_hash("shared text")
    cache.put_many("model-a", {h: [1.0, 0.0]})
    cache.put_many("model-b", {h: [0.0, 1.0]})

    assert cache.get_many("model-a", [h])[h] == pytest.approx([1.0, 0.0], rel=1e-6)
    assert cache.get_many("model-b", [h])[h] == pytest.approx([0.0, 1.0], rel=1e-6)
    assert cache.get_many("model-c", [h]) == {}

    cache.keep_only("model-b")
    assert cache.get_many("model-a", [h]) == {}
    assert cache.get_many("model-b", [h])[h] == pytest.approx([0.0, 1.0], rel=1e-6)


def test_put_many_replaces_existing_and_handles_empty(tmp_path):
    cache = EmbedCache(tmp_path / "embed_cache.db")
    h = text_hash("item")
    cache.put_many("model-a", {})
    assert cache.get_many("model-a", []) == {}

    cache.put_many("model-a", {h: [1.0, 2.0]})
    cache.put_many("model-a", {h: [3.0, 4.0]})
    assert cache.get_many("model-a", [h])[h] == pytest.approx([3.0, 4.0], rel=1e-6)


def test_get_many_batches_over_500_hashes(tmp_path):
    cache = EmbedCache(tmp_path / "embed_cache.db")
    items = {text_hash(f"chunk-{i}"): [float(i), -float(i)] for i in range(1100)}
    cache.put_many("model-a", items)

    got = cache.get_many("model-a", list(items.keys()))
    assert len(got) == 1100
    sample = text_hash("chunk-999")
    assert got[sample] == pytest.approx([999.0, -999.0], rel=1e-6)


def test_concurrent_access(tmp_path):
    cache = EmbedCache(tmp_path / "embed_cache.db")

    def work(i: int) -> list[float]:
        h = text_hash(f"thread-{i}")
        cache.put_many("model-a", {h: [float(i), 1.0]})
        return cache.get_many("model-a", [h])[h]

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(work, range(24)))
    assert len(results) == 24
    assert results[7] == pytest.approx([7.0, 1.0], rel=1e-6)
