"""Retrieval eval: does Index.search find the expected Notes for each Question?

Run: `uv run python -m localrag.evaluation --questions ../eval/demo/questions.yaml`
Uses its own data dir (never your real Index), syncs the eval Vault, then reports hit@k per
Question: every expected entry must appear among the top-k Chunks. An entry is a Note path,
or a list of paths meaning "any of these". Unanswerable Questions (no expected entries) report
their best score, for tuning the "not found" threshold.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import yaml

from localrag.config import ConfigError, load_config
from localrag.index import Index
from localrag.library import Library, VaultError
from localrag.llm import LLMError
from localrag.llm.fake import FakeEmbedder
from localrag.llm.ollama import OllamaEmbedder

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class EvalQuestion:
    id: int
    question: str
    type: str
    expected: list[list[str]]  # groups; each group: any of these Note paths. Empty = unanswerable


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


def load_questions(path: Path) -> tuple[str, Path | None, list[EvalQuestion]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    vault = data.get("vault")
    vault_path = (path.parent / vault).resolve() if vault else None
    questions = []
    for i, q in enumerate(data.get("questions") or [], start=1):
        if not isinstance(q, dict) or not isinstance(q.get("question"), str):
            raise ValueError(f"{path}: entry {i} needs a 'question' text")
        questions.append(
            EvalQuestion(
                id=int(q.get("id", i)),
                question=q["question"],
                type=str(q.get("type", "")),
                expected=[
                    [str(x) for x in e] if isinstance(e, list) else [str(e)]
                    for e in q.get("expected") or []
                ],
            )
        )
    return str(data.get("name") or path.stem), vault_path, questions


def evaluate(index: Index, questions: list[EvalQuestion], scope: set[str], k: int = 8):
    results = []
    for q in questions:
        hits = index.search(q.question, scope, limit=k)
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


def safe_dir_name(name: str) -> str:
    """A question-set name usable as one folder name (never '..' or a path)."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-") or "eval"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m localrag.evaluation", description=__doc__)
    ap.add_argument("--questions", type=Path, required=True)
    ap.add_argument("--vault", type=Path, help="overrides the 'vault' in the questions file")
    ap.add_argument("-k", type=int, default=8)
    ap.add_argument("--fake", action="store_true", help="fake embedder (no Ollama)")
    ap.add_argument("--data-dir", type=Path, help="default: <data_dir>/eval/<name>")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "eval" / "results")
    args = ap.parse_args(argv)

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

    embedder = (
        FakeEmbedder() if args.fake else OllamaEmbedder(config.ollama_url, config.embed_model)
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

    results = evaluate(index, questions, {vault.id}, k=args.k)
    summary = summarize(results)
    for r in results:
        mark = "  -  " if r.hit is None else (" HIT " if r.hit else " MISS")
        rank = f"rank {r.first_rank}" if r.first_rank else "      "
        print(f"{mark} #{r.id:<3} {rank:7} score {r.top_score:.3f}  {r.question[:70]}")
    print(
        f"\nhit@{args.k}: {summary['hits']}/{summary['answerable']}   MRR {summary['mrr']}   "
        f"median top score (hits) {summary['top_score_answered_median']}   "
        f"unanswerable top scores {summary['top_score_unanswerable']}"
    )

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = args.out / f"{name}-{stamp}.json"
    out.write_text(
        json.dumps(
            {
                "name": name,
                "k": args.k,
                "embed_model": embedder.name,
                "summary": summary,
                "results": [asdict(r) for r in results],
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
