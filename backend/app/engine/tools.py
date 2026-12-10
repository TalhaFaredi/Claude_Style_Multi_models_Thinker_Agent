"""Tools offered to HIVE agents (subset of spec 08 section 2 that the engine needs): code_exec, share_insight, checkpoint.

The executor validates arguments, refuses tools that were not offered (audit L4), and appends the agent's
peer notes to every tool result (07 delivery method A), so sharing costs no extra model call.
"""
from __future__ import annotations

import json

from app import sandbox
from app.engine.run import HiveRun

CODE_EXEC = {"type": "function", "function": {
    "name": "code_exec",
    "description": "Run a short Python 3 program and get its printed output. Use it to compute or check numbers exactly. "
                   "Allowed imports: math, fractions, decimal, itertools, functools, collections, statistics, sympy, numpy, mpmath. "
                   "No files, network or system access. Print the values you need. Time limit 20 seconds.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["code"],
                   "properties": {"code": {"type": "string", "maxLength": 20000, "description": "Complete Python program"}}}}}
SHARE_INSIGHT = {"type": "function", "function": {
    "name": "share_insight",
    "description": "Share one short finding with teammates: a verified fact, a constraint, a test result or a dead end. "
                   "Never share your final answer or a guess of it.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["kind", "text"],
                   "properties": {"kind": {"type": "string", "enum": ["fact", "evidence", "constraint", "test", "deadend", "question"]},
                                  "text": {"type": "string", "maxLength": 280},
                                  "confidence": {"type": "number", "minimum": 0, "maximum": 1}}}}}
CHECKPOINT = {"type": "function", "function": {
    "name": "checkpoint",
    "description": "After a major step of long work, record a one-line progress summary and receive teammates' notes.",
    "parameters": {"type": "object", "additionalProperties": False, "required": ["summary"],
                   "properties": {"summary": {"type": "string", "maxLength": 400}}}}}


def specs_for(strategy: str, *, sandbox_ok: bool, bus_on: bool) -> list[dict]:
    """Tools for a proposer. code_exec for strategies that compute; bus tools when the bus is on. Sorted by name (L1 rule)."""
    tools = []
    if sandbox_ok:
        tools.append(CODE_EXEC)
    if bus_on:
        tools += [SHARE_INSIGHT, CHECKPOINT]
    return sorted(tools, key=lambda t: t["function"]["name"])


def _args(raw: str) -> dict:
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


async def execute(run: HiveRun, agent_id: str, name: str, raw_args: str, offered: set[str], *, phase: str = "propose") -> str:
    if name not in offered:
        return f"<tool_result tool=\"{name}\">Refused: this tool is not available in this step.</tool_result>"
    args = _args(raw_args)
    if name == "code_exec":
        code = str(args.get("code", ""))
        res = await sandbox.run_python(code)
        body = res.stdout.strip()[:4000] or "(no output)"
        text = body if res.ok else f"{body}\nERROR: {res.error}"
        # Program output is not auto-shared: it is usually the answer itself, and sharing answers during the
        # independent phase would make the votes copies of each other (03 section 5).
        await run.event("agent.tool_result", {"agent_id": agent_id, "tool": name, "ok": res.ok})
    elif name == "share_insight":
        ok, why = await run.bus.publish(agent_id, str(args.get("kind", "fact")), str(args.get("text", "")),
                                        confidence=float(args.get("confidence", 0.6) or 0.6), phase=phase)
        text = "Shared with the team." if ok else f"Not shared: {why}."
    elif name == "checkpoint":
        await run.bus.publish(agent_id, "subresult", str(args.get("summary", ""))[:280], confidence=0.5, phase=phase)
        text = "Checkpoint recorded."
    else:
        text = "Unknown tool."
    if run.bus.stop.is_set():
        text += "\n\nSTOP: the team already has a verified answer. Finish now with your best answer in the required format."
    notes = run.bus.deliver(agent_id)
    content = f"<tool_result tool=\"{name}\">\n{text}\n</tool_result>"
    return content + ("\n" + notes if notes else "")
