# Progress log

Append-only. Add an entry every time you finish (or abandon) an item. Never edit earlier entries.

Format:

```
## <YYYY-MM-DD HH:MM> · <role> · <item id> · <done | partial | blocked>
- What: ...
- Files: ...
- Tests: <command run> → <result>
- Problems / notes: ...
```

---

## 2026-11-30 · lead · L-01 · partial
- What: Harness set up: feature_list.json, init.sh (Docker or local Postgres 17 on :54329), smoke test, CI workflow, DECISIONS.md (D-01..D-13), expanded CLAUDE.md, base Python deps via uv.
- Files: feature_list.json, init.sh, tests/test_smoke.py, .github/workflows/ci.yml, pyproject.toml, uv.lock, .python-version, DECISIONS.md, CLAUDE.md, claude-progress.md, reports/blocked.md, ledger/__init__.py
- Tests: ./init.sh → smoke 2 passed; uv run ruff check . → clean
- Problems / notes: No Docker on this machine (D-01), no ANTHROPIC_API_KEY (D-02). CI result pending first push.

## 2026-11-30 · lead · L-01 · done
- What: CI green on both harness commits (python + web jobs). Owner installed Docker mid-run → init.sh now prefers Docker Compose (D-01 updated). Spawned fixtures, ingest, analyst, web, qa with their first batches.
- Tests: ./init.sh → smoke 2 passed; ruff clean; gh run 46388945213 → success
