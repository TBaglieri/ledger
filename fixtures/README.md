# Fixtures

Synthetic, deliberately messy statements for testing Ledger, plus hand-checkable ground truth.
**Everything here is fictional; nothing is real financial data.** Owner: the fixtures teammate.

- `statements/`: 3 brokerage PDFs and 3 crypto-exchange CSVs (Jan-Aug 2026).
- `truth/`: one ground-truth JSON per statement; format in `truth/SCHEMA.md` / `truth/schema.json`.
- `holdout/statements/`, `holdout/truth/`: held-out set (F-07, D-24), described at the end.
- `reference/securities.json`: securities master (every symbol except the deliberately unknown one).
- `generate.py`: rebuilds everything deterministically: `uv run python fixtures/generate.py`.
  This README is generated too; edit `README_HEAD` in `generate.py`, not this file.
- Tests: `uv run pytest tests/fixtures -q` (schema, determinism, provenance via pdfplumber/csv,
  arithmetic). They never import `ledger/` code.

Locations follow DECISIONS.md D-07: PDF `page` + 1-based line of pdfplumber
`page.extract_text().splitlines()`; CSV physical line number (header = line 1).

## Statements

| File | Institution / account | Period | Format quirks |
|---|---|---|---|
| `northbridge_2026Q1.pdf` | Northbridge Securities LLC / NB-4471-2093 | 2026-01-01 to 2026-03-31 | New account opened 01/05/2026: no opening positions, opening cash 0.00. Activity table spans pages 2-3; the column header is repeated on page 3. |
| `cascade_2026_mar_may.pdf` | Cascade Brokerage Services / CB-5520-117 | 2026-03-01 to 2026-05-31 | New account funded 2026-03-17 by transfer from Northbridge (cb-t001 <-> nb-t013). Activity table continues on page 2 with a title but NO repeated column header. |
| `harborpoint_2026Q2.pdf` | Harbor Point Investments / HP-88-310572 | 2026-04-01 to 2026-06-30 | Two holdings snapshots: 2026-03-31 (opening) and 2026-06-30 (closing). Transaction table runs from page 2 onto page 3 with no title or column header. |
| `bluefin_BFN-77219.csv` | Bluefin Markets / BFN-77219 | 2026-01-05 to 2026-04-28 | Timestamps are America/New_York with explicit offsets; DST starts 2026-03-08. bf-t004 (21:30 -05:00 on 02-02) and bf-t008 (22:40 -04:00 on 03-21) fall on the next UTC day; `date` is the UTC date. |
| `tidewater_TDW-6620.csv` | Tidewater Coin Pte (fictional) / TDW-6620 | 2026-02-03 to 2026-07-30 | Times are naive local time in Asia/Singapore (UTC+8, no DST); only the header says so. td-t004/td-t005 (07:05 SGT on 03-02) are 2026-03-01 23:05 UTC, so `date` is 03-01. |
| `kestrel_KES-30418.csv` | Kestrel Exchange / KES-30418 | 2026-06-01 to 2026-08-31 | Timestamps are UTC with a trailing Z. Fee is a separate USD column; Total = -(Subtotal + Fee) for buys, Subtotal - Fee for sells. |

## Deliberate problems (every one is in the truth file's `expected_issues`)

| Check | File | Location | Record | What |
|---|---|---|---|---|
| `missing_date` | `cascade_2026_mar_may.pdf` | page 1, line 14 | `cb-t006` | KGSL dividend row has an empty date cell. |
| `invalid_date` | `cascade_2026_mar_may.pdf` | page 2, line 3 | `cb-t008` | Interest row dated 04/31/2026; April has 30 days. |
| `reconciliation` | `harborpoint_2026Q2.pdf` | page 1, line 6 | `closing_balance` | Stated closing cash 3453.63 but opening 3412.58 + activity = 3408.63; statement overstates cash by 45.00. |
| `negative_holding` | `bluefin_BFN-77219.csv` | line 12 | `bf-t011` | ETH position is 1.2 - 0.9 = 0.3 before this 0.5 ETH withdrawal, leaving -0.2. |
| `duplicate` | `tidewater_TDW-6620.csv` | line 6 | `td-t005` | Line 6 repeats line 5 exactly (same Ref T-100301). |
| `unknown_security` | `tidewater_TDW-6620.csv` | line 7 | `td-t006` | FLRB airdrop: symbol is not in fixtures/reference/securities.json. |
| `currency_mismatch` | `kestrel_KES-30418.csv` | line 5 | `ks-t004` | SOL buy priced and settled in EUR in a USD-based account (no FX conversion). |

## Other deliberate features (not validation issues)

