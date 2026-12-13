import json
from pathlib import Path

import pytest

from localrag.assistant import Assistant
from localrag.conversations import Conversations
from localrag.evaluation import (
    EvalQuestion,
    evaluate,
    evaluate_answers,
    load_questions,
    main,
    summarize,
    summarize_answers,
)
from localrag.index import Index
from localrag.llm import LLMUnavailable
from localrag.llm.fake import FakeChat, FakeEmbedder
from localrag.notes import parse_note

DEMO = Path(__file__).resolve().parents[2] / "eval" / "demo" / "questions.yaml"


def test_load_demo_questions():
    name, vault, questions = load_questions(DEMO)
    assert name == "demo"
    assert vault == DEMO.parent / "vault"
    assert len(questions) == 22
    assert questions[12].mode == "find" and questions[0].mode == "grounded"
    assert questions[5].expected == [["Recipes/Tomato Soup.md"], ["Recipes/Sourdough.md"]]
    assert questions[7].type == "unanswerable" and questions[7].expected == []
    assert questions[10].before == ["Which sensor does the weather station use?"]


def test_any_of_groups_in_yaml(tmp_path):
    f = tmp_path / "q.yaml"
    f.write_text(
        "name: x\nquestions:\n  - {question: q, expected: [[A.md, B.md], C.md]}\n",
        encoding="utf-8",
    )
    assert load_questions(f)[2][0].expected == [["A.md", "B.md"], ["C.md"]]


