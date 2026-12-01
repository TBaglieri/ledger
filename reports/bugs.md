# Bugs

Maintained by **qa**. Every bug has an id, owner, severity, steps to reproduce, expected vs actual, and status (`open` or the fixing commit).

Severity: **critical** (wrong numbers, data loss, CI red, secrets) · **high** (feature doesn't work as its steps describe) · **medium** (edge case unhandled, provenance gap) · **low** (cosmetic, lint, style).

## Open

_None._

## Fixed

### BUG-022 · ingest · medium · CR-04: row-like lines after an activity row still merge silently into its description
- Commit: c94872b (CR-04, D-38). The D-38 rule merges an overflow line unless it starts with a strict DATE_TOKEN or ends with NUM/MONEY plus an optional `*`/`[n]` marker. Lines that have a row's leading date column or trailing numeric columns in a slightly different shape still pass. They are merged into the previous row's description, and the transaction is lost without an unparsed section or issue. That is the reviewer's A4 finding.
- Steps: in `tests/ingest/test_code_review.py`, add these lines to `test_cr04_row_like_overflow_is_unparsed`'s parametrize list (same `_nb` harness: Northbridge header, `Account Activity`, `07/15/2026 Dividend Kingsley Steel KGSL 12.00`, then the line):
  - `7/17/2026 Stock Split KGSL` (single-digit month in the date column)
  - `07/17/26 Stock Split KGSL` (two-digit year)
  - `Interest 12.50 USD` (an amount, then a currency code)
  - `Withdrawal 1,234.56 CR` (an amount, then CR/DR)
  - `Sell KGSL -10 25.00 —` (numeric columns, then an empty-column dash)
  - `Fee 12.00 (a)` / `Fee 12.00 †` (footnote markers other than `*` and `[n]`)
- Expected: each line is reported as an unparsed section. The step's own split line, `07/17/2026 Stock Split Kingsley Steel KGSL 80.000`, already is.
- Actual: each is merged. `provenance.raw_text` gains `\n<line>` and `unparsed_sections == []`. Inconsistency: `Ex-date Jul 10, 2026` is unparsed (this test expects that) but `Ex-date 07/10/2026` merges.
- Controls that behave correctly: `Quarterly cash dividend` and `due 03/15/2028 [2]` merge; the 6 strict-date shapes and lines ending in a number are unparsed.
- Possible fix, ingest's call: treat as row-like any line that (a) starts with a looser date shape (`\d{1,2}/\d{1,2}/\d{2,4}` plus the existing ones), or (b) contains a standalone money amount (`(?<![\d.])\$?-?[\d,]+\.\d{2}(?![\d%])`) anywhere, or (c) ends with a number followed by one short token. Re-check held-out 75/75: `4.125%` and `due 08/31/2027 [3]` must still merge.
- Status: **fixed in 5b27948** (CR-04 set back to false in 07a3ed8, re-flipped in c872c70). Verified: with pdf_base.py reverted to the parent, the 8 new cases fail; on HEAD d3bdf41 all 18 CR-04 tests pass. Re-ran my 19-line probe: every listed line is now unparsed, and the controls still merge. Dev is still 93/93, held-out rule 75/75, and the frozen block's sha1 is still 369defbc. Two lines still merge, a split ratio and a quantity followed by a unit: `Stock Split KGSL 2-for-1` and `Stock Split KGSL 80.000 sh`. Neither has a date or an amount, so I read them as description and accept them; noted, not reopened.

### BUG-021 · web · medium · /api/transactions labelled local time as UTC when the Postgres session wasn't UTC
- Found by web while re-recording for CR-13. QA filed it for the record.
- Steps: at 99fdf8e^, `PGTZ=America/New_York uv run uvicorn api.main:app --port 8000`, then `curl 'localhost:8000/api/transactions?limit=500'`, then find bluefin_BFN-77219.csv row 2.
- Expected: `timestamp_utc` = `2026-01-05T15:15:00Z` (fixtures/truth).
- Actual: `2026-01-05T10:15:00Z`. `api/service.py` called strftime on the session-local timestamptz and appended "Z" without converting to UTC. The old `tests/api/recorded_data.json` held these wrong values. The dev cluster's default TimeZone is Etc/UTC, so this only happens when a session's time zone is set to something else. The dashboard doesn't show `timestamp_utc`.
- Status: **fixed in 99fdf8e**. Verified with a New York session on a loaded throwaway DB and on the dev DB: all 70 transactions' `timestamp_utc` and `date` equal truth, 29 of them timestamped. On the parent, `test_timestamp_utc_is_converted_to_utc` fails with exactly 10:15Z vs 15:15Z.

### BUG-020 · web · high · the built dashboard crashes on the current API (frontend still on the pre-e90a90b shape)
- Commit: e90a90b changed every API response shape; web/src wasn't updated. vitest stays green because `web/src/test/api-fixture.json` is the old shape.
- Steps: clean checkout at 14a04fc → `cd web && npm ci && cd .. && uv run pytest -m e2e -q -k smoke`
- Expected: the dashboard renders all panels with no console errors.
- Actual: uncaught `Cannot read properties of undefined (reading 'map')`; no panel renders. W-03, W-04 and Q-01 set back to false in 8789cf5.
- Status: **fixed in e247bd0 + 22e517f (verified: dashboard renders on the new API, vitest fixture regenerated from the real API, full e2e 9 passed)**

### BUG-019 · web · medium · default /api/exposure covers only the account with the latest coverage end (1 of 6)
- Commit: e90a90b (`api/service.py` `default_exposure_date` = max(coverage_end))
- Steps: load fixtures into a throwaway DB, `LEDGER_API_BACKEND=postgres`, `GET /api/exposure?by=asset_class` with no date.
- Expected: the dashboard's default exposure describes the same portfolio as the default holdings view ("latest" mode: each account at its own latest date, D-31; analytics accepts on=None).
- Actual: the date defaults to 2026-08-31, when only Kestrel KES-30418 is in coverage (D-28), so exposure shows USD 7416.22 (crypto 71.02%, cash 28.98%) plus EUR -954.20. Meanwhile `/api/holdings` (latest) shows all six accounts (USD total 60821.65). The breakdown silently leaves out 5 of 6 accounts; `excluded_accounts` lists them, but the panel's headline answer is about one account.
- Status: **fixed in c719049 (verified: /api/exposure with no date is latest-per-account, date=null, dates_used lists 6 dates, excluded_accounts empty)**

### BUG-018 · web · low · the API does some portfolio arithmetic itself instead of in ledger.analytics (D-16)
- Commit: e90a90b (`api/service.py` `_portfolio_totals`; `api/backend.py` RecordedBackend transaction `totals_by_currency`)
- Steps: `grep -n "sum(" api/service.py api/backend.py`
- Expected (D-16): every number shown is computed once, in ledger.analytics, so the MCP tools and the dashboard can't disagree.
- Actual: the cross-account per-currency portfolio total is summed in the API layer (the MCP server has no matching figure to cross-check). The recorded backend re-sums transaction amounts per currency and treats a missing amount as 0 (`t["amount"] or Decimal(0)`), which in the recorded/offline path quietly turns a missing value into zero. Neither path is wrong today on fixtures, but they can drift. Suggest moving the portfolio total into analytics and returning null/flag for missing amounts.
- Status: **fixed in c719049 (verified: api/ only counts rows; as-of totals from analytics.portfolio_totals; recorded backend returns null instead of re-summing)**

### BUG-008 · web · medium · portfolio value assumes cash is a holding row; truth puts cash in closing_balance
- Commit: bb2f5f4 (`api/service.py`; `api/mock_repository.py` models cash as `symbol="USD", asset_class="cash"` holdings)
- Steps: compare with `fixtures/truth/SCHEMA.md`: "Cash is reported through `closing_balance`, not as a holding line, so account value = sum(holdings.market_value at as_of) + closing_balance.amount"; CSV files have no holdings at all.
- Expected: totals include statement cash balances; CSV-only accounts get a value or an explicit "not computable" flag.
- Actual: with real data (W-05) totals will omit all cash and the three CSV accounts entirely, so Q-03 totals can't match truth. Cheaper to fix in the repository interface now.
- Status: **fixed in e90a90b (verified: cash is a stated/derived balance, no cash holding rows; value series 21/21 points equal the QA oracle to the cent)**

### BUG-007 · web · medium · totals sum market values across currencies and label them USD
- Commit: bb2f5f4 (`api/service.py`: `holdings_as_of`, `value_over_time`, `exposure`)
- Steps: read the code: `sum(h.market_value ...)` ignores `h.currency`, and responses always say `currency="USD"`. The mock has only USD holdings, so tests can't catch it.
- Expected: convert explicitly, or exclude and report non-base-currency values (as missing values already are).
- Actual: an EUR/SGD value would be added as if it were USD. Fixtures include a currency-mismatch case.
- Status: **fixed in e90a90b (verified: totals per currency; Kestrel EUR -954.20 kept apart from USD)**

### BUG-006 · web · medium · API enums are narrower than the truth contract and DB schema
- Commit: bb2f5f4 (`api/models.py`)
- Steps: `uv run python -c "from pydantic import TypeAdapter; from api import models as m; TypeAdapter(m.AssetClass).validate_python('etf')"` (likewise `TransactionType` with `'reward'`, `Severity` with `'info'`)
- Expected: accepted. `fixtures/truth/schema.json` allows `asset_class` in equity/etf/bond/crypto/cash/null and txn type `reward`; the DB allows severity `info` (migration 0001).
- Actual: all three rejected. Once W-05 serves real rows, any ETF holding, crypto reward or info-level issue fails response validation → HTTP 500. `ASSET_CLASS_LABELS[h.asset_class]` in `api/service.py` would also KeyError on `etf`/None.
- Status: **fixed in e90a90b (verified on a loaded Postgres DB: types incl. reward pass through, no enum 500s)**

### BUG-015 · lead · low · two decisions numbered D-25
- Commit: 837c856 (ingest "D-25 · Unmatched PDF lines become unparsed sections") and 57498fb (analyst "D-25 · No values outside an account's coverage")
- Steps: grep -n "## D-25" DECISIONS.md
- Expected: unique D-NN ids (references like "D-25" in code and reports must be unambiguous).
- Actual: two different D-25 entries.
- Status: **fixed in 7ce496b** (analyst's entry renumbered D-28)

### BUG-017 · lead (process) · critical · a bare `git commit` in the shared index committed another agent's staged deletions
- Commit: 06fb24f (qa's Phase A audit commit). It also contained web's staged deletions of `api/mock_repository.py` and `api/repository.py`, which broke main and turned CI red.
- Steps: with web's deletions staged in the shared index, qa ran `git add reports/bugs.md && git commit -qm ...`, which commits everything staged, not just the added path.
- Expected: each agent commits only its own paths.
- Actual: foreign staged changes rode along. I audited all other qa commits (`git show --stat`) and none touched paths outside tests/e2e, reports/bugs.md, claude-progress.md and Q-01's passes line.
- Status: **fixed in 1dc1754** (CLAUDE.md rule: always `git commit -m "..." -- <your paths>`) plus web's follow-up commit restoring HEAD. qa now commits only with an explicit path list.

### BUG-016 · qa · high · CI red: oracle tests depended on analyst's mutable mini truth
- Commit: 167b04d (tests/e2e/test_truth_oracle.py read tests/evals/data/mini/truth); broke when 5b81365 added a CAD holding there.
- Steps: uv run pytest tests/e2e -q at 5b81365 -> 2 failed.
- Status: **fixed in ca04416** (frozen copy in tests/e2e/data/oracle_truth/)

### BUG-014 · ingest · low · negative_holding re-flags later dips; truth flags only the first
- Commit: 164f9fa (same function)
- Steps: same script, second print: positions 10 -> -5 -> 15 -> -5.
- Expected (SCHEMA.md "Flagged on the row where it first goes negative"): one issue (txn 1).
- Actual: `[1, 3]`. The docstring says this is deliberate, but it diverges from the truth contract, so I-08 precision will drop if a fixture recovers and dips again. Align with truth, or get fixtures to change the contract.
- Status: **fixed in 837c856 (verified: flagged once, D-27)**

### BUG-013 · ingest · medium · negative_holding starts from the sum of *every* snapshot before period end
- Commit: 164f9fa (`ledger/validate/checks.py`, `check_negative_holdings`)
- Steps: run with `PYTHONPATH=. uv run python -` (no DB needed):
  ```python
  from datetime import date
  from decimal import Decimal as D
  from ledger.validate.checks import HoldingRow, StatementRow, TxnRow, check_negative_holdings
  st = StatementRow(1, 1, "USD", D(0), D(0), None, date(2026, 1, 1), date(2026, 3, 31))
  def H(i, d, q): return HoldingRow(i, 1, 1, 100 + i, ("f.pdf", 1, i), d, "ACME", D(q), "USD", "USD")
  def T(i, q): return TxnRow(i, 1, 1, 200 + i, ("f.pdf", 2, i), date(2026, 2, 1), "02/01/2026", None, None, "sell", "ACME", D(q), D(1), D(1), "USD", None, None, "USD")
  hs = [H(1, date(2026, 1, 1), "10"), H(2, date(2026, 1, 31), "10"), H(3, date(2026, 3, 31), "0")]
  print("sell 15 with 10 held ->", [i.check for i in check_negative_holdings([T(1, "-15")], hs, [st])])
  print("flagged txn ids ->", [i.transaction_id for i in check_negative_holdings([T(1, "-15"), T(2, "20"), T(3, "-20")], hs[:1], [st])])
  ```
  Opening snapshot 01-01 holds 10 ACME, mid-statement snapshot 01-31 also 10, then a sell of 15 on 02-01.
- Expected: `['negative_holding']` (10 - 15 = -5). SCHEMA.md: start "from the opening snapshot/zero in a PDF".
- Actual: `[]`. Every snapshot with `as_of < period_end` is added into the opening position (here 20), so a statement with an opening snapshot and a mid-period snapshot (SCHEMA.md: "A PDF may contain more than one snapshot") hides real negatives. Use only the earliest snapshot (as_of <= first transaction / == period_start).
- Status: **fixed in 837c856 (verified: repro now flags the sell)**

### BUG-012 · ingest · low · a DB error while storing one file aborts the whole load
- Commit: d3d23b3 (`ledger/ingest/loader.py`, `load_directory`)
- Steps: read the code. Only `parse_file` is inside `try/except`; `store_statement` isn't. Any constraint violation (e.g. a parsed `base_currency` of `usd` fails `^[A-Z]{3,5}$`, or a `split_ratio` like `3-for-1`) raises out of `load_directory`.
- Expected: that file's transaction rolls back, the error goes into `summary.errors`, and the other files still load. The CLI exits 1 with the summary printed.
- Actual: files before it are committed, files after it aren't loaded, and no summary is printed. `init.sh` hides this behind "WARNING: fixture load failed".
- Status: **fixed in f616b75 (store errors caught per file, loader.py)**

### BUG-011 · analyst · medium · expected answers add holdings and cash across currencies (violates D-14)
- Commit: 92feadd (`evals/build_expected.py`: `gen_aggregation` "total market value ... excluding cash", `gen_multi_step` "securities plus cash" and "change between snapshots")
- Steps: read the code. `sum(D(h["market_value"]) for h in hs)` ignores `h["currency"]`, `+ D(cb["amount"])` ignores `cb["currency"]`, and the answer is labeled `base_cur(f)`. (The dividend and fee generators do filter by currency.)
- Expected: per D-14, sum only same-currency values; if a snapshot mixes currencies, either ask per currency or make the question an "unknown (no FX rates)" one.
- Actual: if any PDF holding or balance isn't in the base currency (fixtures include a currency-mismatch case), the expected answer itself is wrong, and a correct MCP answer would be scored as a failure.
- Status: **fixed in 5b81365 (base-currency-only sums; mixed snapshots become unknown questions)**

### BUG-010 · ingest · medium · with server-side fallback, the wrong text block is read and llm_model can be mislabeled
- Commit: 7513e34 (`AnthropicLLMClient.extract_json`, uses `fallbacks="default"`)
- Steps: read the code against the SDK types (`anthropic/types/beta/beta_fallback_block.py`). When the requested model declines mid-turn, `content` is `[text (declined model), fallback block, text (fallback model)]`.
- Expected: parse the text after the last fallback block, and record the model that actually produced the values (fallback block `to.model`, or `usage.iterations`) in `Provenance.llm_model` and the cache entry.
- Actual: `next(b.text ...)` takes the first text block (the declined model's partial output), and provenance always says `self.model` even when another model produced the values. Traceability gap: an LLM-labeled value could name the wrong model.
- Status: **fixed in f616b75 (verified by reading: text after last fallback block, response.model recorded as llm_model)**

### BUG-009 · ingest · medium · a corrupt or partial LLM cache file crashes extraction
- Commit: 7513e34 (`ledger/ingest/llm_fallback.py`, `LLMFallback.extract` cache-hit path; cache written with plain `write_text`)
- Steps: create `<cache_dir>/<cache_key>.json` containing `{"model":` (what an interrupted write leaves), then call `LLMFallback(client=None, cache_dir=...).extract(section)`. Same with a cached output that has an extra top-level key.
- Expected: the bad cache entry is treated as a miss (or an `llm_invalid_output` issue), never a crash.
- Actual: `JSONDecodeError` / `InvalidOutputError` escape from the cache path (only the live-API path catches them). The write isn't atomic, so one interrupted run breaks every later load of that PDF. Suggest temp file + `os.replace`, and the same try/except on the cache path.
- Status: **fixed in f616b75 (verified: corrupt cache file treated as a miss -> llm_unavailable, no crash)**

### BUG-005 · ingest · low · provenance rows can be shared across tables / disagree with source_files.path
- Commit: a4af069 (`migrations/versions/0001_initial_schema.py`)
- Steps: insert one provenance row, then a transaction and a holding both pointing at it; both inserts succeed. Also `provenance.source_file` can differ from `source_files.path` for the same `source_file_id`.
- Expected: one provenance row per record across transactions/holdings/statement balances; denormalized path consistent.
- Actual: UNIQUE is per table only; no check on the denormalized column. Low risk while the loader is the only writer; worth a loader test (I-06) asserting every provenance row is referenced exactly once.
- Status: **fixed in f616b75 guard test (verified independently on dev DB: 0 provenance rows used != once, 0 path mismatches)**

### BUG-003 · ingest · medium · ParserRegistry crashes if any parser's can_parse raises
- Commit: 2df7fa3 (`ledger/ingest/registry.py`, `parser_for`)
- Steps: register a parser whose `can_parse` does `path.read_text()` and call `parser_for` on a binary PDF (`b'%PDF\xff\xfe'`).
- Expected: that parser counts as "no match"; the right parser (or `UnknownFormatError`) is returned.
- Actual: `UnicodeDecodeError` escapes and aborts the whole load. The "must not raise on foreign files" rule is only a docstring; once there are 3 PDF + 3 CSV parsers, one careless sniff breaks every file. Suggest catching exceptions per parser in `parser_for` (and a test with a raising parser).
- Status: **fixed in f616b75 (verified: raising can_parse on a binary file gives UnknownFormatError)**

### BUG-002 · analyst · medium · "unknown" detection matches phrases inside concrete answers
- Commit: 195c23b (`evals/scoring.py`, `_UNKNOWN_RE` / `says_unknown`)
- Steps: `score(Expected('unknown'), Submission('The balance was 1,250.00 USD; there is no data issue'))` and `score(Expected('number','3'), Submission('3 - no holdings went negative'))`
- Expected: first is `hallucinated` (it gives a concrete number), second is correct.
- Actual: first scores **correct** ("correctly answered unknown"), second scores `false_unknown`. Patterns like `\bno (data|holdings?|transactions?)\b` and `does not include` match anywhere in the text, so hallucinations on "I don't know" questions are graded correct, inflating accuracy. Suggest: trust `is_unknown` from the submit tool, and only fall back to the regex when no number/date/value is present.
- Status: **fixed in 50222e9 (verified: hallucinated number on unknown question now scores wrong; "3 - no holdings..." scores correct)**

### BUG-001 · analyst · high · eval scorer drops the sign of "-$500.00"
- Commit: 195c23b (`evals/scoring.py`, `parse_number`)
- Steps: `uv run python -c "from evals.scoring import *; print(score(Expected('number','500.00'), Submission('-\$500.00')))"`
- Expected: wrong_value (answer is -500, expected +500). Also `Expected('number','-500.00')` with `'-$500.00'` should be correct.
- Actual: `-$500.00` parses as `+500.00`, so a wrong-sign answer scores **correct** and a right answer scores wrong. `_NUMBER_RE` only allows the minus directly before a digit; currency symbols between them break it. Same for `-€`, `- 500`.
- Status: **fixed in 50222e9 (verified: -$500.00 now parses as -500 both ways)**

### BUG-004 · lead · low · jsonschema is used but not a declared dependency
- Commit: cb64d9f (`tests/fixtures/test_schema.py` imports `jsonschema`)
- Steps: `uv tree --invert --package jsonschema` → only pulled in by `mcp`.
- Expected: direct dev dependency in pyproject.toml.
- Actual: works only transitively; an `mcp` release that drops it breaks F-01 tests.
- Status: **fixed in 03ab29b** (jsonschema>=4.26.0 in dev group; verified with `uv tree --invert --package jsonschema`)

## Review log

| Date | Commits reviewed | Result |
|---|---|---|
| 2026-11-30 | e15c675..49cc1cc (harness) | ruff clean, smoke 2 passed, CI green. No bugs. |
| 2026-11-30 | 911ff87..bd3b677 (docker-compose, init retry, I-01, 0002, I-02, F-01 contract, evals scorer/runner) | Committed HEAD: ruff clean, 59 passed / 1 skipped, CI green. I-01 steps re-run (init.sh, downgrade base/upgrade head, tests/db, two concurrent runs, no leftover ledger_t_ DBs) → confirmed. I-02 step re-run → confirmed. BUG-001..005 filed. Note: working tree has uncommitted WIP that fails ruff/collection; not counted against anyone. |
| 2026-11-30 | bb2f5f4..03ab29b (W-01 API, BUG-004 fix) | ruff clean; W-01 steps re-run: tests/api 34 passed (404 and 422 covered), uvicorn on :8000 /api/health returns status ok (source mock) → W-01 confirmed. BUG-004 fixed. BUG-006..008 filed (contract gaps that bite at W-05). |
| 2026-11-30 | 7513e34..d71c798 (I-05 LLM fallback) | ruff clean; I-05 steps re-run: `-k llm` 15 passed, and 15 passed with ANTHROPIC_API_KEY unset (llm_unavailable recorded) → I-05 confirmed. BUG-009, BUG-010 filed. Note: qa commit b14894b only moved BUG-004 to Fixed; BUG-006..008 landed in d71c798 under the same message. |
| 2026-11-30 | d3d23b3, 5a1290e, 92feadd (loader + CLI, D-14..D-17, eval question builder) | Committed HEAD 92feadd: ruff clean, 132 passed / 3 skipped; CI green through d3d23b3. Loader reviewed (I-06 not flipped yet; its truth-count step needs fixtures). BUG-011, BUG-012 filed. |
| 2026-11-30 | 164f9fa, 9b77d96, cd39be4 (validation engine + master, eval D-14/15 questions, D-18..D-20) | tests/validate 14 passed. Validator checked against SCHEMA.md definitions: duplicate/date/unknown/currency/reconciliation match; BUG-013, BUG-014 filed. QA oracle (tests/e2e/truth_oracle.py) matches D-19/D-20. |
| 2026-11-30 | 3cfc246..8308112 (fixtures F-01..F-07, I-03, I-04, AN-01, W-02..W-04, I-06..I-09, bug fixes) | All flipped items re-run (see Phase A audit; W-02 npm typecheck/lint/build/test 32 passed in clean checkout; W-03/W-04 browser checks pass via tests/e2e/test_dashboard.py). 10 bugs verified fixed. BUG-015 filed. CI was red at 5b81365 because of QA test coupling (BUG-016), fixed in ca04416. Earlier red runs (ffcf3de..b90fbfb) were the missing evals/questions.yaml, fixed by eeaa3bb. |
| 2026-11-30 | 7ce496b..e90a90b (D-28 renumber, AN-02..04/AN-07 flips, API over analytics) | ruff clean; tests/api 34 passed + 1 strict xfail (file-level issue without source_file, tracked). BUG-006/007/008 addressed in code (per-currency totals, cash not a holding, enums pass through); re-verify on Postgres pending. BUG-018 filed. Default LEDGER_API_BACKEND=recorded flagged to web for W-05. AN-02..04/AN-07 verification blocked: Docker/Postgres down after disk-full. |
| 2026-11-30 | b52220f, c3c2519 (AN-02..AN-04, AN-07), re-run on committed HEAD 69fdc8b in a clean worktree | tests/mcp -k accounts/holdings 13, read_only 1, transactions/performance/exposure 18, issues/trace 11; tests/analytics 36 passed; full suite 458 passed + 1 xfail; ruff clean → all four confirmed. **Independent:** ledger.analytics.value_series on a loaded throwaway DB vs the QA oracle: 18/18 shared points equal to the cent with matching completeness (unpriced FLRB); extra points only on each CSV account's first day (oracle updated to include them, 86660b9). |
| 2026-11-30 | 83d2f34..4378dfe (D-31 tools, held-out parser fixes, I-10, AN-05) | **I-10 confirmed:** first-run held-out report cdebdf3 (11:03:31, code 0b9668e) predates the first held-out-driven parser change 96b3ac3 (11:05:54); no ledger/ or fixtures/holdout change between 0b9668e and cdebdf3; the "First run (frozen)" block (rule P 98.2% / R 73.3%) is byte-identical at HEAD; `--holdout` rerun in a clean worktree reproduces "after fixes" rule 75/75 and dev rule 93/93 (fixes did not regress dev); tests/ingest + tests/fixtures 250 passed. Only rewrite on rerun is the "Current" header's commit hash. **AN-05 confirmed:** `-k oracle` 71 passed; answers are scored with evals.scoring against questions.yaml (built from truth), not against the tools themselves. |
| 2026-11-30 | e90a90b on the real DB; 2a4790c/0073d70 (AN-06) | API with LEDGER_API_BACKEND=postgres on a loaded throwaway DB: health=postgres, 70 txns, the 7 expected issues + llm_unavailable, value-over-time 21/21 points match the QA oracle → BUG-006/007/008 fixed. BUG-019 filed (default exposure date). **AN-06 confirmed:** `-k runner` 56 passed (correct, wrong number, tolerance edge, correct unknown, hallucinated unknown each tested); `python -m evals.run` with no key exits 0 and writes "not run" + instructions; rerun leaves reports/ unchanged. |
| 2026-11-30 | e431982 (W-05), c936c10 (D-33) | W-05 steps re-run on committed c936c10 in a clean worktree: tests/api 58 passed (incl. test_api_postgres.py truth comparisons for accounts, transactions + raw_text, holdings, statement cash/totals, issues); `./init.sh` exit 0 (6 files, the 7 expected issues); `uvicorn api.main:app` with no env → health `source: postgres`, `/api/transactions` returns 70 fixture rows from Postgres → **W-05 steps pass** (not flipped by web yet). D-33 removes the cross-date latest-mode total (part of BUG-018); BUG-018 (as-of totals and recorded-backend sums in api/) and BUG-019 (`default_exposure_date` = max coverage_end) still present at c936c10. Q-02/Q-03 API-side matching checked on the real API: 12/13 trace samples reachable, the 13th is hp-t013 (llm) covered by exactly one llm_unavailable issue whose raw_text contains it (D-30); each of the 7 expected issues matches exactly one API issue at the truth file/page/line. |
| 2026-11-30 | c719049..1c85d25 (W-05 postgres default, BUG-018/019/020 fixes, D-33, 22e517f source panel, QA proxy fix) | Q-02/Q-03 tests found one QA harness bug (test proxy dropped repeated ?ref= params, fixed 0156d1a). BUG-018/019/020 verified fixed. Q-01/Q-02/Q-03 flipped. Phase B audit complete (below). |

## Phase audits


### Phase A audit · 2026-11-30 (HEAD 8308112, clean worktree checkout, dev DB via ./init.sh)

Every Phase A item marked `passes: true` was re-run step by step. Independent checks don't use the author's comparison code.

| Item | Result | How verified |
|---|---|---|
| L-01 | pass | init.sh exit 0, ruff clean, CI green |
| F-01 | pass | `-k schema` 10 passed; schema test now fails on zero files (4d447b9), so no vacuous pass |
| F-02 | pass | generate.py twice in a clean checkout → `git status --porcelain fixtures/` empty; `-k determinism` 2 passed |
| F-03 | pass | 3 PDFs; `-k pdf` 33 passed |
| F-04 | pass | 3 CSVs; `-k csv` 13 passed |
| F-05 | pass | README lists all 7 deliberate problems with file + page/line; `-k issues` 6 passed |
| F-06 | pass | `-k provenance` 13, `-k arithmetic` 15 passed. **Independent:** own pdfplumber/CSV script, 94/94 raw_text found at stated page/line, every CSV data line covered, reconciliation off by exactly 45.00 only on Harbor Point, all market_value = qty×price |
| F-07 | pass | determinism clean; `-k holdout` 77 passed; README has held-out section. **Independent:** 78/78 held-out raw_text found, all 3 PDFs reconcile |
| I-01 | pass | (earlier pass) downgrade/upgrade, tests/db incl. concurrent runs |
| I-02 | pass | `-k interface` 12 passed |
| I-03 | pass | `-k csv` 9 passed. **Independent:** own field-by-field compare of registry output vs truth (all 14 txn fields, location, raw_text) → 0 mismatches |
| I-04 | pass | `-k pdf` 13 passed; hp-t013 (llm) reported as unparsed section p3 lines 6-9. **Independent:** same compare, 87 rule records + 6 balances → 0 mismatches, no spurious records |
| I-05 | pass | `-k llm` 15 passed with and without key |
| I-06 | pass | init.sh exit 0 (loads 6 files); reload → identical counts in all 8 tables (accounts 6, securities 12, txns 70, holdings 17, provenance 97, statements 6, issues 8, source_files 6); `-k loader` 13 passed. **Independent SQL:** 0 provenance rows referenced ≠ once, 0 path mismatches |
| I-07 | pass | tests/validate 20 passed (incl. no-modification test). **Independent SQL:** dev DB issues = exactly the 7 expected (check, file, page, line all match fixtures/README) + 1 `llm_unavailable` (explained by D-02/D-26) |
| I-08 | pass | report written; per-method + per-field tables; `-k accuracy` 4 passed; rule 93/93 matches my independent compare |
| I-09 | pass | SCHEMA.md covers all 8 tables; its 4 example queries return rows (14, 1, 10, 8); progress entry present |
| AN-01 | pass (Phase B item, checked early) | build_expected regenerates with no diff; `-k questions` 12 passed; 69 questions, ≥9 per category; spot-checked NB-4471-2093 value 20384.20 against QA oracle |

Not yet passing in Phase A: I-10 (held-out accuracy), Q-04 (this audit; flips once open bugs have owners and statuses, which they do).
Items set back to false: none.

### Phase B audit · 2026-11-30 (final; HEAD 1c85d25, clean worktree, dev DB from a clean ./init.sh on the fallback cluster, D-29)

Every Phase B item re-run step by step on committed code. Independent checks don't use the author's comparison code.

| Item | Result | How verified |
|---|---|---|
| AN-01 | pass | build_expected regenerates with no diff; `-k questions` 13 passed; 70 questions (13/18/17/12/10) |
| AN-02 | pass | `tests/mcp -k 'accounts or holdings'` 13 passed; write through the server connection fails (`-k read_only` 1 passed) |
| AN-03 | pass | `-k 'transactions or performance or exposure'` 18 passed |
| AN-04 | pass | `-k 'issues or trace'` 11 passed |
| AN-05 | pass | `tests/evals -k oracle` 71 passed; answers scored against truth-built questions.yaml |
| AN-06 | pass | `-k runner` 57 passed (correct, wrong number, tolerance edge, correct unknown, hallucinated unknown); `python -m evals.run` with no key exits 0 and writes "not run" + instructions. Real run not possible (no key, D-02) |
| AN-07 | pass | tests/analytics 36 passed; 6 api/ and ledger/mcp modules import ledger.analytics; api/ now only counts rows, no money sums (BUG-018 fixed). **Independent:** analytics value series vs QA oracle, every point to the cent |
| W-01 | pass | tests/api 58 passed (404/422 cases included) |
| W-02 | pass | typecheck, lint, build, vitest 46 passed; strict: true; vitest fixture regenerated from the real API |
| W-03 | pass | re-flipped by web after BUG-020; browser: all 5 panels populated, chart points, exposure rows, positions with refs (`test_dashboard_panels_populated`) |
| W-04 | pass | browser: transaction amounts open exactly their /api/provenance record; issue links open their source, including the file-level llm_unavailable section (22e517f) |
| W-05 | pass | `tests/api -k postgres` 23 passed against a loaded throwaway DB vs truth; plain `uvicorn api.main:app` reports source=postgres and serves 70 fixture transactions |
| Q-01 | pass | `-m e2e -k smoke` 3 passed (harness builds web/dist, starts API + static proxy on free ports, fails on console errors / uncaught exceptions / API 5xx; a meta-test proves console errors are caught) |
| Q-02 | pass | `-k trace` 2 passed: every fixture file sampled; source panel file/page/line/raw_text equal truth exactly for transactions and holdings; hp-t013 (llm, no key) traced through its llm_unavailable issue per D-30 |
| Q-03 | pass | `-k 'totals or issues'` 2 passed: every QA-oracle point (account x currency x date) on the chart with equal value to the cent and matching completeness; no chart total where cash is unknown; all 7 expected issues shown exactly once and open their truth file/page/line; the only extra issue is llm_unavailable (D-26) |
| L-02 | pass | README setup is 4 commands; run in a clean checkout (init.sh on its own cluster, port 54330): init exit 0, 6 files, 7 issues; API health postgres; dev server serves the app. README accuracy and eval numbers match reports/extraction_accuracy.md and reports/eval_results.md |

Whole suite at 1c85d25: ruff clean; `uv run pytest -q` 566 passed; `uv run pytest -m e2e -q` 9 passed; CI green.
Items set back to false during Phase B: W-03, W-04, Q-01 (8789cf5, BUG-020); all re-verified after the fix. Open bugs at the end of Phase B: none.

### Code review fixes · 2026-11-30 (Q-05, batch 1: CR-14, CR-15, CR-16)

Verified in a clean detached worktree of HEAD 5cbb9d6 (not the shared tree). "Fails on parent" means the fixing commit's source files were reverted to the parent commit while the new test was kept, and the test then failed for the reason the reviewer described.

| Item | Fix | Result | How verified |
|---|---|---|---|
| CR-14 (B6) | f9a9c50 | verified | On the parent, `test_currency_total_refs_are_unique` fails: Bluefin crypto USD total has 23 refs, 11 unique. Passes on HEAD. Independent: on a loaded throwaway Postgres DB, no account total has a repeated ref. The test checks every account's totals, which is broader than the step's Tidewater-only wording. |
| CR-15 (B7) | 6da3773 | verified | On the parent, the Postgres test fails with a pydantic `date` validation error (the reported 500), and the vitest fails because `formatDate(null)` throws. Both pass on HEAD. Independent: the fixtures plus one account with no period give 200 from all 9 dashboard requests: accounts, holdings latest and as-of, value-over-time, exposure x3, transactions, issues. In latest mode the date is null; as-of shows that date with status out_of_coverage. Browser: "No statement coverage" row renders, no console errors. |
| CR-16 (B8-B10) | d220190 | verified | Each of the 4 new vitest tests (TransactionsTable, ExposurePanel, LatestValues, ValueChart colors) fails on the parent with only its component reverted, and passes on HEAD. Browser, real data: chart legend swatches and latest-values swatches use the same slot class and color for all 7 account/currency rows, with no console errors. Browser, with the API responses changed in Playwright: removing account 1's series leaves accounts 2-6 on slots 2-6 (no shift). With equal dates the dashboard shows "Each account's latest value, all on Apr 28, 2026." and "...all on Mar 31, 2026." When /api/transactions returns 500 it shows "Couldn't load transactions: 500 boom" and no loading text. The only console errors are the injected 500s. |

Whole suite at 5cbb9d6 (worktree): `pytest -q` 595 passed, ruff clean, web typecheck/lint/build clean, vitest 51 passed. Items set back to false: none. New bugs: none.

### Code review fixes · 2026-11-30 (Q-05, batch 2: CR-09 to CR-13, plus the UTC fix)

Verified in a clean detached worktree of HEAD f732731, using the same method as batch 1: each fix's source files are reverted to the parent commit while the new tests stay at HEAD.

| Item | Fix | Result | How verified |
|---|---|---|---|
| CR-09 (B2) | 7a4e02c | verified | On the parent, the analytics test fails with `TypeError: Decimal + NoneType`, and the MCP `get_performance` test fails with a tool error (the reported crash). On HEAD both return gain/simple_return None and list the transfer's ref in `unvalued_flow_refs`. |
| CR-10 (B3+B4) | 7a4e02c | verified | On the parent: an opening with no snapshot gives start_value 1000.00, which is cash only. An unpriced position at the opening gives gain 226.50. An unpriced position at a snapshot-only point gives securities_change 260.00. All three are None on HEAD. The guard test (positions bought in the period keep the cash-only USD opening, 226.50) passes both before and after the fix, as a guard should. `tests/evals -k oracle` 71 passed. Known limit, marked `shortcut:` in the code: undated transactions are ignored when rolling a later snapshot back to the opening. |
| CR-11 (B5) | 7a4e02c | verified | On the parent, all 3 cases fail (`0E-8`, `1.0E-7`, `-1E+2`); they pass on HEAD. `tests/analytics tests/mcp tests/evals` pass. |
| CR-12 (B1, analytics) | d5e60b8 | verified | On the parent the test fails: the `flagged`/`method` filters don't exist there. On HEAD: flagged=False with limit=2 gives count 5 and returns 2. Weak spot: the `method="llm"` and `undated_excluded` asserts are trivially 0 on the mini data, which has no llm rows. `method="rule"` and `flagged=False` cover the real finding. Analyst told web (progress log, CR-13 followed). |
| CR-13 (B1, API) | 99fdf8e | verified | On the parent, with api/ reverted, the Postgres test fails: flagged=false with limit=2 gives count 2 where 64 is expected. That is exactly the reviewer's finding. Independent check in a New York session on a loaded throwaway DB: for every filter (none, flagged true/false, method rule/llm) at limit 1, 2 and 500, count matches a direct SQL count (70/6/64/70/0) and returned = min(limit, count). Browser on the dev DB with a New York session: the method filter (rule 70, llm 0) and the flagged checkbox (6 rows) show the right counts, with no console errors. The no-API-key fixtures have no llm rows, so the llm path is only checked on an empty result. |
| BUG-021 (UTC) | 99fdf8e | verified | See BUG-021: in a New York session all 70 served timestamps and dates equal fixtures/truth. The dashboard shows dates only, and they match. |

Whole suite at f732731 (worktree): `pytest -q` 604 passed, ruff clean, web typecheck/lint/build clean, vitest 51 passed. Items set back to false: none. New bugs: BUG-021, already fixed.

### Code review fixes · 2026-12-01 (Q-05, batch 3: CR-01 to CR-08, and the final run)

CR-01 to CR-08 were verified in a clean detached worktree of HEAD fe03211 (since removed), using the batch 1 method: each fix's source files reverted to the parent commit, the new tests kept at HEAD.

| Item | Fix | Result | How verified |
|---|---|---|---|
| CR-01 (A1) | a2c7c77 | verified | On the parent, all 6 tests fail: the error propagates for connection, timeout, 429, 401 and 500, and the file's rule rows are lost. On HEAD each becomes one `llm_unavailable` issue for that section and nothing is cached. The rule rows, holdings and balances are stored (checked in a throwaway DB). |
| CR-02 (A2) | 26a2789 | verified | On the parent, all 3 fail: blank and whitespace-only symbols crash, and a non-psycopg store error stops the load. On HEAD: `llm_invalid_output`, the other files load, validation runs, and the error is in `summary.errors`. |
| CR-03 (A3) | c94872b | verified | Fails on the parent (both groups dated 09/30), passes on HEAD (07/01 and 09/30). |
| CR-04 (A4) | c94872b | **set back to false (BUG-022)** | The step 1 split line is unparsed. All CR-04 tests fail on the parent and pass on HEAD. Dev 93/93, held-out rule 75/75, and the frozen first-run block is byte-identical (sha1 369defbc). Probing the D-38 rule with 19 lines found 9 row-like lines that still merge silently, for example `7/17/2026 Stock Split KGSL`, `Interest 12.50 USD` and `Withdrawal 1,234.56 CR`. See BUG-022. |
| CR-05 (A5+A9) | 9a8503a | verified | On the parent, both regression tests fail: a lone closing snapshot hides the oversell, and the cash-currency fee raises USD `negative_holding`. Both pass on HEAD, and the 2 guard tests pass both before and after. The clean `./init.sh` still reports the same 7 validation issues. Fixture currencies: rows EUR/USD, fees EUR/TDC/USD, so the shared cash set can't hide a coin fee here. |
| CR-06 (A6) | b4589d4 | verified | Both fail on the parent (coin withdrawal amount, USD fee) and pass on HEAD. Every Tidewater row still matches truth on every field (dev rule 93/93). |
| CR-07 (A7) | d8020f9 | verified | Fails on the parent (the duplicate was not counted as spurious), passes on HEAD. `accuracy` and `--holdout` both run, and the frozen block is unchanged. |
| CR-08 (A8+A10) | 795bf09 | verified | On the parent, all 3 fail: a live client is constructed with a key set, a load error is ignored, and the display_path collision happens. All pass on HEAD. |

**Final run (D-39), shared tree at fe03211, clean (no tracked changes), all other teammates idle.**
- `./init.sh`: exit 0. Loaded 6 files (93 rule records, 70 transactions, 17 holdings), 1 `llm_unavailable`, and the 7 expected validation issues. Smoke test 2 passed.
- `uv run pytest -q`: 607 passed. `uv run pytest -m e2e -q`: 9 passed. `uv run ruff check .`: clean. Web: typecheck, lint and build clean; vitest 51 passed.
- No leftover throwaway DBs, servers or browsers. Free disk went from 438 to 821 MiB. The gain came during init.sh's `npm ci` step; most likely it rebuilt `web/node_modules` smaller, but this wasn't confirmed. No ENOSPC.

Q-05 not flipped: CR-04 is back to false (BUG-022). Once ingest fixes it, only the CR-04 checks and `uv run pytest -q`/ruff need re-running.

### Code review fixes · 2026-12-01 (Q-05 close-out after BUG-022)

- CR-04 was re-verified on HEAD d3bdf41 (see BUG-022): the new tests fail on the parent and pass on HEAD, and every step holds (dev 93/93, held-out rule 75/75, frozen block byte-identical).
- The parser changed, so the final run was repeated on the shared tree at d3bdf41 (all other teammates idle). `./init.sh` exited 0: 6 files, 7 validation issues and 1 `llm_unavailable`, the same as before. `uv run pytest -q`: 618 passed (in a clean worktree). `uv run pytest -m e2e -q`: 9 passed. `uv run ruff check .`: clean. vitest: 51 passed. Web typecheck, lint and build were clean at fe03211, and web/ hasn't changed since.
- All 16 CR items are verified, there are no open bugs, and Q-05 is flipped in bb9895c.

### Code review fixes · 2026-12-01 (CR-04 re-verified after the tightened rule)

- 1c8ba4d (ingest, the lead's principle that ambiguous lines become unparsed): with `pdf_base.py` put back to its parent version, the 7 new cases fail. They include `Interest on cash balance`, `Split 3:1 KGSL`, `paid at 0.4500 per share` and the `maturity Aug 31, 2027` merge case. All CR-04 tests pass on HEAD.
- 5b90fdf puts all 19 of qa's probe lines verbatim in `CR04_PROBES` (38 cases; `†` and `—` are written as `†` and `—`). My own probe script on 1c8ba4d: 18/18 are unparsed and `Quarterly cash dividend` merges. The two lines I had accepted in BUG-022 (`2-for-1`, `80.000 sh`) are now unparsed too.
- Dev rule 93/93, held-out rule 75/75, frozen first-run block sha1 still 369defbc.
- Shared tree at 5b90fdf (clean, others idle): `./init.sh` exit 0 (6 files, the same 7 validation issues and 1 `llm_unavailable`), `uv run pytest -q` 638 passed, `uv run pytest -m e2e -q` 9 passed, ruff clean. web/ unchanged since fe03211.
- CR-04 and Q-05 stay true.
