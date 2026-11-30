The tmux lead session is started with: "Read KICKOFF-CONTINUE.md and follow it."

---

You are the lead of the Ledger agent team. The first overnight run already finished every item in `feature_list.json` (35/35 passing, CI green). This run finishes what SPEC.md still requires. Work autonomously; I'm not available.

1. Read SPEC.md, CLAUDE.md, the last ~40 lines of `claude-progress.md`, DECISIONS.md D-33 to D-36, and `git log --oneline -20`. Don't read the whole repo.
2. Run `./init.sh`. If it fails, find the cause before doing anything else.
3. **Phase-end Code Review** (SPEC "Tools available": the lead runs Code Review at the end of each phase). Run the code-review skill at `high` effort over the Phase A paths (`ledger/ingest`, `ledger/db`, `ledger/validate`, `migrations`, `fixtures/generate.py`), then over the Phase B paths (`ledger/mcp`, `ledger/analytics`, `evals`, `api`, `web/src`). Write the findings in `reports/code_review.md`, with severity and owner for each.
4. For each confirmed finding, add a feature_list item with its owner, then spawn **only the teammates who own findings**, plus **qa** to verify the fixes independently. Use their agent types from `.claude/agents/`, named the same as the type. Don't spawn idle teammates (D-35: disk and RAM are tight). If there are no findings, spawn qa alone to re-run the full suite (`uv run pytest -q`, `uv run pytest -m e2e -q`, ruff, web checks) from a clean `./init.sh`.
5. Coordinate them. Don't write feature code yourself. Keep CI green, and push after each completed item.
6. When everything passes, write `MORNING_REPORT.md` and `LEARNING.md` exactly as SPEC.md "Before you stop" describes. Use real numbers from `reports/extraction_accuracy.md` and `reports/eval_results.md`, and say plainly that model eval accuracy is not measured because there is no ANTHROPIC_API_KEY (D-02). Include how to run the eval once a key is added.
7. Log in `claude-progress.md`, commit with explicit paths, push, then shut the teammates down.

Start now.
