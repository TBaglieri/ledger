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
| `tests/mcp/`, `tests/evals/`, `tests/analytics/` (and `ledger/analytics/`, see D-16) | analyst |
| `tests/api/` | web |
| `tests/e2e/` | qa |
| `web/src/**/*.test.tsx` | web |

## D-12 · Browser tests in Python Playwright (lead)
**Decision:** `pytest-playwright` in `tests/e2e/`, marked `e2e` and excluded from the default `pytest` run (`uv run pytest -m e2e` runs them).
**Not chosen:** TypeScript `@playwright/test`. It's a second test runner and config, and QA's ground-truth comparisons would need truth-loading code duplicated in TypeScript.

## D-13 · Root files owned by the lead (lead)
`pyproject.toml`/`uv.lock` (anyone may `uv add` a dependency, but must commit `pyproject.toml` and `uv.lock` right away in their own commit), `init.sh`, `.github/`, `CLAUDE.md`, `README.md`, `feature_list.json` (items/steps; owners flip their own `passes`), `DECISIONS.md` (append-only, anyone), `claude-progress.md` (append-only, anyone), `reports/blocked.md` (append-only, anyone), `ledger/__init__.py`.

## D-14 · Never add amounts across currencies (lead)
**Context:** QA's BUG-007 found the mock API summing values across currencies. The fixtures have no FX rates.
**Decision:** Every total (portfolio value, exposure, performance, cash) is **grouped by currency**. With no FX rate source in the data, there's no single combined total. The dashboard and MCP tools show one figure per currency, and a question asking for a combined total in one currency has the correct answer "unknown (no FX rates)".
**Not chosen:** Hard-coded or fetched FX rates. Hard-coded rates would be made-up data. Fetched rates would add an external service and make the numbers untraceable to the source files.

## D-15 · How accounts are valued (lead)
**Context:** PDF statements give holdings and a cash closing balance. The CSV exchange exports give neither, only transactions.
**Decision:**
- **Statement accounts (PDF):** value at a statement's `as_of` = sum(`holdings.market_value`) + `closing_balance.amount`, exactly as stated, per currency (the truth contract in fixtures/truth/SCHEMA.md). Each point is traceable to the holding and balance lines.
- **Transaction-only accounts (CSV):** positions are **derived** as the cumulative sum of signed `quantity` per symbol up to the date. A fee paid in another asset reduces that asset. Cash per currency is the cumulative sum of `amount`. Each position is valued at the **last trade price for that symbol in that account on or before the date** (`valuation_method = "last_trade_price"`), traced to that trade row. With no such price, the value is **null ("unpriced")**, never 0. Derived values are labeled `derived` in the API, the MCP results and the UI.
- **Series points:** statement accounts at each statement `as_of`; transaction-only accounts at each month-end within their data range.
- A derived negative position is not clamped. It surfaces as a `negative_holding` issue (if the validator raises one), never silently fixed.
**Not chosen:** Excluding CSV accounts from portfolio value (hides half the data); external price feeds (untraceable, needs network/service).

## D-16 · One shared analytics module (lead)
**Decision:** Portfolio math (holdings on a date, derived positions, valuation, value series, exposure, performance) lives in **`ledger/analytics/`, owned by analyst**. Both the MCP server and the FastAPI layer (W-05) call it, so the dashboard and the AI can never disagree on a number. It reads Postgres through SQL and does the arithmetic in SQL or with Python `Decimal`.
**Not chosen:** The MCP server and the API each computing their own numbers, which would make it easy for the two to drift apart, and QA would chase mismatches all night.

## D-17 · Performance definition (lead)
**Decision:** `get_performance(period)`, per account and per currency: `start_value`, `end_value`, `net_external_flows` (deposits − withdrawals ± transfers in that currency), `gain = end − start − flows`, `simple_return = gain / start_value` (null if start_value is null or 0). It uses the valuation points from D-15 nearest on or before each period boundary, and reports which dates it used.
**Not chosen:** Time-weighted or Modified Dietz returns. They're more precise but harder to verify by hand against ground truth, and there's too little data for the difference to matter.

