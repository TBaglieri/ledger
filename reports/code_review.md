# Phase-end code review

**Date:** 2026-11-30 · **Reviewer:** lead, running the `code-review` skill at `high` effort · **Code:** `54a6e86`

There were two passes, one per phase, and each reviewed whole directories, not a diff:

- **Phase A:** `ledger/ingest`, `ledger/db`, `ledger/validate`, `migrations`, `fixtures/generate.py`
- **Phase B:** `ledger/mcp`, `ledger/analytics`, `evals`, `api`, `web/src`

**Context.** Rule parsing matches every value in `fixtures/truth/` and `fixtures/holdout/truth/`, and `./init.sh` passes. So none of these findings changes a number shown for today's fixtures. They are failures that would show up with an API key (the LLM path), with real statements, or with inputs the fixtures don't have yet. Each one is still a correctness or traceability risk, and correctness and traceability are the top two priorities in SPEC.

**Confirmation rule (D-37).** A finding counts as confirmed only when its owner has a **failing test that reproduces it**, and it is fixed only when that test passes. If an owner can't reproduce a finding, they reject it with the evidence, and this table records `rejected`. qa then verifies every fix on its own (Q-05).

Severity: **important** = wrong number, crash or lost data on a reachable input; **nit** = misleading UI or a small inconsistency.

## Phase A

| # | Item | Severity | Owner | Location | Finding |
|---|---|---|---|---|---|
| A1 | CR-01 | important | ingest | `ledger/ingest/llm_fallback.py:300` | An API error other than JSON, invalid-output or refusal (network, 429, bad key) propagates out of `extract()` and discards the whole file, rule-parsed rows included. It should become a per-section `llm_unavailable` issue. |
| A2 | CR-02 | important | ingest | `ledger/ingest/loader.py:227` | A holding with an empty symbol raises KeyError in `store_statement`. `load_directory` only catches `psycopg.Error`, so the remaining files and validation never run. |
| A3 | CR-03 | important | ingest | `ledger/ingest/parsers/pdf_base.py:295` | `group_unparsed` dates every unparsed holdings line with the last snapshot's `as_of`, so a line from the opening snapshot reaches the LLM dated at closing. |
| A4 | CR-04 | important | ingest | `ledger/ingest/parsers/pdf_base.py:172` | `_is_continuation` merges any non-row line (e.g. a split row with no money column) into the previous description. The line is silently lost and never reported as unparsed. |
| A5 | CR-05 | important | ingest | `ledger/validate/checks.py:232` | A statement's only snapshot is used as the *opening* position whenever it is dated before `period_end` (e.g. a closing snapshot on the last business day). Positions are double-counted and real oversells are missed. |
| A6 | CR-06 | important | ingest | `ledger/ingest/parsers/exchanges.py:144` | Tidewater `amount` is always ±Value (USD). Per `fixtures/truth/SCHEMA.md` it should be 0.00 for coin deposits and withdrawals, and should include the fee when the fee is paid in the row's currency. |
| A7 | CR-07 | important | ingest | `ledger/ingest/accuracy.py:158` | Parsed records are keyed by (page, line), so a second record at the same location silently replaces the first. Spurious records go uncounted and precision is overstated. |
| A8 | CR-08 | important | ingest | `ledger/db/testing.py:75` | `loaded_db_url` uses `LLMFallback.from_env()` (real, paid API calls whenever `.env` has a key) and ignores `summary.errors`, so tests can run against partially loaded data. |
| A9 | CR-05 | nit | ingest | `ledger/validate/checks.py:241` | A fee paid in a cash currency other than the row's currency is subtracted from a "position" in that cash code, which can raise a spurious `negative_holding` for `USD`. |
| A10 | CR-08 | nit | ingest | `ledger/ingest/base.py:35` | `display_path` cuts at the first `fixtures` path segment, so `tests/fixtures/statements/x.pdf` collides with `fixtures/statements/x.pdf`. |

## Phase B

