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

## 2026-11-30 · qa · Q-01 / Q-04 · partial
- What: Created reports/bugs.md. Reviewed e15c675..b7dab35 (harness, docker-compose, init.sh retry): ruff clean, unit tests pass, CI green. Re-ran L-01 steps (./init.sh exit 0, ruff, CI success) → L-01 confirmed. Built Q-01 harness scaffold: tests/e2e/conftest.py starts API + built web/dist (via tests/e2e/_static_proxy.py, proxies /api) on free ports, fails on console errors / uncaught exceptions / API 5xx; smoke tests in tests/e2e/test_smoke.py. Chromium installed.
- Files: reports/bugs.md, tests/e2e/conftest.py, tests/e2e/_static_proxy.py, tests/e2e/test_smoke.py
- Tests: uv run pytest tests/e2e -m e2e -q → 3 skipped (api/web not built yet)
- Problems / notes: e2e DB fixture expects ledger.db.testing.throwaway_database(load_fixtures=True); will adapt to ingest's actual API when it lands. Asked web for data-testid conventions.
