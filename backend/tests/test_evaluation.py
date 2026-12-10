import json
from pathlib import Path

import pytest

from localrag.evaluation import EvalQuestion, evaluate, load_questions, main, summarize
from localrag.index import Index
from localrag.llm.fake import FakeEmbedder
from localrag.notes import parse_note

DEMO = Path(__file__).resolve().parents[2] / "eval" / "demo" / "questions.yaml"


def test_load_demo_questions():
    name, vault, questions = load_questions(DEMO)
    assert name == "demo"
    assert vault == DEMO.parent / "vault"
    assert len(questions) == 8
    assert questions[5].expected == [["Recipes/Tomato Soup.md"], ["Recipes/Sourdough.md"]]
    assert questions[7].type == "unanswerable" and questions[7].expected == []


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
    assert data["summary"]["answerable"] == 7
    assert data["summary"]["hits"] >= 5  # even bag-of-words fake finds most demo answers
    assert "hit@" in capsys.readouterr().out


def test_question_set_name_cannot_escape_the_eval_folder():
    from localrag.evaluation import safe_dir_name

    assert safe_dir_name("../index") == "index"
    assert safe_dir_name("..") == "eval"
    assert safe_dir_name("C:/Users/x") == "C-Users-x"
    assert safe_dir_name("demo") == "demo"
