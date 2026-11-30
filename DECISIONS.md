# Decisions

Every judgment call made while the owner was asleep, with the alternative not chosen and why. Newest at the bottom. Any agent may append; use the next free `D-NN` number and sign with your role.

## D-01 · Postgres: Docker Compose first, local cluster as fallback (lead)
**Context:** At kickoff Docker wasn't installed on the build machine, but Homebrew PostgreSQL 17 was. The owner installed Docker a few minutes into the run, so **Docker Compose is now the primary path**.
**Decision:** `init.sh` uses Docker Compose whenever Docker is running and `docker-compose.yml` exists. It first stops the fallback cluster if that's holding the port. Otherwise it starts a **project-local Postgres 17 cluster** in `.pgdata/` (gitignored) on port 54329 with trust auth. `docker-compose.yml` is still written (ingest owns it) for other machines, and CI uses a `postgres:17` service container on the same port.
**Not chosen:** `brew services start postgresql@17` (a shared, machine-wide server that could collide with other projects and outlive the repo); installing Docker Desktop overnight (needs the owner's GUI login and license acceptance).

## D-02 · No ANTHROPIC_API_KEY available (lead)
**Context:** There's no `.env` and no key in the environment.
**Decision:** The LLM fallback and the eval runner are fully built and unit-tested against a **fake Anthropic client**. Without a key, the fallback uses `.cache/llm/` if present and otherwise records an `llm_unavailable` validation issue. It never guesses. The eval runner writes a report explaining how to run it. Once a key is added to `.env`, both work unchanged.
**Not chosen:** Skipping the LLM path entirely, which would leave spec item 2 untested.

## D-03 · Alembic for migrations (lead)
**Decision:** Alembic, with `alembic.ini` at the repo root, scripts in `migrations/`, and `env.py` reading `DATABASE_URL`. Owned by ingest.
**Not chosen:** Hand-rolled numbered SQL files (the spec says migrations, not hand-run SQL, and Alembic gives up/downgrade and history for free); yoyo/sqitch (less familiar to interviewers).

## D-04 · uv project layout (lead)
**Decision:** A non-packaged uv project (`[tool.uv] package = false`). Code runs from the repo root as modules (`python -m ledger.ingest`, `python -m ledger.mcp`, `uvicorn api.main:app`), and pytest uses `pythonpath = ["."]` with `--import-mode=importlib`.
**Not chosen:** An installable package with a build backend. It adds packaging config that every agent would have to keep in sync, with no benefit for an app.

## D-05 · Test isolation with throwaway databases (lead)
**Context:** Five agents share one machine and one Postgres server and may run tests at the same time.
**Decision:** Any test needing a database uses `ledger/db/testing.py` (ingest) to create a uniquely named database (`ledger_t_<random>`), migrate it, optionally load fixtures, and drop it afterwards. Nobody runs tests against the `ledger` dev database.
**Not chosen:** A shared `ledger_test` database with truncation between tests, which gives flaky cross-agent interference.

## D-06 · Money is Decimal end to end (lead)
**Decision:** Python `Decimal`, Postgres `NUMERIC`, and **strings** in JSON (truth files, API responses, MCP tool results). Comparisons are exact unless a tolerance is explicitly stated (eval answers may state one).
**Not chosen:** floats, which give rounding errors that break exact reconciliation and ground-truth comparison.

## D-07 · Location conventions for provenance (lead)
**Decision:**
- **PDF:** `page` is 1-based. `line_or_row` is the 1-based index into `page.extract_text().splitlines()` from pdfplumber (default settings) for that page. `raw_text` is that line's exact text. A record spanning multiple lines uses its first line and joins the lines with `\n` in `raw_text`.
- **CSV:** `page` is null. `line_or_row` is the 1-based **physical line number in the file** (the header is line 1, so the first data row is line 2). `raw_text` is that line exactly, without the trailing newline.
**Why:** A human can open the file and land on the exact line, and the fixtures author and the parser author can each derive it independently.
**Not chosen:** pandas row index (0-based, shifts with skipped rows, meaningless to a human); character offsets (not human-checkable).

## D-08 · Ports (lead)
Postgres **54329** (avoids clashing with any default 5432 server), API **8000**, web dev server **5173** (proxies `/api` to 8000).

## D-09 · Shared working tree, explicit staging (lead)
**Context:** All teammates work in the same checkout on `main`.
**Decision:** Stage only your own paths by name (`git add fixtures/ tests/fixtures/`). Never use `git add -A`, `git add .`, `git stash`, `git reset --hard`, `git checkout -- <others' files>` or `git clean`. If `.git/index.lock` exists, wait a few seconds and retry. Push with plain `git push`.
**Not chosen:** One worktree or branch per agent. That means merge overhead all night, and integration bugs found late. Directory ownership already keeps edits apart.

## D-10 · Default Claude model (lead)
**Decision:** `claude-sonnet-5-5` for both the LLM extraction fallback (`LEDGER_LLM_MODEL`) and the eval runner (`LEDGER_EVAL_MODEL`). Both can be overridden by env var.
**Not chosen:** Opus (better but roughly 5x the cost per eval run, so the owner is less likely to rerun it); Haiku (weaker at multi-step tool use, so it would understate what the system can do).

## D-11 · Unit test locations and ownership (lead)
| Path | Owner |
|---|---|
| `tests/test_smoke.py` | lead |
| `tests/fixtures/` | fixtures |
| `tests/db/`, `tests/ingest/`, `tests/validate/` | ingest |
| `tests/mcp/`, `tests/evals/` | analyst |
| `tests/api/` | web |
| `tests/e2e/` | qa |
| `web/src/**/*.test.tsx` | web |

## D-12 · Browser tests in Python Playwright (lead)
**Decision:** `pytest-playwright` in `tests/e2e/`, marked `e2e` and excluded from the default `pytest` run (`uv run pytest -m e2e` runs them).
**Not chosen:** TypeScript `@playwright/test`. It's a second test runner and config, and QA's ground-truth comparisons would need truth-loading code duplicated in TypeScript.

## D-13 · Root files owned by the lead (lead)
`pyproject.toml`/`uv.lock` (anyone may `uv add` a dependency, but must commit `pyproject.toml` and `uv.lock` right away in their own commit), `init.sh`, `.github/`, `CLAUDE.md`, `README.md`, `feature_list.json` (items/steps; owners flip their own `passes`), `DECISIONS.md` (append-only, anyone), `claude-progress.md` (append-only, anyone), `reports/blocked.md` (append-only, anyone), `ledger/__init__.py`.
