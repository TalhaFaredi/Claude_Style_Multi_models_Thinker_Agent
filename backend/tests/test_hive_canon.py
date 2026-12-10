"""Answer canonicalization and FINAL-line parsing (spec 03 section 4.4, 20 P6.4)."""
from __future__ import annotations

import pytest

from app.engine import canonicalize as cz
from app.engine import contracts


@pytest.mark.parametrize("a,b,t", [
    ("1/2", "0.5", "number"), ("50%", "1/2", "number"), ("1,234", "1234", "number"), ("\\frac{1}{2}", "0.5", "number"),
    ("277", "277", "number"), ("-7", "-7.0", "number"), ("12 km", "12000 m", "number"), ("3.2e5", "320000", "number"),
    ("x^2+2x+1", "(x+1)^2", "expression"), ("\\frac{7}{2}", "7/2", "expression"), ("3.5", "\\frac{7}{2}", "expression"),
    ("2-pi/2", "2 - \\frac{\\pi}{2}", "expression"), ("5*sqrt(5)", "5\\sqrt{5}", "expression"), ("\\sqrt{17} - 1", "sqrt(17)-1", "expression"),
    ("-\\frac{1}{21}", "-1/21", "expression"), ("\\frac{7}{3}\\sqrt{3}", "7*sqrt(3)/3", "expression"),
    ("B", "(b)", "choice"), ("Answer: C", "C.", "choice"), ("The Eiffel Tower", "eiffel tower", "short_text"),
    ("three", "3", "short_text"),
])
def test_equivalent(a, b, t):
    assert cz.equivalent(a, b, t)


@pytest.mark.parametrize("a,b,t", [
    ("1/2", "0.51", "number"), ("277", "278", "number"), ("x^2+1", "(x+1)^2", "expression"), ("B", "C", "choice"),
    ("sqrt(17)+1", "sqrt(17)-1", "expression"),
])
def test_not_equivalent(a, b, t):
    assert not cz.equivalent(a, b, t)


def test_unsafe_expression_text_is_never_parsed_by_sympy():
    assert cz.expression_key("__import__('os').system('echo x')") is None
    assert cz.expression_key("x.conjugate()") is None
    assert cz.expression_key("a" * 300) is None


def test_long_text_never_clusters():
    assert cz.canonical_key("same text", "long_text", "c1") != cz.canonical_key("same text", "long_text", "c2")


def test_code_key_ignores_formatting():
    assert cz.code_key("def f(x):\n    return x+1\n") == cz.code_key("def f(x):  return x + 1")


@pytest.mark.parametrize("text,expected", [
    ("work...\nFINAL: 42", "42"), ("so **FINAL:** \\boxed{\\frac{1}{2}}", "\\frac{1}{2}"), ("Final answer: 7.", "7"),
    ("blah \\boxed{3+\\sqrt{2}} done", "3+\\sqrt{2}"), ("no answer here", None), ("FINAL: 1\nmore\nFINAL: 2", "2"),
])
def test_parse_final(text, expected):
    assert contracts.parse_final(text, "number") == expected


def test_parse_final_code_and_checklist():
    assert contracts.parse_final("text\n```python\nprint(1)\n```\nFINAL: code", "code") == "print(1)"
    assert contracts.parse_final("Essay body.\n\nCHECKLIST:\n- done", "long_text") == "Essay body."
