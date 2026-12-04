from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
from dataclasses import dataclass
from math import comb
from pathlib import Path

import emb1c.domain.search as search_module
from emb1c.domain.autocontext import AutoContext, build_auto_contexts
from emb1c.domain.entities import ProjectConfig
from emb1c.domain.search import (
    FileIndex,
    context_bonus_for,
    is_doc_path,
    is_test_path,
    search,
    tokenize,
)
from emb1c.domain.vocabulary import aliases_for
from emb1c.infrastructure.indexer import LocalSourceIndexer

SKIP_CODE = re.compile(
    r"^(\[pre-commit|merge|bump|release|prepare|update changelog|changelog|docs?:|\[automated)",
    re.IGNORECASE,
)
SKIP_DOCS = re.compile(r"^(\[pre-commit|merge|bump|release|prepare|\[automated)", re.IGNORECASE)
MAX_GOLD = 4
MIN_WORDS = 4


@dataclass
class Case:
    task: str
    gold: list[str]


def build_index(repo: Path, no_symbols: bool) -> FileIndex:
    index, _ = LocalSourceIndexer().update(repo, ProjectConfig(), None)
    if no_symbols:
        for entry in index.values():
            entry.symbols = []
            entry.symbol_tokens = []
            entry.summary = ""
    return index


def apply_tuning(assignments: list[str]) -> None:
    for item in assignments:
        name, _, raw = item.partition("=")
        if not hasattr(search_module, name):
            sys.exit(f"unknown constant: {name}")
        setattr(search_module, name, float(raw))


