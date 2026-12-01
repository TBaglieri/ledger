"""Multi-user: users, sessions, MCP tokens, linked sources, user_id on every data row,
per-user uniqueness, composite foreign keys and row-level security (D-40).

Roles (cluster-wide, created only if missing):
- ledger_app  NOLOGIN: DML on the data tables; subject to RLS (not the owner, no BYPASSRLS).
- ledger_auth NOLOGIN: DML on users, sessions, mcp_tokens only.
- ledger_web  LOGIN NOINHERIT, member of both: no privileges of its own; the app SET ROLEs.

Every user-owned row gets `user_id` from the column default, the session setting
`app.user_id`. If that setting is unset, policies match nothing (fail closed).

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CUR = "nullif(current_setting('app.user_id', true), '')::bigint"
OWNED = [
    "source_files",
    "provenance",
    "accounts",
    "statements",
    "transactions",
    "holdings_snapshots",
    "validation_issues",
]


def _role(name: str, spec: str) -> str:
    # A duplicate_object error means a parallel migration created it first: fine.
    return f"""
    do $$ begin
      if not exists (select 1 from pg_roles where rolname = '{name}') then
        create role {name} {spec};
      end if;
    exception when duplicate_object or unique_violation then null;
    end $$;
    """


def upgrade() -> None:
    op.execute(_role("ledger_app", "nologin"))
    op.execute(_role("ledger_auth", "nologin"))
    op.execute(_role("ledger_web", "login password 'ledger_web' noinherit"))
    op.execute("grant ledger_app to ledger_web")
    op.execute("grant ledger_auth to ledger_web")

    op.execute(
        f"""
        create table users (
            id             bigserial primary key,
            email          text not null,
            password_hash  text not null,
            created_at     timestamptz not null default now(),
            last_login_at  timestamptz,
            failed_logins  integer not null default 0,
            locked_until   timestamptz
        );
        create unique index users_email_idx on users (lower(email));

        create table sessions (
            id            bigserial primary key,
            user_id       bigint not null references users(id) on delete cascade,
            token_hash    text not null unique,
            csrf_hash     text not null,
            created_at    timestamptz not null default now(),
            last_seen_at  timestamptz not null default now(),
            expires_at    timestamptz not null,
            user_agent    text
        );
        create index sessions_user_idx on sessions (user_id);

        create table mcp_tokens (
            id            bigserial primary key,
            user_id       bigint not null references users(id) on delete cascade,
            token_hash    text not null unique,
            label         text not null,
            created_at    timestamptz not null default now(),
            last_used_at  timestamptz
        );

        create table linked_sources (
            id                 bigserial primary key,
            user_id            bigint not null default {CUR}
                               references users(id) on delete cascade,
            kind               text not null check (kind in ('snaptrade', 'solana')),
            label              text not null,
            address            text,
            secret_ciphertext  bytea,
            status             text not null default 'active',
            created_at         timestamptz not null default now(),
            last_synced_at     timestamptz,
            last_error         text
        );

        insert into users (email, password_hash) values ('demo@ledger.local', '!');
        """
    )

    for t in OWNED:
        op.execute(
            f"""
            alter table {t} add column user_id bigint references users(id) on delete cascade;
            update {t} set user_id = (select id from users where email = 'demo@ledger.local');
            alter table {t} alter column user_id set not null;
            alter table {t} alter column user_id set default {CUR};
            create index {t}_user_idx on {t} (user_id);
            """
        )
    op.execute(
        f"""
        alter table securities add column user_id bigint references users(id) on delete cascade;
        alter table securities alter column user_id set default {CUR};

        -- per-user uniqueness
        alter table source_files drop constraint source_files_path_key;
        alter table source_files add constraint source_files_user_path_key unique (user_id, path);
        alter table accounts drop constraint accounts_institution_account_number_key;
        alter table accounts add constraint accounts_user_institution_number_key
            unique (user_id, institution, account_number);
        alter table securities drop constraint securities_symbol_key;
        create unique index securities_shared_symbol_idx on securities (symbol)
            where user_id is null;
        alter table securities add constraint securities_user_symbol_key unique (user_id, symbol);

        -- composite keys: a child row can only point at a parent owned by the same user
        alter table accounts add constraint accounts_id_user_key unique (id, user_id);
        alter table source_files add constraint source_files_id_user_key unique (id, user_id);
        alter table statements add constraint statements_id_user_key unique (id, user_id);
        alter table provenance add constraint provenance_id_user_key unique (id, user_id);

        alter table statements
            add constraint statements_account_same_user foreign key (account_id, user_id)
                references accounts (id, user_id),
            add constraint statements_file_same_user foreign key (source_file_id, user_id)
                references source_files (id, user_id) on delete cascade;
        alter table provenance
            add constraint provenance_file_same_user foreign key (source_file_id, user_id)
                references source_files (id, user_id) on delete cascade;
        alter table transactions
            add constraint transactions_account_same_user foreign key (account_id, user_id)
                references accounts (id, user_id),
            add constraint transactions_statement_same_user foreign key (statement_id, user_id)
                references statements (id, user_id) on delete cascade,
            add constraint transactions_provenance_same_user foreign key (provenance_id, user_id)
                references provenance (id, user_id) on delete cascade;
        alter table holdings_snapshots
            add constraint holdings_account_same_user foreign key (account_id, user_id)
                references accounts (id, user_id),
            add constraint holdings_statement_same_user foreign key (statement_id, user_id)
                references statements (id, user_id) on delete cascade,
            add constraint holdings_provenance_same_user foreign key (provenance_id, user_id)
                references provenance (id, user_id) on delete cascade;
        """
    )

    for t in [*OWNED, "linked_sources"]:
        op.execute(
            f"""
            alter table {t} enable row level security;
            alter table {t} force row level security;
            create policy owner on {t} using (user_id = {CUR}) with check (user_id = {CUR});
            """
        )
    op.execute(
        f"""
        alter table securities enable row level security;
        alter table securities force row level security;
        create policy shared_read on securities for select
            using (user_id is null or user_id = {CUR});
        create policy owner_write on securities for all
            using (user_id = {CUR}) with check (user_id = {CUR});
        """
    )

    data = ", ".join([*OWNED, "securities", "linked_sources"])
    data_seqs = ", ".join(f"{t}_id_seq" for t in [*OWNED, "securities", "linked_sources"])
    op.execute(
        f"""
        grant usage on schema public to ledger_app, ledger_auth;
        grant select, insert, update, delete on {data} to ledger_app;
        grant usage, select on {data_seqs} to ledger_app;
        grant select, insert, update, delete on users, sessions, mcp_tokens to ledger_auth;
        grant usage, select on users_id_seq, sessions_id_seq, mcp_tokens_id_seq to ledger_auth;
        """
    )


def downgrade() -> None:
    data = ", ".join([*OWNED, "securities", "linked_sources"])
    op.execute(f"revoke all on {data}, users, sessions, mcp_tokens from ledger_app, ledger_auth")
    for t in OWNED:
        op.execute(
            f"""
            drop policy owner on {t};
            alter table {t} no force row level security;
            alter table {t} disable row level security;
            """
        )
    op.execute(
        """
        drop policy shared_read on securities;
        drop policy owner_write on securities;
        alter table securities no force row level security;
        alter table securities disable row level security;

        alter table holdings_snapshots drop constraint holdings_account_same_user,
            drop constraint holdings_statement_same_user,
            drop constraint holdings_provenance_same_user;
        alter table transactions drop constraint transactions_account_same_user,
            drop constraint transactions_statement_same_user,
            drop constraint transactions_provenance_same_user;
        alter table provenance drop constraint provenance_file_same_user;
        alter table statements drop constraint statements_account_same_user,
            drop constraint statements_file_same_user;
        alter table provenance drop constraint provenance_id_user_key;
        alter table statements drop constraint statements_id_user_key;
        alter table source_files drop constraint source_files_id_user_key;
        alter table accounts drop constraint accounts_id_user_key;

        delete from securities where user_id is not null;
        alter table securities drop constraint securities_user_symbol_key;
        drop index securities_shared_symbol_idx;
        alter table securities add constraint securities_symbol_key unique (symbol);
        alter table accounts drop constraint accounts_user_institution_number_key;
        alter table accounts add constraint accounts_institution_account_number_key
            unique (institution, account_number);
        alter table source_files drop constraint source_files_user_path_key;
        alter table source_files add constraint source_files_path_key unique (path);
        alter table securities drop column user_id;
        """
    )
    for t in OWNED:
        op.execute(f"alter table {t} drop column user_id")
    op.execute("drop table linked_sources, mcp_tokens, sessions, users")
