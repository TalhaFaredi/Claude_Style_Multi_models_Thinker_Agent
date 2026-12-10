r"""Compare HIVE with single models on a frozen benchmark suite (spec 19).

Run from backend/ with the virtualenv. Results append to a JSONL file; rerunning resumes.

    .venv\Scripts\python.exe scripts\run_eval.py --suite aime2026 --limit 10 --max-usd 4 \
        --systems hive-open single:deepseek/deepseek-v4.1-flash-1017 single:anthropic/claude-sonnet-5.5 single:openai/gpt-6.1-sol
    .venv\Scripts\python.exe scripts\run_eval.py --report eval-results\aime2026.jsonl --reference hive-open

--dry-run prints the item list and an upper-bound price per system from live catalog prices, without model calls.
Set DATA_DIR to a scratch folder so eval runs do not write into the app's chat database.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import llm  # noqa: E402
from app.evals import datasets, harness, report  # noqa: E402


def upper_bound(system: str, items: int, reasoning_budget: int) -> float:
    if system.startswith(("single:", "sc3:")):
        info = llm.registry.get(system.split(":", 1)[1])
        return items * info.call_cost(1200, reasoning_budget + 1500) * (3 if system.startswith("sc3:") else 1)
    if system.startswith("cascade:"):
        return sum(items * llm.registry.get(m).call_cost(1200, reasoning_budget + 1500) for m in system.split(":", 1)[1].split(">"))
    return items * 0.6   # HIVE: the per-item cap (it usually spends far less)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="aime2026")
    ap.add_argument("--split", choices=["dev", "test", "all"], default="all")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--systems", nargs="*", default=["hive-open"])
    ap.add_argument("--max-usd", type=float, default=1.0)
    ap.add_argument("--per-item-usd", type=float, default=0.6)
    ap.add_argument("--reasoning-budget", type=int, default=8000)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--out", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--learn", action="store_true", help="let the router learn during the run (default: frozen, specs/22 3.7)")
    ap.add_argument("--report", default="")
    ap.add_argument("--reference", default="hive-open")
    a = ap.parse_args()

    if a.report:
        rows = report.load(Path(a.report))
        summary = report.summarize(rows, reference=a.reference)
        md = report.markdown(summary, title=f"Evaluation: {Path(a.report).stem}", reference=a.reference)
        Path(a.report).with_suffix(".md").write_text(md, encoding="utf-8")
        Path(a.report).with_suffix(".summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(md)
        return

    await llm.registry.load()
    items = datasets.load(a.suite, split=None if a.split == "all" else a.split)[a.offset:]
    if a.limit:
        items = items[: a.limit]
    for s in a.systems:
        if s.startswith(("single:", "sc3:")):
            info = llm.registry.get(s.split(":", 1)[1])
            if not (info.available and info.price_known):
                raise SystemExit(f"{s}: model unavailable or price unknown ({info.why_unavailable})")
    print(f"{len(items)} items from {a.suite} ({a.split}); systems: {', '.join(a.systems)}")
    for s in a.systems:
        print(f"  {s:50s} upper bound about ${upper_bound(s, len(items), a.reasoning_budget):.2f}")
    if a.dry_run:
        return
    out = Path(a.out or f"eval-results/{a.suite}.jsonl")
    status = await harness.run_eval(items, a.systems, out=out, max_usd=a.max_usd, concurrency=a.concurrency,
                                    reasoning_budget=a.reasoning_budget, per_item_usd=a.per_item_usd, freeze_learning=not a.learn)
    print(json.dumps(status))
    await llm.close_client()


if __name__ == "__main__":
    asyncio.run(main())
