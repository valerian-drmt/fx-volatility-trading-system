"""Unit tests for core.trade_preview_regime: the regime label of a preview."""
from __future__ import annotations

import pytest

from core import config_catalog as cc
from core import trade_preview_regime
from core.trade_preview_regime import regime_label


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (None, "calm"),
        ({}, "calm"),
        ({"label": "stressed"}, "stressed"),
        ({"regime": "PRE_EVENT"}, "pre_event"),
        ({"label": "Calm", "event_dampener": True}, "calm"),
    ],
)
def test_regime_label_normalises(payload, expected):
    assert regime_label(payload) == expected


def test_the_settings_nothing_reads_are_gone():
    """Audit 11, M-22: five knobs were shown in Settings and scaled by the
    regime while no check read them."""
    removed = {
        "max_n_open_structures", "max_loss_per_trade_pct", "max_book_vega_usd",
        "max_book_vega_per_tenor_usd", "min_liquidity_quoted_size",
    }
    listed = {p.name for params in cc.DOMAINS.values() for p in params}
    assert listed & removed == set()
    assert not hasattr(trade_preview_regime, "apply_regime_to_limits")
