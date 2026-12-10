"""Indexes on created_at (Phase 8, P8.09) for reads across every organisation:
``ai_runs`` for the platform-wide daily AI spending cap and the admin panel's AI usage,
``audit_events`` for the admin panel's platform trail, newest first.

Revision ID: 0015_created_at_indexes
Revises: 0014_reports
Create Date: 2026-12-09 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015_created_at_indexes"
down_revision: str | Sequence[str] | None = "0014_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_ai_runs_created_at", "ai_runs", ["created_at"])
    op.create_index("ix_audit_events_created_at", "audit_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_created_at", table_name="audit_events")
    op.drop_index("ix_ai_runs_created_at", table_name="ai_runs")
