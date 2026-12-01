# Ledger database schema

Owner: **ingest**. Postgres 17, managed by Alembic (`migrations/versions/0001`–`0003`; `uv run alembic upgrade head`).
Money and quantities are `NUMERIC` (D-06): read them as `Decimal`, and serialise them as strings in JSON.

## The provenance model

Every stored value-row points at exactly one `provenance` row, and every provenance row backs exactly one value-row:

```
source_files 1──* provenance 1──1 transactions
                              1──1 holdings_snapshots
                              1──1 statements.opening_provenance_id / closing_provenance_id / account_provenance_id
```

- `transactions.provenance_id` and `holdings_snapshots.provenance_id` are `NOT NULL UNIQUE`, so a row can't exist without its source. This is tested (`tests/db`, `tests/ingest/test_bugfixes.py::test_bug005...`).
- A provenance row says **where** the value came from (`source_file`, `page`, `line_or_row`, per D-07), **what the source said** (`raw_text`, the exact line(s)), and **how** it was extracted (`extraction_method` `rule` | `llm`; `llm_model` is set if and only if the method is `llm`, enforced by a CHECK).
  - PDF: `page` is 1-based and `line_or_row` is the 1-based index into `page.extract_text().splitlines()`. A multi-line record uses its first line, and `raw_text` joins its lines with `\n`.
  - CSV: `page` is NULL and `line_or_row` is the physical file line (header = 1).
- LLM-extracted rows take their location and `raw_text` from the PDF lines, never from model output (D-25).
- Re-loading a file deletes its `source_files` row, which cascades to its provenance, statements, transactions, holdings and file-level issues, and then inserts everything again. A reload is idempotent.

## Tables

### source_files
One row per loaded statement file.

| column | type | notes |
|---|---|---|
| id | bigint PK | |
| path | text UNIQUE | repo-relative, e.g. `fixtures/statements/northbridge_2026Q1.pdf` |
| sha256 | text | file hash at load time |
| parser | text | concrete parser name, e.g. `northbridge_pdf` |
| file_format | text | `pdf` \| `csv` |
| imported_at | timestamptz | |

### provenance
| column | type | notes |
|---|---|---|
| id | bigint PK | |
| source_file_id | bigint FK → source_files ON DELETE CASCADE | |
| source_file | text | same as `source_files.path` (denormalised for easy display) |
| page | int NULL | 1-based; NULL for CSV |
| line_or_row | int | 1-based (D-07) |
| extraction_method | text | CHECK in (`rule`, `llm`) |
| raw_text | text | exact source line(s) |
| llm_model | text NULL | model that actually produced the value (after any server-side fallback) |
| created_at | timestamptz | |

### accounts
| column | type | notes |
|---|---|---|
| id | bigint PK | |
| institution | text | as printed / per exchange |
| account_number | text | as printed (truth `account.account_id`). UNIQUE(institution, account_number) |
| account_name | text | |
| account_type | text | `brokerage` \| `crypto` |
| base_currency | text | CHECK `^[A-Z]{3,5}$` |

### securities
| column | type | notes |
|---|---|---|
| id | bigint PK | |
| symbol | text UNIQUE | |
| name, asset_class, currency | text | from the securities master, or from statement holdings lines |
| in_reference_master | bool | true if the symbol is in `fixtures/reference/securities.json`. `unknown_security` means false |

### statements
One per source file (CSV exports too): the period and the stated cash balances.

| column | type | notes |
|---|---|---|
| id | bigint PK | |
| source_file_id | FK → source_files CASCADE | |
| account_id | FK → accounts | |
| period_start, period_end | date | PDF: as printed. CSV: first/last UTC transaction date |
| currency | text | currency of the balances |
| opening_balance, closing_balance | numeric NULL | cash **as stated** (NULL when the file states none, e.g. all CSVs) |
| opening_as_of, closing_as_of | date NULL | |
| opening_provenance_id, closing_provenance_id | FK → provenance NULL | |
| account_provenance_id | FK → provenance NULL | the account header line, when printed |
| timezone | text NULL | IANA zone of CSV timestamps; NULL for PDFs |

### transactions
| column | type | notes |
|---|---|---|
| id | bigint PK | |
| account_id | FK → accounts | |
| statement_id | FK → statements CASCADE | |
| provenance_id | FK → provenance, NOT NULL UNIQUE | |
| security_id | FK → securities NULL | NULL for pure cash rows |
| txn_date | date NULL | PDF: printed date. CSV: UTC date of `timestamp_utc`. **NULL when the date is missing or invalid** (see validation_issues) |
| timestamp_utc | timestamptz NULL | CSV only |
| date_raw, timestamp_raw | text NULL | exactly as printed |
| settle_date | date NULL | unused by current fixtures |
| txn_type | text | buy, sell, dividend, interest, deposit, withdrawal, fee, transfer_in, transfer_out, split, reward |
| description | text | |
| quantity | numeric NULL | **signed** position change of the security (buy +, sell −, coin withdrawal −, split + new shares) |
| price | numeric NULL | per unit, in `currency` |
| amount | numeric | **signed net cash effect** in `currency`; includes the fee when `fee_currency = currency` |
| fee, fee_currency | numeric, text NULL | fee in another asset (e.g. TDC) reduces that asset's position, not cash |
| currency | text | |
| external_id | text NULL | unused by current fixtures |
| counterparty_account_id | text NULL | transfers between two Ledger accounts |
| split_ratio | text NULL | `new:old`, CHECK `^[0-9]+:[0-9]+$` |

