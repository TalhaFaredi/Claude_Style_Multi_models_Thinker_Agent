"""Turn many answers into a few answer groups so votes can be counted (spec 03 section 4.4).

number: exact rational key when possible (1/2 == 0.5 == 50%), relative 1e-6 tolerance class for floats, units via pint.
expression: sympy, parsed only after a strict character allow-list (sympy parsing evaluates Python), in a worker
thread with a time limit; numeric sampling fallback. choice: option letter. short_text: normalized words.
structured: sorted JSON. code: normalized AST dump. long_text: never clustered (one group per candidate).
"""
from __future__ import annotations

import ast
import concurrent.futures as cf
import hashlib
import json
import math
import random
import re
from fractions import Fraction
from functools import lru_cache

_POOL = cf.ThreadPoolExecutor(max_workers=2, thread_name_prefix="canon")
_EXPR_OK = re.compile(r"^[0-9a-zA-Z\s+\-*/^().,=!]*$")
_SAFE_WORDS = {"sqrt", "pi", "e", "i", "I", "sin", "cos", "tan", "log", "ln", "exp", "oo", "infty", "abs", "frac", "cdot", "times",
               "x", "y", "z", "n", "k", "a", "b", "c", "m", "t", "r", "s", "u", "v", "w", "p", "q"}
_NUMBER_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
                 "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "twenty": "20", "hundred": "100", "thousand": "1000"}
_ARTICLES = {"a", "an", "the"}


def _strip_latex(s: str) -> str:
    s = s.strip().strip("$").strip()
    s = re.sub(r"\\(?:text|mathrm|textbf|mathbf|operatorname)\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\d?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}", r"(\1)/(\2)", s)
    s = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r"sqrt(\1)", s)
    s = s.replace("\\left", "").replace("\\right", "").replace("\\cdot", "*").replace("\\times", "*").replace("\\pi", "pi")
    s = s.replace("\\%", "%").replace("\\,", "").replace("\\!", "").replace("\\ ", " ").replace("{", "(").replace("}", ")")
    s = s.replace("−", "-").replace("×", "*").replace("·", "*").replace("π", "pi")
    return s.strip()


def _split_unit(s: str) -> tuple[str, str]:
    m = re.match(r"^\s*([-+]?[\d.,/eE+\-]+%?)\s*([a-zA-Z°µ/^0-9 ]*)\s*$", s)
    return (m.group(1), m.group(2).strip()) if m else (s, "")


def parse_number(text: str) -> Fraction | float | None:
    """'1/2', '0.5', '50%', '1,234', '3.2e5', '\\frac{1}{2}', '-7' -> number. None if not a plain number."""
    s = _strip_latex(text).replace(" ", "")
    s = re.sub(r"(?<=\d),(?=\d{3}(\D|$))", "", s)           # thousands separators
    s = s.rstrip(".")
    pct = s.endswith("%")
    s = s.rstrip("%")
    s = re.sub(r"^\((.*)\)$", r"\1", s)
    try:
        if re.fullmatch(r"[-+]?\(?[-+]?\d+\)?/\(?[-+]?\d+\)?", s):
            num, den = s.replace("(", "").replace(")", "").split("/")
            value: Fraction | float = Fraction(int(num), int(den))
        elif re.fullmatch(r"[-+]?\d+", s):
            value = Fraction(int(s))
        elif re.fullmatch(r"[-+]?\d*\.\d+", s):
            value = Fraction(s)
        elif re.fullmatch(r"[-+]?\d+(\.\d+)?[eE][-+]?\d+", s):
            value = float(s)
        else:
            return None
    except (ValueError, ZeroDivisionError):
        return None
    return value / 100 if pct else value


@lru_cache(maxsize=1)
def _ureg():
    import pint
    return pint.UnitRegistry()


def _to_base_units(value: Fraction | float, unit: str) -> tuple[Fraction | float, str] | None:
    try:
        q = _ureg().Quantity(float(value), unit).to_base_units()
    except Exception:
        return None
    return Fraction(q.magnitude).limit_denominator(10**9), str(q.units)


def _number_key(value: Fraction | float) -> str:
    if isinstance(value, Fraction):
        return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"
    if math.isfinite(value) and value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.6g}"   # relative tolerance class about 1e-6


