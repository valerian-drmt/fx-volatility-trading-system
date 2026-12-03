# AWS cost: where the money goes, and what would lower it

Measured on 2026-12-01 for the bill of November 2026 ($57.59). Sources: AWS
Cost Explorer (usage types, credits), CloudWatch (the instance's CPU and
charged credits, two weeks), the prod Prometheus through
`GET /api/v1/dev/containers/metrics` (per-container CPU and memory, 24 hours
ending 2026-12-01 19:52 UTC), the prod database (write rates), and AWS's
price and Savings Plan APIs for the rates quoted.

## Summary

- There is no billing error and no runaway resource. The bill is one
  server running all month, its disk, its public address, one encryption
  key, and 20 % VAT.
- The bill "appeared" in September because **AWS credits ran out**: $91 of
  credits paid June, July, August and part of September. The usage itself
  has been flat at $46 to $48 a month before tax since August.
- The only line that is waste is the **CPU overage: $6.28** before tax. The
  server runs above its included CPU allowance 24 hours a day, weekends
  included. Most of it is not the engines' work: it is their **health
  checks**, each one a new Python process loading libraries it does not
  need (section 3).
- The largest saving needs no engineering: a **one-year commitment on the
  server** takes about $12 a month off, before tax.

| | Today | After the two recommended actions |
|---|---|---|
| Monthly bill, with VAT | $57.59 | about $36 to $38 |

## 1. The bill, line by line

November 2026, before tax, from Cost Explorer:

| Usage type | Quantity | Cost | What it is |
|---|---|---|---|
| `EU-BoxUsage:t3.medium` | 717.6 hours | $32.72 | the prod server, 2 vCPU and 4 GB, on demand at $0.0456 an hour |
| `EU-CPUCredits:t3` | 125.6 vCPU-hours | $6.28 | CPU used above the included allowance, at $0.05 per vCPU-hour |
| `EU-EBS:VolumeUsage.gp3` | 49.7 GB-months | $4.37 | the 50 GB disk |
| `EU-PublicIPv4:InUseAddress` | 719 hours | $3.60 | the public IPv4 address, $0.005 an hour |
| `eu-west-1-KMS-Keys` | 1 key | $1.00 | the key that encrypts the secrets in Parameter Store |
| Cost Explorer API | 2 requests | $0.02 | the queries behind this report |
| **Subtotal** | | **$47.99** | |
| VAT 20 % | | $9.60 | |
| **Total** | | **$57.59** | |

On the bill, "EC2 - Other" ($10.65) is the CPU overage plus the disk, and
"VPC" is the public address.

## 2. Why the bill started in September

| Month | Usage | Credits | Tax | Billed |
|---|---|---|---|---|
| June | $8.67 | -$8.67 | 0 | $0.00 |
| July | $19.73 | -$19.73 | 0 | $0.00 |
| August | $42.86 | -$42.86 | 0 | $0.00 |
| September | $48.49 | -$19.86 | $5.73 | $34.36 |
| October | $46.01 | 0 | $9.21 | $55.22 |
| November | $48.06 | 0 | $9.60 | $57.59 |

The credits ($91.12 in total) were used up during September. Nothing grew
between October and November: the difference is the CPU overage ($3.72 in
October, $6.28 in November) and the disk, resized from 30 to 50 GB in
mid-October.

September's CPU overage was higher than November's ($8.46, 169 vCPU-hours).

## 3. The CPU overage

### How it is billed

A t3.medium includes a CPU allowance of 20 % per vCPU: 0.40 vCPU in total,
earned as credits. The instance is in **unlimited** mode: when it uses more
than it earns, AWS does not slow it down, it bills the difference.

### What the server does

CloudWatch, daily average of the whole host, 17 to 30 November:

| | Host CPU | In vCPU | Above the 0.40 allowance | Charged per day |
|---|---|---|---|---|
| Weekdays | 33 to 34 % | 0.67 | 0.27 vCPU | about 6.5 vCPU-hours ($0.32) |
| Weekends | 24 % | 0.48 | 0.08 vCPU | about 2.0 vCPU-hours ($0.10) |

Two facts matter more than the level:

- **It is flat.** On Monday 30 November every hour of the day sits between
  32 and 35 %. The load does not follow the market: it comes from loops that
  run at a fixed pace whether or not anything changes.
- **Weekends are above the allowance too.** With the market closed and
  nothing to price, the stack still uses 0.48 vCPU.

### Which containers use it

Prometheus, mean over 24 hours (Monday evening to Tuesday evening), in
percent of one core. The 21 containers add up to 61 % of a core, 0.61 vCPU;
the host itself (kernel, Docker, the SSM agent) accounts for the remaining
0.06.

