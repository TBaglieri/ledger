# Ground-truth contract (fixtures/truth/)

Owner: **fixtures**. Machine-readable form: [`schema.json`](schema.json) (JSON Schema 2020-12).
This document is the contract that `ingest` (parsers, validation, accuracy report) and `analyst`
(eval questions) code against. After publication it changes only to fix genuine mistakes, and
every change is announced to ingest and analyst and logged in `claude-progress.md`.

## Files

| Source file (`fixtures/statements/`) | Truth file (`fixtures/truth/`) | Kind |
|---|---|---|
| `northbridge_2026Q1.pdf` | `northbridge_2026Q1.json` | Brokerage PDF, Jan-Mar 2026 |
| `cascade_2026_mar_may.pdf` | `cascade_2026_mar_may.json` | Brokerage PDF, Mar-May 2026 |
| `harborpoint_2026Q2.pdf` | `harborpoint_2026Q2.json` | Brokerage PDF, Apr-Jun 2026 |
| `bluefin_BFN-77219.csv` | `bluefin_BFN-77219.json` | Crypto CSV, Jan-Apr 2026 |
| `tidewater_TDW-6620.csv` | `tidewater_TDW-6620.json` | Crypto CSV, Feb-Jul 2026 |
| `kestrel_KES-30418.csv` | `kestrel_KES-30418.json` | Crypto CSV, Jun-Aug 2026 |

Held-out set (F-07, D-24): `fixtures/holdout/statements/` with truth in `fixtures/holdout/truth/`,
same format; its `source_file` starts with `fixtures/holdout/statements/`.

One truth JSON per source file, same stem. Everything is rebuilt by
`uv run python fixtures/generate.py` (deterministic). Do not hand-edit generated files.

Reference data: [`../reference/securities.json`](../reference/securities.json) is the **securities
master** (symbol, name, asset_class, currency) for every security a fixture mentions, **except the
deliberately unknown one**. `unknown_security` means "symbol not in the securities master".

## Conventions

- **Money and quantities are decimal strings** (`"-1852.00"`, `"0.04210000"`), never floats (D-06).
  Compare them as `Decimal` values, not as strings (`"120"` == `"120.00"`).
- **Dates** are ISO `YYYY-MM-DD`. CSV records also carry `timestamp_utc` (`YYYY-MM-DDTHH:MM:SSZ`).
- **Locations** follow D-07 exactly:
  - PDF: `page` 1-based; `line_or_row` = 1-based index into
    `page.extract_text().splitlines()` (pdfplumber, default settings); `raw_text` = that line exactly.
    A record spanning several lines uses its first line, and `raw_text` joins the lines with `\n`.
  - CSV: `page` = `null`; `line_or_row` = 1-based physical line in the file (header = line 1);
    `raw_text` = the line exactly, without the trailing `\n`. All CSVs use `\n` line endings.
- **`extraction_hint`**: `"rule"` if plain parsing is expected to handle the record, `"llm"` if it
  sits in a section deliberately hard for plain parsing (prose / irregular layout).
- Every record (transaction, holding, balance) has a stable `id` within the file
  (`<prefix>-t001`, `<prefix>-h001`); expected issues refer to records by `id`.

## Top-level fields

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `"1.0"` | |
| `source_file` | string | Repo-relative path, e.g. `fixtures/statements/northbridge_2026Q1.pdf` |
| `file_type` | `"pdf"` \| `"csv"` | |
| `institution` | string | Fictional institution name as printed |
| `account` | object | `account_id` (as printed in the file; for CSVs it is also in the filename), `name`, `base_currency`, `account_type` (`brokerage` \| `crypto`), optional `location`/`raw_text` where it is printed |
| `period` | `{start, end}` | Statement period (PDF) or first/last transaction date in UTC (CSV) |
| `opening_balance`, `closing_balance` | balance \| null | Cash balances **as stated** in the file (null when the file states none, e.g. all CSVs). Fields: `amount`, `currency`, `as_of`, `location`, `raw_text`, `extraction_hint` |
| `timezone` | string \| null | IANA zone of timestamps in the file (`UTC`, `America/New_York`, `Asia/Singapore`); null for PDFs |
| `timezone_convention` | CSV only | `utc_z`, `offset` (ISO with `-05:00`/`-04:00`), `naive_local` (no offset; zone named in the column header) |
| `fee_format` | CSV only | `separate_column`, `embedded_in_amount`, `other_asset` |
| `date_formats` | string[] | strftime patterns of every date format present (informational) |
| `transactions` | transaction[] | Every transaction row in the file, **in file order**, including the duplicate copy |
| `holdings` | holding[] | Every holdings line (PDFs only; CSVs have none) |
| `expected_issues` | issue[] | Every deliberate problem a correct validator must flag, and nothing else |
| `notes` | string[] | Free text for humans |

