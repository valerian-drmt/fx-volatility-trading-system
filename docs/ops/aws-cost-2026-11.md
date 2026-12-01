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
  included.
- The largest saving needs no engineering: a **one-year commitment on the
  server** takes about $12 a month off, before tax.

| | Today | After the two recommended actions |
|---|---|---|
| Monthly bill, with VAT | $57.59 | about $38 to $40 |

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

**Open question: the db-writer.** It uses 7.4 % of a core and the database
shows about 850 rows written per hour (708 account rows, 104 position rows,
19 surfaces). That is far too much CPU for that volume. Its write loop
batches every 5 seconds and does not spin, so the cost is somewhere else,
probably in what it receives and discards. It has not been profiled.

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

Removing the whole overage means taking 0.27 vCPU off the weekday load, 40 %
of it. Realistic steps, with the CPU each consumer uses today:

| Step | Today | Expected effect |
|---|---|---|
| Risk engine: re-price every 5 seconds instead of 2 | 0.082 vCPU | about -0.05, if the cost follows the number of cycles |
| Market data: publish a tick when it changes, at most 4 times a second | 0.067 vCPU | about -0.03 to -0.04 |
| db-writer: find what it spends its CPU on | 0.074 vCPU | unknown until profiled; -0.05 if most of it is waste |
| cAdvisor: measure every 15 seconds instead of 5 | 0.019 vCPU | about -0.012 |

Together about -0.15 vCPU: the weekend overage disappears and the weekday
one is roughly halved, about $3.50 a month. These are estimates from how
each loop works, not measurements; the real figure is known after a week
on the CloudWatch metric `CPUSurplusCreditsCharged`.

The IB Gateway is the largest consumer and the least tunable: it is IB's
own application. What can be tried is holding fewer option market-data
lines open, which the vol engine controls.

What each step costs the desk: the risk panel refreshes every 5 seconds
instead of 2; the top-bar quote moves at most 4 times a second, which the
eye does not distinguish from 10; the Hardware tab's curves are coarser.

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

1. **Now, an afternoon of work:** option B, the four CPU steps, starting
   with the db-writer since nobody knows what it is doing. Measure for a
   week.
2. **Then, five minutes in the console:** option A, the one-year EC2
   Instance plan for t3.medium at $0.0287 an hour.

| | Before tax | With VAT |
|---|---|---|
| Today | $47.99 | $57.59 |
| After B (estimate) | about $44.50 | about $53.40 |
| After B and A | about $32.20 | about $38.60 |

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
weekend; the CPU effects in section 4.B are estimates; the db-writer's cost
is unexplained; September's lower instance line on the console's service
view ($12.93) is that month's credits applied to it, not lower usage.
