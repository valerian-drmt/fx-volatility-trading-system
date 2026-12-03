"""An option held on its expiry date keeps time, vol and greeks (audit 03, R3-01)."""
from __future__ import annotations

from datetime import UTC, date, datetime

from core.positions.position_pricing import _years_to_expiry
from core.pricing.bs import MIN_YEARS_TO_EXPIRY, years_to_expiry
from core.risk.greek_scaling import option_greeks


def test_expiry_day_is_not_zero_time():
    today = date(2026, 12, 4)
    assert years_to_expiry(today, today) == MIN_YEARS_TO_EXPIRY
    assert years_to_expiry(date(2026, 12, 3), today) == MIN_YEARS_TO_EXPIRY
    assert years_to_expiry(date(2027, 12, 4), today) == 1.0


def test_mark_to_market_uses_the_same_floor():
    now = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)
    assert _years_to_expiry(now.date(), now) == MIN_YEARS_TO_EXPIRY


def test_an_at_the_money_leg_has_greeks_on_its_expiry_day():
    today = date(2026, 12, 4)
    g = option_greeks(
        qty=10, mult=125_000, F=1.1000, K=1.1000,
        T=years_to_expiry(today, today), iv=0.08, right="C",
    )
    assert g.delta_usd > 0
    assert g.gamma_usd_per_pip > 0
    assert g.vega_usd_per_volpt > 0
