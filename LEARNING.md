# Learning Ledger: architecture, decisions, interview prep

This is a plain-English walkthrough of how Ledger works and why it was built this way, so you can explain it in an interview. Decision numbers (D-xx) point to `DECISIONS.md`, where each one also records the alternative that was rejected.

## The one-sentence pitch

Ledger reads messy brokerage and crypto statements (PDFs and CSVs) into Postgres so that **every number can be traced to the exact file, page, line and raw text it came from**. Anything that doesn't add up is flagged, never fixed silently. An AI analyst (Claude, over MCP) and a React dashboard both read the same numbers, and an eval suite measures how often the AI is right.

## The architecture, in the order data flows

```
statements (PDF/CSV)
   │  ledger/ingest: one parser class per institution format
   ▼
parsed records + provenance (file, page, line, raw_text, rule|llm)
   │  ledger/ingest/loader.py: one DB transaction per file
   ▼
Postgres: accounts, securities, statements, transactions, holdings_snapshots,
          provenance, source_files, validation_issues (Alembic migrations)
   │  ledger/validate: reconciliation, duplicates, dates, unknown securities,
   │                   negative holdings, currency mismatches → validation_issues
   ▼
ledger/analytics: all portfolio math in one module (SQL + Python Decimal)
   ├──► ledger/mcp: read-only MCP tools ──► Claude ──► evals/ (70 questions, auto-scored)
   └──► api/ (FastAPI) ──► web/ (React + TS dashboard, click any number → its source)
```

Two side outputs check the pipeline against hand-written ground truth (`fixtures/truth/*.json`):

- `reports/extraction_accuracy.md`: did the parsers read every field correctly?
- `reports/eval_results.md`: does the AI answer questions correctly?

### Walking one number through the system

Take the Northbridge dividend `4.27[1]` on page 2, line 14 of a PDF.

1. **Parsing.** `NorthbridgePdfParser` (a subclass of `BaseStatementParser`) reads the page with pdfplumber and splits the text into lines. It matches the line against the layout's row regex, strips the footnote marker `[1]` from the value, and keeps it in `raw_text`. The result is a `ParsedTransaction` with amount `Decimal("4.27")` and `Provenance(file, page=2, line=14, method="rule", raw_text=<the exact line>)`.
2. **Loading.** The loader inserts one `provenance` row and one `transactions` row pointing at it. `transactions.provenance_id` is `NOT NULL UNIQUE`, so the row can't exist without its source.
3. **Validation.** The validator runs over everything. If the statement's opening cash plus all its transaction amounts doesn't equal the stated closing cash, a `reconciliation` issue is stored that points at the closing-balance line.
4. **Reading it back.** The dashboard, or Claude through `trace_value`, asks for that transaction. It gets the number together with the file, page, line, method and raw text.

## The 10 decisions that matter most

### 1. Provenance is a hard database constraint, not a logging feature (D-07, D-25, `ledger/db/SCHEMA.md`)

Every value row (transaction, holding, opening or closing balance) points to exactly one `provenance` row. That row stores `source_file`, `page`, `line_or_row`, `extraction_method` (`rule` | `llm`), `raw_text` and `llm_model`. The schema enforces it:

- `provenance_id` is `NOT NULL UNIQUE`.
- A CHECK constraint requires `llm_model` to be set if and only if the method is `llm`.

**Location convention.** A location means something a human can check by opening the file. For a PDF it's the 1-based line index in pdfplumber's `extract_text().splitlines()`. For a CSV it's the physical line number (header = 1). It is not a pandas row index, which shifts when rows are skipped and means nothing to a person.

**LLM values.** Values extracted by the LLM take their page, line and raw text from the PDF itself. The model only returns a line offset within the section it was given. So the model can get a value wrong, but it can't invent where the value came from.

### 2. Rules first, LLM only for what rules can't read, and never a guess (D-02, D-25, D-26)

Each PDF layout lists its boilerplate (headers, footers, footnotes, totals) explicitly. Every other line must match a row rule. A line that matches neither is not skipped: consecutive unmatched lines become an `UnparsedSection`, and only those sections go to Claude. Claude returns structured JSON, and the result is cached to disk.

**No API key (the situation tonight).** The loader stores an `llm_unavailable` issue with the section's raw text instead of guessing. Hand-writing a cache entry was rejected (D-26), because it would label human-written values as `llm`.

**Interview angle.** Most rows are rule-parsed (93 of 94 records in the dev set), so extraction is cheap, deterministic and testable. The LLM's errors stay confined to clearly labelled rows.

