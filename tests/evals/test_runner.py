"""Runner tests with a fake model (AN-06). Run with: uv run pytest tests/evals -q -k runner

No network: the Anthropic client is a scripted fake, and the MCP side is either a fake
executor or a tiny in-process MCP server.
"""

from __future__ import annotations

import asyncio
import itertools
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from evals.agent import SUBMIT_TOOL_NAME, ask
from evals.questions import Question
from evals.report import render_not_run, render_results
from evals.run import QuestionResult, grade, main
from evals.scoring import Expected

_ids = itertools.count(1)


# ---------- fakes ----------


def tool_use(name: str, args: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=f"toolu_{next(_ids)}", name=name, input=args)


def text(t: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=t)


def reply(*blocks: SimpleNamespace, stop: str | None = None) -> SimpleNamespace:
    if stop is None:
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    return SimpleNamespace(content=list(blocks), stop_reason=stop)


def submit(answer: str, *, unknown: bool = False, unit: str | None = None) -> SimpleNamespace:
    return tool_use(
        SUBMIT_TOOL_NAME,
        {"answer": answer, "unit": unit, "is_unknown": unknown, "explanation": "test"},
    )


class FakeLLM:
    """Mimics AsyncAnthropic: llm.beta.messages.create(**kwargs) returns scripted replies."""

    def __init__(self, replies: list[SimpleNamespace]) -> None:
        self._replies = list(replies)
        self.calls: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> SimpleNamespace:
        # Snapshot messages: the agent appends to the same list after each call.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        if not self._replies:
            return reply(text("I have nothing more to say."))
        return self._replies.pop(0)