## D-18 · Eval runner: manual tool loop, structured submit, refusal fallback (analyst)
**Decision:** `evals/agent.py` runs a hand-written Messages API tool loop over the MCP tools plus a `submit_answer` tool (`strict: true`, fields `answer`, `unit`, `is_unknown`, `explanation`). The loop stops at the first `submit_answer`. A plain-text reply gets one nudge, and after that it scores as `no_answer`. `tool_choice` stays `auto`, because Sonnet 5.5 rejects forced tool choice. Requests opt into the server-side refusal fallback (`fallbacks: "default"`), so a policy decline doesn't masquerade as a model error. MCP docs were read from the installed SDK source (mcp 2.3.0), because Context7 needs the owner's OAuth login.
**Not chosen:** The SDK's beta tool runner. It can't stop on one specific tool call, and it's harder to drive with a scripted fake model. Free-text answers scored by regex or by an LLM judge. That's less reliable, and a judge adds a second model whose errors we'd also have to measure.

## D-19 · Derived positions ignore undated rows (analyst)
**Context:** D-15 derives CSV positions as cumulative sums "up to the date". A row with a missing or invalid date can't be placed in time.
**Decision:** Date-bounded derived positions and valuations use only dated rows. Undated rows are excluded from those sums and listed in the result as `excluded_undated` (ids), so the gap is visible. Flagged duplicates **are** included (D-15: never silently fixed). The same rule is implemented independently in `evals/build_expected.py` and `ledger/analytics`.
**Not chosen:** Placing undated rows at the statement end, or including them always. Both invent a date the data doesn't have.

