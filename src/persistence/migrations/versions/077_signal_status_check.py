"""The check on ``signal_status`` exists in the database too.

``booked_position_metric_history`` declares, in the model,
``ck_signal_track_status``: ``signal_status`` is NULL or one of HOLD, TRIM,
EXIT. The constraint belonged to ``position_signal_tracking`` (migration
016); when that table was folded into this one (migration 026) the column
came across and the constraint did not: 026 names it only in its downgrade
(audit 05, DI-23). The schema page showed a guard the database did not have.

On prod that day every row had a NULL ``signal_status``, so the constraint
validates at once. A value outside the list, if a database has one, is set
to NULL first: the column is a label, and a label nobody can read is not
worth failing a deploy.

Revision ID: 077_signal_status_check
Revises: 076_event_hash_money_numeric
Create Date: 2026-12-03
"""
from __future__ import annotations

from alembic import op

revision: str = "077_signal_status_check"
down_revision: str | None = "076_event_hash_money_numeric"
branch_labels: str | None = None
depends_on: str | None = None

TABLE = "booked_position_metric_history"
NAME = "ck_signal_track_status"
RULE = "signal_status IS NULL OR signal_status IN ('HOLD','TRIM','EXIT')"


def upgrade() -> None:
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {NAME}")
    op.execute(
        f"UPDATE {TABLE} SET signal_status = NULL "
        "WHERE signal_status IS NOT NULL AND signal_status NOT IN ('HOLD','TRIM','EXIT')"
    )
    op.create_check_constraint(NAME, TABLE, RULE)


def downgrade() -> None:
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {NAME}")
