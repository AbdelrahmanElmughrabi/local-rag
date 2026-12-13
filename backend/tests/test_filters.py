import pytest

from localrag.filters import Filters, InvalidFilters, with_parents


def test_build_cleans_tags_folders_and_dates():
    f = Filters.build(
        ["#Project/AI", " project ", "", "#"], ["Projects\\AI/", "/"], " ", "2026-12-01"
    )
    assert f == Filters(("project", "project/ai"), ("Projects/AI",), None, "2026-12-01")
    assert f.active


def test_empty_filters_are_inactive():
    assert not Filters.build().active
    assert not Filters.build([""], ["/"], "", None).active


@pytest.mark.parametrize("args", [("yesterday", None), (None, "2026-13-01")])
def test_bad_date_is_rejected(args):
    with pytest.raises(InvalidFilters, match="not a date"):
        Filters.build(date_from=args[0], date_to=args[1])


def test_reversed_range_is_rejected():
    with pytest.raises(InvalidFilters, match="after the end date"):
        Filters.build(date_from="2026-12-02", date_to="2026-12-01")


def test_with_parents():
    assert with_parents("a/b/c") == ["a", "a/b", "a/b/c"]
    assert with_parents("") == []