| Container | Mean | 95th percentile | Share | What it does all day |
|---|---|---|---|---|
| ib-gateway | 17.9 % | 28.9 % | 29 % | the IB Gateway (a Java application) and the market-data lines the engines hold open |
| risk | 8.2 % | 9.8 % | 13 % | re-prices the whole book every 2 seconds |
| db-writer | 7.4 % | 8.9 % | 12 % | writes history rows; see the open question below |
| market-data | 6.7 % | 8.3 % | 11 % | polls the tick and publishes it 10 times a second, changed or not |
| analytics | 3.9 % | 5.6 % | 6 % | PCA and signals |
| vol-engine | 3.5 % | 5.3 % | 6 % | the vol surface, every 3 minutes |
| api | 2.1 % | 3.9 % | 3 % | |
| cadvisor | 1.9 % | 2.3 % | 3 % | measures every container every 5 seconds |
| postgres | 1.8 % | 2.4 % | 3 % | |
| execution | 1.8 % | 2.3 % | 3 % | |
| redis | 1.2 % | 1.3 % | 2 % | |
| prometheus, grafana, tempo, loki, alloy, alertmanager, otel-collector | 4.1 % | | 7 % | the rest of the observability stack |
| nginx, frontend, docker-socket-proxy | 0.5 % | | 1 % | |

The four first lines are 66 % of the load. The whole observability stack,
cAdvisor included, is 6 % of a core: it is not what causes the overage.

**The db-writer, and what it revealed.** It uses 7.4 % of a core and the
database shows about 850 rows written per hour (708 account rows, 104
position rows, 19 surfaces). That is far too much CPU for that volume, and
its write loop batches every 5 seconds and does not spin.

The cost is not in the engine. It is in its **health check**. Docker runs
each engine's check as a new Python process, and that process loaded the
Redis client and the settings classes before reading one key: 0.56 s of CPU
per run, measured on a development PC, more on the server's slower shared
cores. The db-writer is checked every 15 seconds: 0.56 / 15 is 3.7 % of a
core on the PC, about twice that on the host, which is the 7.4 % observed.
The db-writer does almost nothing else, so its figure is the price of the
check alone.

Five engines carry the same check:

| Engine | Check every | Estimated cost of the check | Measured total |
|---|---|---|---|
| db-writer | 15 s | about 7 % of a core | 7.4 % |
| risk | 15 s | about 7 % | 8.2 % |
| market-data | 30 s | about 3.5 % | 6.7 % |
| analytics | 30 s | about 3.5 % | 3.9 % |
| vol-engine | 60 s | about 2 % | 3.5 % |

About 0.23 vCPU in total, against an overage of 0.27 on weekdays and 0.08
at weekends. It also explains the two observations of the previous section:
the load is flat because a health check runs around the clock, and it does
not stop at weekends. The per-engine split is an estimate scaled from the
db-writer; the db-writer's own figure is a measurement.

### Memory, for the sizing question

The containers hold 2.3 GB of the 3.8 GB (ib-gateway 577 MB, postgres 282,
vol-engine 228, analytics 177, tempo 165, api 159, grafana 145). The next
size down has 2 GB: the stack does not fit, with or without observability.
The server cannot be made smaller.

## 4. What would lower the bill

Figures are per month and before VAT unless stated; add 20 % for the amount
on the bill. Rates were read from AWS's APIs on 2026-12-01.

### A. Commit to one year on the server: about $12.30 a month

A Savings Plan is a commitment to pay for a server for a period, in
exchange for a lower hourly rate. No upfront payment, billed monthly.

| Plan | Hourly rate | Server per month | Saving | What it locks |
|---|---|---|---|---|
| On demand (today) | $0.0456 | $33.29 | | nothing |
| Compute plan, 1 year | $0.0373 | $27.23 | $6.06 | an amount per hour, any server type |
| **EC2 Instance plan, 1 year** | **$0.0287** | **$20.95** | **$12.34** | the t3 family in Ireland |
| EC2 Instance plan, 3 years | $0.0197 | $14.38 | $18.91 | the same, for three years |

It cannot be cancelled. It does not cover the CPU overage, the disk or the
address. Bought in the console: Billing, Savings Plans, Purchase.

### B. Bring the CPU under the allowance: up to $6.28 a month

Done on 2026-12-01 (not deployed at the time of writing):

| Change | Before | After | Expected effect |
|---|---|---|---|
| Health check of the five engines: standard library and a plain socket to Redis, no client library | 0.56 s of CPU per run | 0.10 s (measured, same PC) | about -0.19 vCPU |
| Risk engine pace, market open (owner decision) | every 2 s | every 5 s | a part of the 1 % of a core the engine itself uses |
| Risk and market-data engines, market closed | full pace | idle: every 15 s and every 5 s | weekend load of both engines close to zero |
| Market data: publish a tick when it changes, keepalive once a second | the same tick 10 times a second | 4 polls a second, publish on change | a part of the 3 % the engine itself uses |
| Container metrics (cAdvisor and its scrape) | every 5 s | every 15 s | about -0.012 vCPU |

Expected: about -0.20 to -0.22 vCPU. Weekdays go from 0.67 to about 0.46
vCPU, close to the 0.40 allowance; weekends from 0.48 to under 0.30, below
it. The overage should fall from about $6.30 to about $1 a month. These are
estimates; the proof is one week of the CloudWatch metric
`CPUSurplusCreditsCharged` after the deploy (it reads about 390 a day on
weekdays and 110 at weekends today).

