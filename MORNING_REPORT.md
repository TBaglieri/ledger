# Morning report

**Date:** 2026-12-01 · **HEAD:** see `git log -1` · **Feature items:** 52/52 passing (35 from the first run, 16 code-review fixes CR-01..CR-16, and qa's verification Q-05)

## The short version

Everything SPEC.md asks for is built, tested and pushed, and CI is green. Most numbers on the dashboard and in the MCP tools trace back to a file, page, line and raw text; portfolio values and other derived numbers trace to the lines they were built from. Anything that doesn't add up is flagged, not fixed. The one thing not measured is how accurate Claude is: no `ANTHROPIC_API_KEY` was available (D-02). So the **AI eval accuracy and the LLM-extraction accuracy are not measured**. Everything around them is built and tested with a fake client, and one command runs them once you add a key (below).

This continuation run added a phase-end code review. It produced 20 findings, all 20 were confirmed with a test that failed on the old code, and all 20 were fixed. qa then verified each fix independently (Q-05).

## What's done

### Extraction accuracy (`reports/extraction_accuracy.md`)

| Set | Method | Record precision | Record recall |
|---|---|---:|---:|
| Dev: 6 files (3 PDF, 3 CSV), 94 truth records | rule | 100.0% (93/93) | 100.0% (93/93) |
| Held-out, **first blind run** (frozen): 6 files, 78 truth records | rule | 98.2% (55/56) | 73.3% (55/75) |
| Held-out, after fixes (no longer blind, D-32) | rule | 100.0% (75/75) | 100.0% (75/75) |
| Both sets | llm | not measured (no API key) | not measured (no API key) |

**The number to quote for generalization is the first blind held-out run: 98.2% precision and 73.3% recall.** The parsers never saw those files before that run. One file failed completely on a `(continued)` heading, and wrapped rows and footnote markers were missed. Those were fixed afterwards (D-32), so the 100% on held-out after fixes is not blind.

Four records exist only in prose sections that need the LLM fallback (1 dev, 3 held-out). Without a key, each one is stored as an `llm_unavailable` issue holding its raw text, not guessed (D-26).

### AI analyst eval (`reports/eval_results.md`)

**Status: not run.** There's no API key, so there's no model accuracy number. Here is what is verified without a key:

- **70 questions:** 13 lookup, 18 aggregation, 17 multi-step, 12 flagged-data, 10 where the right answer is "I don't know". Every expected answer is computed only from `fixtures/truth`.
- **A scripted, non-LLM oracle** reaches all 70 expected answers through the MCP tools. So a real run measures the model, not missing tools.
- **The runner and the deterministic scorer** (no LLM judge) are unit-tested with a fake model: wrong numbers, tolerance edges, hallucinated answers to unknown questions, turn limits, tool errors.
- **Known gap:** Q039 and Q040 depend on the one prose-only record (the VTRB split). Without a key, a model has to find it in the raw text of an `llm_unavailable` issue.

### Validation (`./init.sh` on the dev fixtures)

There are 7 validation issues, one per deliberate problem in the fixtures: `currency_mismatch`, `duplicate`, `invalid_date`, `missing_date`, `negative_holding`, `reconciliation`, `unknown_security`. There is also 1 `llm_unavailable` issue (the prose split). All of them are stored and shown on the dashboard, and none is fixed silently.

### Tests and CI (final Q-05 run, clean `./init.sh`)

Final run by qa from a clean `./init.sh` (exit 0: 6 files, the 7 expected issues plus 1 `llm_unavailable`):

| Check | Result |
|---|---|
| `uv run pytest -q` | **638 passed** (566 at the end of the first run) |
| `uv run pytest -m e2e -q` (Playwright, real browser) | **9 passed** |
| `uv run ruff check .` | clean |
| Web: typecheck, lint, build | clean |
| Web: vitest | **51 passed** |
| GitHub Actions CI | green on every push |

### Code review (`reports/code_review.md`)

| Phase | Findings | Owner | Result |
|---|---|---|---|
| A: ingest, db, validate | 10 (8 important, 2 nits) | ingest | all fixed |
| B: analytics, MCP, API | 7 (all important) | analyst (4), web (3) | all fixed |
| B: dashboard | 3 nits | web | all fixed |

None of the 20 changed a number for today's fixtures. They are edge cases that real statements, or an API key, would hit. The most important ones:

- An API error during LLM fallback used to throw away a whole file, including its rule-parsed rows.
- Performance treated a position with no price as worth 0, which inflated the gain.
- The transactions filters ran after the page limit, so counts were wrong.
- Tidewater coin deposits were recorded as cash movements.

Two more bugs turned up along the way, both fixed with tests:

- **BUG-021:** the API labelled local times as UTC when the database session wasn't set to UTC.
- **BUG-022:** qa's re-check of CR-04 found row-like lines still being merged into the previous row's description. The final rule (D-38) is that when a line is ambiguous, it's reported as unparsed rather than merged.

All bugs found over both runs (BUG-001 to BUG-022) are in `reports/bugs.md`. Each has an owner, severity, repro steps and the commit that fixed it. None is open.

## What's broken or blocked

- **No measured model accuracy** (D-02). Not a bug: add a key and run the commands below.
- **Disk is nearly full** (~0.8 GiB free on a 228 GB disk). The project uses about 1.4 GB. The rest is outside the project, about 13 GB of it in `~/Library/Caches`. Low disk caused ENOSPC errors in the first run and limited this one (D-29, D-35, D-39). **Please free some space before the next run.**
- **The 5-hour usage limit stopped the team 4 times** in total, once in this run (`reports/blocked.md`). Each time the work resumed with no loss beyond wall-clock time.
- **Known limits, marked in the code as shortcuts:**
  - When performance works out the opening positions backwards from the next snapshot, it ignores undated transactions (CR-10).
  - The `method=llm` filter is only tested on an empty result, because no LLM rows exist without a key (CR-12/13).

## Decisions to review (`DECISIONS.md`)

- **D-14:** totals are always per currency. With no FX rates in the data, there's no combined total, so "total in USD across everything" is answered as unknown.
- **D-15, D-20:** CSV exchange accounts have no statement balances. Their positions are derived from transactions and valued at the last trade price, labelled `derived`. A position with no price is `null`, never 0.
- **D-17:** performance uses simple return. Time-weighted return is more precise, but it can't be checked by hand against the ground truth.
- **D-24, D-32:** the held-out set, and the parser fixes made after its first blind run.
- **D-33:** the dashboard shows each account at its own latest date and **has no headline total**, because the accounts cover different dates. This is the most visible product choice: please check that you agree.
- **D-37:** code-review findings are confirmed by a failing test.
- **D-38:** how a PDF line after an activity row is classified. Ambiguous lines are reported as unparsed, never merged into the previous row. The tradeoff is that some real wrapped descriptions containing a decimal (e.g. `Series A preferred, 2.50 stated value`) will show up as unparsed sections, which go to the LLM fallback or become an issue, rather than being merged. Percentages count as rates, and dates after "due" or "maturity" are allowed, so bond descriptions still wrap.
- **D-39:** the final verification ran below 1 GiB free disk.

## How to run everything

```bash
./init.sh                                         # Postgres (Docker or local), deps, migrations, load fixtures, smoke test
uv run pytest -q                                  # unit + integration tests
uv run pytest -m e2e -q                           # browser tests (first time: uv run playwright install chromium)
uv run ruff check .
cd web && npm run typecheck && npm run lint && npm test && npm run build && cd ..
uv run python -m ledger.ingest.accuracy --holdout  # regenerate reports/extraction_accuracy.md
uv run uvicorn api.main:app --port 8000           # API
cd web && npm run dev                             # dashboard at http://localhost:5173
uv run python -m ledger.mcp                       # MCP server (stdio)
```

### Running the eval once you have a key

```bash
echo 'ANTHROPIC_API_KEY=sk-ant-...' >> .env        # .env is gitignored; never commit it
./init.sh
uv run python -m evals.run --limit 5               # quick smoke run
uv run python -m evals.run                         # all 70 questions → reports/eval_results.md
```

- **Model:** the default is `claude-sonnet-5-5` (D-10). Override it with `LEDGER_EVAL_MODEL` or `--model`.
- **Transcripts:** per-question transcripts go to `reports/eval_transcripts.jsonl`.
- **LLM extraction accuracy:** with the key set, `./init.sh` also runs the LLM fallback on the prose sections. Its results are cached in `.cache/llm/`. Then `uv run python -m ledger.ingest.accuracy --holdout` reports the LLM-extraction accuracy.
- **After a key-backed run,** update the README numbers.

## Where to read more

- **`LEARNING.md`:** the architecture, the 10 key design decisions, and interview questions with answers.
- **`README.md`, `SPEC.md`, `DECISIONS.md`.**
- **`reports/`:** accuracy, evals, bugs, code review, blocked log.
