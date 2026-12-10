"""Replay simple escalation policies on answers that were already recorded (no API calls, no cost).

Usage:
    python scripts/replay_ladder.py eval-results/aime2026-final.jsonl
    python scripts/replay_ladder.py eval-results/aime2026-final.jsonl --cheap deepseek/deepseek-v4.1-flash-1017 \
        --specialist openai/gpt-6.1-sol --hive hive-open-v3

What it prints (markdown):
    1. Every recorded system as it ran (solved, $ per item).
    2. "cheap first, specialist when the cheap answer is empty": the cheap model's recorded answer is used unless it
       gave no answer (pred is null, usually finish = length); then the specialist's recorded answer and cost are added.
    3. Coverage: problems that the cheap model OR the HIVE run got right (how many answers the team "knew").

The replay is in-sample: it only shows what a rule would have done on these exact recorded answers. Confirm any rule
on a held-out suite with a frozen engine before claiming it.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict


def load(path: str) -> dict[str, dict[str, dict]]:
    by_system: dict[str, dict[str, dict]] = defaultdict(dict)
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                row = json.loads(line)
                by_system[row["system"]][row["item"]] = row
    return by_system


def empty(row: dict) -> bool:
    return row.get("pred") in (None, "")


def cascade(cheap: dict[str, dict], specialist: dict[str, dict], items: list[str]) -> tuple[int, float, list[str]]:
    solved, usd, escalated = 0, 0.0, []
    for item in items:
        first = cheap[item]
        usd += first["usd"]
        if empty(first):
            second = specialist[item]
            usd += second["usd"]
            solved += bool(second["correct"])
            escalated.append(item)
        else:
            solved += bool(first["correct"])
    return solved, usd, escalated


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--cheap", default="deepseek/deepseek-v4.1-flash-1017")
    ap.add_argument("--specialist", action="append", default=None,
                    help="Model slug (read as 'single:<slug>') or a full system name such as hive-open-v3. Repeatable. "
                         "Default: openai/gpt-6.1-sol and the HIVE run.")
    ap.add_argument("--hive", default=None, help="HIVE system name in the file (default: the first one starting with 'hive')")
    args = ap.parse_args()

    data = load(args.results)
    cheap_name = f"single:{args.cheap}"
    hive_name = args.hive or next((s for s in data if s.startswith("hive")), None)
    specialists = args.specialist or ["openai/gpt-6.1-sol"] + ([hive_name] if hive_name else [])
    items = sorted(set.intersection(*(set(rows) for rows in data.values())))
    n = len(items)

    print(f"Problems compared: {n}\n")
    print("| Policy | Solved | $ per problem | Escalated |")
    print("|---|---|---|---|")
    for name in sorted(data, key=lambda s: -sum(bool(data[s][i]["correct"]) for i in items)):
        solved = sum(bool(data[name][i]["correct"]) for i in items)
        usd = sum(data[name][i]["usd"] for i in items)
        print(f"| {name} (as recorded) | {solved}/{n} | {usd / n:.4f} | |")
    for spec in specialists:
        spec_name = spec if spec in data else f"single:{spec}"
        solved, usd, esc = cascade(data[cheap_name], data[spec_name], items)
        short = ", ".join(i.rsplit("-", 1)[-1] for i in esc)
        print(f"| cheap first, {spec_name} when empty | {solved}/{n} | {usd / n:.4f} | {len(esc)} ({short}) |")

    if hive_name:
        union = sum(bool(data[cheap_name][i]["correct"] or data[hive_name][i]["correct"]) for i in items)
        print(f"\nCoverage: {args.cheap} or {hive_name} got {union}/{n} right.")


if __name__ == "__main__":
    main()
