# Regime detection — a threshold rule on [vol_level, vol_of_vol, term_slope]

Every signal the desk generates is gated by a market regime. Three regimes —
**calm**, **stressed**, **pre_event** — are inferred from three volatility
features, and the regime decides both *whether* a signal may trade and *how big*.
This doc covers the feature construction, the classifier (a threshold rule)
and the gate that maps a regime to a size multiplier.

Code: [`core/vol/regime_engine.py`](../../src/core/vol/regime_engine.py),
`detect_regime` in [`core/vol/vrp.py`](../../src/core/vol/vrp.py). The vol-engine
(`_compute_regime`) supplies history and persists the snapshot.

## 1. The three features

`compute_regime_snapshot` builds them from the surface + `feature_history`:

| Feature | Definition |
|---------|------------|
| `vol_level` | ATM IV at 3M (percent) |
| `vol_of_vol` | std of the last 30 days of 3M ATM IV from `feature_history` (needs ≥ 20 obs, else `None`) |
| `term_slope` | `iv_atm_6m − iv_atm_1m` (percent) |

Each feature is z-scored against a 90-day rolling history via
`compute_rolling_zscore`, which **refuses to score below `MIN_OBS_ZSCORE = 30`**
observations — with `N < 30` the sample σ̂ has > 50 % sampling variance and any
`|z| > 2` is trivially obtained, so the panel stays grey for the first ~90 minutes
of engine uptime rather than raising meaningless alerts.

## 2. The classifier — the threshold rule

`detect_regime(vol_level_pct, vol_of_vol_pct, term_slope_pct)` is the only
classifier (`method = "threshold_heuristic"`):

```python
if vol_level_pct > 10.0:  return "stressed"   # sustained high IV
if vol_of_vol_pct > 1.0:  return "stressed"   # extreme jumpiness
if vol_of_vol_pct > 0.4:  return "pre_event"  # surface instability, no sustained level
return "calm"
```

`term_slope` is accepted but currently unused in classification (reserved for a
future term-structure regime). Any `None` feature is ignored; the default is
`calm`.

Until 2026-12-07 a 3-component Gaussian mixture ran in shadow beside this
rule: the analytics engine fitted it hourly and the vol engine stored its
probabilities in `regime_snapshot_history.p_calm / p_stressed / p_pre_event`.
It was never promoted (trained on a calm-only window, its components did not
correspond to real regimes) and nothing read its output, so it was removed
with its columns (migration 080).

## 3. The gate — regime to size multiplier

`gate_decision(label, event_dampener, history_labels)` is the final authorization,
and it enforces **stability first**:

```python
recent = history_labels[:STABILITY_CYCLES]        # last 3 labels
if len(recent) < 3 or any(x != label for x in recent):
    return (False, "regime_unstable", 0.0)        # regime must hold 3 cycles
if event_dampener:  return (True,  "event_dampener_active", 0.5)
if label == "pre_event": return (False, "regime_pre_event", 0.0)
if label == "stressed":  return (True,  "regime_stressed",  0.7)
if label == "calm":      return (True,  "regime_calm",      1.0)
```

The rules are tested in that order, so the event dampener wins over the label:
a held `pre_event` label with an event inside 5 days returns
`(True, "event_dampener_active", 0.5)`. The decision table is:

| Condition | Authorized | size_mult |
|-----------|-----------|-----------|
| regime changed within last 3 cycles | no | 0.0 |
| event dampener active | yes | 0.5 |
| pre_event | no | 0.0 |
| stressed | yes | 0.7 |
| calm | yes | 1.0 |

![The regime label is recomputed from scratch every cycle; only the gate remembers three cycles](../diagrams/regime-state-machine.svg)

The label itself has no memory: `detect_regime` runs on each vol-engine cycle
(180 s) and any label can follow any other. The three-cycle memory lives in
`gate_decision`, which reads the current label plus the two before it. Its
result is served by `GET /regime/state` and logged by the vol engine; the
trade preview does not call it (it refuses `pre_event` through its own
`regime_not_pre_event` check; the regime scales no limit).

## 4. Event dampener

When a high-impact EU/US macro event (from the events pipeline) is closer than
`EVENT_DAMPENER_DAYS = 5`, `event_dampener` is set. It halves sizing (`0.5`) even
in a calm regime — the desk trims exposure into scheduled volatility rather than
blocking outright.

## How regime gates the desk

- **Sizing** — the gate `size_mult` is published for the desk; the trade
  preview does not apply it (see the gate section above).
- **Fair value** — `detect_regime` also selects the [VRP bucket](forecasting.md)
  in `build_fair_q`, so the regime shifts the fair smile itself (a stressed regime
  widens the expected IV−RV premium).
- **Persistence** — the 3-cycle stability rule means a single anomalous cycle
  never flips the published gate into or out of authorization (the label
  shown next to it can still change every cycle).

## See also

- [PCA signals](pca-signals.md) — signals the gate authorizes and sizes
- [Forecasting](forecasting.md) — the VRP table the regime indexes
- [Volatility surface](volatility-surface.md) — source of the ATM IV features
