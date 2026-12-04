# observability

**Up:** [the map](../README.md) · [components](README.md)

## What it does

It answers two questions: is everything running, and what did it say. Metrics
are scraped from every engine and the api, logs are shipped from every
container, and rules turn a bad number into an email. It sits on no request
path: when it is down, trading is not affected.

![Prometheus and Loki collect metrics and logs from every container; Grafana shows them and Alertmanager mails the alerts](../diagrams/component-observability.svg)

## What it talks to

| Piece | Role |
|---|---|
| Prometheus | scrapes `/metrics` of the six engines and the api; keeps 7 days |
| cAdvisor | CPU and memory of each container |
| Loki + alloy | the logs of every container |
| Tempo + otel-collector | traces |
| Grafana | dashboards, reachable on the host only (`127.0.0.1:3000`) |
| Alertmanager | the rules of `obs/alerts.yml`, sent to an SNS topic, then a mailbox |

## Settings

- It runs only when the `obs` profile is on (it is, on prod).
- Every piece has a memory cap: uncapped, it once took the host down.
- Metric names and labels follow [conventions](../reference/metrics.md).

## How it fails

| What you see | Why | Where to go |
|---|---|---|
| An alert email arrives | a rule fired | [alerting](../operations/alerting.md): each alert has its first move |
| No alert for something broken | the rule does not exist, or this stack is down | the host's own disk and certificate checks do not depend on it |
| Grafana unreachable | it listens on the host only | [observability runbooks](../operations/observability-runbooks.md) |

## Where the code is

`obs/` (every config, the rules and their tests), the metric definitions in
`src/shared/observability.py`.