What the desk sees: the risk panel refreshes every 5 seconds instead of 2;
the top-bar quote moves when the price moves, at most 4 times a second; the
Hardware tab's curves have a point every 15 seconds.

**Closed market.** The engines are not stopped, they idle: the containers
stay up and in memory and each loop wakes just often enough to keep its
heartbeat and its last published values alive. Stopping the containers would
turn every health check red, fire the engine alerts and make the IB watchdog
restart the gateway every 15 minutes. A visitor at the weekend sees the last
state of the market: the quote and the greeks from the values the idle loops
keep alive, the vol surface from its last row in the database (the API falls
back to it, flagged stale), positions, trades and P&L from the database.

Not done: the IB Gateway (18 % of a core) is IB's own application. What
could be tried is holding fewer option market-data lines open, which the
vol engine controls.

### C. Move the server to ARM (t4g.medium): $6.40 a month, more with a plan

| | Hourly rate | Server per month |
|---|---|---|
| t4g.medium, on demand | $0.0368 | $26.86 |
| t4g.medium, EC2 Instance plan, 1 year | $0.0232 | $16.94 |

ARM overage is also cheaper ($0.04 per vCPU-hour). The cost is engineering:
the eight images must be built for ARM, and the IB Gateway image must exist
for ARM, which was not checked. Compared with option A alone it adds about
$4 a month for a migration that can break the IB session. And it must be
decided **before** buying an EC2 Instance plan, which locks the family.

### D. Stop the server at weekends: about $10 a month

FX is closed from Friday evening to Sunday evening, 48 hours of 168. Not
recommended: the site is the project's showcase and would be down two days
a week. If the server is under a Savings Plan, stopping it saves nothing.

### E. Small lines

- **Encryption key, $1.00.** The secrets could use AWS's own key for
  Parameter Store, which is free. It means re-entering each secret in the
  console. $14 a year including tax.
- **Public address, $3.60.** Billed for any public IPv4 since 2024. Avoiding
  it means serving only through CloudFront with a private origin: not worth
  the change.
- **Disk, $4.37.** 50 GB, 72 % used. A volume cannot be shrunk in place.

### What does not work

- A smaller server: the stack needs more than 2 GB.
- Switching off unlimited mode: the overage disappears and the engines are
  throttled to 20 % per core once the credits run out, during market hours.

## 5. Recommendation

> **Done, measured on 2026-12-03.** Both steps are in place.
>
> - Option A: an EC2 Instance Savings Plan for `t3` in eu-west-1, one year,
>   no upfront, $0.0287 an hour, active since 2026-12-01 20:28 UTC (ends
>   2027-12-01).
> - Option B: `CPUSurplusCreditsCharged` was about 390 vCPU-minutes on every
>   weekday from 19 November to 1 December (about $0.33 a day at $0.05 per
>   vCPU-hour, $7 a month) and 100 to 140 at weekends. It read 174 on
>   2 December and 40 over the first 17 hours of 3 December. Average CPU went
>   from 33 % to 22 % on a weekday; the free baseline of a t3.medium is 20 %.
>   One weekday is not a week: read the metric again after 10 December.
>
> The console's "current month" figure early in a month includes the plan's
> whole monthly fee ($0.0287 x 744 h, about $21) and the tax on it, so it
> looks high in the first days and flattens afterwards.

1. **Option B, done:** the health check, the paces and the closed-market
   idle. Deploy, then measure for a week.
2. **Then, five minutes in the console:** option A, the one-year EC2
   Instance plan for t3.medium at $0.0287 an hour.

| | Before tax | With VAT |
|---|---|---|
| Today | $47.99 | $57.59 |
| After B (estimate) | about $42.70 | about $51.20 |
| After B and A | about $30.40 | about $36.40 |

Not recommended now: the ARM migration (C). It is worth about $4 a month
more than A, against a real risk on the IB session. If it is ever wanted,
decide it before buying the plan.

## How to reproduce

```bash
# the bill by usage type
aws ce get-cost-and-usage --profile admin --time-period Start=2026-11-01,End=2026-12-01 \
  --granularity MONTHLY --metrics UnblendedCost UsageQuantity \
  --group-by Type=DIMENSION,Key=USAGE_TYPE

# the instance's CPU and the credits charged, per day
aws cloudwatch get-metric-statistics --profile admin --region eu-west-1 --namespace AWS/EC2 \
  --metric-name CPUSurplusCreditsCharged --dimensions Name=InstanceId,Value=<instance id> \
  --start-time 2026-11-17T00:00:00Z --end-time 2026-12-01T00:00:00Z --period 86400 --statistics Sum

# per-container CPU and memory over the last 24 hours
curl -s "https://valeriandarmente.dev/fx-volatility-trading-system/api/v1/dev/containers/metrics?minutes=1440"
```

Limits of this report: the per-container figures cover one weekday, not a
weekend; the CPU effects in section 4.B are estimates until a week of
`CPUSurplusCreditsCharged` confirms them; the split of the health check's
cost between engines is scaled from the db-writer; September's lower instance line on the console's service
view ($12.93) is that month's credits applied to it, not lower usage.
