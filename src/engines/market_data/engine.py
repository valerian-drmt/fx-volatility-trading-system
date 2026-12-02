"""Async MarketDataEngine — standalone service version.

Equivalent to the threaded ``src/engines/market_data_engine.py`` of the
monolith, but :

- 100% asyncio (no ``threading.Thread``, no ``queue.Queue``)
- Publishes ticks directly to Redis (throttled) via ``bus.publisher``
- Emits a heartbeat every cycle so the Docker healthcheck can poll
- Reconnects via ``shared.ib_connection.connect_ib_with_backoff``

The engine does not own Redis / IB singletons — they are injected from
``engines.market_data.main`` so the unit tests pass in stubs.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from bus import keys, publisher
from shared.market_hours import is_fx_market_open, loop_interval

logger = logging.getLogger(__name__)

# Tick-poll cadence. Ticks arrive asynchronously from IB, the poll reads the
# latest one. Four times a second while the market trades (it was ten: the
# eye does not tell the difference and each pass costs CPU around the clock),
# every 5 s when it is closed.
POLL_INTERVAL_S = 0.25
CLOSED_POLL_INTERVAL_S = 5.0
# A tick is published when it CHANGED, and at least this often so that
# ``latest_spot`` (TTL 30 s) and the desk's quote stay alive on a quiet or
# closed market. The engine used to publish the same tick ten times a second.
KEEPALIVE_S = 1.0
CLOSED_KEEPALIVE_S = 5.0
HEARTBEAT_S = 1.0
# Historical bars change slowly and IB paces reqHistoricalData — refresh the
# cache every 15 min (well under IB's ~60-req/10-min budget for 3 timeframes).
BARS_REFRESH_S = 15 * 60


class _RedisLike(Protocol):
    async def publish(self, channel: str, message: str) -> int: ...
    async def set(self, name: str, value: str, ex: int | None = ...) -> Any: ...


class _IBLike(Protocol):
    def isConnected(self) -> bool: ...
    async def connectAsync(self, host: str, port: int, clientId: int, timeout: float = ...) -> Any: ...
    def disconnect(self) -> None: ...


class MarketDataEngine:
    """Long-running async task : stream IB ticks, push to Redis."""

    def __init__(
        self,
        *,
        ib: _IBLike,
        redis: _RedisLike,
        symbol: str,
        ib_host: str,
        ib_port: int,
        client_id: int,
        fetch_latest_tick: Any,
        post_connect_hook: Callable[[], Awaitable[None]] | None = None,
        refresh_bars: Callable[[], Awaitable[None]] | None = None,
        bars_refresh_s: float = BARS_REFRESH_S,
    ) -> None:
        self.ib = ib
        self.redis = redis
        self.symbol = symbol
        self.ib_host = ib_host
        self.ib_port = ib_port
        self.client_id = client_id
        # Injected callable so tests can substitute IB's ticker stream.
        # Signature : () -> dict | None with keys {bid, ask, mid, ts}.
        self._fetch_latest_tick = fetch_latest_tick
        # Called once after IB is connected — use it to reqMktData etc.
        self._post_connect_hook = post_connect_hook
        # Optional periodic historical-bars refresh (IB → Redis cache). None in
        # unit tests; wired in main.py. Failures never break the tick loop.
        self._refresh_bars = refresh_bars
        self._bars_refresh_s = bars_refresh_s
        self._last_bars = 0.0
        self._stop = asyncio.Event()
        self._last_quote: tuple[Any, Any, Any] | None = None   # the last tick published
        self._last_publish = 0.0

    def request_stop(self) -> None:
        """Signal the main loop to exit at the next iteration."""
        self._stop.set()

    async def run(self) -> None:
        """Main engine loop : connect, poll, publish, heartbeat, repeat."""
        from shared.observability import observed_cycle

        await self._ensure_ib_connected()
        await self._maybe_refresh_bars(force=True)
        logger.info("market_data_engine_started", extra={"symbol": self.symbol})

        try:
            last_heartbeat = 0.0
            while not self._stop.is_set():
                # Reconnect check : a no-op while the session is up. After
                # the nightly IB Gateway restart ``isConnected()`` flips
                # False — the loop pauses here (capped backoff) until IB is
                # back, then the hook re-subscribes the tick feed so a fresh
                # ticker object replaces the dead one.
                await self._ensure_ib_connected()
                # P0 obs : each poll = one cycle. cycle_id rotates per poll
                # keeping logs cleanly segmented.
                with observed_cycle("market_data"):
                    await self._poll_once()
                if time.monotonic() - last_heartbeat >= HEARTBEAT_S:
                    last_heartbeat = time.monotonic()
                    await publisher.set_heartbeat(self.redis, keys.ENGINE_MARKET_DATA)
                    # market_status:{symbol} had readers and a TTL but no writer (#327).
                    try:
                        await publisher.set_market_status(self.redis, self.symbol, is_fx_market_open())
                    except Exception:
                        logger.debug("market_status_publish_failed", exc_info=True)
                await self._maybe_refresh_bars()
                try:
                    await asyncio.wait_for(
                        self._stop.wait(), timeout=loop_interval(POLL_INTERVAL_S, CLOSED_POLL_INTERVAL_S))
                    break  # stop requested during sleep
                except TimeoutError:
                    continue  # normal — no stop requested, loop
        finally:
            self._teardown()

    async def _ensure_ib_connected(self) -> None:
        """Connect (or reconnect) IB, then (re-)run the post-connect hook.

        No-op when already connected. ``connect_ib_with_backoff`` retries
        forever with capped backoff, so the poll loop simply pauses until
        the Gateway is back — caches intact, no container restart needed.
        The hook re-subscribes market data (per-session state at IB).
        """
        if self.ib.isConnected():
            return
        from shared.ib_connection import connect_ib_with_backoff

        await connect_ib_with_backoff(
            self.ib, host=self.ib_host, port=self.ib_port, client_id=self.client_id
        )
        if self._post_connect_hook is not None:
            try:
                await self._post_connect_hook()
            except Exception:
                logger.exception("post_connect_hook_failed")

    async def _maybe_refresh_bars(self, *, force: bool = False) -> None:
        """Refresh the historical-bars Redis cache on a timer. Best-effort: any
        failure is logged and swallowed so ticks keep flowing."""
        if self._refresh_bars is None:
            return
        now = time.monotonic()
        if not force and now - self._last_bars < self._bars_refresh_s:
            return
        self._last_bars = now
        try:
            await self._refresh_bars()
        except Exception:
            logger.exception("refresh_bars_failed")

    async def _poll_once(self) -> None:
        tick = self._fetch_latest_tick()
        if not tick:
            return
        # Only a tick that moved is news. The same one is sent again as a
        # keepalive, so the cached quote does not expire while nothing trades.
        quote = (tick.get("bid"), tick.get("ask"), tick.get("mid"))
        now = time.monotonic()
        keepalive = loop_interval(KEEPALIVE_S, CLOSED_KEEPALIVE_S)
        if quote == self._last_quote and now - self._last_publish < keepalive:
            return
        self._last_quote, self._last_publish = quote, now
        try:
            await publisher.publish_tick(
                self.redis,
                self.symbol,
                bid=tick.get("bid"),
                ask=tick.get("ask"),
                mid=tick.get("mid"),
            )
        except Exception:
            logger.exception("publish_tick_failed")

    def _teardown(self) -> None:
        try:
            if self.ib.isConnected():
                self.ib.disconnect()
        except Exception:
            logger.exception("ib_disconnect_failed")
        logger.info("market_data_engine_stopped", extra={"symbol": self.symbol})
