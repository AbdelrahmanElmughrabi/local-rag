"""Eval: does retrieval find the expected Notes, and do grounded Answers cite them?

Run: `uv run python -m localrag.evaluation --questions ../eval/demo/questions.yaml [--answers]`
Uses its own data dir (never your real Index or Conversations), syncs the eval Vault, then:
- retrieval (always): hit@k per Question: every expected entry must appear among the top-k
  Chunks. An entry is a Note path, or a list of paths meaning "any of these". Unanswerable
  Questions (no expected entries) report their best score, for tuning the "not found" threshold.
- answers (`--answers`): asks each Question through `Assistant` in a fresh Conversation (after
  its optional `before` turns, to test follow-ups) and checks the Answer cites every expected
  entry; unanswerable Questions must come back not found. Records text and latency.
  A Question may set `mode: find` (default grounded) to be asked in "find notes" mode; list
  Questions are also scored by precision and recall of the cited Notes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import tempfile
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

from localrag.assistant import Assistant, Citations, Error, NotFound, Token, cited_numbers
from localrag.config import ConfigError, load_config
from localrag.conversations import Conversations
from localrag.index import Index
from localrag.library import Library, VaultError
from localrag.llm import LLMError, Message
from localrag.llm.fake import FakeChat, FakeEmbedder
from localrag.llm.ollama import OllamaChat, OllamaEmbedder

REPO_ROOT = Path(__file__).resolve().parents[2]
MODES = ("grounded", "find")


@dataclass(frozen=True)
class EvalQuestion:
    id: int
    question: str
    type: str
    expected: list[list[str]]  # groups; each group: any of these Note paths. Empty = unanswerable
    before: list[str] = field(default_factory=list)  # earlier turns of the same Conversation
    # key facts the Answer must state; each group: any of these phrases (case-insensitive)
    facts: list[list[str]] = field(default_factory=list)
    mode: str = "grounded"  # how --answers asks it: grounded | find


@dataclass(frozen=True)
class QuestionResult:
    id: int
    question: str
    type: str
    expected: list[list[str]]
    found: list[str]  # distinct Note paths among the top-k Chunks, in rank order
    hit: bool | None  # None for unanswerable
    first_rank: int | None  # 1-based rank of the first expected Note
    top_score: float


@dataclass(frozen=True)
class AnswerResult:
    id: int
    question: str
    type: str
    expected: list[list[str]]
    answer: str
    cited: list[str]  # distinct Note paths cited with [n] in the Answer, in citation order
    not_found: bool
    seconds: float  # time to the complete Answer (incl. follow-up rewrite and search)
    ok: bool  # answerable: every expected entry cited; unanswerable: not found
    facts_ok: bool | None = None  # every fact group stated (None: no facts given)
    error: str | None = None
    mode: str = "grounded"
    precision: float | None = None  # cited Notes that are expected (None: unanswerable)
    recall: float | None = None  # expected entries that were cited (None: unanswerable)


def _groups(entries) -> list[list[str]]:
    """YAML entries -> groups: a string is a group of one, a list means "any of these"."""
    return [[str(x) for x in e] if isinstance(e, list) else [str(e)] for e in entries or []]


def load_questions(path: Path) -> tuple[str, Path | None, list[EvalQuestion]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    vault = data.get("vault")
    vault_path = (path.parent / vault).resolve() if vault else None
    questions = []
    for i, q in enumerate(data.get("questions") or [], start=1):
        if not isinstance(q, dict) or not isinstance(q.get("question"), str):
            raise ValueError(f"{path}: entry {i} needs a 'question' text")
        mode = str(q.get("mode", "grounded"))
        if mode not in MODES:
            raise ValueError(f"{path}: entry {i}: mode must be one of {', '.join(MODES)}")
        questions.append(
            EvalQuestion(
                id=int(q.get("id", i)),
                question=q["question"],
                type=str(q.get("type", "")),
                expected=_groups(q.get("expected")),
                before=[str(t) for t in q.get("before") or []],
                facts=_groups(q.get("facts")),
                mode=mode,
            )
        )
    return str(data.get("name") or path.stem), vault_path, questions


def evaluate(
    index: Index,
    questions: list[EvalQuestion],
    scope: set[str],
    k: int = 8,
    per_note: int | None = None,
):
    """Retrieval only. Follow-up Questions (with `before` turns) are searched as written."""
    results = []
    for q in questions:
        hits = index.search(q.question, scope, limit=k, per_note=per_note)
        found = list(dict.fromkeys(h.path for h in hits))
        ranks = [  # best rank per satisfied group
            min(found.index(p) + 1 for p in group if p in found)
            for group in q.expected
            if any(p in found for p in group)
        ]
        results.append(
            QuestionResult(
                id=q.id,
                question=q.question,
                type=q.type,
                expected=q.expected,
                found=found,
                hit=None if not q.expected else len(ranks) == len(q.expected),
                first_rank=min(ranks) if ranks else None,
                top_score=round(max((h.score for h in hits), default=0.0), 4),
            )
        )
    return results


def summarize(results: list[QuestionResult]) -> dict:
    answerable = [r for r in results if r.hit is not None]
    unanswerable = [r for r in results if r.hit is None]
    hit_scores = [r.top_score for r in answerable if r.hit]
    return {
        "answerable": len(answerable),
        "hits": sum(bool(r.hit) for r in answerable),
        "mrr": round(
            sum(1 / r.first_rank for r in answerable if r.first_rank) / max(1, len(answerable)), 4
        ),
        "unanswerable": len(unanswerable),
        "top_score_answered_median": round(statistics.median(hit_scores), 4)
        if hit_scores
        else None,
        "top_score_unanswerable": [r.top_score for r in unanswerable],
    }


def evaluate_answers(
    assistant: Assistant, conversations: Conversations, questions: list[EvalQuestion]
) -> list[AnswerResult]:
    """Ask each Question in its own new Conversation, after its `before` turns."""
    results = []
    for q in questions:
        cid = conversations.create().id
        error = None
        for turn in q.before:
            error = error or _ask(assistant, cid, turn)[3]
        start = time.perf_counter()
        answer, cited, not_found, ask_error = _ask(assistant, cid, q.question, q.mode)
        seconds = round(time.perf_counter() - start, 2)
        error = error or ask_error
        if error:
            ok = False
        elif q.expected:
            ok = not not_found and all(any(p in cited for p in g) for g in q.expected)
        else:
            ok = not_found
        text = answer.lower()
        facts_ok = (
            all(any(f.lower() in text for f in g) for g in q.facts)
            if q.facts and q.expected
            else None
        )
        precision, recall = _precision_recall(q.expected, cited) if q.expected else (None, None)
        results.append(
            AnswerResult(
                id=q.id,
                question=q.question,
                type=q.type,
                expected=q.expected,
                answer=answer,
                cited=cited,
                not_found=not_found,
                seconds=seconds,
                ok=ok,
                facts_ok=facts_ok,
                error=error,
                mode=q.mode,
                precision=precision,
                recall=recall,
            )
        )
    return results


def _precision_recall(expected: list[list[str]], cited: list[str]) -> tuple[float, float]:
    """Precision: share of cited Notes that are expected (nothing cited = 0). Recall: share of
    expected entries (any-of groups) that were cited."""
    wanted = {p for g in expected for p in g}
    precision = sum(p in wanted for p in cited) / len(cited) if cited else 0.0
    recall = sum(any(p in cited for p in g) for g in expected) / len(expected)
    return round(precision, 3), round(recall, 3)


def _ask(assistant: Assistant, cid: str, question: str, mode: str = "grounded"):
    parts: list[str] = []
    cited: list[str] = []
    not_found = False
    error = None
    for event in assistant.ask(cid, question, mode):
        if isinstance(event, Token):
            parts.append(event.text)
        elif isinstance(event, Citations):
            cited = list(dict.fromkeys(c.path for c in event.citations))
        elif isinstance(event, NotFound):
            not_found = True
        elif isinstance(event, Error):
            error = f"{event.kind}: {event.message}"
    answer = "".join(parts).strip()
    if not cited_numbers(answer):
        cited = []  # the UI lists every source for an uncited Answer; the eval doesn't count it
    return answer, cited, not_found, error


def summarize_answers(results: list[AnswerResult]) -> dict:
    answerable = [r for r in results if r.expected]
    unanswerable = [r for r in results if not r.expected]
    seconds = [r.seconds for r in results if not r.error]
    return {
        "answerable": len(answerable),
        "cited_expected": sum(r.ok for r in answerable),
        "with_facts": sum(r.facts_ok is not None for r in answerable),
        "facts_stated": sum(bool(r.facts_ok) for r in answerable),
        "wrongly_not_found": sum(r.not_found for r in answerable),
        "unanswerable": len(unanswerable),
        "correctly_not_found": sum(r.ok for r in unanswerable),
        "errors": sum(bool(r.error) for r in results),
        "seconds_median": round(statistics.median(seconds), 2) if seconds else None,
        "seconds_max": max(seconds, default=None),
    }


def loaded_model_memory(ollama_url: str, model: str) -> dict | None:
    """{'vram': bytes on the GPU, 'total': bytes overall} for a loaded model, as Ollama reports
    it (best effort; None if unknown). total > vram means part of it runs on the CPU."""
    try:
        with urllib.request.urlopen(f"{ollama_url.rstrip('/')}/api/ps", timeout=5) as resp:
            models = json.loads(resp.read()).get("models", [])
    except (OSError, ValueError):
        return None
    for m in models:
        if m.get("name") in (model, f"{model}:latest") or m.get("model") == model:
            return {"vram": m.get("size_vram"), "total": m.get("size")}
    return None


def _fake_reply(messages) -> str:
    """Fake chat for `--fake --answers`: echo follow-ups as standalone, cite the first source,
    and say not found when the sources share no word with the Question."""
    text = messages[-1].content
    if "standalone question" in messages[0].content.lower():
        return text.rsplit("Follow-up:", 1)[-1].partition("\n")[0].strip()
    if "YES or NO" in text:  # find mode: one Note per call
        question, _, note = text.partition("\n\nNote:")
        words = set(re.findall(r"\w{4,}", question.lower())) - {"question"}
        return "YES, it shares words." if words & set(re.findall(r"\w+", note.lower())) else "NO"
    sources, _, question = text.partition("---\nQuestion:")
    words = set(re.findall(r"\w{4,}", question.split("\n")[0].lower()))
    shared = words & set(re.findall(r"\w+", sources.lower()))
    return "From the notes [1]." if shared else "NOT_FOUND"


def safe_dir_name(name: str) -> str:
    """A question-set name usable as one folder name (never '..' or a path)."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-") or "eval"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m localrag.evaluation", description=__doc__)
    ap.add_argument("--questions", type=Path, required=True)
    ap.add_argument("--vault", type=Path, help="overrides the 'vault' in the questions file")
    ap.add_argument("-k", type=int, help="Chunks per Question (default: config top_k)")
    ap.add_argument("--per-note", type=int, help="max Chunks per Note (default: config; 0 = off)")
    ap.add_argument("--answers", action="store_true", help="also check grounded Answers")
    ap.add_argument("--chat-model", help="chat model for --answers (default: config)")
    ap.add_argument("--context", type=int, help="chat context tokens (default: config)")
    ap.add_argument("--temperature", type=float, help="chat temperature (default: config)")
    ap.add_argument("--threshold", type=float, help="not-found threshold (default: config)")
    ap.add_argument("--fake", action="store_true", help="fake embedder and chat (no Ollama)")
    ap.add_argument("--data-dir", type=Path, help="default: <data_dir>/eval/<name>")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "eval" / "results")
    ap.add_argument("--tag", default="", help="added to the result file name")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # Answers may hold characters the console can't show
        sys.stdout.reconfigure(errors="replace")

    try:
        config = load_config()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2
    name, file_vault, questions = load_questions(args.questions)
    vault_path = args.vault or file_vault
    if vault_path is None:
        print("No vault: set 'vault' in the questions file or pass --vault.", file=sys.stderr)
        return 2
    k = args.k or config.top_k
    per_note = config.max_chunks_per_note if args.per_note is None else args.per_note
    per_note = per_note or None
    threshold = config.not_found_threshold if args.threshold is None else args.threshold

    embedder = (
        FakeEmbedder()
        if args.fake
        else OllamaEmbedder(config.ollama_url, config.embed_model, config.embed_context or None)
    )
    data_dir = args.data_dir or config.data_dir / "eval" / safe_dir_name(name)
    index = Index(data_dir / "index", embedder)
    if index.needs_rebuild:
        index.reset()
    library = Library(data_dir, index)
    wanted = os.path.normcase(str(Path(vault_path).resolve()))
    vault = next((v for v in library.vaults() if os.path.normcase(v.path) == wanted), None)
    vault = vault or library.add_vault(vault_path)
    try:
        report = library.sync(vault.id)
    except (LLMError, VaultError) as e:
        print(f"Can't run the eval: {e}", file=sys.stderr)
        return 1
    print(
        f"Synced '{vault.name}': +{len(report.added)} ~{len(report.updated)} "
        f"-{len(report.removed)} ({report.seconds}s, errors: {len(report.errors)})"
    )

    results = evaluate(index, questions, {vault.id}, k=k, per_note=per_note)
    summary = summarize(results)
    for r in results:
        mark = "  -  " if r.hit is None else (" HIT " if r.hit else " MISS")
        rank = f"rank {r.first_rank}" if r.first_rank else "      "
        print(f"{mark} #{r.id:<3} {rank:7} score {r.top_score:.3f}  {r.question[:70]}")
    print(
        f"\nhit@{k} (per note {per_note or 'off'}): {summary['hits']}/{summary['answerable']}   "
        f"MRR {summary['mrr']}   median top score (hits) {summary['top_score_answered_median']}"
        f"   unanswerable top scores {summary['top_score_unanswerable']}"
    )
    report_data = {
        "name": name,
        "k": k,
        "per_note": per_note,
        "embed_model": embedder.name,
        "summary": summary,
        "results": [asdict(r) for r in results],
    }

    if args.answers:
        model = args.chat_model or config.chat_model
        chat = (
            FakeChat(_fake_reply)
            if args.fake
            else OllamaChat(
                config.ollama_url,
                model,
                args.context or config.chat_context,
                config.chat_temperature if args.temperature is None else args.temperature,
            )
        )
        try:
            "".join(chat.stream([Message("user", "Say OK.")]))  # load the model before timing
        except LLMError as e:
            print(f"Can't run the answer eval: {e}", file=sys.stderr)
            return 1
        memory = None if args.fake else loaded_model_memory(config.ollama_url, model)
        tmp_convs = tempfile.TemporaryDirectory(prefix="localrag-eval-", ignore_cleanup_errors=True)
        with tmp_convs as tmp:
            conversations = Conversations(Path(tmp))
            assistant = Assistant(
                index,
                conversations,
                chat,
                lambda: {vault.id},
                threshold=threshold,
                k=k,
                per_note=per_note,
                find_candidates=config.find_candidates,
            )
            answers = evaluate_answers(assistant, conversations, questions)
            answer_summary = summarize_answers(answers)
            del assistant, conversations  # close SQLite before the temp dir goes
        print(f"\nAnswers by {chat.name} (threshold {threshold}):")
        for a in answers:
            mark = " OK " if a.ok else ("ERR " if a.error else "FAIL")
            mark += {True: "+f", False: "-f", None: "  "}[a.facts_ok]
            shown = a.error or ("NOT FOUND" if a.not_found else a.answer.replace("\n", " "))
            print(f" {mark} #{a.id:<3} {a.seconds:5.1f}s  {shown[:90]}")
            if a.precision is not None and (a.mode == "find" or a.type == "list"):
                print(f"            {a.mode}: precision {a.precision:.2f}  recall {a.recall:.2f}")
        print(
            f"\ncited expected: {answer_summary['cited_expected']}/{answer_summary['answerable']}"
            f"   facts stated: {answer_summary['facts_stated']}/{answer_summary['with_facts']}"
            f"   wrongly not found: {answer_summary['wrongly_not_found']}"
            f"   correctly not found: {answer_summary['correctly_not_found']}"
            f"/{answer_summary['unanswerable']}   median {answer_summary['seconds_median']}s"
            + (
                f"   VRAM {memory['vram'] / 2**30:.1f} of {memory['total'] / 2**30:.1f} GiB"
                if memory and memory["vram"] and memory["total"]
                else ""
            )
        )
        report_data["answers"] = {
            "chat_model": chat.name,
            "context": getattr(chat, "context", None),
            "temperature": getattr(chat, "temperature", None),
            "threshold": threshold,
            "memory_bytes": memory,
            "summary": answer_summary,
            "results": [asdict(a) for a in answers],
        }

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    tag = f"-{safe_dir_name(args.tag)}" if args.tag else ""
    out = args.out / f"{name}{tag}-{stamp}.json"
    out.write_text(json.dumps(report_data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
