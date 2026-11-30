"""Load evals/questions.yaml into typed Question objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from evals.scoring import Expected

Category = Literal["lookup", "aggregation", "multi_step", "flagged_data", "unknown"]
CATEGORIES: tuple[Category, ...] = (
    "lookup",
    "aggregation",
    "multi_step",
    "flagged_data",
    "unknown",
)
QUESTIONS_PATH = Path(__file__).with_name("questions.yaml")


@dataclass(frozen=True)
class Question:
    id: str
    category: Category
    question: str
    expected: Expected
    derivation: str
    sources: list[str] = field(default_factory=list)
    needs_llm_extraction: bool = False


def question_from_dict(d: dict[str, Any]) -> Question:
    e = d["expected"]
    expected = Expected(
        kind=e["kind"],
        value=e.get("value"),
        unit=e.get("unit"),
        tolerance=str(e.get("tolerance", "0")),
        aliases=list(e.get("aliases", [])),
    )
    if d["category"] not in CATEGORIES:
        raise ValueError(f"{d['id']}: bad category {d['category']!r}")
    return Question(
        id=d["id"],
        category=d["category"],
        question=d["question"],
        expected=expected,
        derivation=d["derivation"],
        sources=list(d.get("sources", [])),
        needs_llm_extraction=bool(d.get("needs_llm_extraction", False)),
    )


def load_questions(path: Path = QUESTIONS_PATH) -> list[Question]:
    data = yaml.safe_load(path.read_text())
    return [question_from_dict(d) for d in data["questions"]]
