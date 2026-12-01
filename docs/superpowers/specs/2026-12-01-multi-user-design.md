# Ledger Phase C: multi-user, linked sources, Fidelity and Solana

**Date:** 2026-12-01 · **Status:** draft for approval

## Intent

Ledger today is a single-user tool. It turns statement files into a Postgres dataset where every number traces to its source, and serves that through a dashboard and MCP tools. Phase C makes it a multi-user app where each person can track all their assets in one place:

- Fidelity, through a CSV export or a SnapTrade link.
- A Solana wallet, such as the one in Phantom, by address.
- The existing PDF and CSV statements.

The app is **self-run**: it runs on your machine for demos. It is not hosted for strangers. Apart from the privacy policy, it should have everything a launch would need. It's a resume project, so the multi-user isolation has to be provable, not just claimed.

## Goals

1. **Accounts.** Register, log in, log out, change password, and delete your account along with all your data. Admins can reset passwords from the CLI.
2. **Isolation enforced by Postgres row-level security (RLS).** A user can never read or write another user's rows, through the API or the MCP tools, even with a missing `WHERE` clause or raw SQL on the app's connection.
3. **Login security that's good enough to launch:**
   - argon2id password hashes
   - server-side sessions: a random token in an HttpOnly, SameSite=Lax cookie, stored hashed, expiring after 14 days of inactivity
   - CSRF protection on every state-changing request
   - failed-login throttling
   - error messages that don't reveal whether an email is registered
4. **Uploads from the dashboard.** A user uploads PDF or CSV statements. They are parsed, stored with provenance and validated, all under that user.
5. **Linked sources.** These are SnapTrade (brokerages including Fidelity) and Solana wallet addresses. A user can add, list, sync now and remove each one. SnapTrade secrets are encrypted at rest.
6. **A Fidelity CSV parser.** It handles the Accounts History (activity) export and the Positions (holdings) export.
7. **A Solana wallet source.** It reads SOL and SPL token balances, plus recent transaction history, from a configurable Solana JSON-RPC endpoint.
8. **Everything keeps provenance.** Every stored value traces to a file, row and raw text. For API sources, that file is the saved raw response.
9. **Per-user MCP tools.** A user creates an MCP token in Settings. The MCP server runs as that user.
10. **A demo user.** The existing fixture data belongs to a `demo` user, so a fresh `./init.sh` still shows a populated dashboard.

## Non-goals

- A privacy policy, terms of service, or other legal pages. You asked for these to be left out.
- Hosting: no HTTPS, deployment, domains, backups or email delivery. Password reset is an admin CLI command, not an email link.
- Placing trades or moving money. Every source is read-only.
- Ethereum, Bitcoin or other chains in Phantom. Phase C covers Solana only.
- Scheduled background sync. Sync runs when you press "Sync now" or use the CLI; a cron job can call the CLI.
- Proving wallet ownership with a Phantom signature. Wallet data is public on-chain, so adding any address only exposes public data.
- Live SnapTrade calls in tests or CI. There are no keys, so tests use a fake client, the same pattern as the Claude API (D-02).

## Anti-goals (failure even if it "works")

- Any path where user B sees user A's data: rows, file paths, symbols, issue text, or counts.
- Real financial data committed to git. Real exports and fetched responses go under `private/`, which is gitignored.
- Secrets in plaintext anywhere: the database, logs, API responses, or the repo.
- Breaking the provenance promise. A number from SnapTrade or Solana that can't be traced to stored raw data is a failure.
- Weakening an existing test or ground-truth value to get the migration through.

## Constraints

- **Stack:** Python 3.12 + uv, Postgres 17, Alembic, FastAPI, React + TypeScript strict, pytest, Playwright.
- **New dependencies:** `argon2-cffi`, `cryptography` (Fernet), `python-multipart` (for uploads), and `httpx`, which is already a dependency through anthropic.
- **Repo conventions:** test first, explicit-path commits, CI green after each item, `feature_list.json` items with steps, and decisions logged in `DECISIONS.md` (next is D-40).
- **Disk:** about 5 GiB free. Keep throwaway databases and browsers to one at a time.
- **Test isolation:** tests use the throwaway-DB helper. The existing suite of about 650 tests must stay green.

## Approaches considered

