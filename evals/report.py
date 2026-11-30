"""Render reports/eval_results.md."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from evals.questions import CATEGORIES, Question

if TYPE_CHECKING:
    from evals.run import QuestionResult

FAILURE_EXPLANATIONS = {
    "hallucinated": (
        "Gave a concrete value to a question the data cannot answer. The most serious failure "
        "for a finance assistant: a confident, plausible, wrong number."
    ),
    "false_unknown": (
        "Said 'unknown' although the tools could answer. Usually the model picked the wrong tool "
        "or filter, got an empty result, and stopped instead of trying another path."
    ),
    "wrong_value": (
        "Answered with the wrong value: wrong date/period, wrong account, a sign error, or "
        "arithmetic done by the model instead of by a tool."
    ),
    "unparseable": "Answer field held prose or several numbers instead of one value.",
    "no_answer": "Never called submit_answer (turn limit, refusal, or API error).",
}

HOW_TO_RUN = """\
## How to run

```bash
echo 'ANTHROPIC_API_KEY=sk-ant-...' >> .env     # never commit .env
./init.sh                                       # Postgres + migrations + fixtures loaded
uv run python -m evals.run                      # all questions, writes this file
uv run python -m evals.run --ids Q001,Q017      # a subset
uv run python -m evals.run --limit 5            # a quick smoke run
```

The model defaults to `claude-sonnet-5-5` (DECISIONS.md D-10); override with
`LEDGER_EVAL_MODEL` or `--model`. The runner starts the MCP server itself over stdio
(`uv run python -m ledger.mcp`) against `DATABASE_URL` (default: the dev database that
`./init.sh` loads). Per-question transcripts go to `reports/eval_transcripts.jsonl`.
Regenerate the questions after fixture changes with `uv run python evals/build_expected.py`.
"""

SCORING = """## How answers are scored

Claude gets the question, a system prompt and the read-only Ledger MCP tools ({tools}),
and must finish by calling a `submit_answer` tool (`answer`, `unit`, `is_unknown`,
`explanation`). The scorer (`evals/scoring.py`) is deterministic, with no LLM judge:

- **number**: exactly one number is read from `answer` (handles `$`, commas, `(1.00)`, `-$5`)
  and compared as a Decimal within the question's stated tolerance (money: 0.005).
- **text / date / list**: case- and punctuation-normalized match (with listed aliases), any
  common date format, or an unordered set.
- **unknown**: correct only if `is_unknown` is true or the answer *starts* with an
  I-don't-know phrase. A concrete value given to an unknown question is a `hallucinated`
  failure.