### holdings_snapshots
Positions as stated on a statement (PDFs only). Cash is not a holding: account value = Σ market_value + statement closing cash.

| column | type | notes |
|---|---|---|
| id | bigint PK | |
| account_id, statement_id | FK | |
| provenance_id | FK → provenance, NOT NULL UNIQUE | |
| security_id | FK → securities | |
| as_of | date | a PDF may have an opening and a closing snapshot |
| quantity | numeric | |
| price, market_value, cost_basis | numeric NULL | |
| currency | text | |
| description | text | as printed |

### validation_issues
Issues are stored, never silently fixed. Validation (`ledger/validate`) runs after every load and replaces only its own rows.

| column | type | notes |
|---|---|---|
| id | bigint PK | |
| check_name | text | validation: `reconciliation`, `duplicate`, `missing_date`, `invalid_date`, `unknown_security`, `negative_holding`, `currency_mismatch` (same names as truth `expected_issues[].check`). Ingest-only: `llm_unavailable`, `llm_invalid_output` |
| severity | text | CHECK in (`error`, `warning`, `info`) |
| message | text | human-readable |
| source_file_id, account_id, statement_id, transaction_id, holding_id | FK NULL, CASCADE | the affected rows |
| provenance_id | FK NULL | location of the issue: the flagged row, or the closing-balance line for `reconciliation`. NULL for ingest issues, whose location is in `details` |
| details | jsonb | e.g. `expected_difference` (stated − computed) for reconciliation, `duplicate_of_transaction_id`, `symbol`, `position`; ingest issues carry `source_file`, `page`, `line_or_row`, `raw_text` |
| created_at | timestamptz | |

## Example queries

All of these were run against the dev database after `./init.sh`, and each returns rows.

**Holdings on a date** (latest stated snapshot per account and security on or before the date):

```sql
select a.account_number, s.symbol, h.as_of, h.quantity, h.market_value,
       p.source_file, p.page, p.line_or_row
from (select distinct on (account_id, security_id) *
      from holdings_snapshots
      where as_of <= date '2026-06-30'
      order by account_id, security_id, as_of desc) h
join accounts a on a.id = h.account_id
join securities s on s.id = h.security_id
join provenance p on p.id = h.provenance_id
order by a.account_number, s.symbol;
```

**Trace a value to its source** (any transaction; swap in `holdings_snapshots` or a statement's `closing_provenance_id` the same way):

```sql
select t.id, t.txn_type, t.amount, t.currency,
       p.source_file, p.page, p.line_or_row, p.extraction_method, p.llm_model, p.raw_text
from transactions t
join provenance p on p.id = t.provenance_id
where t.id = (select min(id) from transactions where txn_type = 'sell');
```

**Positions from transactions** (CSV accounts have no snapshots). This sums signed quantities up to an instant. Fees paid in another asset (`fee_currency <> currency`) additionally reduce that asset; add them if you need exact coin balances. Negative results are real data problems, also listed in `validation_issues` (`negative_holding`):

```sql
select a.account_number, s.symbol, sum(t.quantity) as position
from transactions t
join accounts a on a.id = t.account_id
join securities s on s.id = t.security_id
where t.timestamp_utc < timestamp with time zone '2026-07-01 00:00:00+00'
  and t.quantity is not null
group by 1, 2 order by 1, 2;
```

**Issues with their source lines:**

```sql
select v.check_name, v.severity, v.message, p.source_file, p.page, p.line_or_row, p.raw_text
from validation_issues v left join provenance p on p.id = v.provenance_id
order by v.check_name;
```

## Test databases

Never test against the `ledger` dev database (D-05). Use `ledger/db/testing.py`:
`from ledger.db.testing import migrated_db_url, loaded_db_url, db_url  # noqa: F401` in a conftest, or
`with throwaway_database(load_fixtures=True) as url: ...`.

## Multi-user (migration 0004, D-40)

- `users`, `sessions`, `mcp_tokens`: auth tables, reachable only through the `ledger_auth` role.
- `linked_sources`: one SnapTrade link or Solana wallet per row. A secret is stored only as Fernet ciphertext.
- Every data table has `user_id` (defaulting to `app.user_id`) with row-level security, and the composite FKs `(x_id, user_id)` keep every reference inside one user. `securities.user_id` is NULL for the shared reference master.
- Uniqueness is per user: `source_files (user_id, path)` and `accounts (user_id, institution, account_number)`.
- App code connects through `ledger.db.user_connection(user_id)` (data) or `auth_connection()` (auth). Both log in as `ledger_web` (`LEDGER_APP_DATABASE_URL`). Migrations, the fixture loader and admin CLIs use the owner (`DATABASE_URL`).
