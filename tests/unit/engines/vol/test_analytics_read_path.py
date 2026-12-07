"""VolEngine analytics-read path: the vol-engine serves the PC3 history
PUBLISHED by the analytics engine instead of computing it inline. The cheap
per-cycle z-score still runs here.
"""
from __future__ import annotations

import json
from typing import Any

import pytest

import engines.vol.engine as vol_engine_mod
from engines.vol.engine import VolEngine

pytestmark = pytest.mark.unit


class _Redis:
    def __init__(self, store: dict[str, Any]) -> None:
        self._store = store

    async def get(self, name: str) -> Any:
        return self._store.get(name)

    async def set(self, name: str, value: str, ex: int | None = None) -> Any:
        self._store[name] = value
        return True

    async def publish(self, channel: str, message: str) -> int:
        return 0


def _engine(store: dict[str, Any]) -> VolEngine:
    async def _no_chain(_f: float) -> dict:
        return {}

    return VolEngine(
        ib=None, redis=_Redis(store), symbol="EURUSD",
        ib_host="h", ib_port=1, client_id=2, fetch_fop_chain=_no_chain,
    )


@pytest.fixture
def analytics_mode():
    """The analytics-read path is the only path since #334 (the inline flag is gone)."""
    assert not hasattr(vol_engine_mod, "_INLINE_ANALYTICS")


async def test_read_pc3_history_from_analytics(analytics_mode):
    store = {
        "analytics:pc3_history:EURUSD": json.dumps(
            {"skew": [1.0, 2.0, 3.0], "convex": [0.5, 0.6, 0.7]}
        )
    }
    skew, convex = await _engine(store)._read_pc3_history_from_analytics()
    assert skew == [1.0, 2.0, 3.0]
    assert convex == [0.5, 0.6, 0.7]


async def test_read_pc3_history_absent_returns_empty():
    # Absent key → empty arrays (zscore_against degrades to 0), no crash.
    skew, convex = await _engine({})._read_pc3_history_from_analytics()
    assert skew == [] and convex == []
