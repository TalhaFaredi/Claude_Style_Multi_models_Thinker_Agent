"""Typed HIVE configuration (spec 20 P0.2): `config/hive.yaml`, `config/roles.yaml`, `config/models.overlay.yaml`.

The YAML files are the single source of every tunable number. Invalid files fail at load time with a clear error.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import REPO_ROOT, env

CONFIG_DIR = Path(env("HIVE_CONFIG_DIR", default=str(REPO_ROOT / "config")))
TierName = Literal["T0", "T1", "T2", "T3", "T4", "T5"]


class _Loose(BaseModel):
    model_config = ConfigDict(extra="allow")


class TierCfg(_Loose):
    k_max: int = 1
    first_wave: int = 1
    tau: float = 0.8
    max_cost_usd: float = 0.01
    max_latency_s: float = 60
    cross_exam: bool = False
    max_rounds: int = 0
    referee: bool = False
    escalate_to: str | None = None


class ValueCfg(BaseModel):
    fast: float
    auto_base: float
    auto_per_difficulty: float
    think: float
    deep: float
    agent_task: float


class AutoPolicy(BaseModel):
    t1_max_difficulty: float
    t2_max_difficulty: float
    t3_max_difficulty: float
    t1_upgrade_if_exec: bool = True


class TeamCfg(BaseModel):
    delta_quality: float = 0.05
    require_vendor_diversity: bool = True
    cold_start_arms: int = 3
    exploration_share: float = 0.05


class ReadoutCfg(BaseModel):
    kappa_shrink: float = 0.7
    pairwise_judge_margin: float = 0.15
    none_prior_log_odds: float = 0.0
    cross_exam_min_cluster_p: float = 0.20
    collision: dict[str, float] = Field(default_factory=lambda: {"number": 0.2, "expression": 0.2, "choice": 0.35, "short_text": 0.3, "structured": 0.3})
    same_family_agreement_factor: float = 0.5


class VerifierRates(BaseModel):
    tpr: float
    fpr: float


class VerifiersCfg(_Loose):
    trust_after_labeled: int = 50
    default_tpr: float = 0.70
    default_fpr: float = 0.30
    exec_default_tpr: float = 0.95
    exec_default_fpr: float = 0.05
    by_id: dict[str, VerifierRates] = Field(default_factory=dict)


class ReasoningCfg(BaseModel):
    default_budget_tokens: dict[str, int]
    answer_reserve: dict[str, int]
    empty_answer_retry_factor: float = 0.5
    quirk_ttl_hours: int = 24


class BusCfg(BaseModel):
    mode: Literal["off", "evidence", "full"] = "evidence"
    max_notes_per_delivery: int = 3
    max_tokens_per_delivery: int = 160
    max_tokens_per_agent_run: int = 600
    min_score: float = 0.35
    stop_grace_seconds: float = 10


class AcceptCfg(BaseModel):
    trusted_single_min_bound: float = 0.95
    cross_family: bool = True


class LadderCfg(BaseModel):
    enabled_for: list[str] = Field(default_factory=lambda: ["fast", "auto", "think", "deep"])
    answer_types: list[str] = Field(default_factory=lambda: ["number", "expression", "choice", "short_text"])
    r1_max_output_tokens: int = 9000
    accept: AcceptCfg = Field(default_factory=AcceptCfg)
    escalate_on: list[str] = Field(default_factory=lambda: ["empty", "check_fail", "disagree", "no_evidence"])
    same_model_retries: int = 0
    audit_check_share: float = 0.2


class SkillsCfg(BaseModel):
    enabled: bool = True
    shortlist_k: int = 8
    preload_min_score: float = 0.75
    preload_margin: float = 0.10
    max_active: int = 2
    max_body_tokens: int = 4000


class HiveConfig(_Loose):
    version: int
    value_usd: ValueCfg
    tier_policy: dict
    tiers: dict[str, TierCfg]
    team: TeamCfg
    readout: ReadoutCfg
    verifiers: VerifiersCfg
    reasoning: ReasoningCfg
    bus: BusCfg
    ladder: LadderCfg = Field(default_factory=LadderCfg)
    skills: SkillsCfg = Field(default_factory=SkillsCfg)

    @property
    def auto(self) -> AutoPolicy:
        return AutoPolicy(**self.tier_policy["auto"])

    def tier(self, name: str) -> TierCfg:
        return self.tiers.get(name, TierCfg())


def _read(name: str) -> dict:
    path = CONFIG_DIR / name
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise RuntimeError(f"HIVE config file missing: {path}") from e
    except yaml.YAMLError as e:
        raise RuntimeError(f"HIVE config file is not valid YAML: {path}: {e}") from e
    if not isinstance(data, dict):
        raise RuntimeError(f"HIVE config file must contain a mapping: {path}")
    return data


@lru_cache(maxsize=1)
def hive() -> HiveConfig:
    return HiveConfig(**_read("hive.yaml"))


@lru_cache(maxsize=1)
def roles() -> dict:
    return _read("roles.yaml")["roles"]


@lru_cache(maxsize=1)
def ladder_roles() -> dict:
    """specs/22: {"solver_order": {cluster_or_domain: [models]}, "specialist": {"max": [...], "open": [...]}}."""
    data = _read("roles.yaml")
    return {"solver_order": data.get("solver_order") or {}, "specialist": data.get("specialist") or {}}


@lru_cache(maxsize=1)
def overlay() -> dict:
    data = _read("models.overlay.yaml")
    return {"families": data.get("families") or {}, "models": data.get("models") or {},
            "quirks": data.get("quirks") or {}, "deprecated": data.get("deprecated_slugs") or {}}


def reload() -> None:
    """Re-read the YAML files (tests and admin edits)."""
    hive.cache_clear()
    roles.cache_clear()
    ladder_roles.cache_clear()
    overlay.cache_clear()


_VENDOR_PREFIX_FAMILY = {
    "anthropic": "anthropic", "openai": "openai", "google": "google", "deepseek": "deepseek", "moonshotai": "moonshot",
    "z-ai": "zhipu", "qwen": "qwen", "minimax": "minimax", "xiaomi": "xiaomi", "meta-llama": "meta", "mistralai": "mistral",
    "amazon": "amazon", "tencent": "tencent", "nvidia": "nvidia", "x-ai": "xai",
}


def family_of(model_id: str) -> str:
    """Model family for judge independence (05 section 1). Overlay first, then the slug's vendor prefix."""
    entry = overlay()["models"].get(model_id) or {}
    if entry.get("family"):
        return str(entry["family"])
    prefix = model_id.removeprefix("nim:").split("/", 1)[0]
    return _VENDOR_PREFIX_FAMILY.get(prefix, prefix)


def model_overlay(model_id: str) -> dict:
    return dict(overlay()["models"].get(model_id) or {})
