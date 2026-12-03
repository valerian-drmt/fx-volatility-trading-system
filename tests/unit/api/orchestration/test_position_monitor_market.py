"""The position monitor can read the market, and calls no method it does not have.

#512 deleted ``_best_effort_market_snapshot_full`` and kept its call: with an
open position every cycle raised AttributeError, caught and logged, and
nothing was written (audit 05 DI-01, found on 2026-12-03).
"""
from __future__ import annotations

import ast
import inspect

import pytest

from api.orchestration import position_monitor
from api.orchestration.position_monitor import PositionMonitorScheduler, parse_surface_payload


def test_every_method_the_monitor_calls_on_itself_exists():
    tree = ast.parse(inspect.getsource(position_monitor))
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "self"
    }
    sched = PositionMonitorScheduler(sessionmaker_factory=lambda: None)
    missing = sorted(name for name in called if not hasattr(sched, name))
    assert missing == []


def test_surface_payload_gives_surface_spot_and_atm_vol_in_percent():
    payload = {
        "symbol": "EURUSD",
        "spot": 1.1642,
        "surface": {"3M": {"atm": {"iv": 0.0712, "strike": 1.165}}},
    }
    surface, spot, iv_pct = parse_surface_payload(payload)
    assert surface == payload["surface"]
    assert spot == 1.1642
    assert iv_pct == pytest.approx(7.12)


def test_a_payload_without_a_surface_gives_nothing():
    assert parse_surface_payload(None) == (None, None, None)
    assert parse_surface_payload({"spot": 1.1}) == (None, None, None)
    surface, spot, iv_pct = parse_surface_payload({"surface": {"1M": {}}, "spot": None})
    assert surface == {"1M": {}} and spot is None and iv_pct is None


@pytest.mark.asyncio
async def test_no_redis_reads_as_no_market(monkeypatch):
    import api.dependencies as deps

    monkeypatch.setattr(deps, "get_redis_client_or_none", lambda: None)
    sched = PositionMonitorScheduler(sessionmaker_factory=lambda: None)
    assert await sched._best_effort_market_snapshot_full() == (None, None, None)


@pytest.mark.asyncio
async def test_a_cycle_with_an_open_position_runs_and_writes_its_metric_row(monkeypatch):
    """The test nobody had: one whole cycle over one open position."""
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    import api.dependencies as deps
    from persistence.models import BookedPosition, BookedPositionMetricHistory, TradeStructure
    from tests.fixtures.db import make_sqlite_sessionmaker

    monkeypatch.setattr(deps, "get_redis_client_or_none", lambda: None)
    maker, engine = await make_sqlite_sessionmaker()
    try:
        async with maker() as db:
            db.add(TradeStructure(
                id=1, structure_type="straddle", reference_tenor="3M",
                base_qty=1, state="fully_filled", execution_mode="mock",
            ))
            await db.flush()
            db.add(BookedPosition(
                id=1, structure_id=1, opened_at=datetime.now(UTC),
                entry_premium_usd=1000.0, entry_total_cost_usd=20.0, state="open",
                entry_vega_usd_per_volpt=300.0, entry_gamma_usd_per_pip2=10.0,
                entry_theta_usd_per_day=-5.0,
            ))
            await db.flush()
            # Same session: SQLite hands datetimes back without a zone, Postgres does not.
            sched = PositionMonitorScheduler(sessionmaker_factory=lambda: maker)
            report = await sched._cycle(db)
            assert report["open_positions"] == 1
            rows = (await db.execute(select(func.count()).select_from(BookedPositionMetricHistory))).scalar_one()
            assert rows == 1
    finally:
        await engine.dispose()
