"""Events carry their identity; three history tables store money exactly.

Two findings of the 2026-08-01 data audit that were still open on 2026-12-03.

**DI-12.** ``event_calendar.event_hash`` was nullable: an event typed by hand
carried none, so it could sit beside the same event from a source and could
be typed twice. Rows without a hash get the pipeline's own (type, region,
minute in UTC), a row that duplicates another on that identity is removed
(the one with a hash, then the lowest id, is kept), and the column becomes
NOT NULL. On prod that day no row lacked a hash.

**DI-11.** Money, prices and vols were still binary floats in
``booked_position_metric_history``, ``runtime_ib_session`` and
``book_state_snapshot_history``. They become ``NUMERIC`` like the execution
tables (migration 061). Greeks stay floats: they are risk metrics, not money
(``docs/architecture/database.md``).

Revision ID: 076_event_hash_money_numeric
Revises: 075_trade_legs_apart
Create Date: 2026-12-03
"""
from __future__ import annotations

from alembic import op

revision: str = "076_event_hash_money_numeric"
down_revision: str | None = "075_trade_legs_apart"
branch_labels: str | None = None
depends_on: str | None = None

USD = "NUMERIC(15, 2)"
PRICE = "NUMERIC(18, 8)"
PCT = "NUMERIC(10, 4)"

COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("booked_position_metric_history", "spot", PRICE),
    ("booked_position_metric_history", "iv_avg_legs_pct", PCT),
    ("booked_position_metric_history", "current_pnl_gross_usd", USD),
    ("booked_position_metric_history", "current_pnl_net_usd", USD),
    ("booked_position_metric_history", "vega_pnl_usd", USD),
    ("booked_position_metric_history", "gamma_pnl_usd", USD),
    ("booked_position_metric_history", "theta_pnl_usd", USD),
    ("booked_position_metric_history", "other_pnl_usd", USD),
    ("runtime_ib_session", "available_funds_usd", USD),
    ("runtime_ib_session", "buying_power_usd", USD),
    ("runtime_ib_session", "margin_used_usd", USD),
    ("book_state_snapshot_history", "notional_engaged_usd", USD),
    ("book_state_snapshot_history", "capital_total_usd", USD),
    ("book_state_snapshot_history", "margin_used_usd", USD),
)

_SAME_EVENT = (
    "a.event_type = b.event_type AND a.region = b.region "
    "AND date_trunc('minute', a.scheduled_at) = date_trunc('minute', b.scheduled_at)"
)

# The pipeline's hash, in SQL: sha256("type|region|2026-12-03T14:30:00+00:00")[:16].
_HASH = (
    "left(encode(sha256(convert_to("
    "event_type || '|' || region || '|' || "
    "to_char(date_trunc('minute', scheduled_at AT TIME ZONE 'UTC'), 'YYYY-MM-DD\"T\"HH24:MI:SS') || '+00:00'"
    ", 'UTF8')), 'hex'), 16)"
)


def upgrade() -> None:
    # A row without a hash that repeats a row with one: the hashed row stays.
    op.execute(
        "DELETE FROM event_calendar a USING event_calendar b "
        f"WHERE a.event_hash IS NULL AND b.event_hash IS NOT NULL AND {_SAME_EVENT}"
    )
    # Two rows without a hash for the same event: the lowest id stays.
    op.execute(
        "DELETE FROM event_calendar a USING event_calendar b "
        f"WHERE a.event_hash IS NULL AND b.event_hash IS NULL AND a.id > b.id AND {_SAME_EVENT}"
    )
    op.execute(f"UPDATE event_calendar SET event_hash = {_HASH} WHERE event_hash IS NULL")
    op.alter_column("event_calendar", "event_hash", nullable=False)

    for table, column, kind in COLUMNS:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE {kind} USING {column}::{kind}")


def downgrade() -> None:
    for table, column, _kind in COLUMNS:
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {column} TYPE DOUBLE PRECISION "
            f"USING {column}::DOUBLE PRECISION"
        )
    op.alter_column("event_calendar", "event_hash", nullable=True)
