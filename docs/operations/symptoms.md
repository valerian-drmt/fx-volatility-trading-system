# Symptoms: something is wrong, where do I look?

**Up:** [the map](../README.md) · [operations](README.md)

Find what you see in the left column. The middle column is the box of
[the map](../README.md) to suspect first; the right one is where to go.

![Every container of the system and who talks to whom](../diagrams/map-system.svg)

## On the desk

| What you see | Suspect | Go to |
|---|---|---|
| The site answers `502` | [nginx](../components/nginx.md): an expired certificate held in memory, or the api down | alert mail first; then `docker compose restart nginx` on the host ([runbooks](runbooks.md#1-reboot)) |
| "No feed" in the top bar, market open | [market-data](../components/market-data-engine.md), [IB gateway](../components/ib-gateway.md) | [IB session recovery](runbooks.md#4-ib-session-recovery) |
| Prices read `-1`, no error anywhere | another login took the broker session | [session exclusivity](runbooks.md#45-session-exclusivity) |
| "Market closed", weekend or holiday | nothing | the calendar, not an outage |
| The surface has an old time | [vol-engine](../components/vol-engine.md) | its logs; alert `EngineCycleStalled` |
| Greeks or P&L do not move | [risk-engine](../components/risk-engine.md), then what feeds it | fix spot and surface first |
| One panel empty, the rest fine | one route of the [api](../components/api.md) | the dev console, the api logs |
| Cash and margin read zero | a portfolio route failing or timing out | call each portfolio route; the api logs |
| The Docs view shows no list | GitHub's limit of 60 list reads an hour, or GitHub is down | wait; pages still open by link |

## With an order

| What you see | Suspect | Go to |
|---|---|---|
| An order stays "pending" or "submitted" | [execution-engine](../components/execution-engine.md) | [an order is stuck](runbooks.md#6-an-order-is-stuck) |
| Every order is refused | the gate, on a fact: halt on, stale surface, old risk numbers | the reason on the ticket; [an order, from click to fill](../flows/order-to-fill.md) |
| `503` when submitting | no broker session in the execution engine | [IB session recovery](runbooks.md#4-ib-session-recovery) |
| The book and the broker disagree | a "break" | alert `ReconciliationBreakOpen`; [alerting](alerting.md) |

## On the host

| What you see | Suspect | Go to |
|---|---|---|
| An alert email | whatever the alert names | [alerting](alerting.md): every alert has its first move |
| A deploy times out | the disk is full | [deployment](deployment.md); the disk guard mails at 80 % |
| A deploy "succeeds" and a config change is not live | a mounted config file needs a restart | [nginx](../components/nginx.md) |
| A container restarts in a loop | out of memory, or an error at start | `docker logs <name>`; alert `ContainerCrashLoop` |
| The host does not answer the session manager | memory exhausted | [reboot](runbooks.md#1-reboot) |
| After a reboot, some containers are missing | the boot unit | [reboot](runbooks.md#1-reboot), acceptance lines |
| Data must be brought back | | [restore](runbooks.md#3-restore-from-backup) |
| A bad deploy must be undone | | [rollback](runbooks.md#2-rollback) |
