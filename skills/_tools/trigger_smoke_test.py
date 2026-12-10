#!/usr/bin/env python3
"""Keyword-only (BM25) smoke test for skill triggering. No network, no embeddings.

For every skill, its `ask` example should rank the skill in the top 3 among all skills using only
name + description + triggers. This is a lower bound for the production hybrid retriever
(dense + BM25 + RRF, specs/09 section 5) and a quick way to catch vague descriptions.
The real evaluation uses held-out paraphrases in skills/_eval/queries.jsonl (specs/09 section 6).

Usage:  pip install rank_bm25 && python skills/_tools/trigger_smoke_test.py [--min-top3 0.90]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from rank_bm25 import BM25Okapi

ROOT = Path(__file__).resolve().parents[1]
STOP = set("a an the and or of for to in on with by is are be as at this that it from use when you your me my i we our "
           "can how what which do does".split())


def tok(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9^]+", text.lower()) if w not in STOP]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-top3", type=float, default=0.90)
    args = ap.parse_args()
    idx = json.loads((ROOT / "index.json").read_text(encoding="utf-8"))
    docs = [tok(s["name"].replace("-", " ") + " " + s["description"] + " " + " ".join(s["triggers"])) for s in idx]
    bm = BM25Okapi(docs)
    top1 = top3 = 0
    misses = []
    for i, s in enumerate(idx):
        scores = bm.get_scores(tok(s["ask"]))
        order = sorted(range(len(idx)), key=lambda j: -scores[j])
        rank = order.index(i)
        top1 += rank == 0
        top3 += rank < 3
        if rank >= 3:
            misses.append(f"{s['name']} (rank {rank + 1}, top: {idx[order[0]]['name']})")
    n = len(idx)
    print(f"skills={n} top1={top1 / n:.1%} top3={top3 / n:.1%}")
    for m in misses:
        print("  miss:", m)
    return 0 if top3 / n >= args.min_top3 else 1


if __name__ == "__main__":
    sys.exit(main())
