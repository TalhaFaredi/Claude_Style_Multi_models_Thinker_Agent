"""Proposer role cards from prompt files (spec 03 section 4.3): strategy + output contract + phase rule + effort hint."""
from __future__ import annotations

from app import prompts
from app.engine.state import TriageResult

ANSWER_FORMAT = {
    "number": "a single number in simplest exact form (an integer, a fraction such as 3/4, or a decimal), with no units or words",
    "expression": "a single simplified mathematical expression in plain text, for example (x+1)^2/2",
    "choice": "the single option letter, for example B",
    "short_text": "a short phrase of at most 10 words",
    "structured": "valid JSON",
}
LENGTH_TARGET = {"qa_long": "250 words", "generate": "the length the user asked for, or about 400 words"}


def answer_format(triage: TriageResult, hints: dict | None = None) -> str:
    return (hints or {}).get("answer_format") or ANSWER_FORMAT.get(triage.answer_type, "a short phrase")


def output_contract(triage: TriageResult, hints: dict | None = None) -> str:
    t = triage.answer_type
    if t == "code":
        return prompts.render("hive/contracts/code", language=(hints or {}).get("language", "Python"),
                              entrypoint=(hints or {}).get("entrypoint", "the function or program the task asks for"))
    if t == "structured" and (hints or {}).get("schema"):
        return prompts.render("hive/contracts/structured", schema=hints["schema"])
    if t in ("long_text", "artifact"):
        return prompts.render("hive/contracts/long_text", length_target=LENGTH_TARGET.get(triage.task_type, "about 300 words"),
                              requirements="- answer exactly what was asked\n- state assumptions\n- be correct and specific")
    return prompts.render("hive/contracts/short_answer", answer_format=answer_format(triage, hints))


def effort_hint(triage: TriageResult, tier: str, reasoning_model: bool) -> str:
    """Chain-of-Draft only for non-reasoning models on easy or medium steps; never for hard problems (06 section 5)."""
    compact = not reasoning_model and triage.difficulty < 0.5 and tier in ("T1", "T2")
    return prompts.render("hive/fragments/effort_compact" if compact else "hive/fragments/effort_full")


def role_card(strategy: str, triage: TriageResult, tier: str, *, reasoning_model: bool, phase: str = "propose",
              hints: dict | None = None) -> str:
    return prompts.render(
        "hive/proposer",
        strategy_instruction=prompts.render(f"hive/strategies/{strategy}"),
        output_contract=output_contract(triage, hints),
        phase_rule=prompts.render("hive/fragments/phase_deliberate" if phase == "deliberate" else "hive/fragments/phase_propose"),
        effort_hint=effort_hint(triage, tier, reasoning_model),
    )
