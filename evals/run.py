"""Eval runner: `uv run python -m evals.run`.

Asks Claude every question in evals/questions.yaml with the Ledger MCP tools available
(MCP server spawned over stdio), scores the structured answers, and writes
reports/eval_results.md. Without credentials it writes a "not run" report and exits 0 (D-02).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.agent import AgentOutcome, ask
from evals.questions import QUESTIONS_PATH, Question, load_questions
from evals.report import render_not_run, render_results
from evals.scoring import ScoreResult, score

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "reports" / "eval_results.md"
DEFAULT_MODEL = "claude-sonnet-5-5"  # D-10
TRANSCRIPTS = REPO_ROOT / "reports" / "eval_transcripts.jsonl"


@dataclass
class QuestionResult:
    question: Question
    outcome: AgentOutcome
    score: ScoreResult


def grade(question: Question, outcome: AgentOutcome) -> QuestionResult:
    return QuestionResult(question, outcome, score(question.expected, outcome.submission))


def _request_extras(model: str) -> dict[str, Any]:
    # Server-side refusal fallback: if the model declines for policy reasons, the API retries
    # on its default fallback model instead of the question silently scoring as no_answer.
    return {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}


async def run_all(
    questions: list[Question],
    *,
    model: str,
    max_turns: int,
    concurrency: int,
    llm: Any = None,
    database_url: str | None = None,
) -> list[QuestionResult]:
    """Ask every question over one stdio MCP session. `llm` defaults to AsyncAnthropic();
    tests inject a scripted fake. `database_url` overrides DATABASE_URL for the server."""
    from mcp import StdioServerParameters

    if llm is None:
        from anthropic import AsyncAnthropic

        llm = AsyncAnthropic()
    env = {
        k: v
        for k, v in os.environ.items()
        if k in ("DATABASE_URL", "LEDGER_APP_DATABASE_URL", "PATH", "HOME")
    }
    if database_url:
        env["DATABASE_URL"] = database_url
        env["LEDGER_APP_DATABASE_URL"] = database_url
    # The eval runs as the demo user (the fixtures' owner), with a token minted for this run.
    with demo_mcp_token(database_url) as token:
        env["LEDGER_MCP_TOKEN"] = token
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "ledger.mcp"], cwd=str(REPO_ROOT), env=env
        )
        return await _ask_all(params, llm, questions, model, max_turns, concurrency, grade)


@contextmanager
def demo_mcp_token(database_url: str | None = None) -> Iterator[str]:
    """A temporary MCP token for the demo user, created and revoked as the DB owner."""
    import psycopg

    from ledger.auth.sessions import create_mcp_token, revoke_mcp_token
    from ledger.db import database_url as default_url
    from ledger.db import demo_user_id, libpq_url

    with psycopg.connect(libpq_url(database_url or default_url()), autocommit=True) as conn:
        demo = demo_user_id(conn)
        token = create_mcp_token(conn, demo, "eval run")
        token_id = conn.execute("select max(id) from mcp_tokens where user_id = %s", (demo,))
        tid = token_id.fetchone()[0]  # type: ignore[index]
        try:
            yield token
        finally:
            revoke_mcp_token(conn, demo, tid)


async def _ask_all(params, llm, questions, model, max_turns, concurrency, grade):  # type: ignore[no-untyped-def]
    from mcp import Client

    from evals.mcp_tools import McpExecutor

    sem = asyncio.Semaphore(concurrency)
    async with Client(params) as client:
        executor = McpExecutor(client)

        async def one(q: Question) -> QuestionResult:
            async with sem:
                outcome = await ask(
                    llm,
                    executor,
                    q.question,
                    model=model,
                    max_turns=max_turns,
                    request_extras=_request_extras(model),
                )
                res = grade(q, outcome)
                mark = "ok " if res.score.correct else "FAIL"
                print(f"{mark} {q.id} [{q.category}] {res.score.detail}", flush=True)
                return res

        return list(await asyncio.gather(*(one(q) for q in questions)))


def _has_credentials() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__)
    p.add_argument("--questions", type=Path, default=QUESTIONS_PATH)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--model", default=None, help=f"default: $LEDGER_EVAL_MODEL or {DEFAULT_MODEL}")
    p.add_argument("--ids", default=None, help="comma-separated question ids")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--max-turns", type=int, default=12)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--no-dotenv", action="store_true", help="don't read .env (tests)")
    args = p.parse_args(argv)

    if not args.no_dotenv:
        from dotenv import load_dotenv

        load_dotenv(REPO_ROOT / ".env")

    questions = load_questions(args.questions)
    if args.ids:
        wanted = set(args.ids.split(","))
        questions = [q for q in questions if q.id in wanted]
    if args.limit:
        questions = questions[: args.limit]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    if not _has_credentials():
        args.out.write_text(render_not_run("ANTHROPIC_API_KEY is not set", questions))
        print(f"ANTHROPIC_API_KEY not set: eval not run. Wrote instructions to {args.out}")
        return 0

    model = args.model or os.environ.get("LEDGER_EVAL_MODEL", DEFAULT_MODEL)
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    results = asyncio.run(
        run_all(questions, model=model, max_turns=args.max_turns, concurrency=args.concurrency)
    )
    args.out.write_text(render_results(results, model=model, started=started))
    with TRANSCRIPTS.open("w") as f:
        for r in results:
            row = {
                "id": r.question.id,
                "correct": r.score.correct,
                "failure": r.score.failure,
                "detail": r.score.detail,
                "error": r.outcome.error,
                "transcript": r.outcome.transcript,
            }
            f.write(json.dumps(row, default=str) + "\n")
    ok = sum(r.score.correct for r in results)
    print(f"{ok}/{len(results)} correct. Report: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
