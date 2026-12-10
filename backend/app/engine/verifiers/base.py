"""Verifier rates and evidence units (spec 03 section 4.5 rule 4, 04 M6).

a = P(pass | answer right), b = P(pass | answer wrong). Measured per (verifier, domain) in verifier_calibration;
until 50 labeled cases exist the configured defaults apply and only exec-type groups are trusted for stopping.
"""
from __future__ import annotations

import math

from app.core import db, hiveconfig

EXEC_GROUPS = {"exec", "crossexam_exec"}


def rates(verifier: str, domain: str) -> tuple[float, float, bool]:
    """(a, b, trusted). verifier is the id without the model suffix (exec_math, judge_pairwise, format, ...)."""
    cfg = hiveconfig.hive().verifiers
    row = db.one("SELECT tp, fn, fp, tn FROM verifier_calibration WHERE verifier=? AND domain=?", (verifier, domain))
    if row and row["tp"] + row["fn"] + row["fp"] + row["tn"] >= cfg.trust_after_labeled:
        a = (row["tp"] + 1) / (row["tp"] + row["fn"] + 2)
        b = (row["fp"] + 1) / (row["fp"] + row["tn"] + 2)
        return a, b, True
    if verifier in cfg.by_id:
        r = cfg.by_id[verifier]
        return r.tpr, r.fpr, verifier in ("exec_math", "crossexam_exec")
    if verifier.startswith("exec"):
        return cfg.exec_default_tpr, cfg.exec_default_fpr, True
    return cfg.default_tpr, cfg.default_fpr, False


def llr(verdict: str, a: float, b: float) -> float:
    """ln(a/b) for pass, ln((1-a)/(1-b)) for fail, 0 for abstain."""
    a = min(max(a, 1e-4), 1 - 1e-4)
    b = min(max(b, 1e-4), 1 - 1e-4)
    if verdict == "pass":
        return math.log(a / b)
    if verdict == "fail":
        return math.log((1 - a) / (1 - b))
    return 0.0


def record_label(verifier: str, domain: str, verdict: str, correct: bool) -> None:
    """Calibration counts from labeled runs (benchmarks): pass on a correct answer is a true positive."""
    from app.router import stats
    if verdict == "abstain" or stats.FROZEN:
        return
    col = {("pass", True): "tp", ("fail", True): "fn", ("pass", False): "fp", ("fail", False): "tn"}[(verdict, correct)]
    db.run(f"INSERT INTO verifier_calibration(verifier,domain,{col},updated) VALUES(?,?,1,?) "
           f"ON CONFLICT(verifier,domain) DO UPDATE SET {col}={col}+1, updated=excluded.updated", (verifier, domain, db.now()))
