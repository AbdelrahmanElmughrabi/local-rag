from datetime import date, datetime
from textwrap import dedent

import pytest

from localrag.notes import MAX_CHARS, note_date, parse_note


def md(s: str) -> str:
    return dedent(s).lstrip("\n")


def texts(note):
    return [c.text for c in note.chunks]


def paths(note):
    return [c.heading_path for c in note.chunks]


# --- title, frontmatter, tags -------------------------------------------------


def test_title_from_filename_when_no_frontmatter_title():
    assert parse_note("hello", "Projects/My Note.md").title == "My Note"


def test_frontmatter_parsed_and_removed_from_text():
    note = parse_note(
        md("""
        ---
        title: Real Title
        tags: [ai, "#rag"]
        aliases: [x]
        ---
        Body text.
        """),
        "a.md",
    )
    assert note.title == "Real Title"
    assert note.frontmatter["aliases"] == ["x"]
    assert note.tags == {"ai", "rag"}
    assert texts(note) == ["Body text."]


def test_frontmatter_tags_as_string():
    note = parse_note("---\ntags: ai, Research/LLM\n---\nx", "a.md")
    assert note.tags == {"ai", "research/llm"}


def test_broken_frontmatter_does_not_raise():
    note = parse_note("---\ntags: [unclosed\n---\nBody", "a.md")
    assert note.frontmatter == {}
    assert "Body" in texts(note)[0]


def test_inline_tags_found_but_not_in_code_urls_or_headings():
    note = parse_note(
        md("""
        # Heading
        Some #idea and #project/sub-part here. Issue #123 is a number.
        See https://example.com/page#section and `#notatag`.

        ```
        #also-not-a-tag
        ```
        """),
        "a.md",
    )
    assert note.tags == {"idea", "project/sub-part"}


# --- links and embeds --------------------------------------------------------


def test_wikilinks_become_plain_text_and_are_collected():
    note = parse_note(
        "See [[Other Note]], [[Target|the alias]] and [[Deep Note#Some Heading]].", "a.md"
    )
    assert texts(note) == ["See Other Note, the alias and Deep Note > Some Heading."]
    assert note.links == {"Other Note", "Target", "Deep Note"}


def test_embeds():
    note = parse_note("Before ![[diagram.png]] middle ![[Included Note]] after", "a.md")
    assert texts(note) == ["Before middle (embedded: Included Note) after"]
    assert note.links == {"Included Note"}


def test_obsidian_comments_removed():
    note = parse_note("Visible %%hidden note%% text\n%%\nblock\ncomment\n%%\nend", "a.md")
    assert "hidden" not in texts(note)[0] and "block" not in texts(note)[0]
    assert "Visible" in texts(note)[0] and "end" in texts(note)[0]


# --- chunking ----------------------------------------------------------------


def test_chunks_follow_heading_structure():
    note = parse_note(
        md("""
        Intro paragraph that is long enough to stand on its own as a chunk of text here.

        # Alpha
        Alpha body that is long enough to stand on its own as a chunk of text here ok.

        ## Beta
        Beta body that is long enough to stand on its own as a chunk of text here too.

        # Gamma
        Gamma body that is long enough to stand on its own as a chunk of text here also.
        """),
        "a.md",
    )
    assert paths(note) == [[], ["Alpha"], ["Alpha", "Beta"], ["Gamma"]]
    assert [c.ordinal for c in note.chunks] == [0, 1, 2, 3]
    assert texts(note)[2].startswith("Beta body")


def test_heading_inside_code_block_is_not_a_heading():
    note = parse_note(
        md("""
        # Real
        ```python
        # just a comment
        x = 1
        ```
        """),
        "a.md",
    )
    assert paths(note) == [["Real"]]
    assert "# just a comment" in texts(note)[0]


def test_empty_sections_dropped():
    note = parse_note("# A\n\n## B\nBody under B.", "a.md")
    assert paths(note) == [["A", "B"]]


def test_tiny_sibling_sections_are_merged_under_parent():
    note = parse_note(
        md("""
        # Contacts
        ## Email
        a@b.c
        ## Phone
        123
        """),
        "a.md",
    )
    assert paths(note) == [["Contacts"]]
    assert "Email" in texts(note)[0] and "123" in texts(note)[0]


def test_long_section_split_on_paragraphs_within_limit():
    para = "word " * 150  # ~750 chars
    note = parse_note("# Long\n" + "\n\n".join([para.strip()] * 8), "a.md")
    assert len(note.chunks) > 1
    assert all(len(c.text) <= MAX_CHARS for c in note.chunks)
    assert all(c.heading_path == ["Long"] for c in note.chunks)


def test_single_huge_paragraph_still_split():
    note = parse_note("x" * (MAX_CHARS * 3), "a.md")
    assert len(note.chunks) >= 3
    assert all(len(c.text) <= MAX_CHARS for c in note.chunks)


