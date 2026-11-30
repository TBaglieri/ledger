# Ledger — project spec

This file is the source of truth for the overnight build. The lead and every teammate re-read it whenever they're unsure about anything.

## Context

I'm a CS student (Python, Java, some TypeScript/React) and I'm asleep while this runs, so the lead acts as me: make reasonable decisions, write them down, and keep going. This project goes on my resume for software and data internships, so **correctness and traceability matter more than features.**

## The product

**Ledger** pulls in messy personal finance statements (brokerage and crypto, as PDFs and CSV exports), turns them into a clean Postgres dataset where **every number traces back to its source file, page, and line**, flags anything that doesn't reconcile, and lets an AI answer questions about the portfolio through an MCP server, with an eval suite that measures how often it's right. A React dashboard shows the same numbers.

### Phase A: ingestion and trust (finish completely before Phase B)

1. **Synthetic fixtures.** Realistic, messy sample statements in `fixtures/`: at least 3 brokerage-style PDFs (multi-page, tables that span pages, footnotes, inconsistent date formats) and 3 CSV exports from different "exchanges" (different column names, timezones, fee formats), covering at least 6 months. Include deliberate problems: a duplicate transaction, a missing date, a balance that doesn't reconcile, a split or transfer. For each file, write hand-verified ground truth in `fixtures/truth/*.json`. **Never use or commit real financial data.** Real statements go in `private/`, which is gitignored.
2. **Parsers** (Python, pandas, pdfplumber): one adapter per source format behind a common interface (object-oriented: `BaseStatementParser` → concrete parsers). Use plain parsing wherever possible. Use an LLM fallback (Anthropic API, structured JSON output, results cached to disk) **only** for PDF sections plain parsing can't handle, and label every LLM-extracted value as such.
3. **Provenance.** Every stored row records `source_file`, `page`, `line_or_row`, `extraction_method` (`rule` | `llm`), and the raw text it came from.
4. **Postgres schema** (Docker Compose): accounts, securities, transactions, holdings snapshots, provenance, validation issues. Migrations, not hand-run SQL.
5. **Validation engine.** Checks: balances reconcile (opening + transactions = closing), duplicates, missing or invalid dates, unknown securities, negative holdings, currency mismatches. Issues are stored and shown, never silently fixed.
6. **Extraction accuracy report.** Compare parsed output with `fixtures/truth/` and report precision/recall per field and per method (rule vs. LLM) in `reports/extraction_accuracy.md`.

### Phase B: AI analyst and dashboard

7. **MCP server** (official Python MCP SDK) with read-only tools: `list_accounts`, `get_holdings(date)`, `get_transactions(filters)`, `get_performance(period)`, `get_exposure(by)`, `get_validation_issues`, `trace_value(id)` (returns the source of a number). All math happens in SQL or Python, never in the LLM.
8. **Eval suite** in `evals/`: 40+ questions with exact expected answers computed from ground truth (lookups, aggregations, multi-step questions, trick questions about flagged or missing data, questions whose correct answer is "I don't know"). A runner asks Claude through the MCP tools, scores answers automatically, and writes `reports/eval_results.md` with an accuracy table and a written analysis of failure categories. If `ANTHROPIC_API_KEY` isn't set in `.env`, build and unit-test the runner, and leave clear instructions for running it.
9. **API and dashboard.** A FastAPI layer over Postgres plus React + TypeScript (Vite) with: portfolio value over time, holdings and exposure breakdown, a transactions table where clicking a number shows its source (file, page, raw text), and a validation issues panel.

## Engineering standards (all agents)

- Python 3.12 managed with `uv`, `pytest`, type hints, `ruff`. TypeScript strict mode.
- Write the test first for each feature. A feature isn't done until its tests and an end-to-end check pass.
- GitHub Actions CI: lint + tests on every push.
- Small commits with clear messages. Never commit secrets, `.env`, or anything in `private/`.
- README with a one-paragraph pitch, an architecture diagram (Mermaid), setup in under 5 commands, and the latest accuracy and eval numbers.

## Tools available

