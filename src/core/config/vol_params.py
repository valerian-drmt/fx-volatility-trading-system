"""Typed Pydantic schema for every runtime-tunable parameter of the
vol trading pipeline.

Authoritative source of truth for the admin UI and the DB
``vol_config`` table. Field-level constraints (``ge``/``le``/``Literal``)
are enforced at write time by Pydantic, so invalid combinations never
reach the DB or the services.

Design rules :
 - ONE Pydantic model per cockpit panel / refactor phase.
 - Defaults match the values from ``docs/strategy/signals-to-trades.md`` and
   ``docs/vol-modeling/volatility-surface.md`` at the time of writing. The defaults
   are also used as a resilience fallback when the DB is unreachable.
 - Tenor grids expressed in days (30, 60, 90, ...) rather than month
   strings (``1M``, ``2M``, ...) so the engine can do arithmetic directly.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ---------------------------------------------------------------------------
# Panel 1 — Regime Detector
# ---------------------------------------------------------------------------

RegimeLabel = Literal["calm", "stressed", "pre_event"]


class RegimeConfig(BaseModel):
    """Features + thresholds for the GMM-based regime detector."""

    model_config = ConfigDict(extra="ignore")

    gmm_components: int = Field(default=3, ge=2, le=6)
    regime_labels: tuple[RegimeLabel, RegimeLabel, RegimeLabel] = (
        "calm",
        "stressed",
        "pre_event",
    )
    event_dampener_horizon_days: int = Field(default=5, ge=1, le=30)
    vol_of_vol_window_days: int = Field(default=20, ge=5, le=90)
    stressed_sizing_multiplier: float = Field(default=0.7, ge=0.1, le=1.0)


# ---------------------------------------------------------------------------
# Panel 2 / P3 — PCA signal
# ---------------------------------------------------------------------------


class SignalConfig(BaseModel):
    """z-score thresholds for the PCA signal panel."""

    model_config = ConfigDict(extra="ignore")

    # z-score cutoffs mapped to UX badges (WAIT / ARM / STRONG / EXTREME).
    z_threshold_arm: float = Field(default=1.5, ge=0.5, le=3.0)
    z_threshold_strong: float = Field(default=2.0, ge=1.5, le=4.0)
    z_threshold_extreme: float = Field(default=3.0, ge=2.5, le=5.0)

    # Rolling window for the PCA z-score distribution.
    pca_rolling_months: int = Field(default=3, ge=1, le=12)
    variance_explained_min: float = Field(default=0.85, ge=0.6, le=0.99)

    @model_validator(mode="after")
    def _z_thresholds_monotonic(self) -> SignalConfig:
        if self.z_threshold_strong <= self.z_threshold_arm:
            raise ValueError("z_threshold_strong must be > z_threshold_arm")
        if self.z_threshold_extreme <= self.z_threshold_strong:
            raise ValueError("z_threshold_extreme must be > z_threshold_strong")
        return self


# ---------------------------------------------------------------------------
# Panel 3 Section E — Sizing
# ---------------------------------------------------------------------------


class SizingConfig(BaseModel):
    """OpenPosition sizing formula : base × conviction × book_penalty × event."""

    model_config = ConfigDict(extra="ignore")

    base_size: int = Field(default=10, ge=1, le=1000)
    alpha_book: float = Field(default=0.2, ge=0.0, le=1.0)
    book_rejection_threshold: float = Field(default=0.8, ge=0.3, le=1.0)
    event_dampener_multiplier: float = Field(default=0.5, ge=0.1, le=1.0)
    max_loss_pct_capital: float = Field(default=0.02, ge=0.001, le=0.1)


# ---------------------------------------------------------------------------
# Panel 4 — Exit rules
# ---------------------------------------------------------------------------


class ExitRulesConfig(BaseModel):
    """Thresholds that trigger systematic exits on open structures."""

    model_config = ConfigDict(extra="ignore")

    z_flip_exit_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    time_remaining_min_ratio: float = Field(default=0.3, ge=0.1, le=0.5)
    stop_loss_vega_multiplier: float = Field(default=3.0, ge=1.0, le=10.0)
    time_to_expiry_force_exit_days: int = Field(default=7, ge=1, le=30)


# ---------------------------------------------------------------------------
# Panel 5 / P2 — Surface fit
# ---------------------------------------------------------------------------


class SurfaceConfig(BaseModel):
    """Tenor grid, fit diagnostics, no-arb tolerances."""

    model_config = ConfigDict(extra="ignore")

    tenors_days: list[int] = Field(default_factory=lambda: [30, 60, 90, 120, 150, 180])
    delta_pillars: list[int] = Field(default_factory=lambda: [10, 25, 50, 75, 90])
    svi_rmse_max_warn: float = Field(default=0.003, ge=0.0001, le=0.01)
    butterfly_check_grid: int = Field(default=100, ge=20, le=500)
    ssvi_vs_svi_tolerance: float = Field(default=0.20, ge=0.05, le=0.5)

    @field_validator("tenors_days")
    @classmethod
    def _tenors_sorted_positive(cls, v: list[int]) -> list[int]:
        if not v or any(t <= 0 for t in v) or v != sorted(v):
            raise ValueError("tenors_days must be a sorted list of positive ints")
        return v

    @field_validator("delta_pillars")
    @classmethod
    def _pillars_in_range(cls, v: list[int]) -> list[int]:
        if not v or any(not 0 < p < 100 for p in v) or v != sorted(v):
            raise ValueError("delta_pillars must be sorted deltas in (0, 100)")
        return v


# ---------------------------------------------------------------------------
# P1 / P4 — Calibration (VRP, HAR, W1, fair smile)
# ---------------------------------------------------------------------------


class CalibrationConfig(BaseModel):
    """Walk-forward + backtest calibration hyperparameters."""

    model_config = ConfigDict(extra="ignore")

    w1_walk_forward_months: int = Field(default=12, ge=3, le=36)
    w1_clip_min: float = Field(default=0.0, ge=0.0, le=0.5)
    w1_clip_max: float = Field(default=1.0, ge=0.5, le=1.0)

    vrp_train_split: float = Field(default=0.7, ge=0.5, le=0.9)
    vrp_mae_improvement_threshold: float = Field(default=0.20, ge=0.0, le=1.0)

    har_components: tuple[int, int, int] = (1, 5, 22)
    ewma_lambda_fair_smile: float = Field(default=0.94, ge=0.5, le=0.999)

    @model_validator(mode="after")
    def _w1_clip_range_ordered(self) -> CalibrationConfig:
        if self.w1_clip_max <= self.w1_clip_min:
            raise ValueError("w1_clip_max must be > w1_clip_min")
        return self


# ---------------------------------------------------------------------------
# Capacity dial (#371 T7, #372 T8) — how hard the cold path may push the host
# ---------------------------------------------------------------------------

CapacityPreset = Literal["eco", "balanced", "full", "custom"]

# One row per preset; "custom" keeps whatever the fields say. Editing a field
# in the Settings tab sets preset="custom" (the frontend adds it to the patch).
CAPACITY_PRESETS: dict[str, dict[str, int]] = {
    "eco": {
        "analytics_interval_min": 180, "training_window_days": 60, "thread_cap": 1,
        "pca_snapshot_interval_min": 120, "rollup_interval_s": 600,
        "strikes_per_side": 12, "max_concurrent_scans": 1,
    },
    "balanced": {
        "analytics_interval_min": 60, "training_window_days": 90, "thread_cap": 1,
        "pca_snapshot_interval_min": 60, "rollup_interval_s": 300,
        "strikes_per_side": 18, "max_concurrent_scans": 1,
    },
    "full": {
        "analytics_interval_min": 30, "training_window_days": 180, "thread_cap": 2,
        "pca_snapshot_interval_min": 30, "rollup_interval_s": 120,
        "strikes_per_side": 24, "max_concurrent_scans": 2,
    },
}


class CapacityConfig(BaseModel):
    """The capacity dial: cadence, window, thread cap and chain-scan width of
    the cold path, hot-reloaded over ``config:changed`` (#371 / #372).

    The analytics engine reads ``analytics_interval_min``,
    ``training_window_days``, ``thread_cap`` (BLAS / scikit-learn threads via
    ``threadpoolctl``), ``pca_snapshot_interval_min`` and ``rollup_interval_s``
    at the start of each cycle; the vol engine reads ``strikes_per_side`` and
    ``max_concurrent_scans`` on every chain fetch (wing coverage against IB
    Gateway load: ``docs/vol-modeling/volatility-surface.md``).
    """

    model_config = ConfigDict(extra="ignore")

    preset: CapacityPreset = "balanced"
    analytics_interval_min: int = Field(default=60, ge=5, le=1440)
    training_window_days: int = Field(default=90, ge=14, le=365)
    thread_cap: int = Field(default=1, ge=1, le=8)
    pca_snapshot_interval_min: int = Field(default=60, ge=1, le=1440)
    rollup_interval_s: int = Field(default=300, ge=30, le=3600)
    strikes_per_side: int = Field(default=18, ge=6, le=40)
    max_concurrent_scans: int = Field(default=1, ge=1, le=4)

    @model_validator(mode="before")
    @classmethod
    def _preset_fills_the_fields(cls, data: object) -> object:
        """A named preset wins over the fields it defines, so choosing "eco"
        is enough to get eco everywhere; "custom" leaves the fields alone."""
        if isinstance(data, dict):
            preset = data.get("preset", "balanced")
            if preset in CAPACITY_PRESETS:
                return {**data, **CAPACITY_PRESETS[preset]}
        return data


# ---------------------------------------------------------------------------
# P5 — Delta hedge
# ---------------------------------------------------------------------------


class DeltaHedgeConfig(BaseModel):
    """Delta hedging behavior : static / threshold / scheduled."""

    model_config = ConfigDict(extra="ignore")

    mode: Literal["static", "threshold", "scheduled"] = "threshold"
    threshold_delta: float = Field(default=0.05, ge=0.01, le=0.5)
    scheduled_interval_minutes: int = Field(default=60, ge=5, le=1440)


# ---------------------------------------------------------------------------
# P5.1 — Trade structure mapping (signal -> structure factory)
# ---------------------------------------------------------------------------

StructureKind = Literal[
    "straddle_atm",
    "calendar_spread",
    "risk_reversal_25d",
    "butterfly_25d",
]


class TradeStructuresConfig(BaseModel):
    """Which structure is generated for each signal origin."""

    model_config = ConfigDict(extra="ignore")

    pc1_structure: StructureKind = "straddle_atm"
    pc2_structure: StructureKind = "calendar_spread"
    pc3_skew_structure: StructureKind = "risk_reversal_25d"
    pc3_convex_structure: StructureKind = "butterfly_25d"
    default_tenor_days: int = Field(default=90, ge=7, le=365)


# ---------------------------------------------------------------------------
# Root config — the single object written to / read from the DB
# ---------------------------------------------------------------------------


class VolTradingConfig(BaseModel):
    """Root config persisted as JSONB in the ``vol_config`` table.

    Adding a new tunable parameter is a 2-step operation :
      1. add the field to the relevant section below (or create a new
         section if no existing one fits).
      2. reference ``get_current_config().section.field`` from the
         consuming service code.

    The admin UI picks up the new field automatically because RJSF
    generates the form from this schema's JSON Schema export.
    """

    model_config = ConfigDict(extra="ignore")

    regime: RegimeConfig = Field(default_factory=RegimeConfig)
    signal: SignalConfig = Field(default_factory=SignalConfig)
    sizing: SizingConfig = Field(default_factory=SizingConfig)
    exit_rules: ExitRulesConfig = Field(default_factory=ExitRulesConfig)
    surface: SurfaceConfig = Field(default_factory=SurfaceConfig)
    calibration: CalibrationConfig = Field(default_factory=CalibrationConfig)
    delta_hedge: DeltaHedgeConfig = Field(default_factory=DeltaHedgeConfig)
    structures: TradeStructuresConfig = Field(default_factory=TradeStructuresConfig)
    capacity: CapacityConfig = Field(default_factory=CapacityConfig)