### 3. Money is `Decimal` everywhere, and currencies are never added together (D-06, D-14)

Values are Python `Decimal`, Postgres `NUMERIC`, and strings in JSON. Floats would break exact reconciliation (opening + transactions = closing must match to the cent) and exact comparison with ground truth.

The fixtures contain no exchange rates, so every total is grouped by currency. A question like "what's my total in USD across all accounts?" has the correct answer "unknown: no FX rates". Hard-coding rates would be made-up data.

### 4. How reconciliation works (`ledger/validate/checks.py`)

For every statement that states both an opening and a closing cash balance:

```
computed_closing = opening_balance + Σ amount (transactions in that statement, in the balance currency)
if computed_closing != closing_balance → reconciliation issue (error), with the difference
```

This works because of a sign convention set in the ground truth (D-22):

- `amount` is the **signed net cash effect** (buys negative, sells, dividends and deposits positive) and includes the fee when it's paid in the same currency.
- `quantity` is the signed position change.

With that convention, every check is a plain sum.

**Other checks:**

- duplicates (within an account, across files)
- missing or invalid dates
- unknown securities (not in the reference list)
- negative holdings (from the opening snapshot plus quantities; flagged once, on the first row that goes negative)
- currency mismatches

**Issues are stored, never fixed.** A flagged duplicate stays in the data and is shown with its flag. Validation never writes to the data tables (this is tested).

### 5. All math in one shared analytics module, never in the LLM (D-16, D-31)

`ledger/analytics` is the only place portfolio numbers are computed:

- holdings on a date
- derived positions for CSV accounts
- valuation
- performance
- exposure
- transaction totals

The MCP server and the FastAPI layer both call it, so the dashboard and the AI can't disagree. QA found bugs where the API layer did its own arithmetic (BUG-007, BUG-018); those were moved into analytics.

The MCP tools return finished numbers, such as `securities_change` and `count_by_month`, so the model never has to subtract or add. A model doing arithmetic is a source of error you can't trace back to a line in a file.

### 6. Honest valuation: derived values are labelled, unknowns stay unknown (D-15, D-19, D-20, D-28, D-33)

**Two kinds of accounts.**

- PDF accounts state their holdings and cash, so their value = Σ market_value + stated cash.
- CSV exchange exports state neither. Their positions are **derived** by summing signed quantities, and each position is valued at the account's last trade price for that symbol. These values are labelled `derived`. A position with no price is `null` ("unpriced"), never 0.

**When the data doesn't support a value.**

- **No date, no use.** Undated rows can't be placed in time, so they are left out of date-bounded sums and listed as `excluded_undated`.
- **Outside coverage.** A date outside an account's statements returns `out_of_coverage`. A stale value is never carried forward.

**Dashboard (D-33).** The accounts cover different date ranges, so the dashboard shows each account at its own latest date, with that date printed next to it. It shows **no** headline total that would add values from different dates.

### 7. Ground truth written separately from the parsers, plus a held-out set (D-21, D-23, D-24, D-32)

**Separate authors.** The fixtures were written by a different agent from the parser author, with every value a hand-written literal (no random numbers). Each deliberate problem sits on its own, so one bug can't trigger a second, undocumented issue.

**The overfitting problem.** 100% on the dev set says little, because the parsers were built against those files.

**The held-out set.** A second set of statements uses the same institution layouts with new variations: wrapped lines, subtotal rows, footnote markers, page breaks. The parsers never saw them during development. The **first blind run is frozen** in the accuracy report: rule precision 98.2%, recall 73.3%, with one file failing completely on a `(continued)` heading. That's the honest generalization number. After the fixes, held-out accuracy is 100%, but it is no longer blind (D-32 says so explicitly).

### 8. How evals are scored (D-18, `evals/scoring.py`)

**The question set.** 70 questions in five categories: lookup, aggregation, multi-step, flagged-data, and "unknown" (where the correct answer is "I don't know"). Every expected answer is computed from `fixtures/truth` by `evals/build_expected.py`, not from the database. Otherwise a parser bug would be copied into the answer key.

**How Claude answers.** Claude must finish by calling a `submit_answer` tool with `answer`, `unit`, `is_unknown` and `explanation`.

**How answers are scored.** The scorer is deterministic, with no LLM judge:

- **Numbers:** read as `Decimal` and compared within a stated tolerance.
- **Text and dates:** normalized before matching.
- **Unknown questions:** answering one with a concrete value scores as `hallucinated`.