## Transaction

| Field | Meaning |
|---|---|
| `id` | e.g. `nb-t007` |
| `date` | ISO date, or `null` if the date is **missing or invalid** in the source. PDFs: the trade/activity date as printed. CSVs: the **UTC** date of `timestamp_utc` (so a 21:30 New York trade on 03-01 has date 03-02) |
| `date_raw` | Date text exactly as printed (`"03/14/2026"`, `"14-Mar-2026"`); `null` when the cell is empty |
| `timestamp_utc` | CSV: timestamp converted to UTC; PDF: `null` |
| `timestamp_raw` | CSV: timestamp text exactly as in the file; PDF: `null` |
| `type` | `buy`, `sell`, `dividend`, `interest`, `deposit`, `withdrawal`, `fee`, `transfer_in`, `transfer_out`, `split`, `reward`. `deposit`/`withdrawal` move cash or coins to/from the outside world; `transfer_in`/`transfer_out` move them between **two Ledger fixture accounts** and carry `counterparty_account_id` |
| `symbol` | Security/asset symbol, `null` for pure cash rows |
| `description` | Human description (as printed, or a faithful summary for prose sections) |
| `quantity` | **Signed** change in the position of `symbol` (buy +, sell -, coin withdrawal -, split + new shares). `null` for pure cash rows |
| `price` | Per-unit price in `currency`, `null` when not applicable |
| `amount` | **Signed net cash effect** on the account in `currency` (buy negative, sell/dividend/deposit positive). Includes the fee when `fee_currency == currency`. `"0.00"` for splits, coin deposits/withdrawals, and rewards |
| `currency` | Currency of `amount` and `price` |
| `fee` / `fee_currency` | Fee charged on the row (positive) and its currency/asset; both `null` if none. For `embedded_in_amount` files the fee is not a column: it is derived as `abs(amount) - quantity*price` (buy) or `quantity*price - amount` (sell). When `fee_currency` differs from `currency`, the fee reduces the position in `fee_currency` instead of cash |
| `counterparty_account_id` | Transfers only: the other fixture account's `account_id` |
| `split_ratio` | Splits only: `"new:old"`, e.g. `"3:1"` |
| `duplicate_of` | On the second copy of a duplicated row: the `id` of the first copy |
| `location`, `raw_text`, `extraction_hint` | See conventions |

## Holding

`id`, `as_of`, `symbol`, `description`, `quantity`, `price`, `market_value`, optional `cost_basis`,
`currency`, `asset_class` (`equity`, `etf`, `bond`, `crypto`, `cash`, or `null` when the statement
does not say), `location`, `raw_text`, `extraction_hint`. A PDF may contain more than one snapshot
(different `as_of`). Cash is reported through `closing_balance`, not as a holding line, so
**account value = sum(holdings.market_value at as_of) + closing_balance.amount**.

## Expected issue

`check`, `record_id`, `location`, `detail`, and for reconciliation `expected_difference`.
`check` is exactly one of:

| check | Definition used by the fixtures |
|---|---|
| `reconciliation` | `opening_balance + sum(amount of transactions whose currency == opening_balance.currency) != closing_balance`. `record_id` = `"closing_balance"`, location = the closing balance line, `expected_difference` = stated closing - computed closing |
| `duplicate` | A row identical in every field (date/time, type, symbol, quantity, price, amount) to an earlier row of the same account. Flagged on the **later** copy |
| `missing_date` | Date cell empty |
| `invalid_date` | Date text present but not a real calendar date (e.g. `04/31/2026`) |
| `unknown_security` | `symbol` not in `fixtures/reference/securities.json` |
| `negative_holding` | Running position in a symbol (from zero at the start of a CSV, or from the opening snapshot/zero in a PDF, applying `quantity` and other-asset fees in file order) drops below zero. Flagged on the row where it first goes negative |
| `currency_mismatch` | A row's `currency` (of `amount`/`price`) differs from `account.base_currency`. A fee paid in another asset (`fee_currency`) is **not** a mismatch |

`llm_unavailable` is reserved for ingest (LLM fallback without a key, D-02) and never appears in
truth files: a record with `extraction_hint: "llm"` that ingest can't extract is a recall miss,
not a truth issue.

## Arithmetic guarantees (checked by tests/fixtures)

- Every `raw_text` is found at its `location` (pdfplumber / raw file lines, never ledger code).
- For every PDF: `closing_balance == opening_balance + sum(base-currency amounts)`, except the one
  deliberate reconciliation failure, which is off by exactly its `expected_difference`.
- For every holding: `market_value == quantity * price` rounded to cents (half-up).
- For every PDF closing snapshot: quantity = opening snapshot quantity (or 0) + sum of `quantity`
  for that symbol in the period.
- For buy/sell rows: `amount == -(quantity * price) - fee` (fee in same currency), rounded to cents.
