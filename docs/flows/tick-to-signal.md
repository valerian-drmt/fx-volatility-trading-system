# A quote becomes a signal

**Up:** [the map](../README.md) · [flows](README.md)

Why does the desk say a part of the volatility surface is rich or cheap?

![A quote from IB goes through the market-data engine and the vol-engine, becomes a surface, is compared to a fair vol, projected on the PCA modes, stored, and shown on the Signal view](../diagrams/flow-tick-to-signal.svg)

## The steps

| # | Where | What happens | How often |
|---|---|---|---|
| 1 | [market-data engine](../components/market-data-engine.md) | The broker's quote becomes `latest_spot` in Redis. | every change |
| 2 | [vol-engine](../components/vol-engine.md) | Reads the spot, asks the broker for the EUR/USD option chain around it. | every 3 minutes |
| 3 | vol-engine | Fits one smile per tenor through the observed quotes and reads it at the five pillars. | same cycle |
| 4 | vol-engine | Builds the surface: 6 tenors by 5 pillars. | same cycle |
| 5 | vol-engine | Computes the fair vol: a forecast of realised volatility, plus the usual premium of implied over realised. | same cycle |
| 6 | vol-engine | Projects the surface on the three PCA modes and scores how unusual each is. | same cycle |
| 7 | [Redis](../components/redis.md), [db-writer](../components/db-writer.md) | The latest surface goes to Redis; the history to Postgres. | same cycle |
| 8 | [api](../components/api.md), [desk](../components/desk.md) | The Signal view reads both. | on each update |

## What can stop it

- **No spot.** Step 2 needs `latest_spot`; it lives 30 seconds. If the
  market-data engine is down, the vol-engine skips its cycle.
- **No option quotes.** A closed market or a lost broker session: the desk
  keeps the last complete surface, with its time.
- **A slice that will not fit.** A tenor with too few quotes is filled from
  its neighbours and marked as such.

## Go deeper

- The fit: [volatility surface](../concepts/volatility-surface.md).
- The fair vol: [forecasting](../concepts/forecasting.md).
- The signals: [PCA signals](../concepts/pca-signals.md), [regime](../concepts/regime.md).
- From a signal to a trade idea: [signals to trades](../concepts/signals-to-trades.md).
- Every key and its lifetime: [data flow](data-flow.md).
