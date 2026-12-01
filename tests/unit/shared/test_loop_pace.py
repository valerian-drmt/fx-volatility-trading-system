"""The pace of the engine loops follows the market (AWS bill, November 2026).

The host sat above its CPU allowance 24 hours a day, weekends included: the
loops ran at full pace whether or not the market was open, and the market
data engine published the same tick ten times a second.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from engines.market_data import engine as md
from engines.market_data.engine import MarketDataEngine
from engines.risk import engine as risk
from shared import market_hours

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
TUESDAY = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
SATURDAY = datetime(2026, 12, 5, 14, 0, tzinfo=UTC)


def test_a_loop_runs_at_its_pace_when_the_market_trades_and_idles_when_it_is_closed() -> None:
    assert market_hours.loop_interval(5.0, 15.0, TUESDAY) == 5.0
    assert market_hours.loop_interval(5.0, 15.0, SATURDAY) == 15.0


def test_the_operator_override_keeps_the_open_pace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(market_hours, "market_gate_active", lambda: False)
    assert market_hours.loop_interval(5.0, 15.0, SATURDAY) == 5.0


def test_the_risk_engine_reprices_every_five_seconds_and_stays_alive_when_closed() -> None:
    assert risk.CYCLE_SECONDS == 5.0
    # the heartbeat check and the published greeks both expire after 30 s
    assert risk.CLOSED_CYCLE_SECONDS < 30.0
    assert risk.HISTORY_PERSIST_CYCLES * risk.CYCLE_SECONDS == 60.0, "history is still written every minute"


def _engine(ticks: list[dict[str, float] | None], monkeypatch: pytest.MonkeyPatch) -> tuple[MarketDataEngine, list[dict[str, Any]]]:
    """The engine with a scripted tick source; returns what it published."""
    published: list[dict[str, Any]] = []

    async def publish_tick(_redis: Any, _symbol: str, **quote: Any) -> bool:
        published.append(quote)
        return True

    monkeypatch.setattr(md.publisher, "publish_tick", publish_tick)
    it = iter(ticks)
    eng = MarketDataEngine(
        ib=object(), redis=object(), symbol="EURUSD", ib_host="x", ib_port=1, client_id=1,  # type: ignore[arg-type]
        fetch_latest_tick=lambda: next(it),
    )
    return eng, published


async def test_a_tick_is_published_when_it_changes_not_ten_times_a_second(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(md, "loop_interval", lambda open_s, closed_s: open_s)
    same = {"bid": 1.1601, "ask": 1.1603, "mid": 1.1602}
    moved = {"bid": 1.1602, "ask": 1.1604, "mid": 1.1603}
    eng, published = _engine([same, same, same, moved, moved, None], monkeypatch)
    clock = {"t": 100.0}
    monkeypatch.setattr(md.time, "monotonic", lambda: clock["t"])

    for _ in range(3):                      # the same tick, within one second
        await eng._poll_once()
        clock["t"] += 0.25
    assert len(published) == 1

    await eng._poll_once()                  # it moved
    assert len(published) == 2
    clock["t"] += 0.25
    await eng._poll_once()                  # the same again
    assert len(published) == 2
    await eng._poll_once()                  # no tick at all
    assert len(published) == 2


async def test_an_unchanged_tick_is_sent_again_as_a_keepalive(monkeypatch: pytest.MonkeyPatch) -> None:
    """``latest_spot`` expires after 30 s: a quiet or closed market must not
    make the desk's quote disappear."""
    monkeypatch.setattr(md, "loop_interval", lambda open_s, closed_s: closed_s)
    same = {"bid": 1.16, "ask": 1.16, "mid": 1.16}
    eng, published = _engine([same] * 4, monkeypatch)
    clock = {"t": 100.0}
    monkeypatch.setattr(md.time, "monotonic", lambda: clock["t"])
    await eng._poll_once()
    clock["t"] += md.CLOSED_KEEPALIVE_S - 1
    await eng._poll_once()
    assert len(published) == 1
    clock["t"] += 1.5
    await eng._poll_once()
    assert len(published) == 2
    from bus import keys
    assert md.CLOSED_KEEPALIVE_S < keys.TTL_SPOT and md.CLOSED_POLL_INTERVAL_S < keys.TTL_SPOT


def test_container_metrics_are_collected_at_the_scrape_pace() -> None:
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "--housekeeping_interval=15s" in compose
    prom = (ROOT / "obs/prometheus.yml").read_text(encoding="utf-8")
    assert "scrape_interval: 5s" not in prom
