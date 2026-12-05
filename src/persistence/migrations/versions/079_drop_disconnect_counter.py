"""``runtime_ib_session.n_disconnects_24h`` leaves: a counter nothing read.

The execution engine added one on every connected to disconnected flip of its
heartbeat and never windowed or reset it, so the name was wrong from the
first day: prod read 228 on 2026-12-05 for three interruptions of the account
feed in eight days (#591). No route, no metric and no view read the column.
``last_disconnect_at`` stays; the disconnects themselves are in the engine's
logs and the ``IBSessionDown`` alert.

The downgrade puts the column back at 0: the old count meant nothing.

Revision ID: 079_drop_disconnect_counter
Revises: 078_drop_unread_settings
Create Date: 2026-12-05
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "079_drop_disconnect_counter"
down_revision: str | None = "078_drop_unread_settings"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.drop_column("runtime_ib_session", "n_disconnects_24h")


def downgrade() -> None:
    op.add_column(
        "runtime_ib_session",
        sa.Column("n_disconnects_24h", sa.Integer(), nullable=False, server_default="0"),
    )
