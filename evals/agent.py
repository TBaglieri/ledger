"""One eval question -> Claude with MCP tools -> structured answer.

A manual tool-use loop (not the SDK's beta tool runner) because we need to:
  * stop as soon as the model calls `submit_answer` and capture its arguments,
  * record every tool call for the failure analysis,
  * drive it with a scripted fake client in unit tests.

The model does no arithmetic of its own by design: the system prompt tells it to use the
tool outputs verbatim, and all numbers come from SQL/Python in the MCP server.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from evals.scoring import Submission

SUBMIT_TOOL_NAME = "submit_answer"

SUBMIT_TOOL: dict[str, Any] = {
    "name": SUBMIT_TOOL_NAME,
    "description": (
        "Submit your final answer. Call this exactly once, after you have gathered the data "
        "with the other tools. Put only the value in `answer` (e.g. '1234.56', 'AAPL', "
        "'2026-03-14', or a comma-separated list), the unit in `unit`, and set `is_unknown` "
        "to true if the data cannot answer the question."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "answer": {
                "type": "string",
                "description": "Only the value. Empty string when is_unknown is true.",
            },
            "unit": {
                "type": ["string", "null"],
                "description": "Currency code, asset symbol, '%', 'shares', or null.",
            },
            "is_unknown": {
                "type": "boolean",
                "description": "True if the available data cannot answer the question.",
            },
            "explanation": {
                "type": "string",
                "description": "One or two sentences: which tool results the answer came from.",
            },
        },
        "required": ["answer", "unit", "is_unknown", "explanation"],
        "additionalProperties": False,
    },
}

SYSTEM_PROMPT = """\
You answer questions about a personal investment portfolio using only the Ledger tools.

Rules:
- Get every number from a tool result. Do not do arithmetic yourself; if a tool can compute
  a total, change, or breakdown, call that tool. Copy values exactly as the tools return them.
- If the tools return no data for what was asked (a security never held, a date outside the
  statements' coverage, a value flagged as missing or invalid), the answer is unknown. Do not
  estimate, interpolate, or fill in a plausible value.
- Check get_validation_issues when a question touches data that might be flagged.
- When done, call submit_answer exactly once. Do not answer in plain text.
"""

NUDGE = (
    "Please submit your final answer by calling the submit_answer tool "
    "(set is_unknown to true if the data cannot answer the question)."
)


class ToolExecutor(Protocol):
    async def list_tools(self) -> list[dict[str, Any]]: ...

    async def call(self, name: str, args: dict[str, Any]) -> tuple[str, bool]: ...


@dataclass
class AgentOutcome:
    submission: Submission | None
    tool_calls: list[str] = field(default_factory=list)
    turns: int = 0
    error: str | None = None
    transcript: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


def _block_to_param(block: Any) -> Any:
    """Pass SDK content blocks back unchanged; fakes (SimpleNamespace) are converted to dicts."""
    if hasattr(block, "model_dump") or isinstance(block, dict):
        return block
    return dict(vars(block))


async def ask(
    llm: Any,
    executor: ToolExecutor,
    question: str,
    *,
    model: str,
    max_turns: int = 12,
    request_extras: dict[str, Any] | None = None,
) -> AgentOutcome:
    """Run the tool loop for one question. Never raises for model/tool misbehavior."""
    tools = [*await executor.list_tools(), SUBMIT_TOOL]
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    outcome = AgentOutcome(submission=None)
    nudged = False

    for turn in range(1, max_turns + 1):
        outcome.turns = turn
        try:
            response = await llm.beta.messages.create(
                model=model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                tools=tools,
                messages=messages,
                **(request_extras or {}),
            )
        except Exception as exc:  # API errors are recorded as a failed question, not a crash
            outcome.error = f"{type(exc).__name__}: {exc}"
            return outcome

        usage = getattr(response, "usage", None)
        if usage is not None:
            outcome.input_tokens += getattr(usage, "input_tokens", 0) or 0
            outcome.output_tokens += getattr(usage, "output_tokens", 0) or 0

        content = list(response.content)
        outcome.transcript.append(
            {"turn": turn, "stop_reason": response.stop_reason, "content": _summarize(content)}
        )
        messages.append({"role": "assistant", "content": [_block_to_param(b) for b in content]})

        if response.stop_reason == "refusal":
            outcome.error = "model refused"
            return outcome
        if response.stop_reason == "pause_turn":
            continue

        tool_uses = [b for b in content if b.type == "tool_use"]
        submits = [b for b in tool_uses if b.name == SUBMIT_TOOL_NAME]
        if submits:
            args = submits[0].input
            outcome.submission = Submission(
                answer=str(args.get("answer", "")),
                unit=args.get("unit"),
                is_unknown=bool(args.get("is_unknown", False)),
                explanation=str(args.get("explanation", "")),
            )
            return outcome

        if not tool_uses:
            if nudged:
                outcome.error = "model answered in plain text and never called submit_answer"
                return outcome
            nudged = True
            messages.append({"role": "user", "content": NUDGE})
            continue

        results = []
        for tu in tool_uses:
            outcome.tool_calls.append(tu.name)
            try:
                text, is_error = await executor.call(tu.name, dict(tu.input))
            except Exception as exc:
                text, is_error = f"{type(exc).__name__}: {exc}", True
            results.append(
                {"type": "tool_result", "tool_use_id": tu.id, "content": text, "is_error": is_error}
            )
        # All results for one assistant turn go back in a single user message.
        messages.append({"role": "user", "content": results})

    outcome.error = f"hit turn limit ({max_turns}) without submit_answer"
    return outcome


def _summarize(content: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for b in content:
        if b.type == "text":
            out.append({"text": b.text})
        elif b.type == "tool_use":
            out.append({"tool": b.name, "input": json.loads(json.dumps(b.input, default=str))})
    return out