def test_bad_question_file_is_a_clear_error(tmp_path):
    f = tmp_path / "q.yaml"
    f.write_text("name: x\nquestions:\n  - {id: 1}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="question"):
        load_questions(f)


def test_evaluate_scores_hits_ranks_and_unanswerable(tmp_path):
    index = Index(tmp_path / "idx", FakeEmbedder())
    for path, text in {
        "Soup.md": "# Soup\nroast tomatoes for soup",
        "Bread.md": "# Bread\nsourdough bread baking",
        "Car.md": "# Car\noil change schedule",
    }.items():
        index.put_note("v", path, "h", parse_note(text, path))
    qs = [
        EvalQuestion(1, "roast tomatoes soup", "fact", [["Soup.md"]]),
        EvalQuestion(2, "soup and sourdough bread", "combine", [["Soup.md"], ["Bread.md"]]),
        EvalQuestion(3, "something absent", "fact", [["Missing.md"]]),
        EvalQuestion(4, "license plate", "unanswerable", []),
        EvalQuestion(5, "sourdough bread", "fact", [["Missing.md", "Bread.md"]]),
    ]
    res = evaluate(index, qs, {"v"}, k=2)
    assert res[0].hit and res[0].first_rank == 1
    assert res[1].hit
    assert not res[2].hit and res[2].first_rank is None
    assert res[3].hit is None and 0.0 <= res[3].top_score <= 1.0
    assert res[4].hit and res[4].first_rank == 1  # any-of group: one alternative is enough

    s = summarize(res)
    assert (s["answerable"], s["hits"]) == (4, 3)
    assert s["unanswerable"] == 1
    assert 0.0 < s["mrr"] <= 1.0


def test_cli_runs_demo_end_to_end(tmp_path, capsys):
    out = tmp_path / "results"
    code = main(
        ["--questions", str(DEMO), "--fake", "--data-dir", str(tmp_path / "d"), "--out", str(out)]
    )
    assert code == 0
    files = list(out.glob("demo-*.json"))
    assert len(files) == 1
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert data["summary"]["answerable"] == 20
    assert data["summary"]["hits"] >= 5  # even bag-of-words fake finds most demo answers
    assert "hit@" in capsys.readouterr().out


def test_question_set_name_cannot_escape_the_eval_folder():
    from localrag.evaluation import safe_dir_name

    assert safe_dir_name("../index") == "index"
    assert safe_dir_name("..") == "eval"
    assert safe_dir_name("C:/Users/x") == "C-Users-x"
    assert safe_dir_name("demo") == "demo"


@pytest.fixture
def notes_index(tmp_path):
    index = Index(tmp_path / "idx", FakeEmbedder())
    for path, text in {
        "Soup.md": "# Soup\nroast tomatoes for soup",
        "Bread.md": "# Bread\nsourdough bread baking",
    }.items():
        index.put_note("v", path, "h", parse_note(text, path))
    return index


def answering(notes_index, tmp_path, reply, threshold=0.0):
    convs = Conversations(tmp_path / "c")
    chat = FakeChat(reply)
    return Assistant(notes_index, convs, chat, lambda: {"v"}, threshold=threshold), convs, chat


def cite_note(name):
    """Fake model: cites the source whose title is `name` (by its [n])."""

    def reply(msgs):
        text = msgs[-1].content
        if "standalone question" in msgs[0].content.lower():
            return text.rsplit("Follow-up:", 1)[-1].partition("\n")[0].strip()
        for line in text.splitlines():
            if line.startswith("[") and f"] {name}" in line:
                return f"It says so {line.split(']')[0]}]."
        return "NOT_FOUND"

    return reply


def test_answers_pass_when_expected_note_is_cited(notes_index, tmp_path):
    a, convs, _ = answering(notes_index, tmp_path, cite_note("Soup"))
    qs = [
        EvalQuestion(1, "roast tomatoes", "fact", [["Soup.md"]]),
        EvalQuestion(2, "sourdough bread", "fact", [["Bread.md"]]),  # model cites Soup: fail
        EvalQuestion(3, "soup and bread", "combine", [["Soup.md"], ["Bread.md"]]),  # half: fail
        EvalQuestion(4, "anything", "fact", [["Missing.md", "Soup.md"]]),  # any-of: pass
    ]
    res = evaluate_answers(a, convs, qs)
    assert [r.ok for r in res] == [True, False, False, True]
    assert res[0].cited == ["Soup.md"] and res[0].answer.startswith("It says so")
    assert not res[0].not_found and res[0].seconds >= 0 and res[0].error is None


def test_uncited_answer_does_not_count_as_citing(notes_index, tmp_path):
    a, convs, _ = answering(notes_index, tmp_path, ["Roast them, says the soup note."])
    res = evaluate_answers(a, convs, [EvalQuestion(1, "roast tomatoes", "fact", [["Soup.md"]])])
    assert not res[0].ok and res[0].cited == [] and not res[0].not_found


def test_unanswerable_must_come_back_not_found(notes_index, tmp_path):
    replies = ["NOT_FOUND", "A made-up answer [1].", "NOT_FOUND"]
    a, convs, _ = answering(notes_index, tmp_path, replies)
    qs = [
        EvalQuestion(1, "license plate", "unanswerable", []),
        EvalQuestion(2, "license plate again", "unanswerable", []),
        EvalQuestion(3, "roast tomatoes", "fact", [["Soup.md"]]),  # model says not found
    ]
    res = evaluate_answers(a, convs, qs)
    assert res[0].ok and res[0].not_found and res[0].answer == ""
    assert not res[1].ok and not res[1].not_found
    assert not res[2].ok and res[2].not_found

    s = summarize_answers(res)
    assert s["answerable"] == 1 and s["cited_expected"] == 0 and s["wrongly_not_found"] == 1
    assert s["unanswerable"] == 2 and s["correctly_not_found"] == 1
    assert s["errors"] == 0 and s["seconds_median"] is not None


def test_score_gate_says_not_found_without_asking_the_model(notes_index, tmp_path):
    a, convs, chat = answering(notes_index, tmp_path, ["[1]"], threshold=0.99)
    res = evaluate_answers(a, convs, [EvalQuestion(1, "zebra", "unanswerable", [])])
    assert res[0].ok and res[0].not_found
    assert chat.calls == []


def test_before_turns_run_in_the_same_conversation(notes_index, tmp_path):
    a, convs, chat = answering(notes_index, tmp_path, cite_note("Bread"))
    q = EvalQuestion(1, "and at what heat?", "followup", [["Bread.md"]], before=["sourdough?"])
    res = evaluate_answers(a, convs, [q])
    assert res[0].ok
    conv = convs.list()[0]
    assert [m.content for m in convs.messages(conv.id) if m.role == "user"] == [
        "sourdough?",
        "and at what heat?",
    ]
    assert any("standalone question" in c[0].content.lower() for c in chat.calls)


def test_model_errors_are_recorded_not_raised(notes_index, tmp_path):
    def down(_):
        raise LLMUnavailable("Ollama is not running")

    a, convs, _ = answering(notes_index, tmp_path, down)
    res = evaluate_answers(a, convs, [EvalQuestion(1, "roast tomatoes", "fact", [["Soup.md"]])])
    assert not res[0].ok and "llm_unavailable" in res[0].error
    assert summarize_answers(res)["errors"] == 1


def test_facts_check_is_separate_from_citations(notes_index, tmp_path):
    a, convs, _ = answering(notes_index, tmp_path, ["Roast them for 35 minutes [2]."])
    qs = [
        EvalQuestion(1, "roast", "fact", [["Soup.md"]], facts=[["35 min", "35-min"], ["roast"]]),
        EvalQuestion(2, "roast", "fact", [["Soup.md"]], facts=[["40 min"]]),
        EvalQuestion(3, "roast", "fact", [["Soup.md"]]),
    ]
    res = evaluate_answers(a, convs, qs)
    assert [r.facts_ok for r in res] == [True, False, None]
    s = summarize_answers(res)
    assert (s["facts_stated"], s["with_facts"]) == (1, 2)


def test_before_turns_load_from_yaml(tmp_path):
    f = tmp_path / "q.yaml"
    f.write_text(
        "name: x\nquestions:\n  - {question: q2, before: [q1], expected: [A.md],"
        " facts: [[a, b], c]}\n",
        encoding="utf-8",
    )
    q = load_questions(f)[2][0]
    assert q.before == ["q1"] and q.facts == [["a", "b"], ["c"]]


def test_cli_answers_mode_end_to_end(tmp_path, capsys):
    out = tmp_path / "results"
    code = main(
        [
            "--questions",
            str(DEMO),
            "--fake",
            "--answers",
            "--threshold",
            "0",
            "--data-dir",
            str(tmp_path / "d"),
            "--out",
            str(out),
            "--tag",
            "t",
        ]
    )
    assert code == 0
    data = json.loads(next(out.glob("demo-t-*.json")).read_text(encoding="utf-8"))
    answers = data["answers"]
    assert answers["chat_model"] == "fake-chat" and answers["threshold"] == 0.0
    assert len(answers["results"]) == len(data["results"])
    assert answers["summary"]["errors"] == 0
    assert answers["summary"]["cited_expected"] >= 1
    assert "cited expected:" in capsys.readouterr().out


def test_retrieval_only_cli_has_no_answers(tmp_path):
    out = tmp_path / "results"
    assert (
        main(
            [
                "--questions",
                str(DEMO),
                "--fake",
                "--data-dir",
                str(tmp_path / "d"),
                "--out",
                str(out),
                "--per-note",
                "2",
            ]
        )
        == 0
    )
    data = json.loads(next(out.glob("demo-*.json")).read_text(encoding="utf-8"))
    assert "answers" not in data and data["per_note"] == 2


def test_find_questions_are_asked_in_find_mode_and_scored(notes_index, tmp_path):
    def reply(msgs):  # judges every Note YES: Bread is a false positive
        return "YES, it fits."

    a, convs, chat = answering(notes_index, tmp_path, reply)
    q = EvalQuestion(1, "soup bread", "list", [["Soup.md"], ["Missing.md"]], mode="find")
    res = evaluate_answers(a, convs, [q])
    assert res[0].mode == "find"
    assert set(res[0].cited) == {"Soup.md", "Bread.md"}
    assert (res[0].precision, res[0].recall) == (0.5, 0.5)
    assert not res[0].ok
    assert all("YES or NO" in c[-1].content for c in chat.calls)
    assert convs.messages(convs.list()[0].id)[-1].mode == "find"


def test_unknown_mode_in_yaml_is_a_clear_error(tmp_path):
    f = tmp_path / "q.yaml"
    f.write_text("name: x\nquestions:\n  - {question: q, mode: general}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mode"):
        load_questions(f)


def test_cli_prints_precision_and_recall_for_find_questions(tmp_path, capsys):
    out = tmp_path / "results"
    args = ["--questions", str(DEMO), "--fake", "--answers", "--threshold", "0"]
    assert main([*args, "--data-dir", str(tmp_path / "d"), "--out", str(out)]) == 0
    data = json.loads(next(out.glob("demo-*.json")).read_text(encoding="utf-8"))
    find = next(r for r in data["answers"]["results"] if r["mode"] == "find")
    assert find["recall"] is not None and find["precision"] is not None
    assert "find: precision" in capsys.readouterr().out


def test_fake_reply_extracts_follow_up_only():
    from localrag.assistant import REWRITE_SYSTEM
    from localrag.evaluation import _fake_reply
    from localrag.llm import Message

    user = (
        "Conversation:\nUser: Which sensor?\nAssistant: BME280 [1].\n"
        "Follow-up: Did I use SQLite there too?\nStandalone question:"
    )
    assert _fake_reply([Message("system", REWRITE_SYSTEM), Message("user", user)]) == (
        "Did I use SQLite there too?"
    )


def test_cli_passes_embed_context_to_ollama_embedder(tmp_path, monkeypatch):
    from localrag.config import load_config

    seen = []

    def fake_embedder(url, model, context):
        seen.append((url, model, context))
        return FakeEmbedder()

    monkeypatch.setattr("localrag.evaluation.OllamaEmbedder", fake_embedder)
    code = main(
        [
            "--questions",
            str(DEMO),
            "--data-dir",
            str(tmp_path / "d"),
            "--out",
            str(tmp_path / "results"),
        ]
    )
    assert code == 0
    cfg = load_config()
    assert seen == [(cfg.ollama_url, cfg.embed_model, cfg.embed_context or None)]
