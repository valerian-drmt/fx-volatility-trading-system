# Documentation

The **FX Volatility Trading System** trades EUR/USD options. A broker feed
goes through six Python engines that fit the volatility surface, compare it
to a fair value and turn the difference into signals; a trader places option
structures from a web screen (the desk), and every fill is booked in
Postgres. The public site,
[valeriandarmente.dev/fx-volatility-trading-system](https://valeriandarmente.dev/fx-volatility-trading-system/),
is read-only; trading and settings need a sign-in.

## The map

![Every container of docker-compose and who talks to whom: the trader's browser reaches nginx, nginx serves frontend and api, api reads redis and postgres and sends orders to execution-engine, four engines reach the broker through ib-gateway, and nine observability containers watch the others](diagrams/map-system.svg)

**How to read it.** A rounded box is a container, named exactly as in
`docker-compose.yml`; its colour is its family. A pill is a person, a dashed
sharp box a system we do not run, a dashed frame a group of containers. The
same shapes mean the same things in every diagram of these docs
([diagrams first](#diagrams-first)).

Every container has its page:

| Container | Page | | Container | Page |
|---|---|---|---|---|
| `nginx` | [components/nginx.md](components/nginx.md) | | `vol-engine` | [components/vol-engine.md](components/vol-engine.md) |
| `frontend` | [components/frontend.md](components/frontend.md) | | `risk-engine` | [components/risk-engine.md](components/risk-engine.md) |
| `api` | [components/api.md](components/api.md) | | `execution-engine` | [components/execution-engine.md](components/execution-engine.md) |
| `redis` | [components/redis.md](components/redis.md) | | `analytics-engine` | [components/analytics-engine.md](components/analytics-engine.md) |
| `postgres` | [components/postgres.md](components/postgres.md) | | `db-writer` | [components/db-writer.md](components/db-writer.md) |
| `market-data` | [components/market-data.md](components/market-data.md) | | `ib-gateway` | [components/ib-gateway.md](components/ib-gateway.md) |

The nine containers of the observability zone (`prometheus`, `alertmanager`,
`grafana`, `loki`, `alloy`, `tempo`, `otel-collector`, `cadvisor`,
`docker-socket-proxy`) share one page:
[components/observability.md](components/observability.md).

And the arrows that matter have theirs:

| Path | Page |
|---|---|
| A quote becomes a surface, then a signal | [flows/tick-to-signal.md](flows/tick-to-signal.md) |
| An order, from the click to the fill | [flows/order-to-fill.md](flows/order-to-fill.md) |
| A fill becomes a position, then P&L | [flows/fill-to-pnl.md](flows/fill-to-pnl.md) |
| A setting saved on the Settings view reaches every engine | [flows/config-change.md](flows/config-change.md) |
| Every Redis key and database write, in one table | [flows/data-flow.md](flows/data-flow.md) |

## How to read these docs

![A question goes to the map, then to a part or a path, then to the detail](diagrams/map-three-levels.svg)

Start from the map, pick the container or the arrow your question is about,
and go deeper from there. Every page links up to where it came from and down
to the detail.

| Section | What it answers | Start with |
|---|---|---|
| [start-here/](start-here/what-it-does.md) | What is this? I am new. | [what it does](start-here/what-it-does.md), [first day](start-here/first-day.md), [glossary](start-here/glossary.md) |
| [components/](components/README.md) | What does this container do, what does it talk to, how does it fail? | [the list](components/README.md) |
| [flows/](flows/README.md) | How does one thing travel across the containers? | [the list](flows/README.md) |
| [concepts/](concepts/README.md) | The finance and the models. | [the list](concepts/README.md) |
| [operations/](operations/README.md) | It is broken, or I must deploy, restore, rotate a secret. | [symptoms](operations/symptoms.md) |
| [decisions/](decisions/README.md) | Why is it built this way? | [the list](decisions/README.md) |
| [reference/](reference/README.md) | The exact route, table, key, metric or unit. | [the list](reference/README.md) |
| [contributing/](contributing/README.md) | How do I run it, change it, test it, release it? | [local setup](contributing/local-setup.md) |

## Adding or changing a page

Write Markdown in this folder and push it to `main`: the **Docs** view of the
site (the book icon in the left bar,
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

Two things tell a reader what a box is, and they never change from one
diagram to the next.

**The shape says what kind of thing it is:**

| Shape | Means | Example |
|---|---|---|
| Rounded rectangle, name in monospace | a **container**, named exactly as its service in `docker-compose.yml` | `api`, `frontend`, `postgres` |
| Pill | a **person**, or their browser | Trader |
| Sharp box, dashed border | an **external system** we do not run | Interactive Brokers, GitHub, S3 |
| Parallelogram | a piece of **data** inside a store: a Redis key or channel, a Postgres table | `latest_spot:EURUSD`, `open_position` |
| Box with cut corners | a **step** of an algorithm or a procedure: nothing is deployed | "Fair vol" |
| Two stacked boxes | **several containers** named together | "the engines" |
| Dashed frame | a **zone**: a group of containers | the observability zone |

**The colour says which family a container belongs to:** violet faces the
internet, green is the app (`api`, `frontend`), orange an engine, amber a
store, grey a third-party image, teal observability.

So a concept never takes a container's shape: what is drawn as a rounded box
is something that runs, and you can type its name after `docker compose logs`.

The block diagrams are generated, not drawn by hand. Each is a few lines of
Python in [`scripts/docs/gen_diagrams.py`](../scripts/docs/gen_diagrams.py):

```bash
python scripts/docs/gen_diagrams.py     # writes docs/diagrams/<name>.svg
```

Three builders cover most needs: free placement, "what comes in, the
container, what goes out", and a chain of steps. A test checks that every box
drawn as a container carries a real compose service name. Embed a diagram as
`![the one claim the picture makes](../diagrams/x.svg)`. No Mermaid (PyCharm's
preview does not render it) and no HTML. The older diagrams in
`docs/diagrams/` were drawn by hand before these rules and stay as they are.
