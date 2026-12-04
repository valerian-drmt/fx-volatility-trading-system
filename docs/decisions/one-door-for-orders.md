# One door for orders

**Up:** [the map](../README.md) · [decisions](README.md)

## The decision

One container, the [execution engine](../components/execution-engine.md),
holds the broker session that may trade. Inside it, one function (the door)
is the only place that calls the broker's `placeOrder`. The api holds no
broker session at all.

![An order goes from the trader to the api's gate, to the execution engine's door, to the broker, and its fill comes back through the engine to Postgres and the desk](../diagrams/flow-order-overview.svg)

## Why

A check that lives in one place cannot be forgotten on a second path. The
trading halt, the account-type check and the readiness of the broker session
are all enforced at the door, so a manual ticket, a close, a spot order and a
structure are checked alike.

## What was rejected

- The api placing orders itself: two processes with a trading session, two
  places to keep every check.
- A check per route: one route was once left out.

## What it costs

One more hop (api to engine, over HTTP inside the private network), and the
engine is a single point: when it has no broker session, nothing can be sent.

Detail: [an order, from click to fill](../flows/order-to-fill.md).
