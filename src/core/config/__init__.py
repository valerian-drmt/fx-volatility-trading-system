"""Typed runtime config for the vol trading system.

Each section in :class:`VolTradingConfig` maps 1-to-1 to a panel of the
cockpit UI (``docs/strategy/signals-to-trades.md``) and to a phase of the
model refactor plan (``docs/vol-modeling/volatility-surface.md``). Adding a
field here is the only step needed to expose it to the admin Settings
page : the React form (RJSF) is generated from this schema via
``/api/v1/admin/config/schema``.
"""
from core.config.vol_params import (
    CAPACITY_PRESETS,
    CalibrationConfig,
    CapacityConfig,
    DeltaHedgeConfig,
    ExitRulesConfig,
    RegimeConfig,
    SignalConfig,
    SizingConfig,
    SurfaceConfig,
    TradeStructuresConfig,
    VolTradingConfig,
)

__all__ = [
    "CAPACITY_PRESETS",
    "CalibrationConfig",
    "CapacityConfig",
    "DeltaHedgeConfig",
    "ExitRulesConfig",
    "RegimeConfig",
    "SignalConfig",
    "SizingConfig",
    "SurfaceConfig",
    "TradeStructuresConfig",
    "VolTradingConfig",
]
