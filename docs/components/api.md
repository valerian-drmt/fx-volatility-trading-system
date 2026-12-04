# api

**Up:** [the map](../README.md) · [components](README.md)

## What it does

`api` is the one door between the desk (served by `frontend`) and everything
else. It answers the desk's reads (REST under `/api/v1`), pushes live values (WebSocket under
`/ws`), and takes the writes: orders, settings, the trading halt. It holds no
broker session: an order is checked here, then handed to the execution engine.

![api receives every browser request through nginx, reads redis and postgres, answers frontend, and forwards orders to execution-engine](../diagrams/component-api.svg)

## What it talks to

| Neighbour | How | Why |
|---|---|---|
| [nginx](nginx.md) | HTTP and WebSocket, port 8000 | every browser request arrives through it |
| [redis](redis.md) | reads keys, subscribes to channels | latest spot, surface, greeks; the WebSocket streams are Redis channels forwarded as they come |
| [postgres](postgres.md) | reads and writes | the book, history, settings, order previews |
| [execution-engine](execution-engine.md) | HTTP on port 8001, with an internal token | submit, cancel, close: [an order, from click to fill](../flows/order-to-fill.md) |

Three background tasks also live in the api process: the position monitor
(every 60 s it marks each booked position and raises exit alerts, it never
closes anything), the PCA refit scheduler, and the expiry of old trade
previews.

## Settings

- **Who may write.** Reads are public. Writes, the dev console's private part
  and the configuration need the trader cookie: [security](../operations/security.md).
- **Rate limits.** Per client address, on top of nginx's.
- The trading settings themselves (signal thresholds, the trader's own limits)
  are versioned rows the api writes: [a setting reaches every engine](../flows/config-change.md).

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| The whole desk is empty, `502` | the api container is down or restarting | [symptoms](../operations/symptoms.md), alert `ApiDown` |
| One panel is empty, the others fine | one endpoint fails or times out | the dev console, then the api logs |
| Every order is refused | the pre-trade gate refuses on a fact (halt on, stale surface, risk numbers too old) | the refusal reason on the ticket; [risk and limits](../concepts/risk-and-var.md) |
| `503` on an order | the execution engine has no broker session | [IB session recovery](../operations/runbooks.md#4-ib-session-recovery) |

## Where the code is

`src/api/`: `main.py` (the app), `routers/` (one file per group of routes),
`orchestration/` (the logic behind the routes), `ws/` (the Redis-to-WebSocket
bridge), `auth.py`. Every route is listed in the OpenAPI document served at
`/api/openapi.json`; the streams are in [WebSocket reference](../reference/websockets.md).
