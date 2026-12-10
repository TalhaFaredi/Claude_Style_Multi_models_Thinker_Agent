"""The v4 skill library (specs/09): 319 SKILL.md files under <repo>/skills/library, indexed by skills/index.json.

Selection (09 section 5): a shortlist of up to 8 skills (name + one line) goes into layer L5; the model loads a body
with load_skill when one fits. A clear winner is preloaded. Local-first retrieval: BM25 over name, description,
triggers and the example request, plus a trigger-phrase boost and a category boost from triage (the dense half of
the spec's hybrid retrieval arrives with embeddings, P2.5). At most 2 skills and 4,000 body tokens per agent.

Skills are files in this repository and are treated as instructions only because they are reviewed here;
user-uploaded skills (09 section 7) are a later phase.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core import hiveconfig
from app.core.config import REPO_ROOT, env
from app.core.tokens import estimate_tokens

ROOT = Path(env("SKILLS_DIR", default=str(REPO_ROOT / "skills")))
_WORD = re.compile(r"[a-z0-9]+")
_FRONT = re.compile(r"^---\n.*?\n---\n(<!--.*?-->\n)?", re.S)
DOMAIN_CATEGORIES = {
    "math": {"math", "reasoning"}, "science": {"science", "reasoning"}, "code": {"coding", "stacks", "engineering"},
    "analysis": {"data", "reasoning"}, "research": {"research"}, "writing": {"writing", "communication"},
    "files": {"files", "documents"}, "planning": {"agent-ops", "productivity"}, "knowledge": {"research", "reasoning"},
}
OUTPUT_SKILLS = {"pdf": "pdf-report", "docx": "docx-document", "pptx": "pptx-presentation", "xlsx": "xlsx-spreadsheet"}


@dataclass(frozen=True)
class SkillCard:
    name: str
    category: str
    description: str
    roles: tuple[str, ...]
    tools: tuple[str, ...]
    tier_hint: str
    path: str
    score: float = 0.0
    trigger_hit: bool = False

    def line(self) -> str:
        return f"- {self.name}: {self.description.split('. Use')[0][:160]}"


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


@lru_cache(maxsize=1)
def index() -> tuple[list[SkillCard], list[list[str]], list[list[str]]]:
    """(cards, BM25 documents, trigger phrases). Empty when the library is not installed."""
    path = ROOT / "index.json"
    if not path.exists():
        return [], [], []
    entries = json.loads(path.read_text(encoding="utf-8"))
    cards = [SkillCard(e["name"], e["category"], e["description"], tuple(str(e.get("roles", "")).split()), tuple(e.get("tools") or []),
                       str(e.get("tier_hint", "T2")), e["path"]) for e in entries]
    docs = [_tokens(" ".join([e["name"].replace("-", " "), e["description"], " ".join(e.get("triggers") or []), e.get("ask", "")]))
            for e in entries]
    triggers = [[t.lower() for t in (e.get("triggers") or [])] for e in entries]
    return cards, docs, triggers


@lru_cache(maxsize=1)
def _bm25():
    from rank_bm25 import BM25Okapi
    _, docs, _ = index()
    return BM25Okapi(docs) if docs else None


def shortlist(query: str, *, role: str = "proposer", domain: str | None = None, output_kind: str | None = None,
              k: int | None = None) -> list[SkillCard]:
    cards, _, triggers = index()
    bm = _bm25()
    if not cards or bm is None or not query.strip():
        return []
    k = k or hiveconfig.hive().skills.shortlist_k
    raw = bm.get_scores(_tokens(query))
    top = max(raw) or 1.0
    q = query.lower()
    boosted_cats = DOMAIN_CATEGORIES.get(domain or "", set())
    scored = []
    for i, c in enumerate(cards):
        if c.roles and role not in c.roles:
            continue
        s = float(raw[i] / top)
        hit = any(t and t in q for t in triggers[i])
        if hit:
            s += 0.25
        if c.category in boosted_cats:
            s *= 1.15
        if output_kind and OUTPUT_SKILLS.get(output_kind) == c.name:
            s += 0.5
        if s > 0.05:
            scored.append((s, hit, i))
    scored.sort(reverse=True)
    return [SkillCard(**{**cards[i].__dict__, "score": round(s, 4), "trigger_hit": hit}) for s, hit, i in scored[:k]]


def should_preload(cards: list[SkillCard]) -> SkillCard | None:
    """Preload the top skill when one of its trigger phrases is in the request and it is clearly ahead of the second
    (saves one tool turn). Keyword overlap alone never preloads: a wrong preload costs tokens and can mislead."""
    cfg = hiveconfig.hive().skills
    if not cards or not cards[0].trigger_hit:
        return None
    top = cards[0].score / 1.4   # normalized to roughly 0..1 (BM25 1.0 + trigger 0.25, times the category boost)
    second = cards[1].score / 1.4 if len(cards) > 1 else 0.0
    return cards[0] if top >= cfg.preload_min_score and top - second >= cfg.preload_margin else None


def card(name: str) -> SkillCard | None:
    return next((c for c in index()[0] if c.name == name), None)


def body(name: str) -> str | None:
    """SKILL.md without its front matter, or None for an unknown name (never a path from the model)."""
    c = card(name)
    if c is None:
        return None
    path = (ROOT / c.path).resolve()
    if ROOT.resolve() not in path.parents or not path.exists():
        return None
    return _FRONT.sub("", path.read_text(encoding="utf-8"), count=1).strip()


def search(query: str, k: int = 5) -> list[SkillCard]:
    return shortlist(query, role="worker", k=k) or shortlist(query, role="proposer", k=k)


def resource(name: str, rel: str) -> str | None:
    """A file inside a skill folder; paths that leave the folder are refused."""
    c = card(name)
    if c is None or not rel or rel.startswith(("/", "\\")):
        return None
    folder = (ROOT / c.path).resolve().parent
    target = (folder / rel).resolve()
    if folder not in target.parents or not target.is_file():
        return None
    return target.read_text(encoding="utf-8", errors="replace")[:20000]


class ActiveSkills:
    """Per-agent limit: at most max_active skills and max_body_tokens of bodies (09 section 5 rule 4)."""

    def __init__(self) -> None:
        self.loaded: dict[str, int] = {}

    def load(self, name: str) -> str:
        cfg = hiveconfig.hive().skills
        if name in self.loaded:
            return f"Skill {name} is already loaded."
        text = body(name)
        if text is None:
            return f"No skill named {name}. Use search_skills to find one."
        tokens = estimate_tokens(text)
        if len(self.loaded) >= cfg.max_active:
            return f"Warning: {cfg.max_active} skills are already active ({', '.join(self.loaded)}). Finish with them; no more can be loaded."
        if sum(self.loaded.values()) + tokens > cfg.max_body_tokens:
            return "Warning: loading this skill would pass the skill token budget. Continue with the active skills."
        self.loaded[name] = tokens
        return f'<active_skill name="{name}">\n{text}\n</active_skill>'