# --- robustness --------------------------------------------------------------


def test_empty_note_has_no_chunks():
    assert parse_note("", "a.md").chunks == []
    assert parse_note("---\ntitle: x\n---\n", "a.md").chunks == []


def test_crlf_and_bom_handled():
    note = parse_note("﻿# Head\r\nBody line\r\n", "a.md")
    assert paths(note) == [["Head"]]
    assert texts(note) == ["Body line"]


@pytest.mark.parametrize(
    "weird",
    ["```\nunclosed fence\n# not heading", "[[", "]]", "![[", "%%", "---", "#", "# ", "\x00\x01"],
)
def test_never_raises(weird):
    parse_note(weird, "weird.md")


def test_deterministic():
    text = "# A\nsome #tag [[Link]]\n## B\nmore"
    assert parse_note(text, "a.md") == parse_note(text, "a.md")


def test_horizontal_rules_dropped():
    note = parse_note("# A\nfirst part of the body text\n\n---\n\n***\nsecond part\n\n___", "a.md")
    assert texts(note) == ["first part of the body text\n\nsecond part"]


def test_percent_signs_inside_code_are_not_comments():
    text = (
        "# Jupyter\nIntro text here for the note.\n"
        "```python\n%%bash\necho hi\n```\n"
        "Middle prose that must survive.\n"
        '```\nprintf("100%%");\n```\n'
        "Visible %%hidden comment%% end.\n"
        "%%\nmulti-line\ncomment\n%%\nAfter."
    )
    body = " ".join(c.text for c in parse_note(text, "J.md").chunks)
    assert "%%bash" in body and "Middle prose that must survive." in body
    assert 'printf("100%%");' in body
    assert "hidden comment" not in body and "multi-line" not in body
    assert "Visible  end." in body or "Visible end." in body
    assert "After." in body


# --- note_date ---------------------------------------------------------------


def test_note_date_precedence():
    ts = datetime(2026, 1, 10, 12, 0).timestamp()
    # frontmatter date wins over created, filename, and modified
    assert (
        note_date({"date": "2026-04-01", "created": "2026-03-01"}, "2026-02-01 Note.md", ts)
        == "2026-04-01"
    )
    # created wins over filename and modified
    assert note_date({"created": "2026-03-01"}, "2026-02-01 Note.md", ts) == "2026-03-01"
    # filename date at start wins over modified
    assert note_date({}, "Journal/2026-02-01 Standup.md", ts) == "2026-02-01"
    assert note_date({}, "2026-02-05.md", ts) == "2026-02-05"
    # date not at start of filename falls through to modified
    assert note_date({}, "Standup 2026-02-01.md", ts) == "2026-01-10"
    # nothing usable and no modified -> None
    assert note_date({}, "Plain.md", None) is None


@pytest.mark.parametrize(
    "value,expected",
    [
        (date(2026, 5, 9), "2026-05-09"),
        (datetime(2026, 5, 9, 14, 30, 0), "2026-05-09"),
        ("2026-12-01", "2026-12-01"),
        ("2026-12-01T10:00", "2026-12-01"),
        ("2026-12-01T10:00:00Z", "2026-12-01"),
        ("[[2026-12-01]]", "2026-12-01"),
        ('"2026-12-01"', "2026-12-01"),
        ("'2026-12-01'", "2026-12-01"),
        ('"[[2026-12-01]]"', "2026-12-01"),
    ],
)
def test_note_date_yaml_and_string_formats(value, expected):
    assert note_date({"date": value}, "Note.md", None) == expected


def test_note_date_case_insensitive_keys():
    assert note_date({"Date": "2026-06-01"}, "Note.md", None) == "2026-06-01"
    assert note_date({"Created": "2026-06-02"}, "Note.md", None) == "2026-06-02"
    assert (
        note_date({"DATE": "2026-06-03", "CREATED": "2026-06-04"}, "Note.md", None) == "2026-06-03"
    )


def test_note_date_falls_through_on_bad_or_impossible_values():
    ts = datetime(2026, 1, 15, 9, 0).timestamp()
    assert note_date({"date": "2026-02-30", "created": "2026-03-10"}, "Note.md", ts) == "2026-03-10"
    assert note_date({"date": "not a date"}, "2026-04-20.md", ts) == "2026-04-20"
    assert note_date({"date": 20260101, "created": ["bad"]}, "2026-02-31.md", ts) == "2026-01-15"
    assert note_date({"date": "2026-12-0199"}, "Note.md", None) is None


@pytest.mark.parametrize(
    "fm,path,modified",
    [
        ({}, "Note.md", float("nan")),
        ({}, "Note.md", float("inf")),
        ({}, "Note.md", 1e20),
        ({123: "2026-01-01"}, "Note.md", None),
        ({"date": None}, "2026-13-45.md", None),
    ],
)
def test_note_date_never_raises(fm, path, modified):
    assert note_date(fm, path, modified) is None