- **Superpowers skills:** use them for test-driven development, systematic debugging, and code review.
- **Context7:** check current docs for the MCP Python SDK, FastAPI, React, Vite, and pdfplumber before writing code that uses them.
- **Playwright:** QA tests the dashboard in a real browser, clicking through it like a user.
- **Frontend Design:** the web teammate uses it for the dashboard.
- **Code Review:** the lead runs it on the work so far at the end of each phase.
- **typescript-lsp / Python language server** (if installed): use their errors before running tests.
- **GitHub CLI (`gh`):** the repo is connected to GitHub, so push after each completed feature so CI runs.
- **`.env`:** may contain `ANTHROPIC_API_KEY`. Load it with python-dotenv. Never print or commit it.

## Harness (the lead sets this up before any feature work)

The lead creates the following files:

- `feature_list.json`: every feature above broken into small, testable items. Each item has `id`, `phase`, `category`, `description`, `owner`, `steps` (end-to-end verification steps), and `passes: false`. Agents may only flip `passes` to `true` after running its steps. **Editing or deleting steps is not allowed.** Only the lead adds items.
- `init.sh`: starts Postgres, installs dependencies, runs migrations, and runs a smoke test.
- `claude-progress.md`: an append-only log. Every agent adds an entry when it finishes an item (what, files, tests, problems).
- `DECISIONS.md`: every judgment call, with the alternative you didn't choose and why.
- **Expand `CLAUDE.md`** with the exact commands (`init.sh`, test, lint, run) once they exist. Teammates load it automatically.
- An initial commit and push.

**Every agent's work loop:** read `claude-progress.md` and `git log` → run `init.sh` → pick its highest-priority unfinished item owned by it → write the test first → implement → verify → commit → log → repeat.

## The team

The lead spawns each teammate **using its agent type from `.claude/agents/`**, with the names below, so their effort settings apply. Each teammate **owns** its directories and doesn't edit another agent's files. To change someone else's files, message that agent.

| Teammate (agent type) | Owns | Job |
|---|---|---|
| **fixtures** | `fixtures/` | Messy synthetic statements and ground truth. Separate from the parser author, so the ground truth is a real test. |
| **ingest** | `ledger/ingest/`, `ledger/db/`, `ledger/validate/`, `migrations/`, `docker-compose.yml` | Parsers, provenance, schema, validation, accuracy report. |
| **analyst** | `ledger/mcp/`, `evals/` | MCP server, eval set, eval runner, eval report. Writes eval questions from ground truth during Phase A, and builds the MCP server once the schema is stable. |
| **web** | `api/`, `web/` | FastAPI and React dashboard. Starts on the API with mock data during Phase A, then switches to real data. |
| **qa** | `tests/e2e/`, `reports/bugs.md` | Writes no feature code. Runs the full suite and end-to-end browser checks, reviews every new commit for bugs, unhandled edge cases, and numbers that don't match ground truth, and reports bugs to the owner with reproduction steps. Can set `passes` back to `false` if an item doesn't actually work. |

**The lead** doesn't write feature code. The lead maintains `feature_list.json`, splits work into tasks of a size each teammate can finish (5–6 per teammate at a time), unblocks teammates, resolves conflicts, keeps CI green, makes product decisions, and **waits for teammates instead of doing their work.** If a teammate stops or fails, the lead spawns a replacement of the same agent type with a summary of where it left off.

## Decision rules (because I'm not available)

- When unsure, choose the simplest option that keeps numbers correct and traceable, and log it in `DECISIONS.md`.
- Priority order: correctness > traceability > test coverage > features > polish.
- Never weaken a test, validation check, or ground-truth value to get something passing. Fix the code or report the issue.
- If something is blocked for more than ~30 minutes, write it up in `reports/blocked.md` and move to the next item.
- Don't add paid services or anything that needs my credentials, other than the optional `ANTHROPIC_API_KEY`.
- Don't stop just because Phase A is done. Continue into Phase B.

## Before you stop

When every item passes or you've done all you reasonably can, write:

1. `MORNING_REPORT.md`: what's done (with accuracy and eval numbers), what's broken or blocked, decisions I should review, and how to run everything.
2. `LEARNING.md`: a plain-English walkthrough of the architecture and the 8–10 most important design decisions (why provenance works this way, how reconciliation works, why the math isn't done by the LLM, how evals are scored, what failed and why). Write it so I can explain the project in an interview, including likely interview questions with short answers.
