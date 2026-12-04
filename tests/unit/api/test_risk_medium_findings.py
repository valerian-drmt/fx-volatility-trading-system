"""Audit 03, Medium findings closed on 2026-12-03 (R3-17, R3-20)."""
from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from api.orchestration import pretrade_gate
from api.routers import portfolio_panel
from bus import keys

pytestmark = pytest.mark.unit


class _Redis:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    async def get(self, key: str) -> Any:
        return self.data.get(key)


def _iso(age_s: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=age_s)).isoformat().replace("+00:00", "Z")


async def test_the_gate_reads_the_age_of_the_numbers_not_of_the_heartbeat() -> None:
    """R3-17: a fresh heartbeat with no greeks is an engine that priced
    nothing; the gate must see that as "no numbers"."""
    heartbeat = keys.HEARTBEAT.format(engine_name=keys.ENGINE_RISK)
    only_heartbeat = _Redis({heartbeat: _iso(1).encode()})
    assert await pretrade_gate._risk_heartbeat_age_s(only_heartbeat) is None  # type: ignore[arg-type]

    old_numbers = _Redis({
        heartbeat: _iso(1).encode(),
        keys.LATEST_GREEKS_PORTFOLIO: json.dumps({"timestamp": _iso(90), "greeks": {}}).encode(),
    })
    age = await pretrade_gate._risk_heartbeat_age_s(old_numbers)  # type: ignore[arg-type]
    assert age is not None and 89 <= age <= 95


@pytest.mark.parametrize("raw", [b"not json", b"{}", json.dumps({"timestamp": "yesterday"}).encode()])
async def test_unreadable_numbers_are_no_numbers(raw: bytes) -> None:
    assert await pretrade_gate._risk_heartbeat_age_s(_Redis({keys.LATEST_GREEKS_PORTFOLIO: raw})) is None  # type: ignore[arg-type]


async def test_the_replay_runs_off_the_event_loop_and_is_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    """R3-20."""
    calls: list[int] = []

    def fake(baselines: Any, spot: float, shocks: Any) -> list[list[float]]:
        calls.append(threading.get_ident())
        return [[float(spot)]]

    monkeypatch.setattr(portfolio_panel, "simulate_pnl_by_position", fake)
    monkeypatch.setattr(portfolio_panel, "_sim_last", None)
    book = [{"id": 1, "qty": 2.0}]
    assert await portfolio_panel._simulated(book, 1.1, [(1.0, 0.0)]) == [[1.1]]
    assert await portfolio_panel._simulated(book, 1.1, [(1.0, 0.0)]) == [[1.1]]
    assert len(calls) == 1, "same book, spot and scenarios: one replay"
    assert calls[0] != threading.get_ident(), "the replay must not run on the event loop's thread"
    assert await portfolio_panel._simulated(book, 1.2, [(1.0, 0.0)]) == [[1.2]]
    assert len(calls) == 2, "another spot is another replay"