| # | Item | Severity | Owner | Location | Finding |
|---|---|---|---|---|---|
| B1 | CR-12, CR-13 | important | analyst → web | `api/service.py:324` | The `method` and `flagged=false` filters run in Python *after* SQL has applied `LIMIT`, and `count` is the size of that page. Matching rows are missed and the count is wrong. Fix: filter in `ledger.analytics.transactions` (SQL, before LIMIT), then have the API use that. |
| B2 | CR-09 | important | analyst | `ledger/analytics/core.py:554` | `performance` raises TypeError when an external-flow row has a NULL amount (e.g. an in-kind transfer). It should return gain = None and list the refs. |
| B3 | CR-10 | important | analyst | `ledger/analytics/core.py:461` | With no holdings snapshot on or before the opening date, the opening point values securities at 0, so start_value = cash and the gain is inflated. |
| B4 | CR-10 | important | analyst | `ledger/analytics/core.py:492` | Opening points and snapshot-only points are never checked for unpriced positions, so the gain is computed from a start value that leaves them out. |
| B5 | CR-11 | important | analyst | `ledger/analytics/core.py:32` | `to_jsonable` uses `str(Decimal)`, so MCP output can show `0E-8` / `1.0E-7`. The API already uses `format(x, 'f')`. |
| B6 | CR-14 | important | web | `api/service.py:145` | `CurrencyTotal.refs` repeats the same lines (position refs + price_ref + cash refs), so the source panel overcounts lines, has duplicate React keys, and uses up `MAX_SOURCES`. |
| B7 | CR-15 | important | web | `api/models.py:113` | `AccountHoldings.date` is not optional. One account with no coverage window (NULL period) makes `/api/holdings` return 500 for the whole page. |
| B8 | CR-16 | nit | web | `web/src/components/TransactionsTable.tsx:184` | On a request error the table shows "Loading transactions…" next to the error, and the loading text never clears (useAsync drops the previous data on error). |
| B9 | CR-16 | nit | web | `web/src/components/ExposurePanel.tsx:50` | "Valued on different dates (X to X)" appears even when every account has the same date (also `LatestValues.tsx:116`). |
| B10 | CR-16 | nit | web | `web/src/components/ValueChart.tsx:257` | Chart color slots come from the accounts that have series, not from the full account list, so swatches can disagree with the latest-values table. |

## Not covered

- `evals/build_expected.py` (978 lines), CSS and the test files were not reviewed line by line.
- `fixtures/generate.py` was reviewed only for its helpers and its CSV truth builders.

## Outcome

All 20 findings were confirmed: each owner wrote a test that failed on the old code before the fix. None was rejected. The fixture numbers are unchanged: dev 93/93, held-out rule 75/75, and the same 7 validation issues plus 1 `llm_unavailable`.

| Item | Findings | Owner | Fix commit | Notes |
|---|---|---|---|---|
| CR-01 | A1 | ingest | a2c7c77 | Any Anthropic API error becomes an `llm_unavailable` issue for that section, and the result is not cached. |
| CR-02 | A2 | ingest | 26a2789 | A blank symbol is reported as `llm_invalid_output`. Any per-file store error is recorded, and loading continues. |
| CR-03 | A3 | ingest | c94872b | Each unparsed line keeps its own snapshot date, and groups split when the date changes. |
| CR-04 | A4 | ingest | c94872b, 5b27948, 1c8ba4d | qa set it back once (BUG-022), because row-like lines still merged. Final rule (D-38): ambiguous lines are unparsed; overflow merges only with no amount, no leading transaction keyword, and no date except a maturity date. 38 probe lines are in the test. |
| CR-05 | A5, A9 | ingest | 9a8503a | The opening snapshot is used only if it is dated on or before period_start, or if there are two or more snapshot dates. Cash-currency fees no longer count as positions. |
| CR-06 | A6 | ingest | b4589d4 | |
| CR-07 | A7 | ingest | d8020f9 | |
| CR-08 | A8, A10 | ingest | 795bf09 | |
| CR-09 | B2 | analyst | 7a4e02c | Adds `unvalued_flow_refs`. |
| CR-10 | B3, B4 | analyst | 7a4e02c | Per currency. With no earlier snapshot, the opening is rolled back from the next snapshot, and a position held at the opening makes start_value None. |
| CR-11 | B5 | analyst | 7a4e02c | |
| CR-12 | B1 | analyst | d5e60b8 | `transactions(method=, flagged=)` filters in SQL. `count` is the total number of matches; `returned` is the size of the page. |
| CR-13 | B1 | web | 99fdf8e | Also fixes `timestamp_utc`, which was labelled "Z" without being converted to UTC. This was found while re-recording the test backend. |
| CR-14 | B6 | web | f9a9c50 | Duplicates are removed in the API. The source of the duplicates in analytics is unchanged. |
| CR-15 | B7 | web | 6da3773 | |
| CR-16 | B8–B10 | web | d220190 | |

qa verified each fix on its own, and CR-04 again after the BUG-022 fix (Q-05; see the "Code review fixes" section in reports/bugs.md).
