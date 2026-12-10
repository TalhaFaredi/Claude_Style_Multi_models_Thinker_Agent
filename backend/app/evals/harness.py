"""Resumable evaluation runs with one hard spending cap (spec 19 section 4, 20 P12.3).

Results are appended to a JSONL file, one line per (system, item); a rerun skips finished pairs.
Benchmark labels feed router statistics and verifier calibration only for dev-split items (test stays untouched).
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from app.core.costmeter import BudgetExceeded, CostMeter
from app.engine import canonicalize
from app.engine.verifiers.base import record_label
from app.evals import systems
from app.evals.datasets import Item
from app.llm import LLMError
from app.router import stats


def correct(pred: str | None, gold: str, answer_type: str) -> bool:
    return pred is not None and canonicalize.equivalent(pred, gold, answer_type)


def done_pairs(path: Path) -> set[tuple[str, str]]:
    if not path.exists():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
            out.add((d["system"], d["item"]))
        except (ValueError, KeyError):
            continue
    return out


def _learn_from_labels(item: Item, detail: dict) -> None:
    st = detail.get("_state")
    if st is None or item.split != "dev":
        return
    gold_key = canonicalize.canonical_key(item.answer, item.answer_type)
    for c in st.candidates.values():
        if c.phase == "propose":
            ok = correct(c.final, item.answer, item.answer_type)
            stats.record(f"{c.model}|{c.strategy}", st.triage.cluster_id, correct=ok, cost=c.usage.usd, item_id=item.id)
            stats.record(c.model, st.triage.cluster_id, correct=ok, cost=c.usage.usd, item_id=item.id)
    for v in st.verifications:
        if v.cluster_key is not None:
            final = next((st.candidates[m].final for m in st.clusters[v.cluster_key].members), None) if v.cluster_key in st.clusters else None
            right = v.cluster_key == gold_key or (final is not None and correct(final, item.answer, item.answer_type))
            record_label(v.verifier.split(":")[0], st.triage.domain, v.verdict, right)


async def run_one(system: str, item: Item, meter: CostMeter, *, reasoning_budget: int) -> systems.SystemResult:
    """Systems of specs/19 and specs/22 section 3.7."""
    if system == "ladder-open":
        return await systems.run_hive(item, meter, mode="auto", open_only=True)
    if system == "ladder-max":
        return await systems.run_hive(item, meter, mode="auto", open_only=False)
    if system.startswith("hive-open"):                        # the v4 crowd, kept as the ablation
        return await systems.run_hive(item, meter, mode="auto", open_only=True, ladder=False)
    if system == "hive-max":
        return await systems.run_hive(item, meter, mode="auto", open_only=False, ladder=False)
    if system.startswith("hive-deep"):
        return await systems.run_hive(item, meter, mode="deep", open_only=True)
    if system.startswith("cascade:"):
        cheap, specialist = system.split(":", 1)[1].split(">", 1)
        return await systems.run_cascade(cheap, specialist, item, meter, reasoning_budget=reasoning_budget)
    if system.startswith("sc3:"):
        return await systems.run_self_consistency(system.split(":", 1)[1], item, meter, k=3, reasoning_budget=reasoning_budget)
    if system.startswith("single:"):
        return await systems.run_single(system.split(":", 1)[1], item, meter, reasoning_budget=reasoning_budget)
    raise ValueError(f"unknown system {system}")


async def run_eval(items: list[Item], system_names: list[str], *, out: Path, max_usd: float, concurrency: int = 4,
                   reasoning_budget: int = 8000, per_item_usd: float = 0.6, freeze_learning: bool = True) -> dict:
    """freeze_learning (specs/22 3.7, default on): nothing the router learns changes during the run."""
    snapshot = stats.snapshot_hash()
    saved, stats.FROZEN = stats.FROZEN, freeze_learning or stats.FROZEN
    try:
        result = await _run_eval(items, system_names, out=out, max_usd=max_usd, concurrency=concurrency,
                                 reasoning_budget=reasoning_budget, per_item_usd=per_item_usd)
    finally:
        stats.FROZEN = saved
    return {**result, "arm_stats_hash": snapshot, "learning_frozen": freeze_learning}


async def _run_eval(items: list[Item], system_names: list[str], *, out: Path, max_usd: float, concurrency: int,
                    reasoning_budget: int, per_item_usd: float) -> dict:
    """Runs every (system, item) pair not yet in `out`, until max_usd is reached. Returns a short status."""
    meter = CostMeter(budget=max_usd)
    finished = done_pairs(out)
    todo = [(s, i) for i in items for s in system_names if (s, i.id) not in finished]
    sem = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()
    stopped = {"budget": False}
    out.parent.mkdir(parents=True, exist_ok=True)

    async def one(system: str, item: Item) -> None:
        async with sem:
            if stopped["budget"] or meter.remaining < per_item_usd * 0.25:
                stopped["budget"] = True
                return
            item_meter = CostMeter(budget=min(per_item_usd, meter.remaining))
            t0 = time.monotonic()
            error = None
            try:
                res = await run_one(system, item, item_meter, reasoning_budget=reasoning_budget)
            except BudgetExceeded:
                res, error = systems.SystemResult(None, item_meter.usd, time.monotonic() - t0, item_meter.calls, item_meter.out_tokens), "item budget"
            except LLMError as e:
                res, error = systems.SystemResult(None, item_meter.usd, time.monotonic() - t0, item_meter.calls, item_meter.out_tokens), str(e)[:200]
            meter.add(f"eval:{system}", item_meter.usd, item_meter.in_tokens, item_meter.out_tokens, estimated=bool(item_meter.estimated_calls))
            ok = correct(res.final, item.answer, item.answer_type)
            if (system.startswith("hive") or system.startswith("ladder")) and error is None and not stats.FROZEN:
                _learn_from_labels(item, res.detail)
            row = {"system": system, "item": item.id, "suite": item.suite, "split": item.split, "gold": item.answer, "pred": res.final,
                   "correct": ok, "usd": round(res.usd, 6), "seconds": round(res.seconds, 1), "calls": res.calls, "tokens_out": res.tokens_out,
                   "estimated_cost": res.estimated, "error": error, "detail": {k: v for k, v in res.detail.items() if not k.startswith("_")}}
            async with lock:
                with out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            mark = "ok " if ok else "-- "
            print(f"{mark}{system:42s} {item.id:12s} pred={str(res.final)[:24]:24s} gold={item.answer[:16]:16s} ${res.usd:.4f} "
                  f"{res.seconds:5.0f}s total=${meter.usd:.3f}" + (f" ERROR {error}" if error else ""), flush=True)

    await asyncio.gather(*(one(s, i) for s, i in todo))
    return {"ran": len(todo), "spent_usd": round(meter.usd, 4), "stopped_at_budget": stopped["budget"]}
