# Glossary

**Up:** [the map](../README.md)

The words used across these docs, in plain terms. Each links to where it is
explained in full.

## The market

| Word | Meaning |
|---|---|
| Spot | The current EUR/USD price. Kept alive by the [market-data](../components/market-data.md). |
| Option | The right to buy (call) or sell (put) at a set price (the strike) on a set date (the expiry). |
| FOP | Futures option: the options traded here are options on the EUR/USD future, listed on an exchange. |
| Tenor | How far away the expiry is: 1M, 2M ... 6M. |
| Implied volatility (IV) | The volatility that makes a pricing model return the option's market price. The market's own estimate of future movement. |
| Delta pillar | A standard strike, named by its delta: 10-delta put, 25-delta put, at-the-money, 25-delta call, 10-delta call. |
| Paper account | A broker account with simulated money. The only kind this system has run on. |

## The models

| Word | Meaning | More |
|---|---|---|
| Volatility surface | IV for every tenor and every pillar: here 6 tenors by 5 pillars, 30 points. | [volatility surface](../concepts/volatility-surface.md) |
| Smile | One tenor's slice of the surface: IV across strikes. | same |
| Realised volatility | How much the price actually moved. | [forecasting](../concepts/forecasting.md) |
| Fair vol | What IV "should" be, from realised volatility plus the usual premium of implied over realised. | same |
| PCA modes | Three shapes that explain most surface moves: level, slope, curvature. | [PCA signals](../concepts/pca-signals.md) |
| z-score | How unusual a value is, in standard deviations from its own history. A signal is a large z-score. | same |
| Regime | The state of the market (calm, stressed...), found by a statistical model. | [regime](../concepts/regime.md) |

## Risk

| Word | Meaning | More |
|---|---|---|
| Greeks | How a position's value moves: delta (with spot), gamma (delta's own change), vega (with IV), theta (with time). | [units](../reference/units.md) |
| VaR | A loss the book should not exceed on most days (95 % or 99 %). | [risk and VaR](../concepts/risk-and-var.md) |
| Structure | Several options traded as one idea: straddle, strangle, risk reversal, butterfly, calendar. | [structures](../concepts/structures.md) |

## The system

| Word | Meaning | More |
|---|---|---|
| Container | One running service of `docker-compose.yml`. The docs name a container exactly as compose does (`frontend`, `api`, `postgres`). | [components](../components/README.md) |
| Desk | The trading screen: what the `frontend` container serves to the browser. Not a container. | [frontend](../components/frontend.md) |
| Engine | One of the six Python containers that each do one job in a loop. | same |
| The bus | Redis channels: an engine publishes, others subscribe. | [redis](../components/redis.md) |
| `db_events` | The channel whose messages the db-writer turns into rows. | [db-writer](../components/db-writer.md) |
| Open position | What the broker says we hold. | [position figures](../reference/position-figures.md) |
| Booked position | What the desk recorded when a trade was placed: the trade's own lifecycle. | same |
| The gate | The checks an order passes in the api before it is sent. | [an order, from click to fill](../flows/order-to-fill.md) |
| The door | The one function in the execution engine through which every order goes to the broker. | [execution engine](../components/execution-engine.md) |
| Hot path / cold path | What must be fast (orders, fills, positions) versus what may wait (models, rollups). | [hot and cold paths](../decisions/hot-and-cold-paths.md) |