"""


def _scoring() -> str:
    from evals.mcp_tools import server_tool_names

    names = server_tool_names()
    return SCORING.format(tools=f"{len(names)}: " + ", ".join(f"`{n}`" for n in names))


def _gap_text(qs: list[Question]) -> str:
    gap = [q for q in qs if q.needs_llm_extraction]
    if not gap:
        return ""
    ids = ", ".join(q.id for q in gap)
    return (
        "## Known gap: records only an LLM can extract\n\n"
        f"{ids} depend on a truth record that sits in a prose section (the Harbor Point VTRB "
        "3:1 split, `hp-t013`, `extraction_hint: llm`). Without an API key the ingest LLM "
        "fallback can't run (D-02), so the split isn't a transaction in the database. The "
        "section's raw text is kept on its `llm_unavailable` validation issue, which is how "
        "the tool-path oracle still answers these questions. A model has to find that text "
        "instead of a split row, so a miss here is partly a data gap and is reported "
        "separately.\n"
    )


def _pct(n: int, d: int) -> str:
    return f"{(100 * n / d):.1f}%" if d else "n/a"


def render_not_run(reason: str, questions: list[Question]) -> str:
    per = Counter(q.category for q in questions)
    table = ["| category | questions |", "|---|---|"]
    table += [f"| {c} | {per[c]} |" for c in CATEGORIES if per[c]]
    table.append(f"| **all** | {len(questions)} |")
    return "\n".join(
        [
            "# Eval results",
            "",
            f"**Status: not run.** {reason}, so no model accuracy numbers exist yet. Nothing "
            "below is a measured result.",
            "",
            "What is verified without a key:",
            "",
            "- Every expected answer is computed from `fixtures/truth` only "
            "(`uv run python evals/build_expected.py --check`; `uv run pytest tests/evals -q -k "
            "questions`).",
            "- A scripted, non-LLM sequence of MCP tool calls reaches every expected answer "
            "(`uv run pytest tests/evals -q -k oracle`), so a real run measures the model's tool "
            "use and answer discipline, not tool bugs.",
            "- The runner and scorer are unit-tested with a fake model: a correct answer, a "
            "wrong number, a tolerance edge, a correct unknown, a hallucinated answer to an "
            "unknown question, turn limits and tool errors "
            "(`uv run pytest tests/evals -q -k runner`).",
            "",
            "## Question set (`evals/questions.yaml`)",
            "",
            *table,
            "",
            _scoring(),
            _gap_text(questions),
            HOW_TO_RUN,
        ]
    )


def render_results(results: list[QuestionResult], *, model: str, started: str) -> str:
    lines = ["# Eval results", ""]
    lines += [f"Model: `{model}` · run started {started} · {len(results)} questions", ""]

    lines += ["## Accuracy by category", ""]
    lines += ["| category | questions | correct | accuracy |", "|---|---|---|---|"]
    total_ok = 0
    for cat in CATEGORIES:
        rs = [r for r in results if r.question.category == cat]
        if not rs:
            continue
        ok = sum(r.score.correct for r in rs)
        total_ok += ok
        lines.append(f"| {cat} | {len(rs)} | {ok} | {_pct(ok, len(rs))} |")
    lines.append(f"| **all** | {len(results)} | {total_ok} | {_pct(total_ok, len(results))} |")
    clean = [r for r in results if not r.question.needs_llm_extraction]
    if len(clean) != len(results):
        ok = sum(r.score.correct for r in clean)
        lines.append(
            f"| all except LLM-extraction gap | {len(clean)} | {ok} | {_pct(ok, len(clean))} |"
        )
    lines.append("")

    failures = [r for r in results if not r.score.correct]
    counts = Counter(r.score.failure for r in failures)
    lines += ["## Failure categories", ""]
    if not failures:
        lines += ["No failures.", ""]
    else:
        lines += ["| failure | count | what it means |", "|---|---|---|"]
        for f, n in counts.most_common():
            lines.append(f"| {f} | {n} | {FAILURE_EXPLANATIONS.get(str(f), '')} |")
        lines.append("")

    lines += ["## Failed questions", ""]
    if failures:
        lines += ["| id | category | failure | detail | tools called |", "|---|---|---|---|---|"]
        for r in failures:
            detail = r.score.detail + (f" ({r.outcome.error})" if r.outcome.error else "")
            detail = detail.replace("|", "\\|")
            tools = ", ".join(r.outcome.tool_calls) or "none"
            lines.append(
                f"| {r.question.id} | {r.question.category} | {r.score.failure} | {detail} "
                f"| {tools} |"
            )
        lines.append("")
    else:
        lines += ["None.", ""]

    tin = sum(r.outcome.input_tokens for r in results)
    tout = sum(r.outcome.output_tokens for r in results)
    calls = sum(len(r.outcome.tool_calls) for r in results)
    lines += [
        "## Run stats",
        "",
        f"- Tool calls: {calls} ({calls / max(len(results), 1):.1f} per question)",
        f"- Tokens: {tin} input, {tout} output",
        "",
        "## Analysis of failure categories",
        "",
        *_analysis(results),
        "",
        _gap_text([r.question for r in results]),
        _scoring(),
        HOW_TO_RUN,
    ]
    return "\n".join(lines)


def _analysis(results: list[QuestionResult]) -> list[str]:
    """Data-driven analysis: one paragraph per failure category that occurred."""
    failures = [r for r in results if not r.score.correct]
    if not failures:
        return [f"All {len(results)} questions were answered correctly."]
    out = []
    by_failure: dict[str, list[QuestionResult]] = {}
    for r in failures:
        by_failure.setdefault(str(r.score.failure), []).append(r)
    for f, rs in sorted(by_failure.items(), key=lambda kv: -len(kv[1])):
        cats = Counter(r.question.category for r in rs)
        where = ", ".join(f"{c} ({n})" for c, n in cats.most_common())
        gap = sum(r.question.needs_llm_extraction for r in rs)
        no_tools = sum(not r.outcome.tool_calls for r in rs)
        notes = []
        if gap:
            notes.append(f"{gap} of them depend on the LLM-extraction gap")
        if no_tools:
            notes.append(f"{no_tools} answered without calling any tool")
        out.append(
            f"- **{f}** ({len(rs)}: {', '.join(r.question.id for r in rs)}). "
            f"{FAILURE_EXPLANATIONS.get(f, '')} Occurs in: {where}."
            + (f" Note: {'; '.join(notes)}." if notes else "")
        )
    return out
