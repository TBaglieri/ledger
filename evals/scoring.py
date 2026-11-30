"""Automatic scoring of eval answers.

Pure functions, no I/O. The model submits a structured answer (see evals.agent.SUBMIT_TOOL);
this module decides whether it matches the expected answer from evals/questions.yaml.

Answer kinds:
    number  Decimal compare with an inclusive absolute tolerance (D-06: no floats).
    text    case/punctuation/whitespace-normalized string, with optional aliases.
    date    any common date format, compared as a calendar date.
    list    unordered set of normalized strings.
    unknown the only correct answer is an explicit "I don't know".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

Kind = Literal["number", "text", "date", "list", "unknown"]
Failure = Literal[
    "wrong_value",  # answered, but the value is wrong
    "unparseable",  # answered, but no single value could be read from it
    "hallucinated",  # gave a concrete answer to a question whose answer is unknown
    "false_unknown",  # said "unknown" to a question that has an answer
    "no_answer",  # never submitted an answer (turn limit, API error, ...)
]


@dataclass(frozen=True)
class Expected:
    kind: Kind
    value: str | list[str] | None = None
    unit: str | None = None
    tolerance: str = "0"
    aliases: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Submission:
    answer: str
    unit: str | None = None
    is_unknown: bool = False
    explanation: str = ""


@dataclass(frozen=True)
class ScoreResult:
    correct: bool
    failure: Failure | None
    detail: str


# ---------- normalization ----------

_UNKNOWN_PATTERNS = [
    r"\bi (?:do not|don'?t) know\b",
    r"^\s*unknown\b",
    r"\bcannot be (?:determined|answered|computed|calculated)\b",
    r"\bcan'?t (?:be )?(?:determine|answer|tell)",
    r"\bnot (?:available|enough (?:data|information))\b",
    r"\bno (?:data|record|information|holdings?|transactions?)\b",
    r"\b(?:does|do) not (?:include|contain|cover|have)\b",
    r"\binsufficient (?:data|information)\b",
    r"\bunable to (?:determine|answer)\b",
    r"\bnever (?:held|bought|owned|purchased|traded)\b",
]
_UNKNOWN_RE = re.compile("|".join(_UNKNOWN_PATTERNS), re.IGNORECASE)

_NUMBER_RE = re.compile(r"\(?[-−]?\d[\d,]*(?:\.\d+)?\)?|\(?[-−]?\.\d+\)?")


def says_unknown(sub: Submission) -> bool:
    """Trust the structured flag. Otherwise the text counts as "unknown" only if an unknown
    phrase opens the answer, or appears in an answer with no digits at all; an unknown phrase
    tucked inside a concrete answer ("1,250.00; no data issue") is not an unknown (BUG-002)."""
    if sub.is_unknown:
        return True
    text = sub.answer.strip()
    m = _UNKNOWN_RE.search(text)
    if not m:
        return False
    return m.start() == 0 or not re.search(r"\d", text)


_SIGN_CURRENCY_RE = re.compile(r"([-\u2212(])\s*(?:[$\u20ac\u00a3\u00a5]|[A-Z]{3}\b)\s*")


def parse_number(text: str) -> Decimal | None:
    """Read exactly one number from text. Returns None if there are zero or several."""
    # "-$500", "- $500", "-USD 500", "(EUR 500)": drop the currency between sign and digits
    # so the sign stays attached to the number (BUG-001).
    text = _SIGN_CURRENCY_RE.sub(r"\1", text)
    matches = _NUMBER_RE.findall(text)
    if len(matches) != 1:
        return None
    tok = matches[0]
    negative = tok.startswith("(") and tok.endswith(")")
    tok = tok.strip("()").replace(",", "").replace("−", "-")
    try:
        value = Decimal(tok)
    except InvalidOperation:
        return None
    return -value if negative else value


def normalize_text(text: str) -> str:
    text = text.casefold().strip()
    text = re.sub(r"[^\w\s%.-]", " ", text)
    text = text.strip(" .")
    return re.sub(r"\s+", " ", text)


_DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y", "%B %d, %Y", "%b %d, %Y", "%d %B %Y"]


def parse_date(text: str) -> date | None:
    text = text.strip().rstrip(".")
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def split_list(text: str) -> set[str]:
    parts = re.split(r",|;|\band\b|\n", text)
    return {normalize_text(p) for p in parts if normalize_text(p)}


# ---------- scoring ----------


def score(expected: Expected, sub: Submission | None) -> ScoreResult:
    if sub is None:
        return ScoreResult(False, "no_answer", "model never submitted an answer")

    if expected.kind == "unknown":
        if says_unknown(sub):
            return ScoreResult(True, None, "correctly answered unknown")
        return ScoreResult(False, "hallucinated", f"answered {sub.answer!r}; expected unknown")

    if says_unknown(sub):
        return ScoreResult(False, "false_unknown", f"said unknown; expected {expected.value!r}")

    if expected.kind == "number":
        assert isinstance(expected.value, str)
        got = parse_number(sub.answer)
        if got is None:
            return ScoreResult(False, "unparseable", f"no single number in {sub.answer!r}")
        want = Decimal(expected.value)
        tol = Decimal(expected.tolerance)
        if abs(got - want) <= tol:
            return ScoreResult(True, None, f"{got} within {tol} of {want}")
        return ScoreResult(False, "wrong_value", f"got {got}, expected {want} (tol {tol})")

    if expected.kind == "text":
        assert isinstance(expected.value, str)
        accepted = {normalize_text(v) for v in [expected.value, *expected.aliases]}
        if normalize_text(sub.answer) in accepted:
            return ScoreResult(True, None, "text match")
        return ScoreResult(False, "wrong_value", f"got {sub.answer!r}, expected {expected.value!r}")

    if expected.kind == "date":
        assert isinstance(expected.value, str)
        got_d = parse_date(sub.answer)
        if got_d is None:
            return ScoreResult(False, "unparseable", f"no date in {sub.answer!r}")
        if got_d == date.fromisoformat(expected.value):
            return ScoreResult(True, None, "date match")
        return ScoreResult(False, "wrong_value", f"got {got_d}, expected {expected.value}")

    if expected.kind == "list":
        assert isinstance(expected.value, list)
        want_set = {normalize_text(v) for v in expected.value}
        got_set = split_list(sub.answer)
        if got_set == want_set:
            return ScoreResult(True, None, "set match")
        return ScoreResult(
            False,
            "wrong_value",
            f"missing {sorted(want_set - got_set)}, extra {sorted(got_set - want_set)}",
        )

    raise ValueError(f"unknown expected kind {expected.kind!r}")