def number_key(text: str) -> str | None:
    value = parse_number(text)
    if value is not None:
        return _number_key(value)
    num, unit = _split_unit(_strip_latex(text))
    value = parse_number(num)
    if value is None or not unit:
        return None
    base = _to_base_units(value, unit)
    return f"{_number_key(base[0])} {base[1]}" if base else f"{_number_key(value)} {unit.lower()}"


def _sympy_expr(text: str):
    s = _strip_latex(text).replace("^", "**").replace("ln(", "log(")
    if len(s) > 200 or not _EXPR_OK.match(s) or "__" in s:
        return None
    if any(w not in _SAFE_WORDS for w in re.findall(r"[A-Za-z_]+", s)):
        return None
    if "=" in s:   # "x = 3" -> right-hand side
        s = s.split("=")[-1]

    def work():
        from sympy import simplify
        from sympy.parsing.sympy_parser import implicit_multiplication_application, parse_expr, standard_transformations
        return simplify(parse_expr(s, transformations=standard_transformations + (implicit_multiplication_application,),
                                   local_dict={"e": __import__("sympy").E, "I": __import__("sympy").I}))
    try:
        return _POOL.submit(work).result(timeout=2.0)
    except Exception:
        return None


def expression_key(text: str) -> str | None:
    expr = _sympy_expr(text)
    if expr is None:
        return None
    try:
        from sympy import nsimplify, srepr
        if expr.is_number:
            num = complex(expr.evalf())
            if abs(num.imag) < 1e-12:
                return number_key(str(nsimplify(expr))) or f"{num.real:.9g}"
        return srepr(expr)
    except Exception:
        return None


def expressions_equal(a: str, b: str) -> bool:
    ea, eb = _sympy_expr(a), _sympy_expr(b)
    if ea is None or eb is None:
        return False
    try:
        from sympy import simplify
        diff = _POOL.submit(lambda: simplify(ea - eb)).result(timeout=2.0)
        if diff == 0:
            return True
        free = sorted(diff.free_symbols, key=str)
        rnd = random.Random(7)
        for _ in range(5):
            val = complex(diff.subs({s: rnd.uniform(0.3, 2.7) for s in free}).evalf())
            if abs(val) > 1e-9:
                return False
        return True
    except Exception:
        return False


def choice_key(text: str) -> str | None:
    s = _strip_latex(text).strip()
    m = re.match(r"^\(?\s*([A-Ja-j])\s*\)?[.):]?(\s|$)", s) or re.search(r"(?:answer|option|choice)\s*(?:is)?\s*:?\s*\(?([A-Ja-j])\)?\b", s, re.I)
    return m.group(1).upper() if m else None


def short_text_key(text: str) -> str:
    s = _strip_latex(text).lower()
    s = re.sub(r"[^\w\s.-]", " ", s)
    words = [_NUMBER_WORDS.get(w, w) for w in s.split() if w not in _ARTICLES]
    return " ".join(words).strip(" .")


def code_key(code: str) -> str:
    try:
        norm = ast.dump(ast.parse(code), annotate_fields=False, include_attributes=False)
    except SyntaxError:
        norm = re.sub(r"\s+", " ", code).strip()
    return "code:" + hashlib.sha256(norm.encode()).hexdigest()[:16]


def canonical_key(answer: str | None, answer_type: str, candidate_id: str = "") -> str | None:
    """Canonical group key, or None when the answer could not be read."""
    if answer is None or not str(answer).strip():
        return None
    a = str(answer).strip()
    if answer_type == "number":
        return number_key(a) or expression_key(a) or "text:" + short_text_key(a)
    if answer_type == "expression":
        return expression_key(a) or number_key(a) or "text:" + short_text_key(a)
    if answer_type == "choice":
        return choice_key(a) or "text:" + short_text_key(a)
    if answer_type == "structured":
        try:
            return "json:" + json.dumps(json.loads(a), sort_keys=True, separators=(",", ":"))
        except ValueError:
            return "text:" + short_text_key(a)
    if answer_type == "code":
        return code_key(a)
    if answer_type == "short_text":
        return short_text_key(a)
    return f"cand:{candidate_id}"   # long_text and artifact: rubric readout, no voting


def equivalent(a: str, b: str, answer_type: str) -> bool:
    ka, kb = canonical_key(a, answer_type), canonical_key(b, answer_type)
    if ka is not None and ka == kb:
        return True
    if answer_type in ("number", "expression"):
        return expressions_equal(a, b)
    return False
