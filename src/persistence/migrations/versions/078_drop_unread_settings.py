"""Five settings nothing reads leave ``config_scalar``.

``max_n_open_structures``, ``max_loss_per_trade_pct``, ``max_book_vega_usd``,
``max_book_vega_per_tenor_usd`` and ``min_liquidity_quoted_size`` were seeded
by migration 013 for the preview's checks. Those checks were removed (owner
rule, 2026-11-13: no limit derived by the code); the rows stayed, were shown
in Settings and returned by ``GET /trade/limits``, and changed nothing when
edited (audit 11, M-22).

The downgrade puts back the values of migration 013, not the ones a database
held: nothing read them.

Revision ID: 078_drop_unread_settings
Revises: 077_signal_status_check
Create Date: 2026-12-03
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "078_drop_unread_settings"
down_revision: str | None = "077_signal_status_check"
branch_labels: str | None = None
depends_on: str | None = None

SEED: tuple[tuple[str, float, str, str], ...] = (
    ("max_loss_per_trade_pct", 2.0, "pct_capital", "Max loss per trade as % of capital"),
    ("max_book_vega_usd", 5000.0, "usd", "Max total book vega"),
    ("max_book_vega_per_tenor_usd", 2000.0, "usd", "Max vega per single tenor"),
    ("max_n_open_structures", 8.0, "count", "Max simultaneous open structures"),
    ("min_liquidity_quoted_size", 10.0, "count", "Minimum quoted size on legs"),
)


def upgrade() -> None:
    op.get_bind().execute(
        sa.text("DELETE FROM config_scalar WHERE namespace = 'risk' AND name IN :names")
        .bindparams(sa.bindparam("names", expanding=True)),
        {"names": [name for name, *_ in SEED]},
    )


def downgrade() -> None:
    bind = op.get_bind()
    for name, value, unit, description in SEED:
        bind.execute(
            sa.text(
                "INSERT INTO config_scalar (namespace, name, value, unit, description, is_active) "
                "SELECT 'risk', CAST(:name AS VARCHAR), CAST(:value AS DOUBLE PRECISION), "
                "CAST(:unit AS VARCHAR), CAST(:description AS VARCHAR), true "
                "WHERE NOT EXISTS (SELECT 1 FROM config_scalar "
                "WHERE namespace = 'risk' AND name = CAST(:name AS VARCHAR))"
            ),
            {"name": name, "value": value, "unit": unit, "description": description},
        )
