"""run_cycle : each step is best-effort — one failing step must not block the
others, and the cycle returns without raising."""
from __future__ import annotations

import json

import pytest
from _analytics_helpers import (
    FakeRedis,
    FakeResult,
    FakeSessionmaker,
    make_snapshot_row,
    make_surface,
)

from bus import keys
from engines.analytics.engine import AnalyticsEngine


@pytest.mark.asyncio
async def test_run_cycle_survives_a_failing_step(monkeypatch):
    monkeypatch.setenv("PCA_SNAPSHOT_INTERVAL_MIN", "60")
    from datetime import UTC, datetime

    redis = FakeRedis({
        keys.LATEST_VOL_SURFACE.format(symbol="EURUSD"): json.dumps(
            {"symbol": "EURUSD", "surface": make_surface()}
        ),
    })
    # Step 1 (_collect_snapshot) is patched to raise before it opens a
    # session, so the only session opened is step 2's (pc3 rows).
    now = datetime.now(UTC)
    sm = FakeSessionmaker([
        FakeResult(scalars=[make_snapshot_row(now)]),  # step2 : one valid snapshot
    ])
    engine = AnalyticsEngine(redis, sessionmaker=sm)

    async def _boom() -> None:
        raise RuntimeError("snapshot blew up")

    monkeypatch.setattr(engine, "_collect_snapshot", _boom)

    # Must not raise despite the first step failing.
    await engine.run_cycle()

    # Step 1 produced nothing.
    assert not any(f["table"] == "pca_surface_snapshot_history" for f in redis.db_events())
    # Step 2 still published the PC3 history.
    assert keys.LATEST_PC3_HISTORY.format(symbol="EURUSD") in redis.sets
