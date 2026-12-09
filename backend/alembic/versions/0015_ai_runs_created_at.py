"""An index on ai_runs.created_at (Phase 8, P8.09): the platform-wide daily AI spending cap
and the admin panel's AI usage both read the runs of a recent period across every
organisation.

Revision ID: 0015_ai_runs_created_at
Revises: 0014_reports
Create Date: 2026-12-09 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015_ai_runs_created_at"
down_revision: str | Sequence[str] | None = "0014_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_ai_runs_created_at", "ai_runs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_ai_runs_created_at", table_name="ai_runs")
