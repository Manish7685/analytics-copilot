"""The question-set and evaluation commands (``python -m copilot_eval <command>``)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from copilot_llm import GeminiClient, QuotaExceeded
from copilot_supervisor.graph import Settings
from copilot_supervisor.tools import McpTools
from copilot_warehouse.db import connect_readonly

from copilot_eval import agreement, ceiling, synth
from copilot_eval.draft import DocsSearch, draft_all
from copilot_eval.evaluate import InfrastructureError, evaluate, load_runs
from copilot_eval.gold import verify_gold
from copilot_eval.items import QuestionItem, load_items, missing_counts, save_items
from copilot_eval.review import apply_sheet, export_sheet, freeze, test_split_hash
from copilot_eval.score import Prices, llm_judge, report, summarise, tune_s3

COMMANDS = (
    "draft",
    "export",
    "apply",
    "verify",
    "status",
    "freeze",
    "run",
    "tune",
    "score",
    "ceiling",
    "agreement",
    "synth",
    "synth-split",
)
STRATEGIES = ("s1", "s2", "s3", "s4", "s5")


def _llm(replicate: int = 0) -> GeminiClient:
    """COP_LLM_DIR picks the cache and daily ledger (one per API key); default var/llm."""
    return GeminiClient(
        os.environ.get("COP_GEMINI_API_KEY"),
        cache_dir=Path(os.environ.get("COP_LLM_DIR", "var/llm")),
        replicate=replicate,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="copilot_eval")
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--items", type=Path, default=Path("eval/questions/questions.jsonl"))
    parser.add_argument("--db", type=Path, default=Path("data/olist.duckdb"))
    parser.add_argument("--sheet", type=Path, default=Path("eval/questions/review.csv"))
    parser.add_argument("--rag-url", default="http://127.0.0.1:8000")
    parser.add_argument("--strategy", choices=STRATEGIES)
    parser.add_argument("--split", choices=["dev", "test", "adversarial"], default="dev")
    parser.add_argument("--runs", type=Path, default=Path("results/runs"))
    parser.add_argument("--s3-threshold", type=float, help="default: the tuned value")
    parser.add_argument("--synth-dir", type=Path, default=Path("var/templates"))
    parser.add_argument(
        "--replicate", type=int, default=0, help="run: N > 0 repeats with fresh Gemini calls"
    )
    return parser


def _threshold_file(args: argparse.Namespace) -> Path:
    return Path(args.items).with_name("s3_threshold.json")


def _s3_threshold(args: argparse.Namespace) -> float | None:
    """The given value, else the tuned one; on the test split S3 refuses to run untuned."""
    if args.s3_threshold is not None:
        return float(args.s3_threshold)
    tuned = _threshold_file(args)
    if tuned.is_file():
        return float(json.loads(tuned.read_text(encoding="utf-8"))["threshold"])
    return None if args.split == "test" and args.strategy == "s3" else 0.5


def _tune(args: argparse.Namespace, items: list[QuestionItem]) -> int:
    runs = {n: load_runs(args.runs / "dev" / f"{n}.jsonl") for n in ("s1", "s2", "s3")}
    if not all(runs.values()):
        print("tune needs the dev runs of s1, s2 and s3")
        return 1
    dev = [i for i in items if i.split == "dev"]
    tuned = tune_s3(dev, runs["s2"], runs["s1"], runs["s3"])
    text = json.dumps(tuned, indent=2) + "\n"
    _threshold_file(args).write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


def _run(args: argparse.Namespace, items: list[QuestionItem]) -> int:
    if args.split == "test":
        freeze_file = args.items.with_name("test_freeze.json")
        if not freeze_file.is_file():
            print("the test split is not frozen yet (review every item, then `freeze`)")
            return 1
        if json.loads(freeze_file.read_text())["test_sha256"] != test_split_hash(items):
            print("the test split changed since it was frozen")
            return 1
    threshold = _s3_threshold(args)
    if threshold is None:
        print("S3 has no tuned threshold yet (`tune` on the dev runs first)")
        return 1
    tools = McpTools(
        os.environ.get("MCP_SQL_URL", "http://127.0.0.1:8101/mcp"),
        os.environ.get("MCP_DOCS_URL", "http://127.0.0.1:8102/mcp"),
        os.environ.get("COP_INTERNAL_TOKEN"),
    )
    settings = Settings(args.db, strategy=args.strategy, s3_threshold=threshold)
    path = args.runs / args.split / f"{args.strategy}.jsonl"
    try:
        llm = _llm(args.replicate)
        ran = asyncio.run(evaluate(items, llm, tools, settings, path, args.split))
    except (QuotaExceeded, InfrastructureError) as e:
        print(f"stopped: {e}; run the same command again to resume")
        return 1
    print(f"{ran} questions run; {path}")
    return 0


def _score(args: argparse.Namespace, items: list[QuestionItem]) -> int:
    folder = args.runs / args.split
    scored = [i for i in items if i.split == args.split and i.status == "approved"]
    judge = llm_judge(_llm())
    summaries = {
        name: summarise(scored, runs, judge, Prices())
        for name in STRATEGIES
        if (runs := load_runs(folder / f"{name}.jsonl"))
    }
    if not summaries:
        print(f"no runs under {folder}")
        return 1
    text = report(summaries)
    (folder / "summary.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    (folder / "report.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


def _ceiling(args: argparse.Namespace) -> int:
    folder = args.runs / args.split
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    runs = {s: {r["id"]: r for r in load_runs(folder / f"{s}.jsonl")} for s in summary}
    text = ceiling.report(summary, runs)
    (folder / "ceiling.md").write_text(text, encoding="utf-8", newline="\n")
    (folder / "pareto.svg").write_text(
        ceiling.figure(summary, runs), encoding="utf-8", newline="\n"
    )
    print(text)
    return 0


def _agreement(args: argparse.Namespace) -> int:
    folder = args.runs / args.split
    summary_file = folder / "summary.json"
    s5 = {r["id"]: r for r in load_runs(folder / "s5.jsonl")}
    if not (s5 and summary_file.is_file()):
        print(f"agreement needs s5 runs and a scored summary.json under {folder}")
        return 1
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    result = agreement.analyse(summary["s1"]["correct"], s5)
    text = agreement.report(result)
    (folder / "agreement.json").write_text(agreement.dumps(result), encoding="utf-8", newline="\n")
    (folder / "agreement.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


def _synth(args: argparse.Namespace, items: list[QuestionItem]) -> int:
    guard = synth.Guard(items)  # every evaluation question, whatever its review status
    out = args.synth_dir / "candidates.jsonl"
    verdicts = synth.generate(args.db, guard, out, synth.instances())
    print(synth.summary(verdicts))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    items: list[QuestionItem] = load_items(args.items) if args.items.exists() else []
    if args.command == "run":
        if not args.strategy:
            parser.error("run needs --strategy")
        return _run(args, items)
    if args.command == "tune":
        return _tune(args, items)
    if args.command == "score":
        return _score(args, items)
    if args.command == "ceiling":
        return _ceiling(args)
    if args.command == "agreement":
        return _agreement(args)
    if args.command == "synth":
        return _synth(args, items)
    if args.command == "synth-split":
        counts = synth.split_and_audit(args.synth_dir / "candidates.jsonl", args.synth_dir)
        print(json.dumps(counts))
        return 0
    if args.command == "verify":
        problems = verify_gold(connect_readonly(args.db), items)
        print("\n".join(problems) or f"{sum(bool(i.gold_sql) for i in items)} gold answers match")
        return 1 if problems else 0
    if args.command == "freeze":
        print(freeze(items, args.items.with_name("test_freeze.json")))
        return 0

    if args.command == "draft":
        search = DocsSearch(args.rag_url)
        try:
            items = draft_all(_llm(), connect_readonly(args.db), search, items)
        except QuotaExceeded as e:
            print(f"{e}; run again after the quota resets (finished calls are cached)")
            return 1
        save_items(args.items, items)
    elif args.command == "export":
        print(f"{export_sheet(items, args.sheet)} drafts written to {args.sheet}")
    elif args.command == "apply":
        items = apply_sheet(items, args.sheet, connect_readonly(args.db))
        save_items(args.items, items)
    for key, n in sorted(Counter((i.split, i.category, i.status) for i in items).items()):
        print(f"{'/'.join(key):40s}{n:>4d}")
    print(f"missing: {missing_counts(items) or 'nothing'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