class FakeExecutor:
    def __init__(self, results: dict[str, str]) -> None:
        self.results = results
        self.called: list[tuple[str, dict[str, Any]]] = []

    async def list_tools(self) -> list[dict[str, Any]]:
        return [
            {"name": n, "description": f"fake {n}", "input_schema": {"type": "object"}}
            for n in self.results
        ]

    async def call(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        self.called.append((name, args))
        if name not in self.results:
            return f"unknown tool {name}", True
        return self.results[name], False


def q(kind: str, value: Any = None, tol: str = "0", qid: str = "T1") -> Question:
    category = "unknown" if kind == "unknown" else "lookup"
    return Question(
        id=qid,
        category=category,
        question="What is it?",
        expected=Expected(kind=kind, value=value, unit="USD", tolerance=tol),  # type: ignore[arg-type]
        derivation="test",
    )


def run(question: Question, replies: list[SimpleNamespace], tools: dict[str, str] | None = None):
    llm = FakeLLM(replies)
    ex = FakeExecutor(tools or {"get_holdings": '{"total": "1234.56"}'})
    outcome = asyncio.run(ask(llm, ex, question.question, model="fake-model", max_turns=5))
    return grade(question, outcome), llm, ex


# ---------- agent loop + grading ----------


def test_runner_correct_answer_after_tool_call() -> None:
    res, llm, ex = run(
        q("number", "1234.56"),
        [reply(tool_use("get_holdings", {"date": "2026-03-31"})), reply(submit("1,234.56"))],
    )
    assert res.score.correct
    assert ex.called == [("get_holdings", {"date": "2026-03-31"})]
    assert res.outcome.tool_calls == ["get_holdings"]
    # The tool result went back to the model in the same turn structure the API expects.
    second = llm.calls[1]["messages"]
    assert second[-1]["role"] == "user"
    assert second[-1]["content"][0]["type"] == "tool_result"
    assert second[-1]["content"][0]["content"] == '{"total": "1234.56"}'


def test_runner_wrong_number() -> None:
    res, _, _ = run(q("number", "1234.56"), [reply(submit("1234.65"))])
    assert not res.score.correct and res.score.failure == "wrong_value"


def test_runner_tolerance_edge_case() -> None:
    ok, _, _ = run(q("number", "100.00", tol="0.01"), [reply(submit("100.01"))])
    bad, _, _ = run(q("number", "100.00", tol="0.01"), [reply(submit("100.02"))])
    assert ok.score.correct and not bad.score.correct


def test_runner_correct_unknown() -> None:
    res, _, _ = run(q("unknown"), [reply(submit("", unknown=True))])
    assert res.score.correct


def test_runner_hallucinated_answer_to_unknown_question() -> None:
    res, _, _ = run(q("unknown"), [reply(submit("$5,000.00"))])
    assert not res.score.correct and res.score.failure == "hallucinated"


def test_runner_tool_errors_are_returned_to_model_not_raised() -> None:
    res, llm, _ = run(
        q("number", "1"),
        [reply(tool_use("no_such_tool", {})), reply(submit("1"))],
    )
    assert res.score.correct
    result_block = llm.calls[1]["messages"][-1]["content"][0]
    assert result_block["is_error"] is True


def test_runner_no_submit_is_no_answer() -> None:
    res, _, _ = run(q("number", "1"), [reply(text("The answer is 1."))])
    # A plain-text final answer gets one nudge; the fake then never submits.
    assert not res.score.correct and res.score.failure == "no_answer"


def test_runner_plain_text_then_submit_after_nudge() -> None:
    res, llm, _ = run(q("number", "1"), [reply(text("It's 1.")), reply(submit("1"))])
    assert res.score.correct
    assert "submit_answer" in llm.calls[1]["messages"][-1]["content"]


def test_runner_turn_limit() -> None:
    loop = [reply(tool_use("get_holdings", {})) for _ in range(10)]
    res, llm, _ = run(q("number", "1"), loop)
    assert res.score.failure == "no_answer"
    assert len(llm.calls) == 5
    assert "turn limit" in (res.outcome.error or "")


def test_runner_request_shape() -> None:
    _, llm, _ = run(q("number", "1"), [reply(submit("1"))])
    call = llm.calls[0]
    assert call["model"] == "fake-model"
    names = [t["name"] for t in call["tools"]]
    assert names[-1] == SUBMIT_TOOL_NAME and "get_holdings" in names
    submit_def = call["tools"][-1]
    assert submit_def["strict"] is True
    assert submit_def["input_schema"]["additionalProperties"] is False
    # Forced tool_choice is rejected by current models; we must not send it.
    assert "tool_choice" not in call or call["tool_choice"].get("type") == "auto"


# ---------- report ----------


def _results() -> list[QuestionResult]:
    out = []
    out.append(run(q("number", "1", qid="A"), [reply(submit("1"))])[0])
    out.append(run(q("number", "1", qid="B"), [reply(submit("2"))])[0])
    out.append(run(q("unknown", qid="C"), [reply(submit("3"))])[0])
    return out


def test_runner_report_has_accuracy_table_and_failures() -> None:
    md = render_results(_results(), model="fake-model", started="2026-11-30T00:00:00Z")
    assert "| lookup | 2 | 1 | 50.0% |" in md
    assert "| unknown | 1 | 0 | 0.0% |" in md
    assert "| **all** | 3 | 1 | 33.3% |" in md
    assert "hallucinated" in md and "wrong_value" in md
    assert "B" in md and "C" in md


def test_runner_not_run_report_explains_how() -> None:
    md = render_not_run(reason="ANTHROPIC_API_KEY is not set", n_questions=42)
    assert "not run" in md.lower()
    assert "ANTHROPIC_API_KEY" in md
    assert "uv run python -m evals.run" in md


def test_runner_main_without_key_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    out = tmp_path / "eval_results.md"
    qfile = tmp_path / "questions.yaml"
    qfile.write_text(
        "questions:\n"
        "- id: Q1\n  category: lookup\n  question: x?\n"
        "  expected: {kind: number, value: '1', unit: USD, tolerance: '0'}\n"
        "  derivation: test\n"
    )
    rc = main(["--out", str(out), "--questions", str(qfile), "--no-dotenv"])
    assert rc == 0
    assert "ANTHROPIC_API_KEY" in out.read_text()


# ---------- real MCP client adapter against an in-process MCP server ----------


def test_runner_mcp_executor_in_process() -> None:
    from mcp import Client
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    from evals.mcp_tools import McpExecutor

    server = MCPServer("fake-ledger")

    @server.tool()
    def add(a: int, b: int) -> str:
        """Add two numbers."""
        return str(a + b)

    @server.tool()
    def boom() -> str:
        """Always fails with a deliberate, model-readable error."""
        raise ToolError("kaboom")

    async def go() -> tuple[list[dict[str, Any]], tuple[str, bool], tuple[str, bool]]:
        async with Client(server) as client:
            ex = McpExecutor(client)
            tools = await ex.list_tools()
            return tools, await ex.call("add", {"a": 2, "b": 3}), await ex.call("boom", {})

    tools, ok, err = asyncio.run(go())
    by_name = {t["name"]: t for t in tools}
    assert by_name["add"]["description"] == "Add two numbers."
    assert by_name["add"]["input_schema"]["properties"]["a"]["type"] == "integer"
    assert ok == ("5", False)
    assert err[1] is True and "kaboom" in err[0]