| | How | Trade-off |
|---|---|---|
| **A. Postgres RLS (chosen)** | `user_id` on every user-owned table, policies keyed on `current_setting('app.user_id')`, and the app connecting as a restricted non-owner role | The database enforces isolation, which is provable with raw SQL. Costs a migration plus test setup for the user context |
| B. App-level filtering | `WHERE user_id = …` in each of the roughly 30 analytics queries | Simpler, but one missed filter leaks data and nothing catches it |
| C. A database per user | Route each request to its own database | The strongest separation, but N-way migrations and routing in the loader, tests and MCP. Overkill when self-run |

You chose A.

## Design

### Roles and connections

- **Two Postgres roles:**
  - `ledger` is the owner. It runs migrations and admin CLI commands. It is a superuser in Docker, and **RLS never applies to it**.
  - `ledger_app` is created by migration with `NOLOGIN NOINHERIT`, plus a login role `ledger_app_login` that holds only membership in `ledger_app`. It gets DML grants on the user-owned tables and no `BYPASSRLS`.
  - Dev password: `ledger_app` (self-run only). It lives in `LEDGER_APP_DATABASE_URL`, which defaults to `postgresql://ledger_app_login:ledger_app@localhost:54329/ledger`.
- **One helper, `ledger.db.user_connection(user_id, *, read_only)`.** Every user-facing path goes through it: the API, MCP and user uploads. It connects as `ledger_app_login` and runs `SET ROLE ledger_app` and `SELECT set_config('app.user_id', <id>, false)`. It also turns on read-only mode when asked.
- **Policies:** every user-owned table gets `ENABLE` and `FORCE ROW LEVEL SECURITY`, with `USING (user_id = current_setting('app.user_id', true)::bigint)` and the same `WITH CHECK`. An unset `app.user_id` matches nothing, so the database fails closed.

### Data model (migration 0004)

- **New tables:**
  - `users (id, email citext UNIQUE, password_hash, created_at, last_login_at, failed_logins, locked_until)`
  - `sessions (id, user_id FK CASCADE, token_hash UNIQUE, created_at, last_seen_at, expires_at, user_agent)`
  - `mcp_tokens (id, user_id FK CASCADE, token_hash UNIQUE, label, created_at, last_used_at)`
  - `linked_sources (id, user_id FK CASCADE, kind CHECK in ('snaptrade','solana'), label, address NULL, secret_ciphertext bytea NULL, status, last_synced_at, last_error)`
- **`user_id bigint NOT NULL FK → users ON DELETE CASCADE`** is added to `source_files`, `provenance`, `accounts`, `statements`, `transactions`, `holdings_snapshots` and `validation_issues`. A row's `user_id` is denormalised everywhere so each policy is a one-column check, and a CHECK/trigger asserts that a child row's `user_id` equals its parent's.
- **Uniqueness becomes per user:**
  - `source_files.path` becomes `UNIQUE(user_id, path)`.
  - `accounts` becomes `UNIQUE(user_id, institution, account_number)`.
- **`securities` stays shared.** Rows from the reference master have `user_id NULL`. A symbol a user introduces is stored with that user's `user_id`. The policy is `user_id IS NULL OR user_id = current user`, so one user's obscure symbols never show up for another.
- **Migrating existing rows:** the migration creates user `demo@ledger.local` with a random unusable password and assigns it every existing row. `./init.sh` then sets a known demo password (`demo-password`, self-run only) through the admin CLI, and prints it.
- **Deleting an account** removes the `users` row. Every owned row cascades, and so does that user's `private/uploads/<user_id>/` directory.

### Auth and sessions (API)

- **Endpoints:**
  - `POST /api/auth/register`, `/login`, `/logout`, `/change-password` and `DELETE /api/auth/account` (requires the current password)
  - `GET /api/auth/me`
- **Passwords:** argon2id with the library defaults, at least 10 characters, and a rehash on login when the parameters change.
- **Sessions:**
  - A session token is 32 random bytes; the `ledger_session` cookie carries it, set HttpOnly, SameSite=Lax, Secure when served over HTTPS, and Path=/.
  - Only its sha256 is stored.
  - A session expires after 14 days idle, or 90 days in total.
  - Logout, password change and account deletion revoke the user's sessions; password change keeps only the current one.
