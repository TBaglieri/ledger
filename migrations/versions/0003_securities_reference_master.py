"""Mark securities that come from the reference securities master
(fixtures/reference/securities.json). unknown_security = not in the master.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "alter table securities add column in_reference_master boolean not null default false"
    )


def downgrade() -> None:
    op.execute("alter table securities drop column in_reference_master")
