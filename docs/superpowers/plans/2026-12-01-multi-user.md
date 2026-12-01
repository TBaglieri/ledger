# Phase C: Multi-user, Linked Sources, Fidelity and Solana — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Ledger a self-run multi-user app (logins, database-enforced isolation, uploads, linked SnapTrade/Solana sources, per-user MCP) and add Fidelity CSV and Solana wallet sources, then run them on the owner's real data.

**Architecture:** Postgres row-level security keyed on `app.user_id`, with every user-owned row getting `user_id` filled by a column default from that setting. A login role `ledger_web` has no privileges of its own and switches (`SET ROLE`) to `ledger_auth`, which can touch only the auth tables, or `ledger_app`, which can touch only the data tables and is subject to RLS. API sources are saved as raw JSON under `private/` and parsed like any statement file, so provenance is unchanged.

**Tech Stack:** Python 3.12, uv, Postgres 17, Alembic, FastAPI, argon2-cffi, cryptography (Fernet), python-multipart, httpx, React + TS strict (Vite), pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-01-multi-user-design.md`

## Global Constraints

- Test first. Commit with an explicit path list (`git commit -m … -- <paths>`), then push. CI stays green after every task.
- Never weaken an existing test or a truth value. The existing suite (~650 tests) stays green.
- Never commit real data. Real files and fetched responses live under `private/` (gitignored). The data dir is `LEDGER_DATA_DIR` (default `<repo>/private`), and tests point it at `tmp_path`.
- Secrets never appear in plaintext in the DB, logs, API responses or the repo. `LEDGER_ENCRYPTION_KEY` lives in `.env`.
- Passwords: argon2id, minimum 10 chars.
- Sessions:
  - 32-byte token, cookie `ledger_session` (HttpOnly, SameSite=Lax, Path=/)
  - sha256 stored
  - expiry: 14 days idle, 90 days absolute
- CSRF: cookie `ledger_csrf` plus header `X-Ledger-CSRF` on POST/PUT/PATCH/DELETE. `Origin`, when present, must match the `Host`.
- Login throttle: 5 failures lock the email for 15 min, and an IP gets 20 attempts/min. The error message is always `Invalid email or password.`
- Uploads: `.pdf`/`.csv`, 10 MB each.
- Solana: at most `SOLANA_MAX_SIGNATURES` (default 200) signatures per sync. `SOLANA_RPC_URL` defaults to `https://api.mainnet-beta.solana.com`.
- Demo user: `demo@ledger.local`, password `demo-password`, set by `init.sh`. The API binds 127.0.0.1.
- Roles are created only if missing (they're cluster-global). Dev password for `ledger_web`: `ledger_web`. `LEDGER_APP_DATABASE_URL` defaults to `postgresql://ledger_web:ledger_web@localhost:54329/ledger`.
- New decisions go in DECISIONS.md from D-40. New feature items are `MU-01..MU-11` in `feature_list.json`; flip `passes` only after running the item's steps.

## Review Focus

1. **A cross-user reference through a foreign key** (B inserts a transaction pointing at A's `account_id`): it must fail. Composite FKs `(account_id, user_id)` pin this. Test in Task 1.
2. **Two users uploading the same file name, or the same account number** (two people with Fidelity account X123): both load, neither overwrites the other. Test in Task 2.
3. **An expired or logged-out session cookie replayed:** 401, and no data. Test in Task 3.
4. **A user deleting their account while files exist under the data dir:** every row and their `uploads/<id>` and `linked/<id>` dirs are gone, and another user's dirs are untouched. Test in Task 5.
5. **A Solana RPC 429 or timeout mid-sync:** the sync records `last_error`, stores nothing partial, and the previous data stays. Test in Task 8.

---

### Task 0: Feature items and dependencies

**Files:** Modify `feature_list.json`, `pyproject.toml`, `uv.lock`

- [ ] Add items MU-01..MU-11 (phase `C`, owner `lead`, each with the steps from the matching task below), `passes: false`. Commit alone.
- [ ] `uv add argon2-cffi cryptography python-multipart httpx`. Commit `pyproject.toml uv.lock` alone.

### Task 1 (MU-01): Migration 0004, roles and RLS

**Files:**
- Create: `migrations/versions/0004_multi_user.py`, `tests/db/test_isolation.py`
- Modify: `ledger/db/__init__.py`, `ledger/db/SCHEMA.md`

**Interfaces (produces):**
- `ledger.db.DEMO_EMAIL = "demo@ledger.local"`
- `app_database_url() -> str` (env `LEDGER_APP_DATABASE_URL` or the default above)
- `as_user(conn: psycopg.Connection, user_id: int, *, read_only: bool = False) -> None`: `SET ROLE ledger_app`, `set_config('app.user_id', str(user_id), false)`, and `SET default_transaction_read_only = on` if read_only.
- `as_auth(conn) -> None`: `SET ROLE ledger_auth`.
- `user_connection(user_id: int, *, url: str | None = None, read_only: bool = False) -> ContextManager[psycopg.Connection]`, autocommit=False, url defaulting to `app_database_url()`.
- `auth_connection(*, url: str | None = None) -> ContextManager[psycopg.Connection]`, autocommit=True.
- `demo_user_id(conn) -> int`.

**Migration contents:**
- Roles, each created only if missing: `ledger_app NOLOGIN`, `ledger_auth NOLOGIN`, `ledger_web LOGIN PASSWORD 'ledger_web' NOINHERIT IN ROLE ledger_app, ledger_auth`.
- Tables:
  - `users(id bigserial pk, email text not null, password_hash text not null, created_at, last_login_at, failed_logins int default 0, locked_until timestamptz)`, with a unique index on `lower(email)`
  - `sessions(id, user_id fk cascade, token_hash text unique, csrf_hash text, created_at, last_seen_at, expires_at, user_agent)`
  - `mcp_tokens(id, user_id fk cascade, token_hash unique, label, created_at, last_used_at)`
  - `linked_sources(id, user_id not null default app-setting fk cascade, kind check in ('snaptrade','solana'), label, address, secret_ciphertext bytea, status text default 'active', last_synced_at, last_error)`
- Insert the demo user (`password_hash = '!'`, so nobody can log in until `init.sh` sets a password).
- On `source_files, provenance, accounts, statements, transactions, holdings_snapshots, validation_issues`:
  - add `user_id bigint`, set it to the demo id, then `not null`
  - `default nullif(current_setting('app.user_id', true), '')::bigint`
  - FK users on delete cascade
- `securities.user_id` is nullable, with the same default and NULL for every existing row.
- Uniques:
  - drop `source_files.path` unique and add `unique(user_id, path)`
  - accounts: `unique(user_id, institution, account_number)`
  - securities: drop the symbol unique and add `unique index (symbol) where user_id is null` plus `unique (user_id, symbol)`
- Composite FKs:
  - add `unique(id, user_id)` on `accounts`, `source_files` and `statements`
  - `statements(account_id,user_id)`, `transactions(account_id,user_id)` and `holdings_snapshots(account_id,user_id)` → accounts
  - `provenance(source_file_id,user_id)` → source_files
  - `transactions(statement_id,user_id)` and `holdings_snapshots(statement_id,user_id)` → statements
- RLS: `enable` + `force` on the 8 data tables plus `linked_sources`.
  - Policy `owner` is `using (user_id = nullif(current_setting('app.user_id', true),'')::bigint) with check (same)`.
  - securities uses `using (user_id is null or user_id = …) with check (user_id = …)`.
- Grants:
  - `ledger_app`: select/insert/update/delete on the 9 data tables and their sequences (select only on securities rows with `user_id is null` follows from the policy)
  - `ledger_auth`: select/insert/update/delete on users, sessions and mcp_tokens, plus sequences
  - nothing to `ledger_web` directly
- `downgrade` reverses all of this, except that the roles stay.

- [ ] **Step 1: Write `tests/db/test_isolation.py`.** Use the `migrated_db_url` fixture and create users A and B as owner, with A's data inserted through `user_connection(A, url=…)`. Tests:
  - `test_unset_user_sees_nothing`: `as_user` is not called, after `SET ROLE ledger_app`; `select count(*)` on each data table is 0.
  - `test_b_cannot_see_a`: as B, `count(*) = 0` on all 9 tables, while A sees its rows.
  - `test_b_cannot_update_or_delete_a`: `update … set …` and `delete` affect 0 rows.
  - `test_b_cannot_insert_as_a`: an insert with an explicit `user_id = A` raises `psycopg.errors.InsufficientPrivilege` (the RLS check).
  - `test_b_cannot_reference_a_account`: an insert of a transaction with A's `account_id` raises `ForeignKeyViolation`.
  - `test_web_role_has_no_direct_privileges`: connect as `ledger_web` via the swapped URL, then `reset role; select * from transactions` raises `InsufficientPrivilege`.
  - `test_auth_role_cannot_read_data` / `test_app_role_cannot_read_users`.
  - `test_same_account_number_two_users`: both inserts succeed.
  - `test_shared_reference_security_visible_custom_not`.
- [ ] **Step 2:** `uv run pytest tests/db/test_isolation.py -q` → FAIL (no migration).
- [ ] **Step 3:** Implement the migration and the `ledger.db` helpers.
- [ ] **Step 4:** `uv run pytest tests/db -q` → PASS. Then `uv run pytest -q`. Existing tests connect as owner, a superuser, so they bypass RLS. Fix only loader conflict targets here if they break, which Task 2 covers.
- [ ] **Step 5:** Commit (`migrations/versions/0004_multi_user.py ledger/db/ tests/db/test_isolation.py`), log D-40 (role split and default-from-setting), push.

### Task 2 (MU-02): Ingest under a user

**Files:**
- Modify: `ledger/ingest/loader.py`, `ledger/ingest/__main__.py`, `ledger/db/testing.py`, `init.sh`
- Test: `tests/ingest/test_loader_users.py`

**Interfaces:**
- `load_directory(directory, url=None, *, user_id: int | None = None, …)`. `None` resolves `demo_user_id`. The reference master loads as the connected role (owner). Then `as_user(conn, user_id)` runs before any statement is stored, and validation runs as the user.
- `load_file(path: Path, *, user_id: int, url: str | None = None, display_name: str | None = None, llm: LLMFallback | None = None) -> LoadSummary`, for uploads and linked sources. It stores the file under `display_name` and re-runs validation for that user.
- Conflict targets become `(user_id, institution, account_number)`.
- Securities: look up the reference row `where symbol=%s and user_id is null` first; otherwise upsert on `(user_id, symbol)`.
- `run_validation` is unchanged. Under RLS its delete and insert touch only the user's rows.
- `python -m ledger.ingest load <dir> [--user EMAIL]`.

- [ ] **Step 1: Tests.**
  - `test_two_users_same_file_and_account`: load `fixtures/` for A and B, and each sees 70 transactions.
  - `test_reload_for_a_leaves_b`.
  - `test_validation_scoped`: each user sees exactly the 7 dev issues, plus 1 `llm_unavailable` for each.
  - `test_default_user_is_demo`.
  - `test_load_file_display_name`.
- [ ] **Step 2:** Run them → FAIL.
- [ ] **Step 3:** Implement. Make `init.sh` load the fixtures as demo, then run `uv run python -m ledger.users set-password demo@ledger.local --password demo-password` (Task 3) and echo the demo login.
- [ ] **Step 4:** `uv run pytest -q` → all pass, and `./init.sh` → the same counts as before.
- [ ] **Step 5:** Commit and push.

### Task 3 (MU-03): Auth core and admin CLI

**Files:**
- Create: `ledger/auth/__init__.py`, `ledger/auth/passwords.py`, `ledger/auth/sessions.py`, `ledger/auth/users.py`, `ledger/users.py` (CLI, `__main__` style via `python -m ledger.users`)
- Test: `tests/auth/test_auth.py`

**Interfaces:**
- `hash_password(pw: str) -> str` and `verify_password(hash: str, pw: str) -> tuple[bool, str | None]` (the second value is a new hash if a rehash is needed). `MIN_PASSWORD = 10`.
- `class AuthError(Exception)`, raised with the fixed message `Invalid email or password.`; `class WeakPassword(ValueError)`; `class EmailTaken(ValueError)`.
- `create_user(conn, email: str, password: str) -> int`: lowercases and trims the email.
- `authenticate(conn, email, password, *, now: datetime | None = None) -> int`: handles lockout and the failure counter. An unknown email still runs a verify against a dummy hash.
- `change_password(conn, user_id, old, new) -> None` and `delete_user(conn, user_id, password) -> None`.
- `@dataclass NewSession(token: str, csrf: str)`.
- `create_session(conn, user_id, user_agent: str | None) -> NewSession`, `resolve_session(conn, token, *, now=None) -> int | None` (it slides `last_seen_at`), `revoke_sessions(conn, user_id, *, keep_token: str | None = None) -> int`, `check_csrf(conn, token, csrf) -> bool`.
- `create_mcp_token(conn, user_id, label) -> str`, `resolve_mcp_token(conn, token) -> int | None`, `list_mcp_tokens(conn, user_id) -> list[dict]`, `revoke_mcp_token(conn, user_id, token_id) -> bool`.
- Every function takes a connection already under `as_auth`.
- CLI: `create EMAIL [--password]`, `set-password EMAIL --password`, `list`, `delete EMAIL --yes`. It runs as owner on `DATABASE_URL`.

- [ ] **Step 1: Tests.** On a throwaway DB, each through `auth_connection(url=…)`:
  - hashes are argon2id and never equal the password; a weak password is rejected
  - `test_duplicate_email_case_insensitive`
  - `test_wrong_password_and_unknown_email_same_error`
  - `test_lockout_after_5_then_unlock_after_15min` (inject `now`)
  - `test_session_idle_expiry_14d` and `test_session_absolute_90d`
  - `test_revoke_on_password_change_keeps_current`
  - `test_token_stored_hashed` (no raw token in `sessions`/`mcp_tokens`)
  - `test_delete_user_cascades_data` (load the fixtures for that user first)
  - `test_cli_set_password_then_authenticate`
- [ ] **Step 2:** Run them → FAIL. **Step 3:** Implement. **Step 4:** `uv run pytest tests/auth -q` → PASS, plus the full suite. **Step 5:** Commit and push.

### Task 4 (MU-04): API behind auth, per-user backend

**Files:**
- Modify: `api/main.py`, `api/backend.py`, `api/models.py`
- Create: `api/auth.py` (router + dependencies), `tests/api/test_auth_api.py`, `tests/api/test_isolation_api.py`
- Modify (fixtures only): `tests/api/test_api.py`, `tests/api/test_api_postgres.py`, so they log in as demo or override the user dependency. Assertions stay unchanged.

**Interfaces:**
- `PostgresBackend(url: str | None = None, *, user_id: int)`. `_conn` uses `user_connection(user_id, url=url, read_only=True)`.
- `create_app(backend: Backend | None = None, *, backend_factory: Callable[[int], Backend] | None = None, auth_url: str | None = None)`. A fixed `backend` is the recorded/offline mode and always means the demo user.
- `get_backend` depends on `current_user`.
- `current_user(request) -> int`: reads the `ledger_session` cookie and returns 401 `{"detail":"Not logged in"}` if it's missing or invalid.
- A CSRF middleware covers non-GET `/api/*` except `/api/auth/login` and `/api/auth/register`, which check `Origin` instead.
- Routes:
  - `POST /api/auth/register {email,password}` → 201, logs in, sets the cookies
  - `POST /api/auth/login`, `POST /api/auth/logout`
  - `GET /api/auth/me` → `{id,email}`
  - `POST /api/auth/change-password {old,new}`
  - `DELETE /api/auth/account {password}`
  - `GET/POST/DELETE /api/mcp-tokens` (the POST returns the token once)
- The per-IP throttle is an in-process dict of deques, 20/min, returning 429.
- `/api/health` stays public.

- [ ] **Step 1: Tests.**
  - Every data route without a cookie returns 401.
  - Register → `/me`.
  - Login sets HttpOnly, SameSite=Lax cookies.
  - POST without the CSRF header → 403.
  - Logout, then replaying the old cookie → 401.
  - 21 login attempts/min → 429.
  - `test_isolation_api`: two users, A loads the fixtures. Every GET route as B returns empty lists or zero totals, and `/api/provenance?ref=<A's ref>` → 404.
- [ ] **Steps 2–4:** FAIL → implement → `uv run pytest tests/api -q` and the full suite PASS. Re-record the offline fixture if the response shape changed (`tests/api/record_backend.py`, `dump_web_fixture.py`).
- [ ] **Step 5:** Commit and push.

### Task 5 (MU-05): Uploads and account deletion of files

**Files:**
- Create: `api/uploads.py`, `ledger/storage.py`
- Test: `tests/api/test_uploads.py`

**Interfaces:**
- `ledger.storage.data_dir() -> Path` (`LEDGER_DATA_DIR`), `user_dir(user_id, kind: Literal["uploads","linked"]) -> Path`, `purge_user_files(user_id) -> None`.
- `POST /api/uploads` (multipart `files`): for each file, `{name, status: "loaded"|"duplicate"|"rejected", reason?, transactions, holdings, issues}`.
- Saved as `uploads/<uid>/<sha256[:16]>_<sanitized name>`. The display name is `uploads/<original sanitized name>`.
- Rejected: wrong extension, >10 MB, PDF magic bytes missing, or no parser matching (422 per file, not for the batch).
- Account deletion calls `purge_user_files`.

- [ ] **Step 1: Tests.**
  - Upload `fixtures/statements/bluefin_*.csv` as a new user → its transactions appear in `/api/transactions`.
  - The same file again → `duplicate`.
  - A `.exe` or an 11 MB file → rejected.
  - A path-traversal name `../../x.csv` stays inside the user dir.
  - Deleting the account removes the dir, and another user's dir remains.
- [ ] **Steps 2–5:** FAIL → implement → PASS → commit and push.

### Task 6 (MU-06): MCP per user

**Files:**
- Modify: `ledger/mcp/server.py`, `ledger/mcp/__main__.py`, `evals/run.py` (run as demo)
- Test: `tests/mcp/test_mcp_users.py`

**Interfaces:**
- `create_server(url: str | None = None, *, user_id: int)`. `connect()` uses `user_connection(user_id, url=url, read_only=True)`.
- `__main__` resolves `LEDGER_MCP_TOKEN` via `auth_connection` and exits 2 with `LEDGER_MCP_TOKEN is missing or invalid` otherwise.
- The tests and the evals oracle pass the demo `user_id`.

- [ ] **Step 1: Tests.**
  - The server for B over A's data returns `list_accounts == []`, and `trace_value(<A ref>)` raises ToolError "not found".
  - Stdio with a bad token exits 2.
  - A good token lists the demo accounts.
- [ ] **Steps 2–5:** FAIL → implement → `uv run pytest tests/mcp tests/evals -q` PASS → commit and push.

### Task 7 (MU-07): Fidelity CSV parsers

**Files:**
- Create: `fixtures/statements/fidelity_activity_Z11223344.csv`, `fixtures/statements/fidelity_positions_Z11223344.csv`, and their truth JSON in `fixtures/truth/` (same schema as the others, hand-verified)
- Modify: `ledger/ingest/parsers/brokerages.py` or a new `ledger/ingest/parsers/fidelity.py`, the registry
- Test: `tests/ingest/test_fidelity.py`

**Interfaces:**
- `FidelityActivityCsvParser(name="fidelity_activity_csv")` and `FidelityPositionsCsvParser(name="fidelity_positions_csv")`, both `CsvStatementParser` subclasses.
- **Activity file:**
  - `can_parse`: a header row containing `Run Date` and `Action` and `Amount ($)`, after up to 10 preamble lines.
  - Rows end at the first blank line. The disclaimer is ignored.
  - Action mapping (prefix match, case-insensitive): `YOU BOUGHT`→buy, `YOU SOLD`→sell, `DIVIDEND RECEIVED`→dividend, `REINVESTMENT`→buy, `INTEREST EARNED`→interest, `Electronic Funds Transfer Received`→deposit, `Electronic Funds Transfer Paid`→withdrawal, `FEE CHARGED`→fee, `TRANSFERRED FROM`→transfer_in, `TRANSFERRED TO`→transfer_out. Anything else → `other`, plus validation issue `unknown_action`, registered as a new check with severity warning.
  - The account number comes from an `Account` column when present, otherwise from the preamble `Account: Z…`.
- **Positions file:**
  - `can_parse`: a header with `Account Number`, `Symbol` and `Current Value`.
  - The snapshot date is the footer `Date downloaded <date>`.
  - `SPAXX**`/`FCASH**` rows → a cash holding (symbol stripped of `**`).
  - `Pending Activity` rows → ignored, and listed in raw text only.
- **Fixtures** are synthetic and messy: a preamble, a disclaimer, a reinvestment, an unknown action, and a quoted description with a comma.

- [ ] **Step 1: Tests.** The parser output equals truth field by field (reuse `tests/ingest/truth_helpers.py`), and `unknown_action` is raised once. The accuracy report includes the files at 100%.
- [ ] **Steps 2–5:** FAIL → implement → `uv run pytest tests/ingest -q` and the full suite. `./init.sh` counts change by exactly the new fixture rows; update `init.sh` expectations and the README. Commit and push.

### Task 8 (MU-08): Linked-sources framework and Solana

**Files:**
- Create: `ledger/linked/__init__.py`, `ledger/linked/base.py`, `ledger/linked/solana.py`, `ledger/ingest/parsers/solana_json.py`, `api/linked.py`, `tests/linked/test_solana.py`, `tests/linked/data/*.json` (synthetic recorded RPC responses)

**Interfaces:**
- `@dataclass SyncResult(status: Literal["ok","error"], file: str | None, transactions: int, holdings: int, error: str | None)`.
- `class LinkedSource(Protocol)` with `kind: str` and `fetch(source_row: dict) -> dict` (the raw document to save).
- `sync_source(source_id: int, *, user_id: int, url: str | None = None) -> SyncResult`:
  1. fetch
  2. write `linked/<uid>/<sid>/<UTC ts>.json`
  3. `load_file(…, display_name=f"linked/{kind}/{label}/{ts}.json")`
  4. update `last_synced_at`/`last_error`

  On a fetch error nothing is written and the previous data stays.
- `SolanaRpc(url: str, *, http: httpx.Client | None = None, max_signatures: int = 200)`, with methods `balance(addr)`, `token_accounts(addr)`, `signatures(addr)` and `transaction(sig)`. It retries 429 with backoff, 3 tries.
- `is_valid_solana_address(s) -> bool`: base58 decode, 32 bytes. Ship a small base58 decoder; no new dependency.
- `SolanaWalletJsonParser(name="solana_wallet_json")`:
  - `can_parse`: JSON with `"kind": "solana_wallet"`
  - account: institution `Solana`, number = the address, type `crypto`, base currency `SOL`
  - **holdings:** SOL (lamports/1e9) plus each SPL balance, `as_of` = the fetch date. The symbol comes from a bundled small mint map (SOL, USDC, USDT, JUP, BONK); an unknown mint's symbol is its first 4 + last 4 characters, raising `unknown_security`.
  - **transactions,** from the owner's pre/post deltas:
    - +SOL or +token → `transfer_in`
    - −SOL or −token → `transfer_out`
    - the fee → a `fee` row in SOL
    - two different assets moving in opposite directions → one `other` row, with description `swap (review)`
  - `line_or_row` = 1-based index in the document's `records` list. `raw_text` = that record's compact JSON, which includes the signature.
- Prices: `PriceSource` protocol, `CoinGeckoPrices(url=env COINGECKO_URL, default https://api.coingecko.com/api/v3)`. A failure → unpriced, plus a warning in `SyncResult.error`, but the status stays ok.
- API routes:
  - `GET /api/linked`
  - `POST /api/linked {kind:"solana", address, label}` (422 for a bad address)
  - `POST /api/linked/{id}/sync`
  - `DELETE /api/linked/{id}`, which also deletes its source_files rows
- CLI: `python -m ledger.linked sync --user EMAIL [--source ID]`.

- [ ] **Step 1: Tests**, with a `httpx.MockTransport` serving the recorded JSON:
  - SOL, USDC and an unknown mint as holdings
  - a transfer in, a transfer out, a fee and a swap
  - provenance raw text contains the signature
  - a 429 twice then OK → success
  - a 429 forever → `status="error"`, no new file, the old rows kept (Review Focus 5)
  - an invalid address → 422
  - another user cannot sync or delete it → 404
- [ ] **Steps 2–5:** FAIL → implement → PASS → commit and push.

### Task 9 (MU-09): SnapTrade with encrypted secrets

**Files:**
- Create: `ledger/crypto.py`, `ledger/linked/snaptrade.py`, `ledger/ingest/parsers/snaptrade_json.py`, `tests/linked/test_snaptrade.py`, `tests/linked/data/snaptrade_*.json`

**Interfaces:**
- `encrypt(plain: str) -> bytes` and `decrypt(token: bytes) -> str`, using Fernet with `LEDGER_ENCRYPTION_KEY`. If the key is missing, `MissingKey` is raised. `init.sh` appends a generated key to `.env` if absent and never prints it.
- `class SnapTradeClient(Protocol)` with `register_user(user_ref) -> str` (the secret), `login_link(user_ref, secret) -> str`, `accounts(...)`, `holdings(...)` and `activities(...)`.
- `HttpSnapTradeClient(client_id, consumer_key)`. Request signing follows SnapTrade's docs; check them with Context7 or the web at implementation time.
- `SnapTradeSource(client)`. `from_env()` returns None when the keys are unset.
- Routes:
  - `POST /api/linked {kind:"snaptrade"}` → `{portal_url}`. It is 503 with `SnapTrade is not configured` when there are no keys.
  - Sync, through the same `sync_source`.
- `SnapTradeJsonParser(name="snaptrade_json")`: one statement per brokerage account in the document. Institution = the brokerage name from the response.

- [ ] **Step 1: Tests**, with a fake client:
  - The secret is stored as ciphertext (bytes ≠ the plaintext, and the plaintext is not a substring).
  - `decrypt` round-trips.
  - Secrets never appear in `GET /api/linked`.
  - A wrong key → a sync error, not a crash.
  - Sync loads the holdings and transactions from the recorded JSON with provenance.
  - No keys → 503.
- [ ] **Steps 2–5:** FAIL → implement → PASS → commit and push.

### Task 10 (MU-10): Web

**Files:**
- Create: `web/src/auth/AuthContext.tsx`, `web/src/pages/Login.tsx`, `Register.tsx`, `Settings.tsx`, `Sources.tsx`, `web/src/lib/http.ts` (fetch wrapper: credentials, CSRF header from the cookie, 401 → login), and their tests
- Modify: `web/src/App.tsx` (hash routes `#/login`, `#/register`, `#/settings`, `#/sources`, and the dashboard at `#/`; a header with the email and a logout link; an empty state when `/api/accounts` is `[]`), plus the existing API module, to use `http.ts`
- No new npm dependencies.

- [ ] **Step 1: Vitest tests.**
  - Login submits and goes to the dashboard.
  - A wrong password shows `Invalid email or password.`
  - The empty state shows the links "Upload a statement" and "Link an account".
  - Sources lists the linked sources with "Sync now" and the last error.
  - The MCP token is shown once.
  - Delete account requires the password.
- [ ] **Steps 2–4:** FAIL → implement → `cd web && npm run typecheck && npm run lint && npm test && npm run build`.
- [ ] **Step 5:** Commit and push.

### Task 11 (MU-11): End to end, docs, QA pass

**Files:**
- Modify: `tests/e2e/*` (log in as demo in the existing tests; add `test_multi_user.py`), `README.md`, `DECISIONS.md`, `claude-progress.md`, `reports/code_review.md` (not required)
- Test: `tests/e2e/test_multi_user.py`

- [ ] **Step 1: E2E.**
  - Register user X → empty state → upload `fixtures/statements/kestrel_*.csv` → its transactions appear → clicking an amount shows the source → log out.
  - Log in as demo → the original dashboard numbers (NB-4471-2093 = $20,384.20).
  - Log in as X again → no Northbridge account.
- [ ] **Step 2:** A clean `./init.sh`, then `uv run pytest -q`, `uv run pytest -m e2e -q`, `uv run ruff check .`, the web checks and CI green.
- [ ] **Step 3:** README gets a "Multi-user" section: the demo login, register, upload, linking, MCP tokens and the env vars. Then commit, push and flip MU-01..MU-11 one by one after their steps run.

### Task 12: Run on the owner's data (no commit)

- [ ] Ask the user for their Fidelity CSV export(s), placed in `private/`, and their Solana address.
- [ ] Create their user via the CLI. Upload the CSVs through the API, or `load_file` with `--user`. Add the Solana address and sync.
- [ ] Report: files loaded, transactions/holdings per account, validation issues, unknown actions/mints, and any parser mismatch with the real Fidelity layout. Fix mismatches test-first with a synthetic fixture mirroring the layout, never the real file.
- [ ] Confirm `git status` shows nothing from `private/`.
