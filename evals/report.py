"""Render reports/eval_results.md."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from evals.questions import CATEGORIES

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
(`uv run python -m ledger.mcp`) against `DATABASE_URL`.
"""


def _pct(n: int, d: int) -> str:
    return f"{(100 * n / d):.1f}%" if d else "n/a"


def render_not_run(reason: str, n_questions: int) -> str:
    return (
        "# Eval results\n\n"
        f"**Status: not run.** {reason}.\n\n"
        f"The question set has {n_questions} questions (`evals/questions.yaml`). The runner and "
        "scorer are unit-tested with a fake model (`uv run pytest tests/evals -q -k runner`). "
        "The tool-path oracle (`uv run pytest tests/evals -q -k oracle`) checks that a scripted, "
        "non-LLM sequence of MCP tool calls reaches every expected answer, so a real run "
        "measures the model's tool use and answer discipline, not tool bugs.\n\n" + HOW_TO_RUN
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
        "## Analysis",
        "",
        "_Written by hand after each real run; see the failure table above for the raw data._",
        "",
        HOW_TO_RUN,
    ]
    return "\n".join(lines)
