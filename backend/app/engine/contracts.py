"""Reading proposal outputs: the FINAL: line, code blocks, summaries (spec 03 section 4.3 proposal contract)."""
from __future__ import annotations

import re

_FINAL = re.compile(r"^\s*(?:\*\*)?\s*FINAL\s*(?:ANSWER)?\s*(?:\*\*)?\s*[:：]\s*(.+?)\s*$", re.I | re.M)
_BOXED = re.compile(r"\\boxed\s*\{")
_FENCE = re.compile(r"```[ \t]*([\w+#.-]*)[ \t]*\n(.*?)```", re.S)
_CHECKLIST = re.compile(r"\n\s*CHECKLIST\s*:.*\Z", re.S | re.I)


def boxed(text: str) -> str | None:
    """Content of the last \\boxed{...}, with nested braces."""
    starts = [m.end() for m in _BOXED.finditer(text)]
    if not starts:
        return None
    i, depth, out = starts[-1], 1, []
    while i < len(text) and depth:
        ch = text[i]
        depth += ch == "{"
        depth -= ch == "}"
        if depth:
            out.append(ch)
        i += 1
    return "".join(out).strip() if depth == 0 else None


def code_block(text: str) -> tuple[str, str] | None:
    """(language, code) of the last fenced block."""
    blocks = _FENCE.findall(text)
    return (blocks[-1][0].lower(), blocks[-1][1]) if blocks else None


def parse_final(text: str, answer_type: str) -> str | None:
    """The proposal's final answer as written (not yet canonical). None when the contract was not followed."""
    if not text:
        return None
    if answer_type == "code":
        block = code_block(text)
        return block[1].strip() if block else None
    if answer_type in ("long_text", "artifact"):
        return _CHECKLIST.sub("", text).strip() or None
    matches = _FINAL.findall(text)
    if matches:
        value = matches[-1].strip().strip("*").strip()
        inner = boxed(value)
        value = inner if inner is not None else value
        return value.strip().strip("$").strip().rstrip(".").strip() or None
    inner = boxed(text)
    return inner.strip() if inner else None


def strip_contract(text: str) -> str:
    """User-facing text: drop the trailing CHECKLIST block; keep the FINAL line (it states the answer plainly)."""
    return _CHECKLIST.sub("", text or "").strip()


def summary(text: str, max_chars: int = 480) -> str:
    """At most ~120 tokens: the last substantive paragraph before the FINAL line (no extra model call)."""
    body = _FINAL.sub("", text or "")
    body = _FENCE.sub("[code]", body)
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if len(p.strip()) > 20]
    tail = paras[-1] if paras else body.strip()
    return (tail[: max_chars - 3] + "...") if len(tail) > max_chars else tail
