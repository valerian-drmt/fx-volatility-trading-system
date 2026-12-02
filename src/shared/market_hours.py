"""Market-hours gate for the engines: the clock and the operator override
around the pure rule in ``core.market_hours`` (#332).

``is_fx_market_open()`` with no argument reads the wall clock here, in the
infrastructure layer, so ``core`` stays deterministic;
``market_gate_active()`` honours ``FORCE_RUN_MARKET_HOURS`` so an operator
can re-run engines off-hours for replay / debug.
"""
from __future__ import annotations

from datetime import UTC, datetime

from core.market_hours import is_fx_market_open as _is_open_at


def is_fx_market_open(now: datetime | None = None) -> bool:
    """True if the FX cash market is open at ``now`` (default: the wall clock)."""
    return _is_open_at(now if now is not None else datetime.now(UTC))


def market_gate_active() -> bool:
    """Return True when the engine should respect market hours."""
    from shared.config import get_settings

    return not get_settings().force_run_market_hours


def loop_interval(open_s: float, closed_s: float, now: datetime | None = None) -> float:
    """The pause between two passes of an engine loop: ``open_s`` while the FX
    market trades, ``closed_s`` when it is closed (weekend, holidays).

    With the market closed nothing changes: no quote, no fill, the same book.
    The engines used to run at full pace all weekend anyway, and the host
    stayed above its CPU allowance (AWS bill, November 2026). They now idle:
    the containers stay up and in memory, each loop wakes just often enough
    to keep its heartbeat and the last values it published alive in Redis,
    so the desk shows the last state of the market and no health check or
    alert fires. ``FORCE_RUN_MARKET_HOURS`` keeps the open pace, for replay.
    """
    if not market_gate_active() or is_fx_market_open(now):
        return open_s
    return closed_s