def git_log(repo: Path, commits: int) -> list[tuple[str, list[str]]]:
    out = subprocess.run(
        ["git", "log", f"-n{commits}", "--no-merges", "--name-only", "--pretty=format:@@%s"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    parsed: list[tuple[str, list[str]]] = []
    for block in out.split("@@")[1:]:
        lines = block.strip().splitlines()
        if lines:
            parsed.append((lines[0], [f for f in lines[1:] if f]))
    return parsed


def history_cases(
    index: FileIndex, repo: Path, commits: int, src_prefix: str, kind: str
) -> list[Case]:
    skip = SKIP_DOCS if kind == "docs" else SKIP_CODE
    cases: list[Case] = []
    for subject, files in git_log(repo, commits):
        if skip.search(subject) or len(subject.split()) < MIN_WORDS:
            continue
        if kind == "docs":
            gold = [f for f in files if f in index and is_doc_path(f)]
        else:
            gold = [
                f for f in files if f in index and f.startswith(src_prefix) and not is_doc_path(f)
            ]
        if gold and len(gold) <= MAX_GOLD:
            cases.append(Case(subject, gold))
    return cases


def test_cases(
    index: FileIndex, repo: Path, commits: int, src_prefix: str, test_prefix: str
) -> list[Case]:
    cases: list[Case] = []
    for subject, files in git_log(repo, commits):
        if SKIP_CODE.search(subject) or len(subject.split()) < MIN_WORDS:
            continue
        sources = [
            f
            for f in files
            if f in index and f.startswith(src_prefix) and not is_test_path(f) and not is_doc_path(f)
        ]
        gold = [f for f in files if f in index and is_test_path(f) and f.startswith(test_prefix)]
        if sources and gold and len(gold) <= MAX_GOLD:
            cases.append(Case(subject, gold))
    return cases


def evaluate(
    index: FileIndex,
    cases: list[Case],
    limit: int,
    use_vocabulary: bool,
    contexts: list[AutoContext] | None = None,
) -> dict[str, object]:
    aliases = aliases_for if use_vocabulary else None
    buckets: dict[str, list[tuple[bool, bool, float]]] = {"high": [], "medium": [], "low": []}
    context_tokens: list[int] = []
    for case in cases:
        bonus = None
        if contexts:
            bonus = context_bonus_for(tokenize(case.task), [(c.text, c.covers) for c in contexts])
        outcome = search(index, case.task, limit, context_bonus=bonus, aliases=aliases)
        if contexts:
            shown = {c.path for c in outcome.candidates}
            context_tokens.append(sum(c.tokens for c in contexts if shown & set(c.covers)))
        top = [c.path for c in outcome.candidates]
        hit = any(g in top for g in case.gold)
        first = bool(top) and top[0] in case.gold
        recall = sum(g in top for g in case.gold) / len(case.gold)
        buckets[outcome.confidence].append((hit, first, recall))
    everything = [row for rows in buckets.values() for row in rows]
    total = len(index)
    random_hit = (
        statistics.mean(
            1 - comb(total - len(c.gold), limit) / comb(total, limit)
            for c in cases
            if total >= limit + len(c.gold)
        )
        if cases and total > limit + MAX_GOLD
        else 0.0
    )

    def summary(rows: list[tuple[bool, bool, float]]) -> dict[str, float]:
        if not rows:
            return {"n": 0, "share": 0.0, "hit": 0.0, "top1": 0.0, "recall": 0.0}
        return {
            "n": len(rows),
            "share": len(rows) / len(everything),
            "hit": sum(r[0] for r in rows) / len(rows),
            "top1": sum(r[1] for r in rows) / len(rows),
            "recall": statistics.mean(r[2] for r in rows),
        }

    return {
        "files": total,
        "cases": len(cases),
        "limit": limit,
        "random_hit": random_hit,
        "context_tokens": statistics.mean(context_tokens) if context_tokens else 0.0,
        "all": summary(everything),
        "high": summary(buckets["high"]),
        "medium": summary(buckets["medium"]),
        "low": summary(buckets["low"]),
    }


def render(result: dict[str, object], label: str) -> str:
    lines = [
        f"{label}: {result['files']} files, {result['cases']} cases, "
        f"random hit@{result['limit']} = {float(result['random_hit']):.0%}"  # type: ignore[arg-type]
    ]
    for key in ("all", "high", "medium", "low"):
        row = result[key]
        assert isinstance(row, dict)
        lines.append(
            f"  {key:7} n={int(row['n']):5} ({row['share']:4.0%})  hit@{result['limit']}={row['hit']:4.0%}"
            f"  top1={row['top1']:4.0%}  recall={row['recall']:4.0%}"
        )
    if result.get("context_tokens"):
        lines.append(f"  contexts add {float(result['context_tokens']):.0f} tokens per brief")  # type: ignore[arg-type]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate emb1c brief ranking.")
    sub = parser.add_subparsers(dest="mode", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("repo", type=Path)
    common.add_argument("--limit", type=int, default=5, help="Top-N used for hit/recall.")
    common.add_argument("--no-symbols", action="store_true", help="Index paths only (baseline).")
    common.add_argument("--no-vocab", action="store_true", help="Disable the Portuguese bridge.")
    common.add_argument(
        "--tune", action="append", default=[], metavar="NAME=VALUE",
        help="Override a constant of emb1c.domain.search (repeatable).",
    )
    common.add_argument(
        "--with-contexts",
        choices=["summary", "symbols"],
        help="Add auto-generated per-directory contexts (body from docstrings or symbol names).",
    )
    common.add_argument("--json", action="store_true", help="Print JSON instead of a table.")

    history = sub.add_parser("history", parents=[common], help="Commit messages as tasks.")
    history.add_argument("--commits", type=int, default=3000)
    history.add_argument("--src-prefix", default="", help="Only count answers under this path.")
    history.add_argument("--kind", choices=["code", "docs"], default="code")

    related = sub.add_parser("tests", parents=[common], help="Related test discovery.")
    related.add_argument("--commits", type=int, default=3000)
    related.add_argument("--src-prefix", default="")
    related.add_argument("--test-prefix", default="")

    cases = sub.add_parser("cases", parents=[common], help="Tasks from a JSON file.")
    cases.add_argument("file", type=Path, help='JSON list of {"task": str, "gold": [paths]}.')

    args = parser.parse_args()
    apply_tuning(args.tune)
    index = build_index(args.repo, args.no_symbols)

    if args.mode == "history":
        selected = history_cases(index, args.repo, args.commits, args.src_prefix, args.kind)
        label = f"history/{args.kind}"
    elif args.mode == "tests":
        selected = test_cases(index, args.repo, args.commits, args.src_prefix, args.test_prefix)
        index = {p: e for p, e in index.items() if is_test_path(p) and not is_doc_path(p)}
        label = "related tests"
    else:
        raw = json.loads(args.file.read_text(encoding="utf-8"))
        selected = [Case(item["task"], item["gold"]) for item in raw]
        label = f"cases/{args.file.name}"

    if not selected:
        sys.exit("no usable cases found")
    contexts = build_auto_contexts(index, mode=args.with_contexts) if args.with_contexts else None
    result = evaluate(index, selected, args.limit, not args.no_vocab, contexts)
    print(json.dumps(result, indent=2) if args.json else render(result, label))


if __name__ == "__main__":
    main()
