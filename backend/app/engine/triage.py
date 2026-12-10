"""Triage (spec 03 section 4.1): what kind of question, how hard, can a machine check the answer.

1. Rules pass (free).  2. Small model only when the rules are not confident (prompts/hive/triage.md).
3. Combine. The embedding k-NN pass over labeled exemplars arrives with the clustering job (P11); until then
the cluster is "domain:answer_type" and the formula's cluster-prior term is replaced by the rule features.
"""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass, field

from app import llm, prompts
from app.core import hiveconfig
from app.engine.state import TriageResult

_CODE = re.compile(r"```|\bdef \w+\(|\bclass \w+[:(]|\bfunction\s+\w+\(|#include|\bpublic static\b|=>|\bimport \w+", re.I)
_CODE_ASK = re.compile(r"\b(write|implement|fix|debug|refactor)\b.{0,40}\b(code|function|program|script|class|bug|test|api)\b", re.I)
_MATH = re.compile(r"\\frac|\\sum|\\int|\\sqrt|\$[^$]+\$|\b(integral|derivative|equation|prime|probability|remainder|modulo|polynomial|"
                   r"triangle|circle|sequence|digits?|integers?|real numbers?|solve for|how many|compute|evaluate|find the (value|number|sum|"
                   r"area|least|greatest|smallest|largest))\b|[0-9]\s*[\^*/+=-]\s*[0-9(x]", re.I)
_CHOICE = re.compile(r"(?:^|\n)\s*\(?[A-E][).:]\s+\S.*(?:\n\s*\(?[B-E][).:]\s+\S.*){1,}", re.M)
_TIME = re.compile(r"\b(latest|today|current(ly)?|this (week|month|year)|news|price of|stock|weather|who is the (ceo|president)|20(2[6-9]))\b", re.I)
_ARTIFACT = re.compile(r"\b(make|create|build|generate|write)\b.{0,30}\b(pdf|slides?|deck|presentation|pptx|spreadsheet|xlsx|excel|"
                       r"docx|word document|report|web ?page|website|app|dashboard|chart|diagram)\b", re.I)
_CHAT = re.compile(r"^\s*(hi|hello|hey|thanks|thank you|good (morning|evening|night)|how are you)\b[\s!.?]*$", re.I)
_WRITE = re.compile(r"\b(write|draft|rewrite|edit|summari[sz]e|email|essay|poem|story|letter|blog|translate)\b", re.I)
_PROOF = re.compile(r"\b(prove|proof|show that)\b", re.I)


@dataclass
class RuleFeatures:
    domain: str = "other"
    answer_type: str = "long_text"
    verifiability: str = "judge_only"
    task_type: str = "qa_long"
    output_kind: str = "chat"
    time_sensitive: bool = False
    feature_difficulty: float = 0.3
    confidence: float = 0.4
    needs_tools: list[str] = field(default_factory=list)


def rule_features(text: str, has_files: bool = False) -> RuleFeatures:
    t = text.strip()
    f = RuleFeatures(time_sensitive=bool(_TIME.search(t)))
    words = len(t.split())
    parts = len(re.findall(r"\?|\n\s*\(?[a-d0-9][).]\s", t))
    f.feature_difficulty = min(1.0, 0.15 + 0.0025 * words + 0.08 * max(0, parts - 1) + (0.25 if _PROOF.search(t) else 0))
    if _CHAT.match(t):
        f.domain, f.answer_type, f.task_type, f.confidence, f.feature_difficulty = "chat", "short_text", "converse", 0.95, 0.05
    elif _ARTIFACT.search(t):
        f.domain, f.answer_type, f.task_type, f.output_kind, f.confidence = "writing", "artifact", "generate", "artifact", 0.75
    elif _CODE.search(t) or _CODE_ASK.search(t):
        f.domain, f.answer_type, f.task_type, f.verifiability, f.confidence = "code", "code", "generate", "exec", 0.7
    elif _CHOICE.search(t):
        f.domain, f.answer_type, f.task_type, f.verifiability, f.confidence = "science", "choice", "solve", "checkable", 0.75
    elif _MATH.search(t) and not _WRITE.search(t):
        f.domain, f.answer_type, f.task_type, f.verifiability, f.confidence = "math", "number", "solve", "exec", 0.6
        f.feature_difficulty = max(f.feature_difficulty, 0.35)
    elif has_files:
        f.domain, f.task_type, f.confidence = "files", "qa_long", 0.6
    elif _WRITE.search(t):
        f.domain, f.task_type, f.confidence = "writing", "generate", 0.6
    if f.time_sensitive:
        f.needs_tools.append("web_search")
        f.confidence = min(f.confidence, 0.6)
    if f.verifiability == "exec":
        f.needs_tools.append("code_exec")
    return f


_CACHE: "OrderedDict[str, TriageResult]" = OrderedDict()


def triage_model(open_only: bool = False) -> str | None:
    """First usable model of the triage role (roles.yaml primary, then fallbacks)."""
    from app.router.pool import role_model
    return role_model("triage", open_only=open_only)


def _clip(x: float) -> float:
    return max(0.0, min(1.0, x))


async def triage(text: str, *, has_files: bool = False, has_history: bool = False, ctx: llm.CallContext | None = None,
                 hints: dict | None = None, use_model: bool = True, open_only: bool = False) -> TriageResult:
    """hints: fields known from outside (an eval suite states the answer format), applied after the combine."""
    key = hashlib.sha256(f"{text}|{has_files}|{has_history}|{sorted((hints or {}).items())}".encode()).hexdigest()
    cacheable = not has_files and not has_history
    if cacheable and key in _CACHE:
        return _CACHE[key].model_copy()
    f = rule_features(text, has_files)
    result = TriageResult(domain=f.domain, task_type=f.task_type, answer_type=f.answer_type, difficulty=_clip(f.feature_difficulty),
                          verifiability=f.verifiability, needs_tools=f.needs_tools, output_kind=f.output_kind,
                          time_sensitive=f.time_sensitive, personal=has_files, confidence=f.confidence, source="rules")
    model = triage_model(open_only) if use_model and f.confidence < 0.7 else None
    if model:
        hint = f"domain~{f.domain}, answer~{f.answer_type}" + (", time-sensitive" if f.time_sensitive else "")
        system = prompts.render("hive/triage", has_files=str(has_files).lower(), has_history=str(has_history).lower(), rule_hints=hint)
        try:
            data, _ = await llm.ask_json(model, system, text[:6000], stage="hive:triage", ctx=ctx, max_tokens=160)
        except llm.LLMError:
            data = None
        if isinstance(data, dict):
            try:
                rated = float(data.get("difficulty", f.feature_difficulty))
                merged = {**result.model_dump(), **{k: v for k, v in data.items() if k in TriageResult.model_fields}}
                merged["difficulty"] = _clip(0.6 * _clip(rated) + 0.4 * f.feature_difficulty)
                merged["needs_tools"] = sorted(set(merged.get("needs_tools") or []) | set(f.needs_tools))
                merged["personal"], merged["confidence"], merged["source"] = has_files, 0.8, "model"
                result = TriageResult(**merged)
            except (TypeError, ValueError):
                pass   # a malformed model answer keeps the rule result
    if hints:
        result = TriageResult(**{**result.model_dump(), **hints, "source": "hint" if result.source == "rules" else result.source})
    result.cluster_id = f"{result.domain}:{result.answer_type}"
    if cacheable:
        _CACHE[key] = result.model_copy()
        while len(_CACHE) > 2000:
            _CACHE.popitem(last=False)
    return result
