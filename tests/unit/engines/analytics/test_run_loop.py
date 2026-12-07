"""``run`` : the compute loop, the rollup loop and the heartbeat start together
and stop together; the snapshot step skips a surface it cannot read."""
from __future__ import annotations

import asyncio
import json

import pytest
from _analytics_helpers import FakeRedis, FakeSessionmaker

from bus import keys
from engines.analytics.engine import AnalyticsEngine, _any_butterfly_violation


@pytest.mark.asyncio
async def test_run_starts_the_three_loops_and_stops_on_request(monkeypatch):
    redis = FakeRedis()
    engine = AnalyticsEngine(redis, sessionmaker=FakeSessionmaker(), interval_s=3600, rollup_interval_s=3600)
    calls: list[str] = []

    async def _cycle() -> None:
        calls.append("cycle")

    async def _rollups() -> dict:
        calls.append("rollups")
        return {}

    monkeypatch.setattr(engine, "run_cycle", _cycle)
    monkeypatch.setattr(engine, "run_rollup_cycle", _rollups)

    task = asyncio.create_task(engine.run())
    for _ in range(200):  # let the three loops take their first turn
        if {"cycle", "rollups"} <= set(calls) and f"heartbeat:{keys.ENGINE_ANALYTICS}" in redis.sets:
            break
        await asyncio.sleep(0.01)
    engine.request_stop()
    await asyncio.wait_for(task, timeout=5)

    # One pass each: the intervals are an hour, so a second pass means the
    # loops did not wait on the stop event.
    assert calls.count("cycle") == 1 and calls.count("rollups") == 1
    assert f"heartbeat:{keys.ENGINE_ANALYTICS}" in redis.sets


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [
    None,                                   # nothing published yet
    "{not json",                            # unreadable
    json.dumps({"symbol": "EURUSD"}),       # no surface body
    json.dumps({"surface": {"1M": {}}}),    # incomplete grid: no 30-dim vector
])
async def test_collect_snapshot_skips_a_surface_it_cannot_read(stored):
    key = keys.LATEST_VOL_SURFACE.format(symbol="EURUSD")
    redis = FakeRedis({} if stored is None else {key: stored})
    engine = AnalyticsEngine(redis, sessionmaker=FakeSessionmaker())

    await engine._collect_snapshot()

    assert redis.db_events() == []


def test_butterfly_violation_is_any_negative_g_min():
    assert not _any_butterfly_violation({})
    assert not _any_butterfly_violation({"_svi": {"1M": {"butterfly_g_min": 0.02}, "3M": "n/a"}})
    assert _any_butterfly_violation({"_svi": {"1M": {"butterfly_g_min": 0.02}, "3M": {"butterfly_g_min": -0.01}}})
