"""Redis key name templates for the live-state cache.

Every string follows the spec in ``09-redis.md``. Templates that include
``{symbol}`` or ``{engine_name}`` are meant to be used with
``.format()``. Other keys are already final.

Usage :

    from bus import keys
    await redis.set(keys.LATEST_SPOT.format(symbol="EURUSD"), "1.0857", ex=keys.TTL_SPOT)
    await redis.set(keys.LATEST_GREEKS_PORTFOLIO, payload, ex=keys.TTL_GREEKS)

The TTL constants live in this module too because each key has a
prescribed expiration in the architecture doc — storing them together
with the key itself keeps the prescription local and obvious.
"""

from __future__ import annotations

# --- keys --------------------------------------------------------------------

# Per-symbol live quotes (Market Data Engine → everyone)
LATEST_SPOT: str = "latest_spot:{symbol}"
LATEST_BID: str = "latest_bid:{symbol}"
LATEST_ASK: str = "latest_ask:{symbol}"

# Per-symbol vol snapshot (Vol Engine → Risk Engine, FastAPI)
LATEST_VOL_SURFACE: str = "latest_vol_surface:{symbol}"
LATEST_SIGNALS: str = "latest_signals:{symbol}"

# Analytics engine → Vol Engine (model serving : train centrally, infer at edge)
# LATEST_REGIME_MODEL : serialized GMM (means/covariances/weights/precisions_
#   cholesky + component→label) the vol-engine deserializes to run infer_proba
#   per cycle on the live obs (shadow probas).
# LATEST_PC3_HISTORY  : the PC3 skew/convex rolling arrays (≤200 each) the
#   vol-engine z-scores the live snapshot against.
LATEST_REGIME_MODEL: str = "analytics:regime_model:{symbol}"
LATEST_PC3_HISTORY: str = "analytics:pc3_history:{symbol}"

# Portfolio-level aggregates (Risk Engine → FastAPI)
# No ``{symbol}`` : greeks and PnL are computed across the whole book.
LATEST_GREEKS_PORTFOLIO: str = "latest_greeks:portfolio"
LATEST_PNL_CURVE: str = "latest_pnl_curve"

# Account snapshot (Market Data → FastAPI)
ACCOUNT_SNAPSHOT: str = "account_snapshot"

# Historical OHLC bars per symbol+timeframe (Market Data → FastAPI ticker).
# Value = JSON list of {t, o, h, l, c}. Broker-backed cache, refreshed on a timer.
BARS: str = "bars:{symbol}:{timeframe}"

# Market open/closed state per symbol (Market Data → everyone)
MARKET_STATUS: str = "market_status:{symbol}"

# Per-engine liveness (each engine writes its own key → monitoring)
HEARTBEAT: str = "heartbeat:{engine_name}"

# Execution-engine mark hashes (position_sync → api /positions): one field per
# open position id, pruned to the open set each sync (#327).
CONTRACT_MARKS: str = "contract_marks:{symbol}"
OPTION_MARKS: str = "option_marks:{symbol}"
UNREALIZED_PNL: str = "unrealized_pnl:{symbol}"

# Vol-engine cycle progress (hash: stage / task / completed) for the dev panel.
CYCLE_PROGRESS: str = "cycle_progress:{engine_name}"


# --- TTL policy (seconds) ----------------------------------------------------

# Short TTL : data is refreshed many times per TTL window. If a producer
# dies, consumers see a stale/missing key within 30s and can flag an issue.
TTL_SPOT: int = 30
TTL_BID_ASK: int = 30
TTL_GREEKS: int = 30
# 300s = above the cycle of the slowest engine (vol-engine, 180s) plus
# compute margin (~5s GARCH/SVI/SSVI). All compose healthchecks are
# age-based (they compute `now - parse(ts)`) so bumping the TTL does not
# slow down detection of the fast engines (risk HC < 30s, market-data
# < 60s) — the age will speak long before the key expires. Without this,
# vol-engine lost its heartbeat key for 150s/180s between 2 cycles.
TTL_HEARTBEAT: int = 300

# Medium TTL : refreshed every 10s to 60s — 60s ceiling matches the
# snapshot cadence and leaves a 6× margin.
TTL_ACCOUNT: int = 60
# Mark hashes and the cycle-progress hash: one position sync / vol cycle
# refreshes them; 600 s rides out an engine restart.
TTL_MARKS: int = 600
# Each mark hash carries the time it was written, in this field, and a reader
# ignores a hash older than MARKS_MAX_AGE_S. The TTL alone let a stalled
# execution engine serve ten-minute-old marks as current (audit 05, DI-15);
# the sync writes every second, so a minute without one means it is stalled.
MARKS_AS_OF_FIELD: str = "_as_of"
MARKS_MAX_AGE_S: float = 60.0
TTL_CYCLE_PROGRESS: int = 600

# Long TTL : vol scan runs every ~3 minutes ; keep the surface valid for
# 10 minutes so a skipped or slow scan does not blank the UI.
TTL_VOL_SURFACE: int = 600
TTL_SIGNALS: int = 600

# Analytics runs hourly (ANALYTICS_INTERVAL_MIN=60). 2h TTL survives one skipped
# or slow run without blanking the vol-engine's shadow probas / PC3 z-scores.
TTL_ANALYTICS: int = 2 * 60 * 60

# Bars are a broker-backed cache refreshed every ~15 min; 6h TTL keeps the
# chart populated through a missed refresh / brief engine restart.
TTL_BARS: int = 6 * 60 * 60

# Semi-static : market_status rarely flips, 5 min refresh is fine.
TTL_MARKET_STATUS: int = 300

# Same as greeks — refreshed every risk cycle.
TTL_PNL_CURVE: int = 30


# --- canonical engine names (used to format HEARTBEAT) ----------------------

ENGINE_MARKET_DATA: str = "market_data"
ENGINE_VOL: str = "vol_engine"
ENGINE_RISK: str = "risk_engine"
ENGINE_DB_WRITER: str = "db_writer"
ENGINE_ANALYTICS: str = "analytics_engine"
ENGINE_EXECUTION: str = "execution"
