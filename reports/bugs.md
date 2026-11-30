# Bugs

Maintained by **qa**. Every bug has an id, owner, severity, steps to reproduce, expected vs actual, and status (`open` or the fixing commit).

Severity: **critical** (wrong numbers, data loss, CI red, secrets) · **high** (feature doesn't work as its steps describe) · **medium** (edge case unhandled, provenance gap) · **low** (cosmetic, lint, style).

## Open

### BUG-001 · analyst · high · eval scorer drops the sign of "-$500.00"
- Commit: 195c23b (`evals/scoring.py`, `parse_number`)
- Steps: `uv run python -c "from evals.scoring import *; print(score(Expected('number','500.00'), Submission('-\$500.00')))"`
- Expected: wrong_value (answer is -500, expected +500). Also `Expected('number','-500.00')` with `'-$500.00'` should be correct.
- Actual: `-$500.00` parses as `+500.00`, so a wrong-sign answer scores **correct** and a right answer scores wrong. `_NUMBER_RE` only allows the minus directly before a digit; currency symbols between them break it. Same for `-€`, `- 500`.
- Status: open

### BUG-002 · analyst · medium · "unknown" detection matches phrases inside concrete answers
- Commit: 195c23b (`evals/scoring.py`, `_UNKNOWN_RE` / `says_unknown`)
- Steps: `score(Expected('unknown'), Submission('The balance was 1,250.00 USD; there is no data issue'))` and `score(Expected('number','3'), Submission('3 - no holdings went negative'))`
- Expected: first is `hallucinated` (it gives a concrete number), second is correct.
- Actual: first scores **correct** ("correctly answered unknown"), second scores `false_unknown`. Patterns like `\bno (data|holdings?|transactions?)\b` and `does not include` match anywhere in the text, so hallucinations on "I don't know" questions are graded correct, inflating accuracy. Suggest: trust `is_unknown` from the submit tool, and only fall back to the regex when no number/date/value is present.
- Status: open

### BUG-003 · ingest · medium · ParserRegistry crashes if any parser's can_parse raises
- Commit: 2df7fa3 (`ledger/ingest/registry.py`, `parser_for`)
- Steps: register a parser whose `can_parse` does `path.read_text()` and call `parser_for` on a binary PDF (`b'%PDF\xff\xfe'`).
- Expected: that parser counts as "no match"; the right parser (or `UnknownFormatError`) is returned.
- Actual: `UnicodeDecodeError` escapes and aborts the whole load. The "must not raise on foreign files" rule is only a docstring; once there are 3 PDF + 3 CSV parsers, one careless sniff breaks every file. Suggest catching exceptions per parser in `parser_for` (and a test with a raising parser).
- Status: open

### BUG-005 · ingest · low · provenance rows can be shared across tables / disagree with source_files.path
- Commit: a4af069 (`migrations/versions/0001_initial_schema.py`)
- Steps: insert one provenance row, then a transaction and a holding both pointing at it; both inserts succeed. Also `provenance.source_file` can differ from `source_files.path` for the same `source_file_id`.
- Expected: one provenance row per record across transactions/holdings/statement balances; denormalized path consistent.
- Actual: UNIQUE is per table only; no check on the denormalized column. Low risk while the loader is the only writer; worth a loader test (I-06) asserting every provenance row is referenced exactly once.
- Status: open

### BUG-006 · web · medium · API enums are narrower than the truth contract and DB schema
- Commit: bb2f5f4 (`api/models.py`)
- Steps: `uv run python -c "from pydantic import TypeAdapter; from api import models as m; TypeAdapter(m.AssetClass).validate_python('etf')"` (likewise `TransactionType` with `'reward'`, `Severity` with `'info'`)
- Expected: accepted. `fixtures/truth/schema.json` allows `asset_class` in equity/etf/bond/crypto/cash/null and txn type `reward`; the DB allows severity `info` (migration 0001).
- Actual: all three rejected. Once W-05 serves real rows, any ETF holding, crypto reward or info-level issue fails response validation → HTTP 500. `ASSET_CLASS_LABELS[h.asset_class]` in `api/service.py` would also KeyError on `etf`/None.
- Status: open

### BUG-007 · web · medium · totals sum market values across currencies and label them USD
- Commit: bb2f5f4 (`api/service.py`: `holdings_as_of`, `value_over_time`, `exposure`)
- Steps: read the code: `sum(h.market_value ...)` ignores `h.currency`, and responses always say `currency="USD"`. The mock has only USD holdings, so tests can't catch it.
- Expected: convert explicitly, or exclude and report non-base-currency values (as missing values already are).
- Actual: an EUR/SGD value would be added as if it were USD. Fixtures include a currency-mismatch case.
- Status: open

### BUG-008 · web · medium · portfolio value assumes cash is a holding row; truth puts cash in closing_balance
- Commit: bb2f5f4 (`api/service.py`; `api/mock_repository.py` models cash as `symbol="USD", asset_class="cash"` holdings)
- Steps: compare with `fixtures/truth/SCHEMA.md`: "Cash is reported through `closing_balance`, not as a holding line, so account value = sum(holdings.market_value at as_of) + closing_balance.amount"; CSV files have no holdings at all.
- Expected: totals include statement cash balances; CSV-only accounts get a value or an explicit "not computable" flag.
- Actual: with real data (W-05) totals will omit all cash and the three CSV accounts entirely, so Q-03 totals can't match truth. Cheaper to fix in the repository interface now.
- Status: open

### BUG-009 · ingest · medium · a corrupt or partial LLM cache file crashes extraction
- Commit: 7513e34 (`ledger/ingest/llm_fallback.py`, `LLMFallback.extract` cache-hit path; cache written with plain `write_text`)
- Steps: create `<cache_dir>/<cache_key>.json` containing `{"model":` (what an interrupted write leaves), then call `LLMFallback(client=None, cache_dir=...).extract(section)`. Same with a cached output that has an extra top-level key.
- Expected: the bad cache entry is treated as a miss (or an `llm_invalid_output` issue), never a crash.
- Actual: `JSONDecodeError` / `InvalidOutputError` escape from the cache path (only the live-API path catches them). The write isn't atomic, so one interrupted run breaks every later load of that PDF. Suggest temp file + `os.replace`, and the same try/except on the cache path.
- Status: open

### BUG-010 · ingest · medium · with server-side fallback, the wrong text block is read and llm_model can be mislabeled
- Commit: 7513e34 (`AnthropicLLMClient.extract_json`, uses `fallbacks="default"`)
- Steps: read the code against the SDK types (`anthropic/types/beta/beta_fallback_block.py`). When the requested model declines mid-turn, `content` is `[text (declined model), fallback block, text (fallback model)]`.
- Expected: parse the text after the last fallback block, and record the model that actually produced the values (fallback block `to.model`, or `usage.iterations`) in `Provenance.llm_model` and the cache entry.
- Actual: `next(b.text ...)` takes the first text block (the declined model's partial output), and provenance always says `self.model` even when another model produced the values. Traceability gap: an LLM-labeled value could name the wrong model.
- Status: open

### BUG-011 · analyst · medium · expected answers add holdings and cash across currencies (violates D-14)
- Commit: 92feadd (`evals/build_expected.py`: `gen_aggregation` "total market value ... excluding cash", `gen_multi_step` "securities plus cash" and "change between snapshots")
- Steps: read the code. `sum(D(h["market_value"]) for h in hs)` ignores `h["currency"]`, `+ D(cb["amount"])` ignores `cb["currency"]`, and the answer is labeled `base_cur(f)`. (The dividend and fee generators do filter by currency.)
- Expected: per D-14, sum only same-currency values; if a snapshot mixes currencies, either ask per currency or make the question an "unknown (no FX rates)" one.
- Actual: if any PDF holding or balance isn't in the base currency (fixtures include a currency-mismatch case), the expected answer itself is wrong, and a correct MCP answer would be scored as a failure.
- Status: open

### BUG-012 · ingest · low · a DB error while storing one file aborts the whole load
- Commit: d3d23b3 (`ledger/ingest/loader.py`, `load_directory`)
- Steps: read the code. Only `parse_file` is inside `try/except`; `store_statement` isn't. Any constraint violation (e.g. a parsed `base_currency` of `usd` fails `^[A-Z]{3,5}$`, or a `split_ratio` like `3-for-1`) raises out of `load_directory`.
- Expected: that file's transaction rolls back, the error goes into `summary.errors`, and the other files still load. The CLI exits 1 with the summary printed.
- Actual: files before it are committed, files after it aren't loaded, and no summary is printed. `init.sh` hides this behind "WARNING: fixture load failed".
- Status: open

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
- Status: open

### BUG-014 · ingest · low · negative_holding re-flags later dips; truth flags only the first
- Commit: 164f9fa (same function)
- Steps: same script, second print: positions 10 -> -5 -> 15 -> -5.
- Expected (SCHEMA.md "Flagged on the row where it first goes negative"): one issue (txn 1).
- Actual: `[1, 3]`. The docstring says this is deliberate, but it diverges from the truth contract, so I-08 precision will drop if a fixture recovers and dips again. Align with truth, or get fixtures to change the contract.
- Status: open

## Fixed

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

## Phase audits

_(Q-04: a dated section per phase listing each item checked and its result.)_
