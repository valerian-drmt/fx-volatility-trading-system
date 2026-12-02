"""Unit tests for the marketable-limit pricing decision.

Why it matters: a limit at the theoretical preview premium doesn't cross (a BUY
sits below the ask, a SELL above the bid), so a leg priced that way hangs
'submitted'. The order must price at the LIVE touch when a quote exists — the
reason a strangle leg lags while a standalone vanilla (warm quote) fills fast.
"""
from __future__ import annotations

from engines.execution.live_submit import marketable_from_quote

_TICK = 0.0001


def test_buy_prices_at_the_ask_snapped_up() -> None:
    # Audit EX-10 (07#9): pricing at IB's raw touch was pinned here with no
    # refusal anywhere. The touch is still the price; the collar test below
    # (``collar_ok``) is where an absurd touch is refused before it reaches IB.
    # BUY crosses at the ask, rounded UP to the tick so it's marketable.
    assert marketable_from_quote("BUY", 0.0100, 0.01234, 0.011, 0.009) == 0.0124


def test_sell_prices_at_the_bid_snapped_down() -> None:
    # SELL crosses at the bid, rounded DOWN to the tick.
    assert marketable_from_quote("SELL", 0.01236, 0.0130, 0.012, 0.015) == 0.0123


def test_buy_without_ask_falls_back_to_theoretical() -> None:
    # No ask and no mkt → fall back to the preview limit (the non-marketable case
    # that hangs — the bug we warm the quote to avoid).
    assert marketable_from_quote("BUY", 0.0100, None, None, 0.0091) == 0.0091


def test_sell_without_bid_falls_back_to_theoretical() -> None:
    assert marketable_from_quote("SELL", None, 0.0130, None, 0.0125) == 0.0125


def test_marketprice_used_when_touch_side_missing() -> None:
    # BUY with no ask but a marketPrice → price off mkt, still marketable-ish.
    assert marketable_from_quote("BUY", None, None, 0.0117, 0.009) == 0.0117
    # SELL with no bid but a marketPrice → price off mkt.
    assert marketable_from_quote("SELL", None, None, 0.01151, 0.009) == 0.0115


# ── #315 : price collar (pure) ───────────────────────────────────────────────

def test_collar_accepts_within_band_and_refuses_beyond_or_without_a_reference():
    from engines.execution.live_submit import collar_ok
    assert collar_ok(0.0120, 0.0100, 0.5)          # +20 % inside a 50 % collar
    assert not collar_ok(0.0160, 0.0100, 0.5)      # +60 % outside
    assert not collar_ok(0.0040, 0.0100, 0.5)      # -60 % outside
    assert not collar_ok(0.0120, 0.0, 0.5)         # no reference: refuse, not pass
    assert not collar_ok(float("nan"), 0.01, 0.5)
    assert not collar_ok(0.0, 0.01, 0.5)


# ── the limit sent crosses the touch with room (order 136, 2026-12-02) ───────

def test_the_limit_sent_goes_beyond_the_touch_so_it_does_not_rest() -> None:
    from engines.execution.live_submit import crossing_limit
    # BUY: 25 % above the ask, snapped up; the fill still happens at the ask.
    assert crossing_limit("BUY", 0.0239, 0.25) == 0.0299
    # SELL: 25 % below the bid, snapped down, never zero or negative.
    assert crossing_limit("SELL", 0.0240, 0.25) == 0.0180
    assert crossing_limit("SELL", 0.0001, 0.25) == 0.0001


async def test_a_live_quote_gives_the_touch_for_the_collar_and_a_crossing_limit(monkeypatch) -> None:
    from engines.execution import live_submit

    async def quote(_ib, _contract):
        return None, None, 0.0239          # IB paper: a last price, no bid/ask

    monkeypatch.setattr(live_submit, "_live_quote", quote)
    touch, limit = await live_submit._marketable_limit(object(), object(), "BUY", 0.0306)
    assert touch == 0.0239
    assert limit == live_submit.crossing_limit(
        "BUY", 0.0239, float(live_submit.get_settings().MARKETABLE_LIMIT_BUFFER))
    assert limit > touch


async def test_without_a_quote_the_preview_limit_is_sent_as_it_is(monkeypatch) -> None:
    from engines.execution import live_submit

    async def quote(_ib, _contract):
        return None, None, None

    monkeypatch.setattr(live_submit, "_live_quote", quote)
    assert await live_submit._marketable_limit(object(), object(), "BUY", 0.0306) == (0.0306, 0.0306)