- **CSRF:** every state-changing method needs the `X-Ledger-CSRF` header to match the `ledger_csrf` cookie (the double-submit pattern), and `Origin` must be the app's own origin when present.
- **Throttling:**
  - 5 failed logins lock that email for 15 minutes.
  - There's a per-IP in-memory limit of 20 login attempts a minute.
  - The error message is identical whether the email is unknown or the password is wrong, and the timing is equalised by verifying against a dummy hash.
- **Every data endpoint requires a session.** The `get_backend` dependency becomes per-request: `PostgresBackend(user_id)` opens `user_connection`, and data endpoints answer 401 without a session. `RecordedBackend` stays for offline unit tests, as the demo user only.
- **Admin CLI** `python -m ledger.users`: `create`, `set-password`, `list` and `delete`. It runs as the owner.

### Ingest under a user

- `load_directory` and `store_statement` take a `user_id`, and write through `user_connection(user_id)`, which RLS checks on write. `./init.sh` loads the fixtures as the demo user.
- **Upload: `POST /api/uploads`** (multipart, one or more files, 10 MB each, `.pdf`/`.csv` only, content sniffed).
  - The file is saved to `private/uploads/<user_id>/<sha256>_<safe name>`.
  - The parser is picked by the registry, then the file is stored and validated as that user.
  - An unknown format returns 422 with the reason.
- **Paths:** the stored `source_file` path is the display name `uploads/<original name>`. The real disk path is never shown to the client.
- **Re-uploading the same file** (same sha256 for the same user) is idempotent.
- **Validation** runs per user and only over that user's rows.

### Linked sources

These share an interface: a `LinkedSource` with `sync(user_id) -> SyncResult`. Each sync:

- writes the raw provider responses to `private/linked/<user_id>/<source_id>/<UTC timestamp>.json`;
- parses that saved file with a normal parser, so provenance is `source_file` = that JSON, `line_or_row` = the record's index, and `raw_text` = that record's JSON;
- loads it like any other file.

API sources therefore reuse the provenance model unchanged.

**SnapTrade**

- **Registration:** `registerUser` gives a `userSecret`, which is Fernet-encrypted with `LEDGER_ENCRYPTION_KEY` from `.env`. `init.sh` generates the key if it's missing. The key is never logged.
- **Linking:** the connection portal link opens in a new tab.
- **Sync** lists the accounts, then the holdings and transactions for each.
- **The client sits behind a protocol, like `LLMClient`.** With `SNAPTRADE_CLIENT_ID` and `SNAPTRADE_CONSUMER_KEY` unset, the UI shows "SnapTrade not configured", and the tests use a fake client with recorded synthetic responses.

**Solana**

- **Adding a wallet:** the user adds a base58 address, validated as 32 bytes.
- **Sync** uses `SOLANA_RPC_URL` (default `https://api.mainnet-beta.solana.com`; a Helius RPC URL works too):
  - `getBalance` for SOL
  - `getTokenAccountsByOwner` (jsonParsed) for both token programs
  - `getSignaturesForAddress`, capped at the latest 200, then `getTransaction` (jsonParsed) for each
- **Transactions** come from the pre/post balance deltas for the owner.
  - Each transaction maps to a transfer in or out, or to a fee, with the signature kept in the description and raw text.
  - A swap becomes `type='other'` with both legs in the raw text, flagged for review, never guessed.
- **Prices** come from a configurable price API (CoinGecko simple price by default) for SOL and well-known mints. A token without a price is stored unpriced (`value = NULL`), which the analytics and dashboard already handle (D-17).
- **Unknown mints** raise `unknown_security`.
- **The account row** is `institution='Solana'`, with `account_number` = the address and `account_type='crypto'`.
- **Retries:** the client backs off on 429. Tests use recorded synthetic RPC responses, never the network.

**Fidelity CSV**

- **Two parsers in the registry:**
  - `fidelity_activity_csv` handles the Accounts History export: preamble lines, the header `Run Date,Action,Symbol,Description,Type,Quantity,Price ($),Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date`, and a trailing disclaimer block.
  - `fidelity_positions_csv` handles the Positions export: one holdings snapshot per account, dated from the "Date downloaded" footer line.
- **Fixtures:** synthetic files for each, plus hand-verified truth in `fixtures/truth/`. They join the dev accuracy report.
- **Mapping:** the action text maps to types such as `YOU BOUGHT`, `YOU SOLD`, `DIVIDEND RECEIVED`, `REINVESTMENT` and `Electronic Funds Transfer`. An unmapped action is stored as `other` with a validation issue, never dropped.

