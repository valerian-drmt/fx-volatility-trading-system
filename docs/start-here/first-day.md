# First day

**Up:** [the map](../README.md)

A path for someone who has never seen the system. An hour, in this order.

![A question goes to the map, then to a part or a path, then to the detail](../diagrams/map-three-levels.svg)

## 1. See it (5 minutes)

Open the public desk:
[valeriandarmente.dev/fx-volatility-trading-system](https://valeriandarmente.dev/fx-volatility-trading-system/).
It is read-only. Walk the left bar: Dashboard, Trade, Signal, Risk,
Portfolio. The numbers are a paper account and delayed market data.

## 2. Read the map (10 minutes)

[The map](../README.md) shows every container. Three ideas are enough to
read it:

- **The engines produce, Redis carries, Postgres remembers.** Each engine
  writes the latest value of what it computes to Redis; what must be kept
  goes to Postgres.
- **The api is the desk's only door.** The desk never talks to an engine, to
  Redis or to the broker.
- **One container sends orders.** Only the execution engine may place an
  order with the broker.

Then [what it does](what-it-does.md) for the same picture in prose, and the
[glossary](glossary.md) for the words.

## 3. Follow one trade (20 minutes)

Read these three flows in order; each opens with its diagram:

1. [A quote becomes a signal](../flows/tick-to-signal.md): why the desk says
   a part of the surface is rich or cheap.
2. [An order, from the click to the fill](../flows/order-to-fill.md): what
   happens when the trader acts on it.
3. [A fill becomes P&L](../flows/fill-to-pnl.md): how the position shows up
   and is valued.

## 4. Run it (25 minutes)

[Local setup](../contributing/local-setup.md) starts the stack on your
machine. Without a broker login you get the api, the desk, Postgres and
Redis: enough to read the code path of any screen.

## 5. Where to go next

- A box you will work on: its page under [components](../components/README.md).
- The finance behind a number: [concepts](../concepts/README.md).
- Why something is the way it is: [decisions](../decisions/README.md).
- How changes ship: [git workflow](../contributing/git-workflow.md).
