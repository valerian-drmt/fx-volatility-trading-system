# The app is not the trader

**Up:** [the map](../README.md) · [decisions](README.md)

**Decided** by the owner on 2026-11-13.

![An order passes the fact checks, then the trader's own limits if any are set, and is sent; a limit the code computed never refuses](../diagrams/decision-order-refusal.svg)

## The decision

The code computes no limit, no reference level and no suggested size, and
asks for no confirmation. An order is refused on a **fact** (the market, the
account, the broker) or on a **limit the trader typed**, and on nothing else.
Nothing is closed, hedged or re-priced automatically.

## Why

A limit the code derives is the code's opinion about risk. On a discretionary
desk that opinion belongs to the trader. An earlier version refused every
standard trade for a day on limits it had computed itself; nobody had asked
for them.

## What it means in practice

- The pre-trade gate checks facts: trading is not halted, the account is the
  kind the system was started for, the surface and the risk numbers are fresh.
- The trader may set five limits (delta, vega, gamma, notional, contracts).
  None is set by default; one that is not set does not exist.
- Exit rules raise an alert on the screen. The trader closes.
- Signals inform. Every order is placed by hand.

## What was rejected

- Limits derived from the account size and a stress budget: they are still
  computed and shown as a calculator, but no order path reads them.
- An automatic exit and automatic delta hedges: removed.

## What it costs

No safety net beyond the trader's own limits and the facts. That is the
intent, and it is why the system runs on a paper account.

Detail: [risk and VaR, limits](../concepts/risk-and-var.md),
[greek limits](../concepts/greek-limits.md).