**The oracle test.** A scripted oracle (no LLM) proves the MCP tools can reach all 70 answers. So a failed eval measures the model's tool use, not a missing tool.

### 9. One throwaway database per test, and a migration-managed schema (D-03, D-05)

Five agents shared one Postgres server, so every DB test creates `ledger_t_<random>`, migrates it with Alembic, optionally loads fixtures, and drops it afterwards. Nobody tests against the dev database. This removed a whole class of flaky cross-test interference.

### 10. Read-only everywhere the AI touches (spec §7, `ledger/mcp/server.py`)

Every MCP tool opens a read-only database connection. A test proves that a write through the server's connection fails with `ReadOnlySqlTransaction`. The AI can query the data but never change it.

## What failed, and why (the good interview stories)

- **The held-out first run** (98.2% precision, 73.3% recall). The parsers were overfit to the dev layouts. One `(continued)` heading raised a ValueError that discarded a whole file. Fix: one bad line becomes unparsed instead of fatal, plus handling for wrapped rows and glued footnote markers. The lesson: measure on data you didn't build against, and keep the first number.
- **Cross-currency and cross-date sums** (BUG-007, BUG-011, BUG-018/019). Both the API and the eval answer builder added USD and EUR together, or values from different dates. These are plausible-looking numbers that are wrong. The fix was a rule (D-14), one module for the math (D-16), and a dashboard design without a cross-date total (D-33).
- **The scorer dropped a minus sign** (BUG-001). It read "-$500.00" as +500. A grading bug silently inflates accuracy, so the scorer has its own unit tests.
- **Process: a shared git index** (BUG-017). One agent's bare `git commit` committed another agent's staged deletions and turned CI red. New rule: always `git commit -- <paths>`.
- **The phase-end code review** (`reports/code_review.md`) found 20 edge cases that today's fixtures don't trigger. Examples:
  - an API error that would drop a whole file's rule-parsed rows
  - a performance start value that counts unpriced positions as zero
  - an accuracy report that could hide spurious records

  Each was confirmed with a failing test before it was fixed (D-37).
- **No API key** (D-02). The LLM fallback and the eval runner are built and tested against fake clients, but the model's real accuracy is **not measured yet**.

## Likely interview questions, short answers

**Q: Why not just send the whole PDF to an LLM?**
Cost, determinism and traceability. Rules read 93 of 94 dev records exactly, for free, the same way every time. The LLM only sees the sections rules can't read, and its output is labelled `llm` and located by the PDF's own lines.

**Q: How do you know the parser is right?**
Field-by-field comparison with hand-verified ground truth written by a different author, reported per field and per method. There is also a held-out set whose first blind result is frozen: 98.2% precision, 73.3% recall, then 100% after fixes.

**Q: Isn't 100% accuracy suspicious?**
Yes, on the dev set it is. That's why the held-out first-run number is the one I quote as generalization, and why the report says the post-fix held-out number is no longer blind.

**Q: How does reconciliation work?**
Opening cash plus the signed net cash effect of each transaction must equal the stated closing cash, exactly, using Decimal. A mismatch is stored as an issue with the difference and a link to the closing-balance line. It is never adjusted.

**Q: Why doesn't the LLM do the math?**
LLM arithmetic can't be traced to a source and is a known error mode. All math is in `ledger/analytics` (SQL + Decimal), shared by the MCP tools and the API, so the AI and the dashboard always agree.

**Q: How do you score free-text AI answers without an LLM judge?**
The model must call a structured `submit_answer` tool. Numbers are parsed and compared as Decimals within a tolerance. Text is normalized. "Unknown" questions require an explicit unknown, and a concrete answer counts as a hallucination.

**Q: What happens when data is missing or contradictory?**
It's flagged, never guessed. Undated rows are excluded and listed. Out-of-coverage dates return `out_of_coverage`. Unpriced positions are `null`, not 0. Cross-currency totals don't exist.

**Q: Why Postgres and migrations instead of SQLite or a script?**
The spec asks for Postgres. Alembic gives versioned up and down migrations. Constraints (NOT NULL UNIQUE provenance, CHECK on method) enforce traceability in the database itself, not just in application code.

**Q: How would you scale this to real users?**
More parser adapters behind the same `BaseStatementParser` interface, a price and FX source with its own provenance, and per-user tenancy. The provenance model and the validation-as-data approach carry over unchanged.

**Q: What would you do next?**
Add an API key and run the eval suite to get real model accuracy (and LLM extraction accuracy), build a fresh held-out set for a new blind number, and add an FX source so cross-currency totals become possible, with the rates traceable.
