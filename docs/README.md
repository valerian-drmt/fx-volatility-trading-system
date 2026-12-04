# Documentation

The **FX Volatility Trading System** trades EUR/USD options. A broker feed
goes through six Python engines that fit the volatility surface, compare it
to a fair value and turn the difference into signals; a trader places option
structures from a web desk, and every fill is booked in Postgres. The public
site, [valeriandarmente.dev/fx-volatility-trading-system](https://valeriandarmente.dev/fx-volatility-trading-system/),
is read-only; trading and settings need a sign-in.

## The map

![Every container of the system and who talks to whom: the browser reaches nginx, nginx serves the desk and the api, the api reads Redis and Postgres and sends orders to the execution engine, the engines read the broker through the IB gateway](diagrams/map-system.svg)

Every box has its page:

| Box | Page | | Box | Page |
|---|---|---|---|---|
| nginx | [components/nginx.md](components/nginx.md) | | vol-engine | [components/vol-engine.md](components/vol-engine.md) |
| desk | [components/desk.md](components/desk.md) | | risk-engine | [components/risk-engine.md](components/risk-engine.md) |
| api | [components/api.md](components/api.md) | | execution-engine | [components/execution-engine.md](components/execution-engine.md) |
| Redis | [components/redis.md](components/redis.md) | | analytics-engine | [components/analytics-engine.md](components/analytics-engine.md) |
| Postgres | [components/postgres.md](components/postgres.md) | | db-writer | [components/db-writer.md](components/db-writer.md) |
| market-data | [components/market-data-engine.md](components/market-data-engine.md) | | IB gateway | [components/ib-gateway.md](components/ib-gateway.md) |
| observability | [components/observability.md](components/observability.md) | | | |

And the arrows that matter have theirs:

| Path | Page |
|---|---|
| A quote becomes a surface, then a signal | [flows/tick-to-signal.md](flows/tick-to-signal.md) |
| An order, from the click to the fill | [flows/order-to-fill.md](flows/order-to-fill.md) |
| A fill becomes a position, then P&L | [flows/fill-to-pnl.md](flows/fill-to-pnl.md) |
| A setting saved on the desk reaches every engine | [flows/config-change.md](flows/config-change.md) |
| Every Redis key and database write, in one table | [flows/data-flow.md](flows/data-flow.md) |

## How to read these docs

![A question goes to the map, then to a part or a path, then to the detail](diagrams/map-three-levels.svg)

Start from the map, pick the box or the arrow your question is about, and go
deeper from there. Every page links up to where it came from and down to the
detail.

| Section | What it answers | Start with |
|---|---|---|
| [start-here/](start-here/what-it-does.md) | What is this? I am new. | [what it does](start-here/what-it-does.md), [first day](start-here/first-day.md), [glossary](start-here/glossary.md) |
| [components/](components/README.md) | What does this box do, what does it talk to, how does it fail? | [the list](components/README.md) |
| [flows/](flows/README.md) | How does one thing travel across the boxes? | [the list](flows/README.md) |
| [concepts/](concepts/README.md) | The finance and the models. | [the list](concepts/README.md) |
| [operations/](operations/README.md) | It is broken, or I must deploy, restore, rotate a secret. | [symptoms](operations/symptoms.md) |
| [decisions/](decisions/README.md) | Why is it built this way? | [the list](decisions/README.md) |
| [reference/](reference/README.md) | The exact route, table, key, metric or unit. | [the list](reference/README.md) |
| [contributing/](contributing/README.md) | How do I run it, change it, test it, release it? | [local setup](contributing/local-setup.md) |

## Adding or changing a page

Write Markdown in this folder and push it to `main`: the desk's **Docs** view
(the book icon in the left bar,
[valeriandarmente.dev/fx-volatility-trading-system/#docs](https://valeriandarmente.dev/fx-volatility-trading-system/#docs))
reads the folder from GitHub and shows the page within about five minutes.
There is no build step and no list to update: a new file appears in the left
list under its folder, named after its file (`data-flow.md` reads "Data
flow"). Link pages and images with relative paths, as GitHub expects.

Put the page in the section that matches its depth, and link it up (to its
section or the map) and down (to the detail).

## Diagrams first

A pipeline or an algorithm is drawn before it is described: a few coloured
blocks say more than a paragraph of "take x, then transform it". The prose
then adds the order, the causes and the exceptions.

The block diagrams are generated, not drawn by hand. Each is a few lines of
Python in [`scripts/docs/gen_diagrams.py`](../scripts/docs/gen_diagrams.py):

```bash
python scripts/docs/gen_diagrams.py     # writes docs/diagrams/<name>.svg
```

A box's colour is its role, the same in every diagram: blue a person, violet
what faces the internet, green the api and the desk, orange an engine, amber
a store, grey what we do not run, teal observability, red a refusal or a
failure. Three shapes cover most needs: free placement, "what comes in, the
part, what goes out", and a chain of steps. Embed a diagram as
`![the one claim the picture makes](../diagrams/x.svg)`. No Mermaid (PyCharm's
preview does not render it) and no HTML. The older diagrams in
`docs/diagrams/` were drawn by hand and stay as they are.
