# Eval results

**Status: not run.** ANTHROPIC_API_KEY is not set, so no model accuracy numbers exist yet. Nothing below is a measured result.

What is verified without a key:

- Every expected answer is computed from `fixtures/truth` only (`uv run python evals/build_expected.py --check`; `uv run pytest tests/evals -q -k questions`).
- A scripted, non-LLM sequence of MCP tool calls reaches every expected answer (`uv run pytest tests/evals -q -k oracle`), so a real run measures the model's tool use and answer discipline, not tool bugs.
- The runner and scorer are unit-tested with a fake model: a correct answer, a wrong number, a tolerance edge, a correct unknown, a hallucinated answer to an unknown question, turn limits and tool errors (`uv run pytest tests/evals -q -k runner`).

## Question set (`evals/questions.yaml`)

| category | questions |
|---|---|
| lookup | 13 |
| aggregation | 18 |
| multi_step | 17 |
| flagged_data | 12 |
| unknown | 10 |
| **all** | 70 |

## How answers are scored

Claude gets the question, a system prompt and the read-only Ledger MCP tools (8: `list_accounts`, `get_holdings`, `get_transactions`, `get_performance`, `get_exposure`, `get_portfolio_totals`, `get_validation_issues`, `trace_value`),
and must finish by calling a `submit_answer` tool (`answer`, `unit`, `is_unknown`,
`explanation`). The scorer (`evals/scoring.py`) is deterministic, with no LLM judge:

- **number**: exactly one number is read from `answer` (handles `$`, commas, `(1.00)`, `-$5`)
  and compared as a Decimal within the question's stated tolerance (money: 0.005).
- **text / date / list**: case- and punctuation-normalized match (with listed aliases), any
  common date format, or an unordered set.
- **unknown**: correct only if `is_unknown` is true or the answer *starts* with an
  I-don't-know phrase. A concrete value given to an unknown question is a `hallucinated`
  failure.

## Known gap: records only an LLM can extract

Q039, Q040 depend on a truth record that sits in a prose section (the Harbor Point VTRB 3:1 split, `hp-t013`, `extraction_hint: llm`). Without an API key the ingest LLM fallback can't run (D-02), so the split isn't a transaction in the database. The section's raw text is kept on its `llm_unavailable` validation issue, which is how the tool-path oracle still answers these questions. A model has to find that text instead of a split row, so a miss here is partly a data gap and is reported separately.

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
