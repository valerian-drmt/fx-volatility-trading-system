# market-data

**Up:** [the map](../README.md) · [components](README.md)

## What it does

It keeps one number alive: the EUR/USD spot price. It listens to the broker's
quote stream, writes the latest mid to Redis, publishes ticks for the desk,
and refreshes the historical bars the charts use. Every other engine starts
its cycle by reading the spot this engine wrote.

![market-data reads quotes and bars from ib-gateway and writes the latest_spot key, the ticks channel and the bars keys in redis](../diagrams/component-market-data.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| [ib-gateway](ib-gateway.md) | IB client 1 | the quote stream and the historical bars |
| [redis](redis.md) | sets `latest_spot:EURUSD` (30 s life), publishes `ticks` | the spot for the engines, the ticks for the desk |

The path a quote takes after this engine: [from a quote to a signal](../flows/tick-to-signal.md).

## Settings

- It polls four times a second while the market trades, every 5 s when it is
  closed. A tick is published when it changed, and at least every second so
  the 30-second key never expires on a quiet market.
- Bars are refreshed every 15 minutes (IB limits how often history may be asked).
- The data is **delayed** (about 15 to 20 minutes): the engines ask IB for
  delayed quotes. See the known limitations in the repo README.

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| The desk says "no feed" while the market is open | the engine has no broker session, or IB sends nothing | [IB session recovery](../operations/runbooks.md#4-ib-session-recovery) |
| Prices read `-1`, no error anywhere | another login took the IB session | [session exclusivity](../operations/runbooks.md#45-session-exclusivity) |
| "Market closed" on a weekend | nothing is wrong: the stream is quiet by calendar | nothing to do |
| The other engines skip their cycles | `latest_spot` expired, so they have no spot | fix this engine first |

## Where the code is

`src/engines/market_data/`: `engine.py` (the loop), `bars_fetcher.py`,
`main.py` (the wiring). The Redis writes are in `src/bus/publisher.py`.
