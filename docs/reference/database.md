# Database

Persistence is PostgreSQL 16, accessed through SQLAlchemy 2 async. Every table maps
to an ORM class in [`src/persistence/models.py`](../../src/persistence/models.py) on a
single declarative `Base`, so Alembic can diff them together. The classes group into
four domains: **Trading**, **Vol & analytics**, **Regime & PCA**, and **Config**.

![ER of the core trading tables](../diagrams/database-er.svg)

## Trading

The order-to-position pipeline and the book. A `trade_structure` is one multi-leg
trade; each `trade_order` is a leg; `trade_fill` is one execution event.
`leg_position` is the authoritative book (a signed fold of a leg's fills), while
`open_position` is demoted to a reconciliation mirror of the netted IB book.

| Class | Table | Role |
|---|---|---|
| `TradePreviewRow` | `trade_preview` | armed-trade audit row (checks, expiry, state) |
| `TradeStructure` | `trade_structure` | multi-leg trade + state machine |
| `StructureOrder` | `trade_order` | one leg (entry / closing / unwind / hedge) |
| `StructureFill` | `trade_fill` | one execution event on a leg |
| `LegPosition` | `leg_position` | forward per-leg book (`open_qty`, `reserved_qty`) |
| `ReconciliationBreak` | `reconciliation_break` | materialised book vs IB-mirror gap |
| `BookedPosition` | `booked_position` | trade-level entity: entry cost, state, P&L |
| `BookedPositionMetricHistory` | `booked_position_metric_history` | per-cycle MTM + signal tracking |
| `OpenPosition` | `open_position` | live IB book mirror (one row per contract) |
| `OpenPositionHistory` | `open_position_history` | per-cycle greeks/pnl/iv per leg; no FK to the mirror since migration 058, so a close keeps the leg's history (#330) |
| `HedgeOrder` | `hedge_order` | delta-rebalancing future order |
| `ExitAlert` | `exit_alert` | one exit-rule trigger |
| `Package` | `package` | optional grouping of several trades |
| `TradeEvent` | `trade_event` | unified append-only event journal |
| `AccountHistory` | `account_history` | IB account snapshot (NetLiq, margin, cushion) |
| `IbConnectionState` | `runtime_ib_session` | singleton broker connectivity row |
| `BookStateSnapshot` | `book_state_snapshot_history` | aggregated book greeks + exposure |
| `PortfolioDaily` | `portfolio_daily` | one row per UTC day: net-liq open/close, MTM, realised (analytics engine, every 5 min; #368) |
| `PnlAttributionLatest` | `pnl_attribution_latest` | per-position P&L attribution per lookback window (analytics engine; the api reads one row) |

## Vol & analytics

| Class | Table | Role |
|---|---|---|
| `VolSurface` | `vol_surface_history` | fitted surface snapshot (JSONB `surface_data`) |
| `FeatureHistory` | `feature_history` | wide-format feature timeseries (ATM IVs, RV, slope, z-scores) |
| `Event` | `event_calendar` | economic calendar (dedup by `event_hash`) |

## Regime & PCA

| Class | Table | Role |
|---|---|---|
| `RegimeSnapshot` | `regime_snapshot_history` | per-cycle regime label, its features and the event dampener |
| `SurfaceSnapshotHourly` | `pca_surface_snapshot_history` | 30-dim snapshot (6 tenors × 5 deltas) for the PCA fit |
| `PcaModel` | `pca_model` | versioned PCA (means/stds/loadings/eigenvalues as JSONB) |
| `PcaSignal` | `pca_signal_history` | one row per PC per cycle (raw/z score, label, actionable) |

`SurfaceSnapshotHourly` declares its 30 IV columns (`iv_{tenor}_{delta}`) dynamically
from the `_TENORS × _DELTAS` grid.

## Config

| Class | Table | Role |
|---|---|---|
| `VolConfig` | `config_vol_engine` | append-only versioned vol config |
| `AppConfigScalar` | `config_scalar` | scalar params by `namespace` (`risk`, `delta_hedge`) |
| `ExitRulesConfig` | `config_exit_rules` | hot-reloadable exit-rule params |

## VolConfig versioning

`VolConfig` is **append-only and versioned**. Its primary key is `version` (an int);
every `PUT /api/v1/admin/config` inserts a new row with the next version, and the
latest row is the source of truth. Older rows provide the audit trail, revert, and
backtest reproducibility (a backtest can pin `config_version=N` to replay that
config). The config body is stored as JSONB, so adding a Pydantic field needs no
migration. On write, the admin endpoint publishes the new version number on the
`config:changed` Redis channel and the engines hot-reload without a restart.

## Numeric policy (#326)

| Kind of value | Column type | Python side |
|---|---|---|
| USD amounts: premium, commission, slippage, cost, realised / unrealised P&L | `NUMERIC(15, 2)` | `MoneyNumeric` → bound from float / Decimal, read back as float |
| prices, strikes, spots, forwards, fill prices | `NUMERIC(18, 8)` | same decorator (`Price`) |
| IVs in percent | `NUMERIC(10, 4)` | same decorator (`Pct`) |
| ledger tables (`account_history`, `open_position*`) | `Numeric`, read as `Decimal` | unchanged: these feed sums and are converted at the serialiser |
| money, spot and vol in `booked_position_metric_history`, `runtime_ib_session`, `book_state_snapshot_history` | `NUMERIC` through `Money` / `Price` / `Pct` (migration 076) | read back as float; their greeks stay `Float` |
| risk metrics that are not money (greeks, thresholds, z-scores, ratios) | `Float` | plain floats |

Why both: the ledger code already handles `Decimal`; the execution code and
every JSON payload expect floats, so the execution tables get exactness in
the database without a Decimal migration of the call sites. Migration 061
converted the execution money columns; a new money column uses `Money` /
`Price` / `Pct`, never `Float`.

Timestamps are timezone-aware everywhere: `DateTime(timezone=True)` on
every column and ruff's `DTZ` rules reject a naive `datetime.now()`,
`utcnow()`, `date.today()` or a `strptime` without a zone.

## Migrations

Schema changes are Alembic revisions under `src/persistence/migrations/versions/`
(50+ revisions). Apply the chain with:

```bash
docker compose exec api alembic -c src/persistence/alembic.ini upgrade head
docker compose exec api alembic -c src/persistence/alembic.ini revision --autogenerate -m "<msg>"
```

Table renames and column folds are threaded through the revisions (the docstrings in
`models.py` cite the migration that introduced each change — e.g. `open_position`
was renamed from `position` in migration 033, and the scalar config tables were
unified in migration 037). The `/dev` console renders both the ORM-vs-DB drift and
the live migration chain.

## Related

- [backend.md](../contributing/code-layout.md) — the `persistence` adapter and its contracts.
- [data-flow.md](../flows/data-flow.md) — how rows get written by db-writer and the engines.

## Append-only tables

`config_vol_engine` (the versioned `VolTradingConfig`) is append-only by
contract and, since migration 062 (#329), by the database: a `BEFORE UPDATE OR
DELETE` trigger refuses both with an `integrity_constraint_violation`, whatever
the role. A revert is a new row. Backtests pin `config_version=N` and the
Settings tab's history pane read a history nothing can rewrite.

## Write-side hygiene (#373)

| | Before | Since #373 |
|---|---|---|
| `open_position_history` cadence | one row per open position every 30 s, moved or not | the persist pass runs every 60 s; a row is written only when the position's greeks or P&L moved beyond `core/risk/history_policy.py`'s thresholds (1 % relative with a $1 floor on delta / gamma / vega / theta, $1 on P&L, 0.05 vol pt on IV) or when its last row is older than 15 min. The live row on `open_position` is still updated every pass. |
| retention | at engine start, then every N cycles, one DELETE per table | once a night at 02:30 UTC (after the IB Gateway restart, before London), in 50 k-row batches, each its own short transaction (`persistence/retention.py`), so no hot read waits behind the delete |
| what is pruned | `open_position_history`, `account_history`, `vol_surface_history`, `pca_signal_history`: rows older than 90 days | since 2026-12-03 also `booked_position_metric_history` and `exit_alert`, for positions that are no longer open (a live position keeps its whole timeline). Every other table that only grows is listed with its reason in `KEPT_FOR_EVER` (`persistence/retention.py`): the model inputs, the audit trails, the daily series. A test fails when a new history table is in neither list |
| autovacuum | defaults (20 % of the table) | migration 063: `autovacuum_vacuum_scale_factor 0.02`, `analyze 0.01`, `cost_delay 2 ms` on `open_position_history` and `booked_position_metric_history` |
| server memory | image defaults (128 MB buffers, 4 GB cache assumption) | `shared_buffers 128MB`, `effective_cache_size 768MB`, `work_mem 8MB`, `maintenance_work_mem 64MB`, `autovacuum_naptime 30s` for the 512 MB container on the 3.8 GB host (compose `command`) |

Acceptance: history row growth halves on a quiet book (measured as rows per
position per day in `open_position_history`) and the nightly prune finishes
in minutes with no p95 regression on the Desk fluidity panel.