- **Transfer** (transfer_out, -5000.00 USD, counterparty CB-5520-117): `northbridge_2026Q1.pdf` page 3, line 6 (`nb-t013`).
- **Transfer** (transfer_in, 5000.00 USD, counterparty NB-4471-2093): `cascade_2026_mar_may.pdf` page 1, line 9 (`cb-t001`).
- **Stock split** VTRB 3:1: `harborpoint_2026Q2.pdf` page 3, line 6 (`hp-t013`); prose paragraph only, `extraction_hint: llm`.
- **Tables spanning a page break:** Northbridge pp. 2-3 (header repeated), Cascade pp. 1-2 (title but no column header), Harbor Point pp. 2-3 (no title, no header).
- **Mixed date formats:** Northbridge `01/05/2026` + `Jan 20, 2026`; Cascade `2026-03-17` + `03/24/2026` + `14 Apr 2026`; Harbor Point `02-Apr-2026` + `2026-04-10`.
- **Negative number styles:** `-1,852.00` (Northbridge), `(1,571.00)` (Cascade), `1,076.50-` (Harbor Point).
- **Footnotes:** Northbridge `[1]`-`[3]`, Cascade `*`, Harbor Point `[a]`/`[b]`.
- **Timezones:** Kestrel UTC `Z`; Bluefin America/New_York offsets across the DST change; Tidewater naive Singapore time (header says UTC+8). CSV `date` is the UTC date.
- **Fee formats:** Kestrel separate USD column; Bluefin embedded in Net Amount; Tidewater paid in TDC token.
- **Holdings snapshots:** Northbridge 2026-03-31, Cascade 2026-05-31 (no asset class), Harbor Point 2026-03-31 and 2026-06-30.

## Held-out set (F-07, DECISIONS.md D-24)

One new statement per dev layout: same institutions and formats, but new accounts, new periods
(Jul-Dec 2026) and new data. The truth format is the same (`truth/schema.json`), and the same
independent checks run on it (`uv run pytest tests/fixtures -q -k holdout`). **Do not develop
parsers against these files and do not load them into the dev database.** The accuracy report
keeps its first-run held-out numbers permanently. The held-out files contain no deliberate
validation issues (`expected_issues` is empty). Variations the dev set does not have:

- **Wrapped descriptions:** an activity row whose description continues on the next line
  (truth `raw_text` has both lines joined by `\n`; `description` joins them with a space).
- **Subtotal rows:** monthly subtotal lines inside each PDF activity table. They are not
  transactions, and each equals the sum of that month's table rows.
- **Footnote marker on a number:** `4.27[1]`, `20.00*`, `1.07[c]`.
- **Different page breaks:** Northbridge's holdings table spans pages 1-2; every activity table
  breaks at a different row than in the dev file.
- **Prose sections (`extraction_hint: llm`):** a cash merger (Northbridge), a 2:1 split
  (Cascade), a tender offer with a fee (Harbor Point).
- **CSVs:** same layouts, later date ranges (Bluefin crosses the November DST change).


| File | Institution / account | Period | Deliberate variations |
|---|---|---|---|
| `holdout/statements/northbridge_2026Q3.pdf` | Northbridge Securities LLC / NB-6032-1185 | 2026-07-01 to 2026-09-30 | Held-out. Holdings table splits across pages 1-2; activity splits across pages 2-3. Monthly 'Subtotal <Month> 2026' rows inside the activity table are not transactions. nbh-t003 and nbh-t005 descriptions wrap onto a second line (raw_text has 2 lines). nbh-t004 prints its amount as '4.27[1]' (footnote marker glued to the number). The MPLW cash merger (nbh-t012) exists only in the 'Corporate Actions' prose (llm). |
| `holdout/statements/cascade_2026_jun_aug.pdf` | Cascade Brokerage Services / CB-7741-208 | 2026-06-01 to 2026-08-31 | Held-out. Activity breaks to page 2 mid-July (after 5 rows), no repeated column header. Monthly 'SUBTOTAL <MON> 2026' rows inside the activity table are not transactions. cbh-t002 description wraps onto a second line (raw_text has 2 lines). cbh-t003 prints its amount as '20.00*' (footnote marker glued to the number). The KGSL 2:1 split (cbh-t012) exists only in the 'Corporate Action Notice' prose (llm). |
| `holdout/statements/harborpoint_2026Q3.pdf` | Harbor Point Investments / HP-91-447016 | 2026-07-01 to 2026-09-30 | Held-out. Transaction table breaks to page 3 inside August, right after a wrapped row. Monthly 'Subtotal Mon-2026' rows inside the transaction table are not transactions. hph-t004 description wraps onto a second line (raw_text has 2 lines). hph-t006 prints its amount as '1.07[c]' (footnote marker glued to the number). The ORNX tender offer (hph-t012) exists only in the 'Corporate Actions' prose (llm). Cash reconciles in this file (no deliberate reconciliation failure). |
| `holdout/statements/bluefin_BFN-80456.csv` | Bluefin Markets / BFN-80456 | 2026-09-02 to 2026-12-28 | Held-out Bluefin export (same layout as the dev file), Sep-Dec 2026. Crosses the DST end on 2026-11-01 (-04:00 -> -05:00); three rows fall on the next UTC day. |
| `holdout/statements/tidewater_TDW-7781.csv` | Tidewater Coin Pte (fictional) / TDW-7781 | 2026-08-04 to 2026-11-16 | Held-out Tidewater export (same layout as the dev file), Aug-Nov 2026. Two rows in early-morning SGT fall on the previous UTC day. |
| `holdout/statements/kestrel_KES-41207.csv` | Kestrel Exchange / KES-41207 | 2026-09-01 to 2026-11-27 | Held-out Kestrel export (same layout as the dev file), Sep-Nov 2026. Includes a coin withdrawal of BTC and a trade one second after midnight UTC. |
