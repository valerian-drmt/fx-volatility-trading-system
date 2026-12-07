# analytics-engine

**Up:** [the map](../README.md) · [components](README.md)

## What it does

It runs the work that is heavy and not urgent, so the engines on the trading
path never wait for it. Hourly: a snapshot of the surface for the PCA and
the history of the third PCA mode. Every five
minutes: the portfolio rollups the desk reads (daily P&L, P&L attribution).

![The analytics-engine reads the surface from Redis and history from Postgres, and produces the PCA snapshot, the PC3 history and the portfolio rollups](../diagrams/component-analytics-engine.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| [redis](redis.md) | reads `latest_vol_surface` | the surface to snapshot |
| [postgres](postgres.md) | reads the PCA snapshots and the account history | the last 200 snapshots for the PC3 history; account history for the rollups |
| [db-writer](db-writer.md) | publishes `db_events` | the hourly PCA surface snapshot |
| [redis](redis.md) | stores the PC3 history (`analytics:pc3_history`) | the [vol-engine](vol-engine.md) z-scores the live surface against it |
| [postgres](postgres.md) | writes `portfolio_daily`, `pnl_attribution_latest` | the api serves them instead of computing per request |

It has no broker session. Why it exists as a separate engine:
[hot and cold paths](../decisions/hot-and-cold-paths.md).

## Settings

- The model cycle is hourly, the rollup cycle every 5 minutes.
- Its heartbeat is separate from its work (every 60 s), so the container
  reads healthy between two hourly cycles.

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| The P&L attribution or the daily P&L is behind | the rollup loop is failing | the engine's logs; alert `EngineCycleStalled` |

Each step is isolated: one that fails does not stop the others.

## Where the code is

`src/engines/analytics/engine.py`; the rollups are `src/persistence/rollups.py`.
