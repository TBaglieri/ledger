# Fidelity fixtures (Phase C, MU-07)

These are synthetic Fidelity exports with hand-verified truth, in the same truth format as `fixtures/truth/` (see `fixtures/truth/SCHEMA.md`). Every account number and amount is made up.

| File | Export | What it exercises |
|---|---|---|
| `statements/fidelity_activity_Z11223344.csv` | Accounts History | Account line before the header, a disclaimer footer, a reinvestment, fees, a sale, an unknown action (line 13 → type `other` + `unknown_action` issue), a quoted description with a comma |
| `statements/fidelity_positions_Z11223344.csv` | Positions | `$`/`,`/`+` money formats, the trailing empty column, the `SPAXX**` core position as cash, a `Pending Activity` line that is not a position, the snapshot dated by its `Date downloaded` footer |

The cash adds up across the two files. Activity nets to $37.56, which is the SPAXX value in the positions file. The positions are the activity's buys minus its sales.

This set is kept apart from `fixtures/statements/` so the 70 eval questions and the dev numbers don't change (D-42). `uv run python -m ledger.ingest.accuracy` scores it in its own section.
