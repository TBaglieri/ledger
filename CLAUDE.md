# Ledger

Personal finance statement parser and AI analyst. **The full spec is in SPEC.md. Read it before doing anything, and re-read it whenever you're unsure.** Also read DECISIONS.md: it holds conventions everyone must follow (locations, ports, test isolation, git rules).

## Rules for every agent
- Only edit the files and directories your role owns (see "The team" in SPEC.md and D-11/D-13 in DECISIONS.md). To change anything else, message its owner.
- Work loop: read `claude-progress.md` and `git log` → run `./init.sh` → take your highest-priority unfinished item → write the test first → implement → verify → commit → log.
- Only flip `passes` in `feature_list.json` after running that item's steps. Never edit or delete steps.
- Never weaken a test, validation check, or ground-truth value to get something passing.
- Never commit `.env`, secrets, or anything in `private/`. Never use real financial data.
- Log judgment calls in `DECISIONS.md`, and anything blocked for more than ~30 minutes in `reports/blocked.md`.

## Git (shared working tree, everyone on `main`)
- **Always commit with an explicit path list: `git commit -m "msg" -- <your paths>`.** The index is shared, so a bare `git commit` also commits whatever another agent has staged (this broke main once: a QA commit swept in web's staged deletions). Never `git rm` or `git add` files you aren't committing right now.
- Stage **only your own paths by name**: `git add fixtures/ tests/fixtures/`. Never `git add -A`, `git add .`, `git stash`, `git reset --hard`, `git clean`, or `git checkout --` on files you don't own.
- If `.git/index.lock` exists, wait a few seconds and retry.
- If `git push` fails with `cannot lock ref` (another agent pushed at the same moment), wait a few seconds and run `git push` again. Everyone shares one local `main`, so there's nothing to pull or rebase.
- Commit small with clear messages, then `git push`. When editing `feature_list.json` to flip `passes`, change only your item's `passes` line and commit it on its own.
- Your tests must not read another owner's test-data files (e.g. `tests/evals/data/`). Copy what you need into your own test directory, or read the published sources (`fixtures/`). Otherwise their edits turn your tests red.
- Added a dependency with `uv add`? Commit `pyproject.toml` and `uv.lock` immediately, in a commit of their own.

## Stack
Python 3.12 + uv + pytest + ruff · Postgres 17 (Docker Compose, or a local cluster when Docker is missing) · Alembic · pdfplumber + pandas · official MCP Python SDK · FastAPI · React + TypeScript (Vite, strict) · Playwright (Python) · GitHub Actions

## Commands
| What | Command |
|---|---|
| Bootstrap everything (Postgres, deps, migrations, load fixtures, smoke test) | `./init.sh` |
| Python tests (all unit/integration) | `uv run pytest -q` |
| One area | `uv run pytest tests/ingest -q` |
| Browser end-to-end tests | `uv run pytest -m e2e -q` (first time: `uv run playwright install chromium`) |
| Lint | `uv run ruff check .` (auto-fix: `uv run ruff check --fix .`; format: `uv run ruff format <your paths>`) |
| Migrations | `uv run alembic upgrade head` |
| Regenerate fixtures | `uv run python fixtures/generate.py` |
| Load fixtures into dev DB | `uv run python -m ledger.ingest load fixtures/` |
| Accuracy report | `uv run python -m ledger.ingest.accuracy` |
| MCP server (stdio) | `uv run python -m ledger.mcp` |
| Eval runner | `uv run python -m evals.run` |
| API | `uv run uvicorn api.main:app --port 8000 --reload` |
| Web dev server | `cd web && npm run dev` (port 5173, proxies `/api` to 8000) |
| Web checks | `cd web && npm run typecheck && npm run lint && npm test && npm run build` |
| CI status | `gh run list --limit 3` |

Some commands only work once their owner has built them (see `feature_list.json`).

## Tools and token budget
- Don't re-read the whole repo. Hand off through `claude-progress.md` and `git log`; keep task messages to a few lines.
- Load a skill only when the task needs it: Superpowers for TDD/debugging, Context7 for version-sensitive library APIs, frontend-design / `vercel-react-best-practices` / `web-design-guidelines` for `web/` only, Playwright for browser checks, Code Review at phase checkpoints (lead), `find-skills` only when no installed skill covers a real need.
- Graphify for targeted architecture questions: `graphify update .` (AST only, no API cost) builds `graphify-out/` (gitignored), then `graphify query "<question>"`, `graphify path "A" "B"` or `graphify explain "X"` instead of broad greps.
- The ponytail plugin favours the smallest working change. That never overrides SPEC.md: tests first, provenance, and validation are not "extra code".
- Effort comes from `.claude/agents/*.md` (`effort:`). Leave `CLAUDE_CODE_EFFORT_LEVEL` unset, or it overrides every teammate.
- Low disk (D-35): keep at most one dev server and one Playwright browser running; stop them when done; remove scratch worktrees and throwaway DBs.

## Environment
- `DATABASE_URL` defaults to `postgresql://ledger:ledger@localhost:54329/ledger` (dev DB; don't run tests against it).
- Tests that need a database use the throwaway-DB helper in `ledger/db/testing.py` (D-05).
- SQLAlchemy needs the `postgresql+psycopg://` form: convert `DATABASE_URL` in code, don't change the env var.
- `.env` may hold `ANTHROPIC_API_KEY`. Load it with python-dotenv, and never print, log or commit it. Currently it's **not set** (D-02), so anything calling Claude must have a fake-client test path.
- Models: `LEDGER_LLM_MODEL` / `LEDGER_EVAL_MODEL`, both defaulting to `claude-sonnet-5-5` (D-10). Load the `claude-api` skill before writing Anthropic SDK code.