## D-20 · Clarifications to D-15 (lead)
1. **"Last trade price"** comes only from `buy`/`sell` rows with a non-null `price` for that symbol in that account, dated on or before the valuation date (D-19: undated rows don't count), in that row's `currency`. `reward`, `deposit`, `withdrawal`, `transfer_*` and `split` rows never set a price. If two qualifying trades share the latest timestamp, the one with the later source line wins (deterministic and traceable).
2. **A PDF holdings snapshot with no stated cash balance on the same `as_of`** (e.g. a mid-statement snapshot) produces **no account-value point**, because cash on that date is unknown. The snapshot is still returned by `holdings_on(date)`, and its holdings market value can be reported as "holdings value (excludes cash)". It is never presented as account value.
**Not chosen:** Deriving mid-period cash as opening balance + transactions to date. It mixes stated and derived values in one number, and it's unreliable around the deliberate reconciliation failure and undated rows.

## D-21 · Fixture values are hand-written literals, no RNG (fixtures)
**Decision:** `fixtures/generate.py` contains every value as a literal (no random numbers), and reportlab runs with `invariant=1`. Determinism is trivially guaranteed and every number can be checked by hand; `tests/fixtures/test_determinism.py` also checks that the committed files are byte-identical to fresh output.
**Not chosen:** A seeded RNG. It would make data look more varied but harder to verify by hand, and it would tie output to the RNG implementation.

## D-22 · Truth sign conventions and CSV dates (fixtures)
**Decision:** `quantity` is the signed position change and `amount` the signed net cash effect (it includes the fee when the fee is in the same currency). Cash lives in opening/closing balances, not in holdings. A CSV row's `date` is the **UTC** date of its timestamp. A fee paid in another asset (Tidewater TDC) reduces that asset's position and is not a currency mismatch. `unknown_security` means "not in `fixtures/reference/securities.json`".
**Not chosen:** Unsigned quantities with direction implied by type (easy to get wrong in sums); local-time dates for CSVs (ambiguous across three timezone conventions).

## D-23 · Deliberate problems isolated from each other (fixtures)
**Decision:** Each deliberate problem sits where it can't trigger a second, undocumented issue. The duplicate and the currency mismatch are in CSVs, which state no balances, so neither breaks a reconciliation. The single reconciliation failure is in a PDF with otherwise clean rows. The negative holding is the last ETH row in its file. `tests/fixtures/test_issues.py` recomputes every check independently and requires its result to equal `expected_issues` exactly.
**Not chosen:** Stacking problems in one file. That is more realistic, but then a validator's correct output depends on the order of its checks, and the truth becomes ambiguous.

## D-24 · A held-out fixture set for honest accuracy numbers (lead)
**Context:** The parsers are written against the six dev fixtures, so near-100% accuracy on them shows little. That would be an easy interview question to fail ("isn't that just overfitting?").
**Decision:** fixtures builds a **held-out set** (`fixtures/holdout/`): new statements in the same institution layouts, with realistic variations (wrapped descriptions, subtotal rows, footnote markers on numbers, different page breaks). The accuracy report shows dev and held-out results separately and keeps the **first-run held-out numbers** permanently, even after fixes. The held-out files aren't loaded into the dev database, so eval answers and the dashboard stay tied to the dev fixtures.
**Not chosen:** Reporting only dev-set accuracy; randomly generated fixture variants (hard to verify by hand, per D-21).

## D-25 · Unmatched PDF lines become unparsed sections, never dropped (ingest)
**Decision:** Each PDF layout lists its boilerplate explicitly (page headers/footers, column headers, footnotes, totals). Every other line must match a row rule; anything that doesn't is grouped into an `UnparsedSection` (consecutive lines, same page and section). Only those sections go to the LLM fallback. LLM records get their page, line and raw_text from the PDF lines (the model returns a line offset into the section), never from model output.
**Not chosen:** Silently skipping unrecognised lines (loses data invisibly), or sending whole pages to the LLM (leaks rule-parsed data to the model and blurs which values are `llm`).

## D-26 · Missing LLM extraction is an issue, not a fabricated cache (ingest)
**Context:** There's no API key (D-02), so Harbor Point's prose split (hp-t013, the only `extraction_hint: llm` record) can't be extracted.
**Decision:** The loader stores an `llm_unavailable` issue covering that section (location in `details`), and the I-06 count test requires that every truth record is either stored or covered by such an issue. With a key or a cached result, counts must match exactly. Nobody hand-writes `.cache/llm/` entries, because that would label human-written values as `llm`.
**Not chosen:** Hand-writing a cache entry so counts match (fabricated provenance); a rule for the prose paragraph (would defeat the point of the llm section).

## D-27 · Validation scope choices (ingest)
- `currency_mismatch` checks transaction rows only. The contract defines it on a row's amount/price currency, and every expected issue is a transaction. Holdings in a foreign currency would be an FX question, not a data error.
- `negative_holding` starts from the earliest snapshot in a statement (if it predates the period end) or from zero, and flags each symbol once per statement, on the first row where it goes negative (BUG-013/014).
- `duplicate` compares within an account across files in file order (source file, page, line), so overlapping statements of one account are caught too.
- Validation replaces only its own issue rows on each run. Ingest issues (`llm_unavailable`, `llm_invalid_output`) stay, and no data table is ever written (tested).
**Not chosen:** Flagging holdings currency mismatches (no truth basis); re-flagging every dip below zero (truth flags the first).

## D-28 · No values outside an account's coverage (analyst)
*(Renumbered from a duplicate D-25 by the lead, BUG-015. References to "D-25" in ledger/analytics, tests/analytics and tests/mcp mean this entry until they are updated.)*
**Decision:** `ledger.analytics` returns `status: "out_of_coverage"` and no positions, cash or value for a date outside an account's statement coverage (min `period_start` .. max `period_end`). Nothing is carried forward past the last statement or back before the first. Inside coverage, a statement account uses its latest snapshot on or before the date, with cash only when stated on that same `as_of` (D-20). The opening valuation point used by performance (D-17) is the start-of-day opening balance plus the latest snapshot on or before it, or zero positions if there is none (the truth contract's "opening snapshot or zero"). Flows dated on an opening point's date count inside the period.
**Not chosen:** Carrying the last snapshot forward indefinitely. "What was it worth in 2027?" would get a confident, stale number instead of "unknown".

