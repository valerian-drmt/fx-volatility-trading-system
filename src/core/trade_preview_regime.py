"""The regime label of a preview.

Pure helper. This module used to scale four risk limits by the regime
(``max_book_vega_usd``, ``max_book_vega_per_tenor_usd``,
``max_loss_per_trade_pct``, ``max_n_open_structures``): 0.7 in a stressed
regime, 0 before an event. No check read those limits any more (owner rule,
2026-11-13: the app is not the trader), so the scaling multiplied numbers
nobody looked at. It was removed with the settings themselves on 2026-12-03
(audit 11, M-22 / L-13). The regime still conditions the suggested size
(``compute_sizing`` in ``core.trade_preview``).
"""
from __future__ import annotations

from collections.abc import Mapping


def regime_label(regime: Mapping[str, object] | None) -> str:
    """Normalise regime payload to a lower-case label. ``None`` → ``calm``."""
    if regime is None:
        return "calm"
    raw = regime.get("regime") or regime.get("label") or "calm"
    return str(raw).lower()
