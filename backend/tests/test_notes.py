from textwrap import dedent

import pytest

from localrag.notes import MAX_CHARS, parse_note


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
