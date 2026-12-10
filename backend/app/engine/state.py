"""HIVE data types (spec 03 section 3)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Domain = Literal["math", "code", "science", "knowledge", "writing", "analysis", "research", "chat", "files", "creative", "planning", "other"]
TaskType = Literal["qa_short", "qa_long", "solve", "generate", "edit", "transform", "plan", "converse"]
AnswerType = Literal["number", "expression", "choice", "code", "short_text", "long_text", "structured", "artifact"]
Verifiability = Literal["exec", "checkable", "judge_only"]
Tier = Literal["T0", "T1", "T2", "T3", "T4", "T5"]
SHORT_TYPES = {"number", "expression", "choice", "short_text", "structured"}


class Usage(BaseModel):
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    usd: float = 0.0
    estimated: bool = False
    latency_ms: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.cached_tokens += other.cached_tokens
        self.output_tokens += other.output_tokens
        self.reasoning_tokens += other.reasoning_tokens
        self.usd += other.usd
        self.estimated = self.estimated or other.estimated
        self.latency_ms += other.latency_ms


class TriageResult(BaseModel):
    domain: Domain = "other"
    task_type: TaskType = "qa_long"
    answer_type: AnswerType = "long_text"
    difficulty: float = Field(0.3, ge=0.0, le=1.0)
    verifiability: Verifiability = "judge_only"
    needs_tools: list[str] = Field(default_factory=list)
    output_kind: Literal["chat", "file", "artifact", "mixed"] = "chat"
    multi_step: bool = False
    time_sensitive: bool = False
    personal: bool = False
    cluster_id: str = "other:long_text"     # local-first clusters: domain:answer_type (embedding k-means in P11)
    language: str = "en"
    confidence: float = 0.5
    source: str = "rules"                   # rules | model | hint

    def label(self) -> str:
        hard = "very hard" if self.difficulty >= 0.85 else "hard" if self.difficulty >= 0.65 else "medium" if self.difficulty >= 0.3 else "easy"
        check = {"exec": "checkable by code", "checkable": "checkable", "judge_only": "judged by reading"}[self.verifiability]
        return f"{self.domain.capitalize()}, {hard}, {check}"


class TierDecision(BaseModel):
    tier: Tier
    value_usd: float
    max_cost_usd: float
    max_latency_s: float
    k_max: int
    first_wave: int
    tau: float
    allow_escalation: bool
    allow_cross_exam: bool
    max_rounds: int = 0
    reason: str = ""


class Arm(BaseModel):
    model: str
    strategy: str = "direct"
    effort: str = "auto"

    @property
    def key(self) -> str:
        return f"{self.model}|{self.strategy}"


class Citation(BaseModel):
    source: str
    quote: str = ""


class Candidate(BaseModel):
    id: str
    model: str
    strategy: str
    effort: str = "auto"
    text: str
    final: str | None = None
    key: str | None = None                  # canonical cluster key
    summary: str = ""
    citations: list[Citation] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    confidence: float | None = None
    phase: Literal["propose", "deliberate", "referee"] = "propose"
    tool_calls: int = 0
    superseded: bool = False                # replaced by its author's cross-examination answer
    finish: str = ""                        # provider finish reason of the last call ("length" = cut off)


class VerifierResult(BaseModel):
    candidate_id: str
    cluster_key: str | None = None
    verifier: str
    group: str
    verdict: Literal["pass", "fail", "abstain"]
    score: float | None = None
    notes: str = ""
    usage: Usage = Field(default_factory=Usage)
    trusted: bool = False


class AnswerCluster(BaseModel):
    key: str
    members: list[str] = Field(default_factory=list)
    preview: str = ""
    log_odds: float = 0.0
    p: float = 0.0


class ActionRecord(BaseModel):
    kind: str
    detail: str = ""
    predicted_gain: float = 0.0
    predicted_cost: float = 0.0
    net: float = 0.0
    actual_cost: float = 0.0
    p_before: float = 0.0
    p_after: float | None = None


class RunState(BaseModel):
    question: str
    triage: TriageResult
    tier: TierDecision
    candidates: dict[str, Candidate] = Field(default_factory=dict)
    clusters: dict[str, AnswerCluster] = Field(default_factory=dict)
    verifications: list[VerifierResult] = Field(default_factory=list)
    p_none: float = 0.0
    spend_usd: float = 0.0
    elapsed_s: float = 0.0
    actions: list[ActionRecord] = Field(default_factory=list)
    done_actions: set[str] = Field(default_factory=set)
    stop_reason: str | None = None
    rounds: int = 0
    rungs: list[str] = Field(default_factory=list)       # specs/22 ladder rungs used, in order

    def top(self) -> list[AnswerCluster]:
        return sorted(self.clusters.values(), key=lambda c: c.p, reverse=True)

    def p_top(self) -> float:
        tops = self.top()
        return tops[0].p if tops else 0.0


class FinalAnswer(BaseModel):
    text: str
    final: str | None
    key: str | None
    p: float
    explanation: str
    stop_reason: str
    candidate_id: str | None
    model: str | None
    tier: Tier
    usage: Usage
    low_confidence: bool = False
    evidence: list[str] = Field(default_factory=list)   # specs/22 accept rule: exec_pass, agree:a+b, trusted:model
    verified: bool = False
    rungs: list[str] = Field(default_factory=list)
