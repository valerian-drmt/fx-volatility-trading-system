# vol-engine

**Up:** [the map](../README.md) · [components](README.md)

## What it does

Every three minutes it turns the option quotes of the market into what the
desk trades on: a volatility surface (6 tenors by 5 strikes), a fair
volatility to compare it with, and the signals that say where the surface is
rich or cheap.

![The vol-engine reads the spot and the PC3 history from Redis and the option chain from the IB gateway, and writes the surface to Redis and its history through the db-writer](../diagrams/component-vol-engine.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| [redis](redis.md) | reads `latest_spot` | no spot, no cycle |
| [ib-gateway](ib-gateway.md) | IB client 2 | the EUR/USD option chain and the price history |
| [analytics-engine](analytics-engine.md) | reads the PC3 history from Redis | computed hourly there, the live surface is z-scored against it here |
| [redis](redis.md) | sets `latest_vol_surface` (10 min life), publishes `vol_update` | the risk engine and the api read it |
| [db-writer](db-writer.md) | publishes `db_events` | four history tables: surface, features, regime, signals |

What happens inside a cycle, step by step: [from a quote to a signal](../flows/tick-to-signal.md).
The models: [volatility surface](../concepts/volatility-surface.md),
[forecasting](../concepts/forecasting.md), [PCA signals](../concepts/pca-signals.md),
[regime](../concepts/regime.md).

## Settings

- The cycle is three minutes, fixed: the engine works, then sleeps until the
  next deadline.
- Signal thresholds and model choices are trading settings, changed from the
  desk: [a setting reaches every engine](../flows/config-change.md).

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| The surface on the desk has an old timestamp | cycles are failing or skipped (no spot, no option quotes) | alert `EngineCycleStalled`; [symptoms](../operations/symptoms.md) |
| "Closed market" banner with the last surface | the market is closed: the last complete grid is served | nothing to do |
| Orders refused for a stale surface | the pre-trade gate will not price on an old surface | wait for a cycle, or fix the engine |
| Out of memory, restart loop | the model libraries are the heaviest of the engines | alert `ContainerCrashLoop`; [alerting](../operations/alerting.md) |

## Where the code is

`src/engines/vol/`: `engine.py` (the cycle), `chain_fetcher.py` (the option
chain), `historical_fetcher.py`. The maths is pure code under `src/core/vol/`.
