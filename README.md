# Ledger

Ledger parses messy brokerage and crypto statements (PDF and CSV) into a clean Postgres dataset where every number traces back to its source file, page and line. It flags anything that doesn't reconcile instead of guessing, serves the data to a React dashboard where any number can be clicked to show its source, and lets Claude answer portfolio questions through an MCP server, with an eval suite that measures how often it's right. All data in this repo is synthetic.

## Architecture

```mermaid
flowchart LR
    S["Statements<br/>PDF + CSV<br/>fixtures/statements"] --> I["Ingest<br/>ledger.ingest<br/>rule parsers (pdfplumber, pandas)<br/>+ LLM fallback for prose"]
    I --> V["Validation<br/>ledger.validate<br/>reconciliation checks"]
    I --> DB[("Postgres 17<br/>accounts, securities, transactions,<br/>holdings, provenance, issues")]
    V --> DB
    DB --> A["ledger.analytics<br/>one place for all portfolio math"]
    A --> M["MCP server<br/>ledger.mcp (stdio, read-only)"]
    A --> API["FastAPI<br/>api/"]
    API --> W["React + TypeScript dashboard<br/>web/ (click any number → source)"]
    M --> C["Claude"]
    E["Eval runner<br/>evals/ (70 questions)"] --> C
    T["Ground truth<br/>fixtures/truth"] --> E
    T --> R["Accuracy report<br/>reports/extraction_accuracy.md"]
    I --> R
```

## Setup

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22.12+, and either Docker or a local Postgres 17 (`init.sh` uses Docker Compose when it's running, otherwise a project-local cluster in `.pgdata/`).

```bash
git clone https://github.com/TBaglieri/ledger.git && cd ledger
./init.sh                                          # Postgres, deps, migrations, load fixtures, smoke test
uv run uvicorn api.main:app --port 8000 &          # API
cd web && npm run dev                              # dashboard at http://localhost:5173
```

Optional: put `ANTHROPIC_API_KEY=...` in `.env` (never commit it) to enable the LLM extraction fallback and the eval run. Everything else works without it. See `CLAUDE.md` for the full command list (tests, lint, accuracy report, MCP server, evals).

## Latest numbers

### Extraction accuracy ([reports/extraction_accuracy.md](reports/extraction_accuracy.md))

Field-by-field comparison of parsed output against hand-verified ground truth.

| Set | Method | Record precision | Record recall |
|---|---|---:|---:|
| Dev (6 files, 94 truth records) | rule | 100.0% (93/93) | 100.0% (93/93) |
| Held-out, first blind run (6 files, 78 truth records) | rule | 98.2% (55/56) | 73.3% (55/75) |
| Held-out, after fixes | rule | 100.0% (75/75) | 100.0% (75/75) |
| Both sets | llm | not measured (no API key) | not measured (no API key) |

The held-out statements were never used to build the parsers; the first-run row is frozen and is the honest generalization number. The four records that only the LLM fallback can extract (1 dev, 3 held-out, all prose sections) are stored as `llm_unavailable` validation issues with their raw text instead of being guessed.

### AI analyst evals ([reports/eval_results.md](reports/eval_results.md))

**Not run yet: no `ANTHROPIC_API_KEY`**, so there is no measured model accuracy. The 70-question set (13 lookup, 18 aggregation, 17 multi-step, 12 flagged-data, 10 unknown) is built only from ground truth, and a scripted, non-LLM sequence of MCP tool calls reaches all 70 expected answers, so a real run measures the model rather than tool bugs. To run it: add the key to `.env`, then `uv run python -m evals.run`.

## More

- `SPEC.md`: what Ledger does and how it was built.
- `DECISIONS.md`: every judgment call, numbered (D-xx).
- `ledger/db/SCHEMA.md`: the database schema with example queries.
- `reports/`: extraction accuracy, eval results, bug log.