## D-29 · Keep running on the local Postgres fallback while Docker is down (lead)
**Context:** At about 16:00 UTC the disk reached 99% (2.3 GiB free) and Docker Desktop stopped, so the Compose Postgres went away. The project itself uses only about 2.6 GB (.venv, node_modules, Playwright/uv caches, the 1 GB Docker disk image); the rest belongs to the owner.
**Decision:** The team keeps working on the project-local cluster in `.pgdata/` (port 54329), which `init.sh` already selects automatically when `docker info` fails (D-01). No code change is needed. Tests keep using throwaway DBs (D-05), which are a few MB each. Nobody deletes anything outside the repo to free space. If free space drops below ~1 GiB, agents stop starting new DB-heavy runs and report it in `reports/blocked.md`.
**Not chosen:** Restarting Docker Desktop (needs free space and probably the owner's GUI); deleting the owner's caches or files to make room (not ours to delete).

## D-30 · Q-02 traces an LLM record through its llm_unavailable issue when there's no key (qa)
**Context:** Q-02 asks the e2e trace test to cover "an LLM-labeled record". With no `ANTHROPIC_API_KEY` (D-02), Harbor Point's prose split (hp-t013, the only `extraction_hint: llm` record) isn't stored; the loader records an `llm_unavailable` issue for its section instead (D-26).
**Decision:** For each truth record with `extraction_hint: llm`, the trace test accepts exactly one of two outcomes. (a) The record is stored: clicking it shows method `llm` and exactly the truth file, page, line and raw_text. (b) It isn't stored: the issues panel lists an `llm_unavailable` issue for the same file and page whose line range covers the record's line, and opening that issue's source shows text that contains the record's raw_text verbatim. Anything else fails (a missing record with no covering issue is a silent gap). Once a key or cache exists, outcome (a) is required, because the test then also checks the record count.
**Not chosen:** Skipping the LLM record when no key is set (would never exercise the gap path the owner will actually see); a hand-written cache entry (fabricated provenance, ruled out by D-26).

## D-31 · Coverage includes holdings snapshot dates; snapshots are valuation points (analyst)
**Context:** Harbor Point's opening holdings snapshot is dated 2026-03-31, one day before its statement period. Under D-28 that date was "out of coverage", so the tools couldn't show a snapshot the statement prints, and the eval question "how did securities value change from 03-31 to 06-30" was unanswerable from the tools.
**Decision:** An account's coverage runs from the earliest of its statement period starts and holdings snapshot dates to its latest period end. Every snapshot date is also a performance valuation point: securities values are known, while cash and totals stay null unless cash is stated that day (D-20). `get_performance` reports `securities_change` from those points, so no answer needs the model to subtract. `get_transactions` adds an `account_kind` filter and SQL `count_by_month`, and `get_holdings` / `get_exposure` accept no date (each account at its own latest date), so the AN-05 oracle needs no model arithmetic.
**Not chosen:** Dropping the question (weakening the eval), or letting the model subtract two tool values (math in the LLM).

## D-32 · Held-out-driven PDF parser changes (ingest, I-10)
**Context:** The first blind held-out run (code `0b9668e`, report commit `cdebdf3`, frozen) gave rule precision 98.2% and recall 73.3%. The Northbridge file failed entirely, and wrapped rows, glued footnote markers and subtotal rows were missed. Each change below was made **after** that first run was committed, in response to it:
1. **A bad line no longer aborts a file.** A `ValueError` while reading one line or heading (e.g. `Holdings as of 09/30/2026 (continued)`) makes that line unparsed. Before, the whole Northbridge file was lost.
2. **`(continued)` headings** for holdings/positions tables keep the snapshot date.
3. **Wrapped descriptions.** The line after an activity row is that row's overflow if it is on the same page, carries no amount, and is neither boilerplate, a heading nor a row of its own. If the row parses alone, the overflow is appended to its description. If not (the symbol is on the overflow line), the overflow is inserted before the row's trailing numeric columns. raw_text holds both lines joined with `\n` (D-07).
4. **Footnote markers glued to amounts** (`20.00*`, `4.27[1]`, `1.07[c]`) are stripped from the value and kept in raw_text.
5. **Monthly subtotal rows** and holdings `Total` lines are explicit boilerplate per layout, not unparsed noise sent to the LLM.
6. **Northbridge "Important Messages"** is an informational section (no records). Northbridge "Corporate Actions" and Cascade "Corporate Action Notice" are prose sections for the LLM fallback.
**Result:** held-out rule precision and recall are both 100% after the fixes (reported separately under *Current*; the first-run block is unchanged). The dev set is still 100%. The new behaviour is unit-tested on synthetic lines (`tests/ingest/test_pdf_engine.py`), not on held-out files, so the held-out set stays a measurement.
**Caveat:** post-fix held-out numbers are no longer blind; only the first-run block is an unbiased estimate. A fresh held-out set would be needed for a new blind number.
**Not chosen:** Adding the held-out files to the parser tests (would turn them into training data); special-casing held-out record ids or line numbers.

## D-33 · Dashboard shows each account at its own latest date; no cross-date totals (web, lead-approved)
**Context:** Account coverage is staggered (Jan-Mar, Mar-May, Apr-Jun for the PDFs; Jan-Apr, Feb-Jul, Jun-Aug for the CSVs), so on any single date most accounts are out of coverage (D-25).
**Decision:** The default ("latest") view values each account at its own coverage end and prints that date beside it. The header shows each account's latest value with its date, grouped by currency, plus a coverage strip showing each account's window. The latest view has **no portfolio total**: `/api/holdings` without `date` returns `totals: []`. The value chart draws one line per account and currency. A strict as-of view (`/api/holdings?date=`) gives per-currency totals over only the accounts in coverage on that date, labelled "N of M accounts have data on <date>" (`accounts_with_data` / `account_count`).
**Not chosen:** (1) A single portfolio-value line, which would jump as accounts enter and leave coverage. (2) A headline sum of each account's latest value, even with a label. It adds values from different dates, the kind of number this project exists to avoid.
**Note:** This is D-28 in earlier messages; that number was taken by the time it was written down.

## D-34 · Postgres bound to localhost only (setup, 2026-11-30)
**Context:** `docker-compose.yml` published `54329:5432`, which listens on every network interface with the dev password `ledger`. The machine is reached remotely.
**Decision:** Publish as `127.0.0.1:54329:5432`. The connection string is unchanged for local tools and tests.
**Not chosen:** Keeping the bind open and relying on the firewall. A dev password shouldn't depend on that.

## D-35 · Lean continuation run because disk is nearly full (setup, 2026-11-30)
**Context:** All 35 items pass. What remains in SPEC is the lead's phase-end Code Review, MORNING_REPORT.md and LEARNING.md. The disk has 1.5–5 GB free, and macOS swap grows under memory pressure (≈4.8 GB at setup), which already caused ENOSPC during the first run.
**Decision:** The lead spawns only the teammates that review findings require (always qa for independent verification), never all five at once. Dev servers and browsers are stopped after use.
**Not chosen:** Re-spawning the full five-person team to idle. It costs tokens and RAM, and the extra swap risks another ENOSPC.

## D-36 · Graphify without PreToolUse hooks (setup, 2026-11-30)
**Context:** `graphify install --project` adds PreToolUse hooks that run on every Read/Grep/Bash call by every agent.
**Decision:** Keep the graphify skill and CLI, but skip the per-call hooks. Agents use graphify deliberately for architecture questions (CLAUDE.md, "Tools and token budget").
**Not chosen:** The hooks. They add a process spawn and reminder text to every tool call across five agents, which works against the token budget.

## D-37 · Code review findings are confirmed by a failing test (lead, 2026-11-30)
**Context:** The phase-end review (reports/code_review.md) produced 20 findings over whole directories. None of them changes a number for today's fixtures, so they need a reproduction before anyone changes code.
**Decision:** Each finding becomes a CR item owned by the code's owner. The owner first writes a test that fails on the current code: that confirms the finding. Then they fix the code and the test passes. If a finding can't be reproduced, the owner rejects it with evidence, and the outcome is logged in reports/code_review.md. qa verifies every fix independently (Q-05). Ingest's fixes must not change the fixture numbers (dev 93/93, held-out rule 75/75, 7 validation issues).
**Not chosen:** (1) The lead confirming each finding by hand. That's feature-code work the lead doesn't do, and an owner's test is a stronger confirmation. (2) Leaving the nits out. They are small and in the same files.

## D-38 · A wrapped-description line must not look like a row (ingest, 2026-11-30)
**Context:** CR-04 (code review A4): `_is_continuation` merged any non-row line into the previous activity row's description, so a row the rules can't read (e.g. `07/17/2026 Stock Split Kingsley Steel KGSL 80.000`) was silently lost. The item text proposed "text only: no date token and no numeric token anywhere". Measured with that rule, held-out rule accuracy fell to 74/75: `due 08/31/2027 [3]` is a real wrapped bond description (a maturity date inside the text) in fixtures/holdout/truth.
**Principle (lead, BUG-022):** when a line is ambiguous it becomes **unparsed**. A wrongly unparsed line is visible (an LLM section or an issue); a wrong merge loses a transaction silently.
**Decision:** Besides the existing checks (same page, next line, not boilerplate, not a heading, not a row of its own), an overflow line merges only when `looks_like_row` in pdf_base.py is false. That means all of these hold:
- It does not start with a transaction keyword (buy, bought, sell, sold, interest, int, dividend, div, fee, deposit, dep, withdrawal, wd, transfer, xfer, wire, eft, split, reinvest…, any case).
- It has no date anywhere, in strict or loose form (`7/17/2026`, `07/17/26`, `Jul 10, 2026`, …), except a date right after "due", "maturity", "matures" or "maturing".
- Once those maturity dates are removed, it has no decimal number (a percentage like `4.125%` is a rate, not an amount) and does not end with a number (optionally followed by a footnote marker).
`Quarterly cash dividend`, `Class B shares, non-voting` and held-out nbh-t003's `due 08/31/2027 [3]` still merge. Every one of qa's BUG-022 lines, the 6 strict date shapes and the keyword lines become unparsed (tests/ingest/test_code_review.py, `CR04_PROBES`). Dev 93/93 and held-out 75/75 are unchanged, and the frozen first-run block is byte-identical.
**Not chosen:** (1) The item's literal "no date and no number anywhere" rule: held-out fell to 74/75, because it drops real bond descriptions with maturity dates. (2) The intermediate rule from 5b27948 (leading date, 2-decimal amount, trailing number or date): it still merged keyword lines like `Interest on cash balance`, as well as dates and 4-decimal prices in the middle of a line.

## D-39 · Final verification run below 1 GiB free (lead, 2026-12-01)
**Context:** Free disk fell to ~860 MiB during the CR fixes. D-29 says agents stop starting new DB-heavy runs below ~1 GiB. The project uses ~1.4 GB in total (.venv, node_modules, the Docker image and volume). The rest of the disk is the owner's (~13 GB in ~/Library/Caches), and we don't delete it.
**Decision:** qa's final Q-05 run (clean ./init.sh, full pytest, e2e, ruff, web checks) still goes ahead, but only after every other teammate has stopped running tests, and with one browser and one dev server. Each throwaway DB is a few MB. Leftover `ledger_t_*` DBs are dropped once nobody is running tests. If ENOSPC occurs, qa stops, logs it in reports/blocked.md, and the morning report says the final run is incomplete.
**Not chosen:** (1) Skipping the final run. Verifying the fixes independently is the point of Q-05. (2) Freeing space in the owner's caches, which aren't ours to delete.

## D-40 · Multi-user isolation is enforced by Postgres row-level security (lead, 2026-12-01)
**Context:** Phase C makes Ledger multi-user (design: docs/superpowers/specs/2026-12-01-multi-user-design.md). One missed `WHERE user_id = …` in ~30 analytics queries would leak another user's data.
**Decision:** Every user-owned table has `user_id NOT NULL`, defaulting to the session setting `app.user_id`. Each table has ENABLE + FORCE row-level security with the policy `user_id = app.user_id`. There are three roles:
- `ledger_app` can do DML on the data tables and is subject to RLS.
- `ledger_auth` can do DML on users, sessions and mcp_tokens only.
- `ledger_web` is the app's login. It is NOINHERIT and holds no privileges of its own; the app `SET ROLE`s per purpose (`ledger.db.as_user` / `as_auth`).

Other rules:
- An unset `app.user_id` matches nothing, so the database fails closed.
- Composite foreign keys `(parent_id, user_id)` stop a row from pointing at another user's account, file, statement or provenance.
- The reference master securities are shared (`user_id NULL`). A symbol a user introduces belongs to that user.
- The existing data belongs to `demo@ledger.local`.
- Tests that write rows directly as the owner (a superuser, so RLS doesn't apply to it) set the demo user with `ledger.db.testing.act_as_demo`. They never default to it silently.

**Not chosen:** (1) Filtering in the application: unprovable, and one omission leaks data. (2) A database per user: N migrations and routing everywhere, which is overkill for a self-run app. (3) Defaulting an unset `user_id` to the demo user: that fails open for owner-context writes.

## D-41 · API sessions, CSRF and the recorded mode (lead, 2026-12-01)
**Decision:**
- **Sessions:** the login is a server-side session held in the HttpOnly, SameSite=Lax `ledger_session` cookie. It expires after 14 days idle or 90 days absolute, and only a sha256 of the token is stored.
- **CSRF:** each session has its own token. A state-changing `/api` request must send `X-Ledger-CSRF`, equal to the `ledger_csrf` cookie and to the stored hash. A cross-site `Origin` is refused (403); the allowed origins are the request's own host plus `LEDGER_ALLOWED_ORIGINS`, which defaults to the Vite dev and preview ports.
- **Throttling:** 20 login/register attempts per IP per minute, on top of the per-email lockout of 5 failures for 15 minutes. The error is the same for an unknown email and a wrong password.
- **Recorded mode:** `create_app(backend=...)` with a fixed backend, or `LEDGER_API_BACKEND=recorded`, serves the recorded demo data without login. It is for offline tests only, since it holds nothing but fixture data. The default postgres mode builds a `PostgresBackend(user_id)` per request.
- **Health:** `/api/health` is public and returns no data.

**Not chosen:** (1) JWTs: they can't be revoked on logout or password change without a server-side list, which brings the session table back. (2) Requiring login in recorded mode: it has no database to log in against.

## D-42 · Fidelity exports, multi-account files and the `other` type (lead, 2026-12-01)
**Decision:**
- **Fidelity Accounts History** (`fidelity_activity_csv`): the header is found by its columns, rows run to the first blank line, and the footer is ignored. Actions are mapped by prefix. An unknown action becomes the new transaction type `other`, plus an `unknown_action` warning, so it is never guessed and never dropped.
- **Fidelity Positions** (`fidelity_positions_csv`): the snapshot is dated by its `Date downloaded` footer, and a file without one is refused. The `**` core money-market line is the cash balance. `Pending Activity` is not a position.
- **Several accounts in one file:** a file may hold several accounts (`BaseStatementParser.parse_many`). The loader stores them under one `source_files` row in one transaction (`store_statements`), so reloading the file replaces all of them.
- **Fixtures:** the Fidelity fixtures live in `fixtures/fidelity/` with their own truth and their own section in the accuracy report.

**Not chosen:** (1) Adding them to `fixtures/statements/`: that changes the expected answers of the 70 eval questions and the dev numbers in the README. (2) Splitting multi-account files into one virtual file per account: that would give provenance paths that are not real files.

## D-43 · Linked sources keep file-based provenance (lead, 2026-12-01)
**Decision:**
- **Raw files:** a sync saves the provider's raw response as JSON Lines under `<data>/linked/<user>/<source>/<UTC timestamp>.jsonl`: a header line, then one raw record per line. A normal parser then loads that file, so every number traces to a physical line with its exact raw text. For Solana, that line holds the transaction signature.
- **One source name per link:** each linked source has one stable `source_file` name, so a re-sync replaces that link's rows instead of duplicating them. Every raw fetch file stays on disk.
- **Failures:** a failed fetch writes nothing and records `last_error`, and the previous data stays.
- **Solana conventions:** they follow `fixtures/truth/SCHEMA.md`.
  - Coins received are `deposit` and coins sent are `withdrawal`, with `amount = 0.00` USD.
  - The network fee is `fee` + `fee_currency = SOL`.
  - A swap is a single `other` row plus a `swap_review` warning.
  - An unpriced token has `price = NULL`.
  - A price API failure never fails the sync; the tokens are stored unpriced with a warning.

**Not chosen:** (1) A new "API" provenance kind with no file: numbers would trace to nothing anyone can open. (2) A new source name per sync: the same transactions would be stored on every sync.
**Rate limits:** the public mainnet RPC returns 429 for bursts. The client spaces requests 0.4 s apart on that endpoint (`SOLANA_RPC_MIN_INTERVAL`), honours `Retry-After`, and otherwise backs off 1, 2, 4, 8 and 16 s over 6 tries. A first real wallet sync took about 5 minutes for 200 signatures.
**Known limits:** only the latest 200 signatures are fetched (`SOLANA_MAX_SIGNATURES`). With older history cut off, `negative_holding` can flag a coin that was received before the window. Real symbols such as SOL and USDC are not in the fixture securities master, so they show as `unknown_security`.

## D-44 · SnapTrade secrets are encrypted at rest (lead, 2026-12-01)
**Decision:**
- **Linking:** Ledger registers a SnapTrade user under a random id (`ledger-<uuid>`, stored in `linked_sources.address`; not a secret).
- **The secret:** SnapTrade returns a `userSecret`, which is stored only as Fernet ciphertext (`ledger.crypto`) under `LEDGER_ENCRYPTION_KEY` from `.env`.
- **Where the plaintext lives:** it exists only in memory during a link or sync. It is never in an API response, a log, or a saved raw file (the sync saves accounts, balances, positions and activities only).
- **Key problems:** a missing key returns 503 on linking. A wrong key makes the sync fail with a clear message.
- **init.sh** prints the one-line command to create a key but never writes `.env` itself.
- **Signing:** requests follow SnapTrade's documented scheme: HMAC-SHA256 over canonical JSON `{content, path, query}`, sent in the `Signature` header.
- **Testing:** without `SNAPTRADE_CLIENT_ID`/`SNAPTRADE_CONSUMER_KEY` the feature is off, and tests use a fake client. The live HTTP client has not been run against SnapTrade.

**Not chosen:** (1) Storing the secret in plaintext behind RLS alone: a database dump would expose it. (2) Postgres pgcrypto: the key would then travel in SQL statements and could end up in server logs.
