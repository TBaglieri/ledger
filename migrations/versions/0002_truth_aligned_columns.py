"""Columns that mirror fixtures/truth/schema.json: raw timestamps, transfer counterparty,
split ratio, holding description, balance as-of dates, statement timezone, account header
provenance.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        alter table transactions
            add column timestamp_raw text,
            add column counterparty_account_id text,
            add column split_ratio text check (split_ratio ~ '^[0-9]+:[0-9]+$');
        alter table holdings_snapshots add column description text;
        alter table statements
            add column opening_as_of date,
            add column closing_as_of date,
            add column timezone text,
            add column account_provenance_id bigint references provenance(id) on delete cascade;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        alter table statements
            drop column account_provenance_id,
            drop column timezone,
            drop column closing_as_of,
            drop column opening_as_of;
        alter table holdings_snapshots drop column description;
        alter table transactions
            drop column split_ratio,
            drop column counterparty_account_id,
            drop column timestamp_raw;
        """
    )
