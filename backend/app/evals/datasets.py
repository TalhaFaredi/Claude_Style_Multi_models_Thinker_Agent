"""Frozen benchmark suites (spec 19 section 2): JSONL files checked against manifest.json hashes."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"


@dataclass(frozen=True)
class Item:
    id: str
    problem: str
    answer: str
    answer_type: str
    suite: str

    @property
    def split(self) -> str:
        """Deterministic 30% dev / 70% test split by id hash (19 section 2)."""
        return "dev" if int(hashlib.sha256(self.id.encode()).hexdigest(), 16) % 10 < 3 else "test"


def manifest() -> dict:
    return json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))


def load(suite: str, *, split: str | None = None) -> list[Item]:
    meta = manifest()["suites"].get(suite)
    if not meta:
        raise KeyError(f"unknown suite {suite}; known: {', '.join(manifest()['suites'])}")
    body = (DATA / meta["file"]).read_bytes()
    if hashlib.sha256(body).hexdigest() != meta["sha256"]:
        raise ValueError(f"suite {suite} does not match its manifest hash (the frozen data changed)")
    items = [Item(d["id"], d["problem"], d["answer"], d["answer_type"], suite) for d in map(json.loads, body.decode("utf-8").splitlines()) if d]
    return [i for i in items if split is None or i.split == split]
