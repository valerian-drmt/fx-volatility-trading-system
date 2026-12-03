# From PC signal to structure

The vol surface is decomposed by PCA into three principal components; each PC's
z-score is a tradable signal, and each maps to exactly one canonical structure.
The map lives in `signal_to_structure()` in
[`src/core/structures.py`](../../src/core/structures.py);
the per-PC structure choice and the thresholds are constants in the code, not
settings (see below).

See [vol-modeling/pca-signals.md](../vol-modeling/pca-signals.md) for how the PCs
and z-scores are computed, and [structures.md](structures.md) for the structures.

## The mapping

| PC | `pc_label` | Surface meaning | Structure | View |
|---|---|---|---|---|
| PC1 | `level` | parallel shift of the whole surface | `StraddleATM` | vol level |
| PC2 | `term_slope` | near-vs-far term structure | `CalendarSpread(near="1M", far=tenor)` | term slope |
| PC3 | `skew` | 25Δ put−call asymmetry | `RiskReversal25d` | skew |
| PC3 | `smile` | wing-vs-body curvature | `Butterfly25d` | convexity |

```python
side: Side = "SELL" if direction == "EXPENSIVE" else "BUY"
if pc_label == "level":       return StraddleATM(tenor=tenor, side=side)
if pc_label == "term_slope":  return CalendarSpread(tenor_near="1M", tenor_far=tenor, side=side)
if pc_label == "smile":       return Butterfly25d(tenor=tenor, side=side)
if pc_label == "skew":        return RiskReversal25d(tenor=tenor,
                                  direction="LONG_CALL" if side == "BUY" else "LONG_PUT")
```

The map is a reference, not a pipeline step: `POST /trade/preview` does not
call `signal_to_structure()`. Signal-driven auto-structuring was removed; the
trader reads the z-scores and composes the position (free legs or a named
template), and the preview runs with `mode = "manual"`.

## Direction: cheap vs expensive

`direction` carries the sign of the trade. `"CHEAP"` (default) → `BUY` the
structure (long the factor); `"EXPENSIVE"` → `SELL`. For the risk reversal the
sign instead picks the leg orientation (`LONG_CALL` vs `LONG_PUT`); for the
calendar the sign of the PC2 z-score drives which tenor is near vs far.

## Thresholds: when a signal reads as strong

A raw z-score is turned into a badge by `THRESHOLDS` in
[`src/core/vol/pca_engine.py`](../../src/core/vol/pca_engine.py):

| Band | Absolute z-score from |
|---|---|
| weak | 1.0 |
| moderate | 1.5 |
| strong | 2.0 |
| extreme | 3.0 |

The structure each PC maps to is fixed in `signal_to_structure()` (level to
an ATM straddle, term slope to a calendar, smile to a 25-delta butterfly,
skew to a 25-delta risk reversal), with the 3M tenor by default.

These are constants. Until 2026-12-03 the Settings screen showed a
`SignalConfig` and a `TradeStructuresConfig` with the same numbers, which no
code read: changing them changed nothing. They were removed
(`src/core/config/vol_params.py` says what a setting must do to exist).

## Regime gate and sizing

The GMM regime modulates the raw signal before it sizes a trade
(see [vol-modeling/regime.md](../vol-modeling/regime.md)); its multipliers
and the event horizon are constants of the regime engine, not settings.

The preview
sizes with `compute_sizing` in `core/trade_preview.py`
(`base × z_factor × book_penalty × event_dampener × regime_mult`), and in the
manual mode it always runs today the trader's `qty` overrides the result.
The regime acts on the limits instead: `apply_regime_to_limits` scales
`max_book_vega_usd` and `max_loss_per_trade_pct` by 0.7 in `stressed` and 0 in
`pre_event`.

## From a reading to a submitted trade

The arm step builds, prices and checks the preview; the submit step re-checks
it and runs the fail-closed pre-trade gate before any order reaches
[execution](../execution/oms.md).

![The preview arms on five pre-submit checks; the submit takes a lock, revalidates, and passes the pre-trade gate before any order exists](../diagrams/signal-to-submit-sequence.svg)

Two of the five pre-submit checks never refuse today: `no_arb_violation_on_legs`
and `minimum_liquidity` get constant inputs (`has_arb_violation=False`,
`min_quoted_size=99`), and `signal_still_actionable` sees `armed_z = current_z
= 2.0` on a manual preview. The checks that can block an armed preview are
`regime_not_pre_event` and `vega_under_book_limit`; everything else is caught
at submit by `revalidate_preview` and `run_pretrade_gate`
(see [risk.md](risk.md)).
