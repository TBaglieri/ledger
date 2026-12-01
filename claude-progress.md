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

## 2026-11-30 · ingest · I-01 · done
- What: docker-compose.yml (postgres:17, :54329, healthcheck, named volume); Alembic (alembic.ini, migrations/env.py reading DATABASE_URL or a config attribute); migration 0001 with source_files, provenance, accounts, securities, statements, transactions, holdings_snapshots, validation_issues. Every transaction/holding has provenance_id NOT NULL UNIQUE; extraction_method CHECK in (rule, llm); NUMERIC money. ledger/db/testing.py creates and drops a throwaway database per session (fixtures migrated_db_url, loaded_db_url, db_url).
- Files: docker-compose.yml, alembic.ini, migrations/, ledger/db/__init__.py, ledger/db/testing.py, tests/db/
- Tests: ./init.sh → exit 0 (with PGPASSWORD=ledger; reported the init.sh password bug to the lead); alembic downgrade base && upgrade head → OK; uv run pytest tests/db -q → 10 passed; two concurrent runs → both 10 passed.
- Problems / notes: init.sh psql needs PGPASSWORD under Docker (lead's file, reported). Preliminary schema sent to web; asked the lead to forward it to analyst.

## 2026-11-30 · fixtures · F-01 · partial (contract published)
- What: Published the ground-truth contract fixtures/truth/SCHEMA.md + fixtures/truth/schema.json. **ingest and analyst were notified** via SendMessage (commit cb64d9f).
- Files: fixtures/truth/SCHEMA.md, fixtures/truth/schema.json, tests/fixtures/conftest.py, tests/fixtures/test_schema.py
- Tests: uv run pytest tests/fixtures -q -k schema → 3 passed, 1 skipped (no truth files yet)
- Problems / notes: passes flips once generated truth files validate (F-02).

## 2026-11-30 · web · W-01 · done
- What: FastAPI app (`api/main.py`, `create_app(repo)`), `Repository` protocol (`api/repository.py`), in-memory `MockRepository` with synthetic data shaped like the planned schema, and Decimal services for holdings totals, value over time and exposure (`api/service.py`). Endpoints: /api/health, /api/accounts, /api/securities, /api/holdings?date=&account_id=, /api/transactions (account_id/start/end/type/symbol/flagged/method), /api/portfolio/value-over-time, /api/exposure?by=&date=, /api/validation-issues?severity=, /api/provenance/{transaction|holding}/{id}.
- Files: api/__init__.py, api/models.py, api/repository.py, api/mock_repository.py, api/service.py, api/main.py, tests/api/test_api.py
- Tests: uv run pytest tests/api -q → 34 passed; uvicorn + curl /api/health → {"status":"ok","source":"mock"}
- Problems / notes: Missing market values are null and excluded from sums with `is_complete: false` / `excluded[]`, never 0. Mock includes LLM rows, duplicate, missing date, unknown security, reconciliation gap, negative holding, currency mismatch, missing snapshot.

## 2026-11-30 · qa · Q-04 / Q-03 prep · partial
- What: Review passes over 911ff87..f443e80. Re-ran steps for I-01, I-02, W-01, I-05 → all confirmed (none set back). Filed BUG-001..014 (see reports/bugs.md); BUG-004 fixed in 03ab29b. Built independent D-14/D-15/D-19/D-20 truth oracle for Q-03 (tests/e2e/truth_oracle.py) with hand-computed tests on analyst's mini truth; e2e auto-marker now only applies to browser/server tests so the oracle tests run in CI.
- Files: reports/bugs.md, tests/e2e/conftest.py, tests/e2e/truth_oracle.py, tests/e2e/test_truth_oracle.py
- Tests: committed HEAD f443e80 → ruff clean, 150 passed / 3 skipped; CI green.
- Problems / notes: Q-01 blocked on W-02 (web/package.json not committed). F-01 treated as not passing until truth JSONs exist (agreed with lead).

## 2026-11-30 · fixtures · F-01..F-06 · done
- What: Contract (SCHEMA.md/schema.json) + deterministic generator producing 3 brokerage PDFs (Northbridge Q1, Cascade Mar-May, Harbor Point Q2) and 3 crypto CSVs (Bluefin NY offsets/embedded fee, Tidewater naive SGT/fee in TDC, Kestrel UTC/separate fee), truth JSON per file, securities master, generated README with every deliberate problem + location. Coverage 2026-01-05..2026-08-31. Issues: missing_date, invalid_date (Cascade), reconciliation +45.00 (Harbor), negative_holding (Bluefin), duplicate + unknown_security FLRB (Tidewater), currency_mismatch EUR (Kestrel). Split VTRB 3:1 in Harbor prose (llm); transfer Northbridge -> Cascade 5000.00. ingest and analyst notified of contract (F-01) and of the files/quirks.
- Files: fixtures/generate.py, fixtures/statements/*, fixtures/truth/*.json, fixtures/reference/securities.json, fixtures/README.md, tests/fixtures/*
- Tests: uv run pytest tests/fixtures -q → 67 passed; each item's -k step (schema/determinism/pdf/csv/issues/provenance/arithmetic) passes; generate.py run twice → git status --porcelain fixtures/ empty; ruff clean. Mutation check (wrong line, wrong amount in truth) → 6 tests fail as expected.
- Problems / notes: pdfplumber collapses runs of spaces to one, so printed lines use single spaces between words. D-21..D-23 logged.

## 2026-11-30 · analyst · AN-01 · done
- What: evals/build_expected.py generates evals/questions.yaml from fixtures/truth only: 69 questions (lookup 13, aggregation 18, multi_step 17, flagged_data 12, unknown 9), each with a derivation citing truth record ids. Follows D-14/D-15/D-17 and D-19 (new). Ambiguous questions (ties) aren't generated. Q039/Q040 (VTRB split) are marked needs_llm_extraction: the split exists only in a prose section, so it isn't in the DB without an API key.
- Also (AN-06 prep, passes not flipped): evals/scoring.py, evals/agent.py (manual Claude tool loop with a strict submit_answer tool), evals/mcp_tools.py (MCP v2 Client adapter), evals/report.py, evals/run.py (no-key path writes a "not run" report and exits 0). D-18 logged.
- Files: evals/*, tests/evals/* (incl. a hand-checked mini truth sample in tests/evals/data/mini, built by make_mini.py)
- Tests: uv run python evals/build_expected.py --check → no diff; uv run pytest tests/evals -q → 57 passed (-k questions: 12 passed)
- Problems / notes: Context7 needs owner OAuth, so MCP SDK 2.3.0 docs were read from the installed package source.

## 2026-11-30 10:22 UTC · lead · coordination · note
- What: All five teammates hit the account's 5-hour usage limit at ~09:34 UTC (resets 10:20 UTC) and stopped mid-task. Resumed all five at 10:22 with their next items. At the outage: 17/35 items passing (L-01, F-01..F-06, I-01..I-05, AN-01, W-01..W-04). Uncommitted WIP left in the tree: ledger/analytics/, tests/analytics/ (analyst), tests/ingest/test_loader_fixtures.py (ingest), fixtures/generate.py (fixtures). Told everyone to commit in smaller steps so work isn't stranded by a limit hit.
- Added since L-01: D-14..D-17, D-20 (valuation and currency rules), D-24 (held-out set); items AN-07, F-07, I-10.

## 2026-11-30 · web · W-02, W-03, W-04 · done
- What: Vite + React 19 + TypeScript (strict, noUncheckedIndexedAccess, exactOptionalPropertyTypes) dashboard in web/ with dev/build/typecheck/lint/test scripts and /api proxy to :8000. Views: portfolio summary, value-over-time SVG chart (incomplete dates drawn hollow/dashed and explained), holdings grouped by statement, exposure by asset class/security/account, validation issues (jump to row + source), transactions with filters. Clicking any number opens a source drawer (file, page, line, method, exact raw text with the value highlighted). Money is formatted from Decimal strings with BigInt, never floats. LLM values get a violet mark + "LLM" badge; flagged rows a red rule + issue badges; missing values read "missing", never 0.
- Files: web/** (src/App.tsx, src/components/*, src/lib/format.ts, src/api/*), tests/api/dump_web_fixture.py (regenerates web/src/test/api-fixture.json from the mock API)
- Tests: cd web && npm run typecheck && npm run lint && npm run build && npm test → all pass, 32 vitest tests; strict: true in tsconfig.app.json and tsconfig.node.json. Manual browser check with Playwright MCP (desktop light/dark, 390px mobile): all panels populated, clicking a transaction amount shows file/page/line/raw text.
- Problems / notes: testid conventions sent to qa. Data loads async; e2e tests must wait for elements.

## 2026-11-30 · fixtures · F-07 · done
- What: Held-out set (D-24) in fixtures/holdout/{statements,truth}. One new file per dev layout, each with a new account and a later period: Northbridge Q3, Cascade Jun-Aug, Harbor Point Q3 PDFs; Bluefin Sep-Dec, Tidewater Aug-Nov, Kestrel Sep-Nov CSVs. Each PDF has a wrapped two-line description, monthly subtotal rows inside the activity table, a footnote marker glued to a number, page breaks at new points (Northbridge's holdings table spans pages 1-2), and one prose section with extraction_hint=llm (cash merger, 2:1 split, tender offer with fee). No deliberate validation issues in the held-out set. Documented in the "Held-out set" section of fixtures/README.md. The dev files are byte-identical to before.
- Contract change (announced to ingest, analyst, qa): the schema.json source_file pattern now also accepts fixtures/holdout/statements/; SCHEMA.md mentions the held-out location. No field or value changes.
- Files: fixtures/generate.py, fixtures/holdout/**, fixtures/README.md, fixtures/truth/schema.json, fixtures/truth/SCHEMA.md, tests/fixtures/conftest.py, tests/fixtures/test_holdout.py, tests/fixtures/test_{schema,provenance,arithmetic,csv,issues,determinism}.py
- Tests: generate.py run twice → git status --porcelain fixtures/ empty; uv run pytest tests/fixtures -q -k holdout → 77 passed; tests/fixtures → 165 passed; ruff clean on my paths. Subtotals and closing cash hand-checked (NB 3120.31, CB 1334.23, HP 4990.37).
- Problems / notes: ingest's loader only scans fixtures/statements/ and qa's oracle only fixtures/truth/*.json, so neither picks up the held-out files. The full suite currently has 6 failures outside my area (CAD/mini data in analytics/evals/e2e oracle), not caused by fixtures. Fixed a test assumption (llm prose quantity can be negative).

## 2026-11-30 · ingest · I-02, I-05 · done
- What: BaseStatementParser + ParserRegistry (clear UnknownFormatError / AmbiguousFormatError), truth-aligned dataclasses with validated Provenance. LLM fallback: unparsed sections only, structured JSON output validated again in code, .cache/llm/ keyed by sha256(model, prompt version, system, prompt), llm_unavailable without a key, server-side refusal fallback with the serving model recorded.
- Files: ledger/ingest/{base,models,registry,llm_fallback}.py, tests/ingest/test_interface.py, tests/ingest/test_llm_fallback.py
- Tests: uv run pytest tests/ingest -q -k interface → pass; -k llm (with and without ANTHROPIC_API_KEY) → pass

## 2026-11-30 · ingest · I-03, I-04 · done
- What: CSV parsers (pandas, physical-line provenance, refuses row/line drift) for Bluefin (offset tz, embedded fee), Tidewater (naive UTC+8, fee in TDC), Kestrel (Z, separate fee). Rule-based PDF parsers for Northbridge, Cascade and Harbor Point on a shared engine: explicit boilerplate patterns; unmatched lines become UnparsedSections (D-25).
- Files: ledger/ingest/parsers/*, tests/ingest/test_csv_parsers.py, tests/ingest/test_pdf_parsers.py, tests/ingest/truth_helpers.py
- Tests: -k csv → 9 passed (all fields exact incl. timestamp_utc, fee, location, raw_text); -k pdf → 13 passed; Harbor Point corporate-actions prose reported as unparsed p3 lines 6-9.

## 2026-11-30 · ingest · I-06, I-07 · done
- What: loader CLI `python -m ledger.ingest load <dir>` (reads <dir>/statements only, never holdout/ per D-24; per-file replace; per-file error isolation; runs validation). Validation engine: 7 checks as pure functions + DB runner that only replaces its own rows.
- Files: ledger/ingest/{loader,__main__}.py, ledger/validate/*, migrations/versions/0003_*, tests/ingest/test_loader*.py, tests/validate/*
- Tests: ./init.sh → exit 0; second load → identical counts in all 8 tables; -k loader → 13 passed; tests/validate → 20 passed. Validation finds exactly the 7 truth expected_issues at their locations, plus 1 llm_unavailable (D-26).
- Problems / notes: fixed QA BUG-003/005/009/010/012/013/014 (tests/ingest/test_bugfixes.py). Decisions D-25..D-27.

## 2026-11-30 · ingest · I-08, I-09 · done
- What: accuracy report (per field, per method, missed/spurious/wrong lists). Rule extraction is 93/93 records exact; llm recall 0/1 without a key. LLM schema gained split_ratio/counterparty_account_id. ledger/db/SCHEMA.md documents every table plus tested example SQL.
- Files: ledger/ingest/accuracy.py, reports/extraction_accuracy.md, ledger/db/SCHEMA.md
- Tests: uv run python -m ledger.ingest.accuracy → report written; -k accuracy → 4 passed (hand-computed example). Example queries run on the dev DB → rows.
- Announcement: schema STABLE, sent to web and to the lead (lead forwards to analyst, who isn't addressable from ingest).

## 2026-11-30 · analyst · AN-07 · partial (steps 1-2 pass; step 3 waits on W-05)
- What: ledger/analytics (D-16): accounts, holdings_on, derived_positions, account_values, value_series, exposure, performance, transactions (SQL totals), validation_issues, trace. Follows D-14/D-15/D-17/D-19/D-20 and D-25 (new: no values outside coverage). Exposure discloses each statement account's snapshot date. BUG-001/002 (scorer) and BUG-011 (builder cross-currency sums) fixed with regression tests.
- Files: ledger/analytics/*, tests/analytics/* (truth_db.py loads truth JSON straight into a throwaway DB; the fixture tests use the real loader)
- Tests: uv run pytest tests/analytics -q → 32 passed (hand-checked mini sample + real fixtures vs evals/build_expected.py helpers)
- Problems / notes: step 3 (api/ imports ledger.analytics) is web's W-05; web has the API summary.

## 2026-11-30 · analyst · AN-02, AN-03, AN-04 · done
- What: MCP server (official SDK 2.3, MCPServer, stdio) `uv run python -m ledger.mcp` with list_accounts, get_holdings, get_transactions, get_performance, get_exposure, get_validation_issues, trace_value. Each tool opens a read-only connection and calls ledger.analytics. Bad input raises ToolError with a readable message. Accounts resolve by number or institution name.
- Files: ledger/mcp/__init__.py, __main__.py, server.py; tests/mcp/test_server.py
- Tests: uv run pytest tests/mcp -q -k 'accounts or holdings' → 13 passed (incl. a write through the server connection → ReadOnlySqlTransaction); -k 'transactions or performance or exposure' → 18 passed; -k 'issues or trace' → 10 passed; stdio subprocess test → passed. Expected values come from fixtures/truth via build_expected helpers.
- Problems / notes: LLM-only truth rows (the VTRB split, hp-t013) are absent without an API key; count tests assert rule rows ⊆ stored ⊆ truth.

## 2026-11-30 · analyst · AN-07 · done
- Tests: uv run pytest tests/analytics -q → 32 passed; currency-mixing and unpriced=null tests pass; grep shows ledger/mcp/server.py and api/{backend,service,main,models}.py use ledger.analytics (api/service.py only sums analytics' per-currency account totals within one currency).

## 2026-11-30 · qa · Q-01 done; Q-04 Phase A audit · partial
- What: Verified every newly flipped item (F-01..F-07, I-03, I-04, I-06..I-09, AN-01, W-02..W-04) step by step in a clean worktree, plus independent checks (own pdfplumber/CSV provenance script, own parser-vs-truth field compare, own SQL on loaded dev DB). None set back. Q-01 flipped after `uv run pytest -m e2e -q -k smoke` → 3 passed. Added tests/e2e/test_dashboard.py (panels, click-to-source vs API, console-error meta-test; Q-02/Q-03 truth tests skip until W-05). 10 bugs verified fixed; BUG-015 (duplicate D-25) and BUG-016 (my CI break, fixed in ca04416) filed.
- Files: reports/bugs.md, tests/e2e/test_dashboard.py, tests/e2e/test_truth_oracle.py, tests/e2e/data/oracle_truth/, feature_list.json (Q-01 passes)
- Tests: uv run pytest -m e2e tests/e2e → 7 passed, 3 skipped (mock API); uv run pytest tests/e2e -q → 3 passed
- Problems / notes: Q-02/Q-03 wait on W-05 + BUG-006..008. Q-04 flips after the Phase B audit.

## 2026-11-30 15:22 UTC · lead · coordination · note
- What: Second team-wide usage-limit stop at 11:05 UTC (reset 15:20 UTC). Resumed ingest, analyst, web and qa; fixtures stays on standby (all F items done). Passing at resume: 27/35; open: I-10, AN-05, AN-06, W-05, Q-02, Q-03, Q-04, L-02.
- Incident: CI red since b52220f. Root cause: qa commit 06fb24f ran a bare `git commit`, which also committed web's staged deletions of api/mock_repository.py and api/repository.py (shared index), so HEAD had half of web's refactor. New rule in CLAUDE.md (1dc1754): always `git commit -m ... -- <paths>`. web is committing the finished refactor to restore green.

## 2026-11-30 · ingest · I-10 · done
- What: `python -m ledger.ingest.accuracy --holdout` adds a held-out section with a frozen first-run block (marker-delimited, carried forward verbatim) and a *Current (after fixes)* block. A file that fails to parse counts as fully missed instead of aborting. llm accuracy is reported as "not measured (no API key)" with the affected records listed.
- First run (blind, code 0b9668e, committed in cdebdf3 before any parser change): rule precision 98.2% (55/56), recall 73.3% (55/75). Northbridge Q3 failed entirely on a "(continued)" heading; wrapped rows, glued footnote markers and subtotal rows were missed.
- Fixes (96b3ac3, each logged in D-32): a bad line is unparsed instead of fatal; (continued) headings; wrapped descriptions; glued markers stripped from values; subtotal/total rows as boilerplate; notice and corporate-action sections. Unit-tested on synthetic lines only (tests/ingest/test_pdf_engine.py).
- After fixes: held-out rule 75/75 records exact (100%/100%), dev still 93/93. The 3 llm-only prose records per set are reported as unparsed and not measured (no key).
- Tests: uv run pytest tests/db tests/ingest tests/validate -q → 116 passed. The frozen block at HEAD is byte-identical to cdebdf3.
- Problems / notes: the disk hit ENOSPC mid-item (reported to the lead); only ~2.4 GiB was free when work resumed. The loader skips fixtures/holdout/ (tested by test_loader_never_loads_holdout).

## 2026-11-30 · analyst · AN-05, AN-06 · done
- What: AN-05 tests/evals/test_oracle.py: a scripted, non-LLM sequence of MCP tool calls answers all 70 questions; the oracle only selects and compares values from tool results. Unknown answers must be backed by tool evidence. Writing it exposed tool gaps, fixed in the tools, not the answers (D-31): coverage now includes snapshot dates (Harbor Point's 03-31 opening snapshot), snapshots are performance points with securities_change, plus get_transactions account_kind/count_by_month, optional dates in get_holdings/get_exposure, statements in list_accounts, and issue counts. Q039/Q040 (VTRB split, LLM-only record hp-t013) are answered from the raw text kept on the llm_unavailable issue. AN-06: the no-key run writes reports/eval_results.md (status not run, question set, scoring rules, known gap, exact run commands). The results report adds gap-excluded accuracy and a data-driven failure analysis. run_all is tested end to end over stdio with a fake model.
- Also: web's latest-per-account mode (on=None), portfolio_totals, account_id on account groups; validation_issues location falls back to source_file/details (web's report); D-25 → D-28 refs (BUG-015).
- Files: ledger/analytics/*, ledger/mcp/server.py, evals/*, tests/{analytics,mcp,evals}/*, reports/eval_results.md, DECISIONS.md (D-31)
- Tests: uv run pytest tests/evals -q -k oracle → 71 passed; -k runner → 56 passed; tests/evals+analytics+mcp → all pass; `env -u ANTHROPIC_API_KEY uv run python -m evals.run` → exit 0, report written.
- Problems / notes: no ANTHROPIC_API_KEY (D-02), so no measured model accuracy yet. Disk was full mid-session (ENOSPC, reported to lead); 2.2 GB free now.

## 2026-11-30 20:22 UTC · lead · coordination · note
- What: Third team-wide usage-limit stop (~16:15–20:20 UTC). Resumed web (BUG-020 first: frontend work uncommitted in the tree, then BUG-019, BUG-018) and qa (verify W-05/D-33 on HEAD, then re-run W-03, W-04, Q-01 and finish the Phase B audit). analyst on light duty for analytics questions; ingest and fixtures on standby. Passing at resume: 27/35; open: W-03, W-04, W-05, Q-01, Q-02, Q-03, Q-04, L-02.
- Problems / notes: disk ~1.4 GiB free (13 GB in ~/Library/Caches, outside the project; flagged to the user).

## 2026-11-30 · web · W-05 (+ BUG-006/007/008/018/019/020, W-03/W-04 re-verified) · done
- What: API reads everything from ledger.analytics (D-16) through a Backend protocol: PostgresBackend (default; read-only session on DATABASE_URL) and RecordedBackend (analytics results recorded from the fixture DB, unit tests/offline only, LEDGER_API_BACKEND=recorded). Enum-like values pass through (BUG-006), totals are per currency (BUG-007), cash is a stated/derived balance and CSV accounts are derived (BUG-008), api/ adds no numbers: latest mode uses analytics on=None and as-of totals use analytics.portfolio_totals (BUG-018), exposure defaults to latest-per-account (BUG-019). Dashboard rebuilt on the new contract (BUG-020) with the lead-approved D-33 design: latest value per account with its date, coverage strip, no cross-date total, as-of totals labelled "N of M accounts have data", per-account/per-currency chart with table view, derived/unpriced marks, multi-ref source panel, closing-balance issues link to their statement line.
- Files: api/{backend,main,models,service}.py, tests/api/{test_api.py,test_api_postgres.py,record_backend.py,recorded_data.json,dump_web_fixture.py}, web/src/**, DECISIONS.md (D-33)
- Tests: uv run pytest tests/api -q → 58 passed (23 against a throwaway DB loaded with fixtures, compared with fixtures/truth: accounts, all transactions by file/page/line incl. raw_text, holdings, closing cash, account totals, issues); ./init.sh + uvicorn + curl /api/transactions → 70 fixture rows from Postgres, /api/health source=postgres; cd web && typecheck, lint, 45 vitest, build → pass; uv run pytest -m e2e -k smoke → 3 passed; browser: tx amount click shows file/page/line/method and raw_text identical to /api/provenance.
- Problems / notes: Disk is nearly full (1.4 GiB). Re-record after analytics changes: PYTHONPATH=. uv run python tests/api/record_backend.py && PYTHONPATH=. uv run python tests/api/dump_web_fixture.py. testids for positions changed (see message to qa).

## 2026-11-30 20:40 UTC · lead · L-02 · done
- What: README.md with a one-paragraph pitch, Mermaid architecture diagram, 4-command setup, and the latest extraction accuracy (dev rule 93/93; held-out first blind run 98.2% precision / 73.3% recall, after fixes 75/75; llm not measured) and eval status (not run: no key; 70 questions, oracle reaches all 70).
- Tests: step 1: fresh `git clone` of f1990b7 into the scratchpad, `PGPORT=54339 ./init.sh` → exit 0 (6 files, 7 validation + 1 llm_unavailable issues, smoke 2 passed); API on :8000 reports source=postgres; `npm run dev` on :5173 proxies /api; the dashboard renders in Playwright with 0 console errors (NB-4471-2093 = $20,384.20, matching the QA oracle). Port 54339 only because the dev DB holds 54329; a clean machine uses the README commands as written. Step 2: every README number grepped back to reports/extraction_accuracy.md and reports/eval_results.md. Clone, its Postgres and the servers removed afterwards.
- Problems / notes: I stopped web's idle dev servers (pids 55046, 55068) to free the ports, per web's offer; told web.

## 2026-11-30 · qa · Q-01, Q-02, Q-03, Q-04 · done
- What: Re-verified W-05 and D-33 on committed HEAD; verified BUG-018/019/020 fixed. Rewrote Q-02/Q-03 for the new API (data-refs, source-item, per-account chart points; D-30 for the LLM record without a key). Found and fixed a QA harness bug (test proxy dropped repeated query params, 0156d1a). Flipped Q-01/Q-02/Q-03 after running their steps in a clean worktree. Phase B audit from a clean ./init.sh: every Phase B item re-run (incl. L-02 setup in a clean checkout on its own cluster), all pass; flipped Q-04.
- Files: tests/e2e/test_dashboard.py, tests/e2e/_static_proxy.py, tests/e2e/conftest.py, tests/e2e/truth_oracle.py, reports/bugs.md, DECISIONS.md (D-30), feature_list.json (Q-01..Q-04)
- Tests: uv run pytest -q → 566 passed; uv run pytest -m e2e -q → 9 passed; ruff clean; CI green
- Problems / notes: 21 bugs filed over the night (incl. BUG-016/017 that were QA's own), all fixed. Worktree and test cluster removed; 0 leftover ledger_t_ DBs; disk ~1.5 GiB free.
- Correction to the entry above: 20 bugs were filed (BUG-001..BUG-020), not 21; all fixed.

## 2026-11-30 · web · CR-14, CR-15, CR-16 · done (CR-13 waits on analyst's CR-12)
- What: CR-14 CurrencyTotal.refs deduped in api/service.py (analytics repeats position/price/cash refs). CR-15 AccountHoldings.date is optional; an account with no statement period returns date null + out_of_coverage instead of a 500, and the holdings table says "No statement coverage". CR-16 transactions table hides "Loading…" on error; LatestValues/ExposurePanel only say "different dates" when they differ; ValueChart takes accountIds so swatch slots match the latest-values table.
- Files: api/{service,models}.py, tests/api/{test_api,test_api_postgres}.py, web/src/** (incl. new LatestValues.test.tsx, TransactionsTable.test.tsx), web/src/test/api-fixture.json
- Tests: each new test failed first. tests/api 60 passed; web typecheck/lint/build pass, vitest 51 passed; uv run pytest -q on a clean HEAD worktree → 578 passed; ruff clean.
- Problems / notes: in the shared tree, uv run pytest shows ~20 failures in tests/analytics, evals, mcp from other teammates' uncommitted ledger/ edits; clean HEAD is green.

## 2026-11-30 · ingest · CR-01..CR-04 · done
- CR-01 (a2c7c77): any `anthropic.APIError` (connection, timeout, 429, 401, 5xx) during LLM fallback becomes an `llm_unavailable` issue for that section only; never cached; the file's rule rows, holdings and balances are stored.
- CR-02 (26a2789): an LLM holding with a blank symbol is `llm_invalid_output`; `load_directory` records any per-file store exception in `summary.errors` and carries on, and validation still runs.
- CR-03, CR-04 (c94872b): each unparsed PDF line keeps the `as_of` it was read under, and groups split on a date change. A line after an activity row merges as overflow only if it neither starts with a date nor ends with a number or amount. The item text's "no date or number anywhere" rule broke held-out nbh-t003 (`due 08/31/2027 [3]`), so the narrower rule is logged in D-38.
- Tests: tests/ingest/test_code_review.py (each test failed on the old code first). uv run pytest -q → 593 passed; ruff clean; accuracy --holdout: dev 93/93, held-out rule 75/75, frozen block byte-identical.

## 2026-11-30 · analyst · CR-09..CR-12 done
- CR-12 (d5e60b8): `ledger.analytics.transactions` gains `flagged: bool|None` and `method: 'rule'|'llm'`, both in SQL before LIMIT; `count` = all matches, `returned` = page. web told (CR-13).
- CR-09/10/11 (7a4e02c): NULL-amount external flows → net_external_flows/gain None plus `unvalued_flow_refs`; an opening with no snapshot on or before it rolls the first later snapshot back through the transactions, and positions held at the opening make that currency's start total unknown; unpriced positions at opening/snapshot-only points count as incomplete; `to_jsonable` uses format(x, 'f').
- Fixture numbers unchanged: oracle 70/70, full suite 595 passed, ruff clean.

## 2026-11-30 · web · CR-13 · done
- What: /api/transactions passes method and flagged (True/False) to ledger.analytics.transactions (analyst's CR-12), so filtering happens in SQL before LIMIT and count is every match; the Python post-filter is gone and totals now come from SQL for every filter. RecordedBackend replays the same filters. Re-recording exposed two bugs, both fixed: a `method` kwarg collided with the backend's call-name parameter (now positional-only), and timestamp_utc was strftime'd without converting to UTC (a non-UTC DB session served local time labelled Z; values now match fixtures/truth).
- Files: api/{backend,service}.py, tests/api/{test_api,test_api_postgres}.py, tests/api/recorded_data.json, web/src/test/api-fixture.json
- Tests: new Postgres test failed first (flagged=false&limit=2 gave count 2, expected 64); new UTC test failed first. tests/api 62 passed; vitest 51 passed; uv run pytest -q 601 passed; ruff clean.

## 2026-11-30 · qa · Q-05 batch 1 (CR-14, CR-15, CR-16) · verified
- Each regression test fails with the fix reverted to its parent and passes on HEAD 5cbb9d6, in a clean worktree (since removed). Each test reproduces the reviewer's finding itself, not a weaker version.
- Independent checks: Postgres refs unique; all 9 dashboard requests return 200 with a no-coverage account. Browser: matching swatch slots even when an account has no series, "all on <date>" text, transactions error state without loading text, no console errors apart from the injected 500s.
- Full suite at 5cbb9d6: 595 passed, ruff clean, web checks clean. None set back. Q-05 stays false (CR-05..08 and CR-13 still to verify, plus the final clean ./init.sh run).
- Results are in reports/bugs.md under "Code review fixes · 2026-11-30".

## 2026-12-01 · ingest · CR-05..CR-08 · done
- CR-05 (9a8503a): the negative_holding check uses the earliest snapshot as the opening position only when it is dated on or before period_start, or when snapshots exist on two or more dates (a lone closing snapshot is never added). A fee in a cash currency (any row or base currency in the data) is cash, not a position.
- CR-06 (b4589d4): Tidewater amount is 0.00 for coin deposits and withdrawals, and a USD fee is included in the amount (SCHEMA.md).
- CR-07 (d8020f9): accuracy keys a second parsed record at a location already matched separately, so it counts as spurious (`parsed@p:l#2`).
- CR-08 (795bf09): `throwaway_database(load_fixtures=True)` loads with `LLMFallback(client=None)` and an empty temp cache (no API calls, no local-cache dependence) and raises when `summary.errors` is non-empty; the DB is still dropped. `display_path` is relative to the repo root.
- Tests: tests/{ingest,validate}/test_code_review.py, tests/ingest/test_accuracy.py, tests/db/test_testing_helper.py (each failed on the old code first). uv run pytest -q → 607 passed; ruff clean; ./init.sh → same 7 validation issues + 1 llm_unavailable; accuracy --holdout → dev 93/93, held-out rule 75/75, frozen block byte-identical.
- Problems / notes: DECISIONS.md now has two entries numbered D-38 (ingest's from c94872b and the lead's from f732731); told the lead.

## 2026-11-30 · qa · Q-05 batch 2 (CR-09 to CR-13, plus the UTC fix) · verified
- Each regression test fails on its fix's parent, failing as the reviewer described, and passes on HEAD f732731 in a clean worktree (since removed). None set back.
- Independent checks: in a New York Postgres session, API counts for every method/flagged filter at limit 1/2/500 match direct SQL. All 70 served `timestamp_utc` and `date` values equal fixtures/truth. In the browser the filters give the right counts with no console errors.
- Filed BUG-021 (web, medium, fixed in 99fdf8e) for the record. Full suite at f732731: 604 passed, ruff clean, web checks clean.
- Still to verify: CR-01 to CR-08, then the final clean ./init.sh run. Q-05 stays false.

## 2026-12-01 · qa · Q-05 batch 3 (CR-01 to CR-08) and final run · CR-04 set back
- CR-01 to CR-03 and CR-05 to CR-08 verified: each regression test fails on its fix's parent and passes on HEAD fe03211, and each item's steps were re-run.
- CR-04 set back to false (07a3ed8). BUG-022 (ingest, medium): the D-38 rule still silently merges row-like lines such as `7/17/2026 Stock Split KGSL`, `Interest 12.50 USD` and `Withdrawal 1,234.56 CR`. Dev 93/93 and held-out 75/75 still hold.
- Final run (D-39): clean ./init.sh exit 0, 7 issues; pytest 607 passed; e2e 9 passed; ruff clean; web checks clean; no ENOSPC.
- Q-05 stays false until BUG-022 is fixed. Then re-run the CR-04 checks, `pytest -q` and ruff.

## 2026-12-01 · ingest · CR-04 / BUG-022 · done
- What: qa found row-like lines that the first D-38 rule still merged. `ROW_LIKE` in pdf_base.py now also catches loose leading dates (`7/17/2026`, `07/17/26`), a 2-decimal amount anywhere (`12.50 USD`, `1,234.56 CR`, `12.00 †`, `25.00 —`) and a trailing bare date (`Ex-date 07/10/2026`). Text with coupons and maturities still wraps (`4.125% due 08/31/2027 [3]`). D-38 is revised to match. Fix 5b27948, flip c872c70; report regenerated on c872c70.
- Tests: the 8 BUG-022 lines failed before the fix; 3 merge controls added. uv run pytest -q → 618 passed; ruff clean; accuracy --holdout → dev 93/93, held-out rule 75/75, frozen block byte-identical.

## 2026-12-01 · qa · Q-05 done
- BUG-022 fix (5b27948) verified: the 8 new CR-04 cases fail on the parent and pass on HEAD, my probe lines are now unparsed, and holdout is 75/75 with dev 93/93. Two ambiguous lines still merge (`2-for-1`, `80.000 sh`); I accepted them and noted them in bugs.md.
- Final run at d3bdf41: init.sh 7 issues, pytest 618, e2e 9, ruff clean, vitest 51. Q-05 flipped (bb9895c). No open bugs.

## 2026-12-01 · ingest · CR-04 / BUG-022 (lead principle) · done
- What: the lead decided that ambiguous lines become unparsed. `looks_like_row` in pdf_base.py now lets an overflow line merge only when it has no leading transaction keyword, no date (strict or loose) except one right after due/maturity/matures/maturing, and, once those dates are removed, no decimal number and no trailing number. D-38 is rewritten with the principle. Commit 1c8ba4d; CR-04 was already true (c872c70, verified by qa in dec85fe), so there was nothing to flip. Report regenerated on 1c8ba4d.
- Tests: `CR04_PROBES` in tests/ingest/test_code_review.py has 31 lines (qa's 8 BUG-022 lines, the 6 strict date shapes, number, keyword and mid-line-date lines, and 7 that must merge). The 7 new cases failed on c872c70. uv run pytest -q → 633 passed; ruff clean; accuracy --holdout → dev 93/93, held-out rule 75/75, frozen block sha1 369defbc unchanged.
- Problems / notes: qa's original 19 probe lines aren't recorded anywhere; I've asked qa for them so the test matches exactly.

## 2026-12-01 · qa · CR-04 re-verified (1c8ba4d, 5b90fdf)
- The new rule's 7 cases fail on the parent and pass on HEAD. All 19 qa probe lines are in CR04_PROBES with the right results. Holdout 75/75, dev 93/93, frozen block unchanged.
- At 5b90fdf: init.sh 7 issues, pytest 638, e2e 9, ruff clean. Q-05 stays true.

## 2026-12-01 02:50 UTC · lead · continuation run (code review, CR-01..CR-16, Q-05, MORNING_REPORT, LEARNING) · done
- What: Phase-end Code Review (code-review skill, high) over the Phase A and Phase B paths found 20 findings (reports/code_review.md). They became CR-01..CR-16 plus Q-05 (D-37: each confirmed by a failing test first). Spawned only ingest, analyst and web for the findings, then qa (D-35). All 20 were confirmed and fixed. qa verified each one independently, set CR-04 back once (BUG-022), and re-verified it after ingest tightened the rule under the lead's principle "ambiguous lines are unparsed" (D-38). Also found and fixed: BUG-021 (UTC label on local time). D-39 covers the final run below 1 GiB free.
- Files: reports/code_review.md, feature_list.json (CR/Q-05 items), DECISIONS.md (D-37, D-39), reports/blocked.md, LEARNING.md, MORNING_REPORT.md
- Tests (qa, final): ./init.sh exit 0 (same 7 issues + 1 llm_unavailable); pytest 638 passed; e2e 9 passed; ruff clean; web typecheck/lint/build clean, vitest 51 passed; CI green. 52/52 items pass. Accuracy unchanged (dev 93/93; held-out first blind run 98.2%/73.3%, after fixes 75/75); eval not run (no key, D-02).
- Problems / notes: One usage-limit stop (21:53 to ~01:25 UTC). Disk is ~0.77 GiB free. analyst used `git stash` on its own file once and was told not to.

## 2026-12-01 · lead (single session) · Phase C MU-01..MU-11 · done
- **What:** Ledger is now multi-user and self-run (design: docs/superpowers/specs/2026-12-01-multi-user-design.md; plan: docs/superpowers/plans/2026-12-01-multi-user.md).
  - Postgres row-level security on every data table, with the roles ledger_web/app/auth and composite FKs (D-40).
  - Login with argon2id, sessions, CSRF, throttling and lockout, and an admin CLI (D-41).
  - Per-user uploads, the MCP server per user via token, and the existing data owned by demo@ledger.local / demo-password.
  - Fidelity Accounts History and Positions CSV parsers, with multi-account files, the `other` type and the `unknown_action` issue (D-42).
  - Linked sources: Solana over JSON-RPC (D-43), and SnapTrade with Fernet-encrypted secrets (D-44).
  - Web login, register, settings, sources and an empty state.
  - A multi-user browser test.
- **Files:** migrations/0004, ledger/{db,auth,users.py,storage.py,crypto.py,linked}, ledger/ingest/{loader,base,models,accuracy,parsers/{fidelity,solana_json,snaptrade_json}}, api/{auth,uploads,linked,main,backend}, ledger/mcp, evals/run.py, web/src/{Root,pages,lib/http,api/account}, fixtures/fidelity, tests/{db,auth,api,ingest,mcp,linked,e2e}.
- **Tests:**
  - `uv run pytest -q` → 749 passed
  - `uv run pytest -m e2e -q` → 10 passed
  - web: typecheck, lint, 62 vitest, build all pass
  - `ruff` clean, CI green
  - `./init.sh` gives the same counts as before and prints the demo login
  - accuracy: dev 93/93, held-out 75/75 (frozen block byte-identical), Fidelity 15/15
- **Problems / notes:**
  - The e2e test proxy dropped repeated Set-Cookie headers and kept a shared cookie jar, which replayed one browser's session for all; both are fixed.
  - init.sh can't write LEDGER_ENCRYPTION_KEY into .env (blocked), so it prints the command instead.
  - The SnapTrade live client is untested (no keys).
  - Known noise on real data: every real ticker is `unknown_security` (the securities master is fixture-only), and a wallet with truncated history can raise `negative_holding`.
