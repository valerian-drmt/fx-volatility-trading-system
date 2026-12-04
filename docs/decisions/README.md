# Decisions

**Up:** [the map](../README.md)

Why the system is built the way it is. One page per choice: what was
decided, why, what was rejected, and what it costs.

| Decision | In one line |
|---|---|
| [The app is not the trader](the-app-is-not-the-trader.md) | The code refuses an order on a fact or on a limit the trader typed, never on a limit it computed. |
| [One door for orders](one-door-for-orders.md) | A single container, through a single function, may send an order to the broker. |
| [Redis as the bus](redis-as-bus.md) | Latest values and messages go through Redis; what a restart loses is accepted and written down. |
| [Hot and cold paths](hot-and-cold-paths.md) | What must be fast is kept apart from what may wait. |
| [One host](one-host.md) | Everything runs on one server; no high availability. |
| [Docs read from GitHub](docs-read-from-github.md) | The desk's Docs view reads the repo's folder at view time. |
