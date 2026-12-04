# A fill becomes P&L

**Up:** [the map](../README.md) · [flows](README.md)

How does a trade become a position with greeks and a profit or a loss?

![A fill from IB is written by the execution engine, the position sync mirrors the broker's holdings, the risk engine values each position, the analytics engine rolls the numbers up and the api serves them to the desk](../diagrams/flow-fill-to-pnl.svg)

## The steps

| # | Where | What happens | How often |
|---|---|---|---|
| 1 | [execution-engine](../components/execution-engine.md) | The broker reports a fill; the fill row is written and the order's state moves. | on the event |
| 2 | [postgres](../components/postgres.md) | The order, the fill and the booked position of the trade are stored. | same transaction |
| 3 | execution-engine, position sync | The broker's holdings are mirrored into `open_position`; account and marks go to Redis. | every sync |
| 4 | [risk-engine](../components/risk-engine.md) | Each open position is repriced: greeks and P&L written on its row, history every minute. | every 5 s |
| 5 | [analytics-engine](../components/analytics-engine.md) | Daily P&L and P&L attribution are rolled up. | every 5 minutes |
| 6 | [api](../components/api.md), [frontend](../components/frontend.md) | Portfolio and Risk views read the rows and the rollups. | on each update |

## Two books, on purpose

- **Open positions** are what the broker says we hold. Risk is computed on these.
- **Booked positions** are what the desk recorded for each trade: its legs,
  its entry, its lifecycle.

A background check compares the two every minute; a difference that stays
is a "break" and raises an alert. Which screen reads which table:
[position figures](../reference/position-figures.md).

## What can stop it

- **The fill never arrives.** The order stays "submitted": [an order is stuck](../operations/runbooks.md#6-an-order-is-stuck).
- **No price for a position.** No volatility for its strike: it is listed as
  unpriced, and left out of the totals with its reason.
- **Old numbers.** If the risk engine is behind, the desk's badges say so and
  the pre-trade gate refuses new orders.

## Go deeper

- What each number means and its unit: [units](../reference/units.md), [risk and VaR](../concepts/risk-and-var.md).
- The pricing kernel: [pricing](../concepts/pricing.md).
