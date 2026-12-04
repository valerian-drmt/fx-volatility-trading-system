# Components

One page per box of [the map](../README.md). Every page has the same outline,
so once you have read one you know where to look in the others:

1. **What it does**, in a few sentences.
2. **Its diagram**: what comes in, what goes out.
3. **What it talks to**, each a link to the neighbour or to the flow.
4. **Settings** that change its behaviour.
5. **How it fails**, each failure a link to the symptom or the runbook.
6. **Where the code is.**

| Box | Page | In one line |
|---|---|---|
| nginx | [nginx.md](nginx.md) | The only container the internet reaches: TLS, limits, routing. |
| desk | [desk.md](desk.md) | The React screen the trader uses. |
| api | [api.md](api.md) | The one door for the desk: REST and WebSocket. |
| market-data | [market-data-engine.md](market-data-engine.md) | Keeps the spot price alive in Redis. |
| vol-engine | [vol-engine.md](vol-engine.md) | Option quotes become a surface, a fair vol and signals. |
| risk-engine | [risk-engine.md](risk-engine.md) | Greeks and P&L of every open position. |
| execution-engine | [execution-engine.md](execution-engine.md) | The only one that sends an order to the broker. |
| analytics-engine | [analytics-engine.md](analytics-engine.md) | The slow models and the portfolio rollups. |
| db-writer | [db-writer.md](db-writer.md) | Turns bus messages into database rows. |
| Redis | [redis.md](redis.md) | The latest value of everything, and the bus between containers. |
| Postgres | [postgres.md](postgres.md) | The book and its history. |
| IB gateway | [ib-gateway.md](ib-gateway.md) | The broker session. |
| observability | [observability.md](observability.md) | Metrics, logs, alerts. |
