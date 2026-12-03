"""A trade can be shown as its legs, one line each (owner request, 2026-12-03).

The three position panels group the open lines of a trade under one header
("Straddle"). ``trade_structure.legs_apart`` is the desk's choice to show the
legs of one trade as separate lines instead ("Vanilla Call", "Vanilla Put").

Display only: the trade, its orders, its fills and its P&L are unchanged, and
the choice can be undone.

Revision ID: 075_trade_legs_apart
Revises: 074_fred_out_of_postgres
Create Date: 2026-12-03
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "075_trade_legs_apart"
down_revision: str | None = "074_fred_out_of_postgres"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "trade_structure",
        sa.Column("legs_apart", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("trade_structure", "legs_apart")