### MCP

- A user creates a token in Settings. It's shown once; only its sha256 is stored.
- `LEDGER_MCP_TOKEN=<token> uv run python -m ledger.mcp` resolves the token to a user at startup and exits with a clear error if it's invalid. Every tool then uses `user_connection(user_id, read_only=True)`. The tool signatures are unchanged.
- The eval runner and oracle run as the demo user.

### Web

- **New routes:**
  - Login, Register
  - Settings: change password, MCP tokens, delete account
  - Sources: upload statements, linked accounts with "Sync now", status and last error
- **The current dashboard** sits behind login, with a header showing the user and a logout link.
- **The API client** sends `credentials: 'same-origin'` and the CSRF header.
- **Empty state** for a new user, with "Upload a statement" or "Link an account".

### Testing

- **The isolation suite (the headline).** With two users A and B on a throwaway DB, the suite runs every API endpoint, every MCP tool, and raw `SELECT`/`UPDATE`/`DELETE` on every table, all over B's connection. It finds zero rows belonging to A, and writes that set A's `user_id` fail. An unset `app.user_id` sees nothing.
- **Auth tests:**
  - register, login, logout and expiry
  - a stolen cookie is useless after logout
  - CSRF rejection
  - lockout after 5 failures
  - identical errors
  - password change revoking other sessions
  - account deletion cascading, including the uploads directory
- **Secrets:** the `userSecret` is unreadable in the database (ciphertext only), absent from API responses and logs, and decrypts only with the key.
- **Parsers:** the Fidelity parsers are scored against truth (and join the accuracy report). The Solana parser is tested on recorded synthetic RPC JSON (a transfer, an SPL receive, a swap, a fee-only transaction, and an unknown mint).
- **Existing suite:** the fixture loaders gain `user_id=demo`. No test is weakened.
- **E2E (Playwright):**
  - register → upload a fixture CSV → see its transactions → click a number to see its source → log out → log in as a second user → see nothing
  - the demo user's dashboard is unchanged

### Order of work

Each step is a `feature_list.json` item, phase C:

1. Migration 0004, the roles and RLS, plus the isolation suite at the SQL level.
2. Users, sessions and the admin CLI. Auth endpoints with CSRF and throttling.
3. The per-user backend and connection helper. All API endpoints behind auth. MCP tokens.
4. Ingest under a user, plus the upload endpoint.
5. Web: login, register, settings, sources and the empty state.
6. Fidelity CSV parsers, with fixtures and truth.
7. Solana source, and the linked-sources framework.
8. SnapTrade source (fake client) and encrypted secret storage.
9. E2E multi-user flow, the README section, and a QA pass from a clean `./init.sh`.
10. **Run on your data:** load your real Fidelity CSV from `private/` and sync your Solana address under your own user. Report what parsed, what was flagged and what wasn't understood. Nothing is committed.

## Calls I made (correct any)

- Admin CLI password reset instead of email, since there's no email when self-run.
- Throttling is in-memory per IP plus per-email lockout in the database. This is fine for one process.
- The Solana history is capped at the latest 200 signatures per sync, which keeps the public RPC within its rate limits. Raise it with `SOLANA_MAX_SIGNATURES`.
- Swaps are recorded as `other` and flagged, not split into a buy and a sell.
- `securities` is shared with per-user custom symbols, not fully per-user.
- The demo user's password is printed by `init.sh`, which is fine for self-run. This is also why the app must never be exposed beyond localhost. Postgres is already bound to localhost (D-34), and the API is served on `127.0.0.1` only.
- Postgres roles belong to the whole cluster, not to one database. The migration therefore creates `ledger_app`/`ledger_app_login` only if they don't exist, so every throwaway test database and CI can run it safely.
- The Fidelity parsers are built from Fidelity's published export layout and the synthetic fixtures. If your real export (step 10) differs, for example in extra columns, preamble text or an account-per-section layout, the parser is adapted to it. The new layout is then mirrored in a synthetic fixture, so the test covers it without committing your data.
- The price API can be unreachable or need a key. In that case tokens are stored unpriced and a warning is shown. A sync never fails because of a price lookup.

## Left to the builder

- Exact table and column names beyond those above, index choices, and React component structure and styling (following the existing dashboard).
- The Fidelity action-to-type mapping table, beyond the actions listed, from Fidelity's published export format.
