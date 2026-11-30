"""Initial schema: source files, provenance, accounts, securities, statements,
transactions, holdings snapshots, validation issues.

Every transaction and holding row points at exactly one provenance row (NOT NULL + UNIQUE).
Money and quantities are NUMERIC (D-06). Deleting a source file cascades to everything
parsed from it, which is how the loader re-imports a file idempotently.

Revision ID: 0001
Revises:
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        create table source_files (
            id            bigserial primary key,
            path          text not null unique,          -- repo-relative, e.g. fixtures/pdf/x.pdf
            sha256        text not null,
            parser        text not null,                 -- concrete parser class name
            file_format   text,                          -- 'pdf' | 'csv'
            imported_at   timestamptz not null default now()
        );

        create table provenance (
            id                bigserial primary key,
            source_file_id    bigint not null references source_files(id) on delete cascade,
            source_file       text not null,             -- same as source_files.path (denormalized)
            page              integer check (page is null or page >= 1), -- 1-based; null for CSV
            line_or_row       integer not null check (line_or_row >= 1),       -- D-07
            extraction_method text not null check (extraction_method in ('rule', 'llm')),
            raw_text          text not null,
            llm_model         text,                      -- set when extraction_method = 'llm'
            created_at        timestamptz not null default now(),
            check ((extraction_method = 'llm') = (llm_model is not null))
        );
        create index provenance_source_file_idx on provenance (source_file_id);

        create table accounts (
            id             bigserial primary key,
            institution    text not null,
            account_number text not null,                -- as printed (synthetic / masked)
            account_name   text,
            account_type   text,                         -- brokerage | crypto | ...
            base_currency  text not null check (base_currency ~ '^[A-Z]{3,5}$'),
            unique (institution, account_number)
        );

        create table securities (
            id          bigserial primary key,
            symbol      text not null unique,
            name        text,
            asset_class text,                            -- equity | etf | crypto | cash | ...
            currency    text
        );

        create table statements (
            id                    bigserial primary key,
            source_file_id        bigint not null references source_files(id) on delete cascade,
            account_id            bigint not null references accounts(id),
            period_start          date,
            period_end            date,
            currency              text,
            opening_balance       numeric,
            closing_balance       numeric,
            opening_provenance_id bigint references provenance(id) on delete cascade,
            closing_provenance_id bigint references provenance(id) on delete cascade
        );

        create table transactions (
            id             bigserial primary key,
            account_id     bigint not null references accounts(id),
            statement_id   bigint references statements(id) on delete cascade,
            provenance_id  bigint not null unique references provenance(id) on delete cascade,
            security_id    bigint references securities(id),
            txn_date       date,                         -- null when missing/invalid in source
            timestamp_utc  timestamptz,                  -- CSV exports with times
            settle_date    date,
            date_raw       text,                         -- date exactly as printed
            txn_type       text not null,
            description    text,
            quantity       numeric,
            price          numeric,
            amount         numeric,                      -- signed cash effect
            fee            numeric,
            fee_currency   text,
            currency       text not null,
            external_id    text
        );
        create index transactions_account_date_idx on transactions (account_id, txn_date);
        create index transactions_security_idx on transactions (security_id);

        create table holdings_snapshots (
            id             bigserial primary key,
            account_id     bigint not null references accounts(id),
            statement_id   bigint references statements(id) on delete cascade,
            provenance_id  bigint not null unique references provenance(id) on delete cascade,
            security_id    bigint references securities(id),
            as_of          date not null,
            quantity       numeric not null,
            price          numeric,
            market_value   numeric,
            cost_basis     numeric,
            currency       text not null
        );
        create index holdings_account_asof_idx on holdings_snapshots (account_id, as_of);

        create table validation_issues (
            id             bigserial primary key,
            check_name     text not null,
            severity       text not null check (severity in ('error', 'warning', 'info')),
            message        text not null,
            source_file_id bigint references source_files(id) on delete cascade,
            account_id     bigint references accounts(id) on delete cascade,
            statement_id   bigint references statements(id) on delete cascade,
            transaction_id bigint references transactions(id) on delete cascade,
            holding_id     bigint references holdings_snapshots(id) on delete cascade,
            provenance_id  bigint references provenance(id) on delete cascade,
            details        jsonb not null default '{}'::jsonb,
            created_at     timestamptz not null default now()
        );
        create index validation_issues_check_idx on validation_issues (check_name);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        drop table if exists validation_issues;
        drop table if exists holdings_snapshots;
        drop table if exists transactions;
        drop table if exists statements;
        drop table if exists securities;
        drop table if exists accounts;
        drop table if exists provenance;
        drop table if exists source_files;
        """
    )
