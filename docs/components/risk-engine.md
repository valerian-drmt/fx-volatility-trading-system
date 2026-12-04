# risk-engine

**Up:** [the map](../README.md) · [components](README.md)

## What it does

Every five seconds it reprices every open position at the current spot and
volatility, and writes its greeks and its P&L. The desk's Risk and Portfolio
views, the VaR and the pre-trade gate all read what this engine wrote.

![The risk-engine reads the spot and the surface from Redis and the open positions from Postgres, writes greeks and history to Postgres and the book's totals to Redis](../diagrams/component-risk-engine.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| [Redis](redis.md) | reads `latest_spot`, `latest_vol_surface` | the two market inputs of a price |
| [Postgres](postgres.md) | reads `open_position` | the book, as the broker reports it |
| [Postgres](postgres.md) | writes greeks on `open_position`, a row of `open_position_history` every minute | the live numbers and their history |
| [Redis](redis.md) | sets `latest_greeks:portfolio`, publishes `risk_update` | the book's totals, and the signal the desk refreshes on |
| [IB gateway](ib-gateway.md) | IB client 3 | marks |

Where its numbers go next: [from a fill to the P&L](../flows/fill-to-pnl.md).
What the numbers mean: [risk and VaR](../concepts/risk-and-var.md),
[units](../reference/units.md), [pricing](../concepts/pricing.md).

## Settings

- One cycle every 5 s while the market trades, every 15 s when it is closed.
- History rows are written every 12 cycles (one minute).
- Once a day (02:30 UTC) it prunes its history tables to 90 days.

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| Greeks or P&L frozen on the desk | cycles skipped: no spot, or no surface yet | fix [market-data](market-data-engine.md) or [vol-engine](vol-engine.md) first |
| A position listed as "unpriced" | no volatility for its strike, or a symbol the parser does not know | the list on the Risk view names the row and the reason |
| Orders refused: "risk numbers too old" | the gate reads the age of `latest_greeks:portfolio` | this engine is behind; alert `EngineCycleStalled` |
| Alert `HistoryPruneFailing` | a nightly prune failed, the table keeps growing | [alerting](../operations/alerting.md) |

## Where the code is

`src/engines/risk/engine.py`. The pricing kernel is `src/core/pricing/bs.py`,
the scaling of each greek `src/core/risk/greek_scaling.py`, the pruning
`src/persistence/retention.py`.
