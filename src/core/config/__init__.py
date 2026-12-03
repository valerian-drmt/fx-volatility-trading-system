"""Runtime configuration read by the engines.

:class:`VolTradingConfig` is the versioned object behind the Settings screen
and ``/api/v1/admin/config``; its JSON Schema is served at
``/api/v1/admin/config/schema``. It holds only parameters an engine reads
(``vol_params.py`` says why).
"""
from core.config.vol_params import CAPACITY_PRESETS, CapacityConfig, VolTradingConfig

__all__ = ["CAPACITY_PRESETS", "CapacityConfig", "VolTradingConfig"]
