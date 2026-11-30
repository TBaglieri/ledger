# Ledger

Personal finance statement parser and AI analyst. **The full spec is in SPEC.md. Read it before doing anything, and re-read it whenever you're unsure.**

## Rules for every agent
- Only edit the files and directories your role owns (see "The team" in SPEC.md). To change anything else, message its owner.
- Work loop: read `claude-progress.md` and `git log` → run `./init.sh` → take your highest-priority unfinished item → write the test first → implement → verify → commit → log.
- Only flip `passes` in `feature_list.json` after running that item's steps. Never edit or delete steps.
- Never weaken a test, validation check, or ground-truth value to get something passing.
- Never commit `.env`, secrets, or anything in `private/`. Never use real financial data.
- Log judgment calls in `DECISIONS.md`, and anything blocked for more than ~30 minutes in `reports/blocked.md`.

## Stack
Python 3.12 + uv + pytest + ruff · Postgres (Docker Compose) · pdfplumber + pandas · official MCP Python SDK · FastAPI · React + TypeScript (Vite, strict) · Playwright · GitHub Actions

## Commands
(The lead fills these in once they exist: init, test, lint, run API, run web, run evals.)
