"""The block diagrams of the docs, as data. Writes docs/diagrams/<name>.svg.

    python scripts/docs/gen_diagrams.py           # (re)write the SVG files
    python scripts/docs/gen_diagrams.py --check   # exit 1 when a file is stale

To add a diagram: append a ``Diagram``, an ``io_diagram`` or a ``chain`` to
``DIAGRAMS`` below, run the script, embed the file in the page. The colours
and their meaning are in ``scripts/docs/blocks.py``. A test runs ``--check``,
so a diagram edited by hand, or a spec changed without regenerating, fails CI.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blocks import Diagram, Edge, Node, chain, io_diagram

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "diagrams"

DIAGRAMS: list[Diagram] = []

# ── the map ──────────────────────────────────────────────────────────────────
DIAGRAMS.append(Diagram(
    "map-system",
    "The system: every container, and who talks to whom",
    nodes=[
        Node("trader", 0, 2, "actor", "Trader / visitor", ("a browser",), width=150),
        Node("nginx", 1, 2, "edge", "nginx", ("TLS, rate limits",), width=150),
        Node("desk", 2, 0.7, "app", "desk", ("React app, static",), width=150),
        Node("api", 2, 2, "app", "api", ("REST + WebSocket",), width=150),
        Node("redis", 3, 0, "store", "Redis", ("latest values + bus",), width=150),
        Node("dbw", 3, 1.25, "engine", "db-writer", ("bus → rows",), width=150),
        Node("pg", 3, 4, "store", "Postgres", ("the book, the history",), width=150),
        Node("md", 4, 0, "engine", "market-data", ("spot ticks, bars",), width=150),
        Node("vol", 4, 1, "engine", "vol-engine", ("surface, signals",), width=150),
        Node("risk", 4, 2, "engine", "risk-engine", ("greeks, P&L",), width=150),
        Node("exec", 4, 3, "engine", "execution-engine", ("orders, fills",), width=150),
        Node("ana", 4, 4, "engine", "analytics-engine", ("hourly models",), width=150),
        Node("ibg", 5, 1.5, "external", "IB gateway", ("broker session",), width=150),
        Node("obs", 0.5, 4, "obs", "observability", ("metrics, logs, alerts",), width=150),
    ],
    edges=[
        Edge("trader", "nginx", "HTTPS"),
        Edge("nginx", "desk"),
        Edge("nginx", "api", "/api /ws"),
        Edge("api", "redis", "read", shift=0.55),
        Edge("api", "pg", "read / write", shift=0.6),
        Edge("api", "exec", "orders (HTTP)", shift=0.5),
        Edge("md", "redis"),
        Edge("vol", "redis", both=True),
        Edge("risk", "redis", both=True),
        Edge("redis", "dbw", "db_events"),
        Edge("dbw", "pg"),
        Edge("risk", "pg"),
        Edge("exec", "pg"),
        Edge("ana", "pg", both=True),
        Edge("md", "ibg"),
        Edge("vol", "ibg"),
        Edge("risk", "ibg"),
        Edge("exec", "ibg", "orders"),
    ],
    col_w=175,
    note="observability scrapes every container; it is on no request path. IB itself is outside, behind the gateway.",
))


# ── how to read the docs ─────────────────────────────────────────────────────
DIAGRAMS.append(chain(
    "map-three-levels",
    "Three levels: from the whole to the detail",
    [
        ("actor", "A question", ("\"an order to IB fails\"",)),
        ("app", "1. The map", ("which boxes, which arrow",)),
        ("engine", "2. A part or a path", ("components/ and flows/",)),
        ("store", "3. The detail", ("reference/, runbooks, code",)),
    ],
    ["start", "pick the arrow", "go deeper"],
))

# ── components: what comes in, the part, what goes out ───────────────────────
DIAGRAMS.append(io_diagram(
    "component-api", "api: the one door for the desk",
    ("app", "api", ("FastAPI, port 8000", "REST /api/v1 + /ws")),
    [
        (("edge", "nginx", ("every browser request",)), "HTTP, WS"),
        (("store", "Redis", ("latest values, channels",)), "read, subscribe"),
        (("store", "Postgres", ("book, history, settings",)), "read / write"),
    ],
    [
        (("actor", "The desk", ("JSON and live streams",)), "answers"),
        (("engine", "execution-engine", ("the only order sender",)), "orders (HTTP)"),
        (("store", "Redis", ("config:changed, halt",)), "publish"),
    ],
    note="The api never talks to IB: an order goes to the execution engine, which owns the broker session.",
))

DIAGRAMS.append(io_diagram(
    "component-market-data", "market-data engine: the spot price, alive",
    ("engine", "market-data", ("IB client 1", "poll 4x / s when open")),
    [
        (("external", "IB gateway", ("EUR/USD quote stream",)), "ticks"),
        (("external", "IB gateway", ("historical bars",)), "every 15 min"),
    ],
    [
        (("store", "Redis key", ("latest_spot:EURUSD, 30 s",)), "every change"),
        (("store", "Redis channel", ("ticks (throttled)",)), "publish"),
        (("store", "Redis key", ("bars:*, heartbeat",)), "cache"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-vol-engine", "vol-engine: from option quotes to a surface and signals",
    ("engine", "vol-engine", ("IB client 2", "one cycle every 3 min")),
    [
        (("store", "Redis", ("latest_spot",)), "spot"),
        (("external", "IB gateway", ("EUR/USD option chain",)), "quotes"),
        (("store", "Redis", ("GMM model (analytics)",)), "regime model"),
    ],
    [
        (("store", "Redis", ("latest_vol_surface, 10 min",)), "surface"),
        (("store", "Redis channel", ("vol_update",)), "publish"),
        (("engine", "db-writer", ("4 history tables",)), "db_events"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-risk-engine", "risk-engine: greeks and P&L of every open position",
    ("engine", "risk-engine", ("IB client 3", "5 s open, 15 s closed")),
    [
        (("store", "Redis", ("latest_spot",)), "spot"),
        (("store", "Redis", ("latest_vol_surface",)), "vols"),
        (("store", "Postgres", ("open_position",)), "the book"),
    ],
    [
        (("store", "Postgres", ("greeks on open_position",)), "each cycle"),
        (("store", "Postgres", ("open_position_history",)), "every minute"),
        (("store", "Redis", ("latest_greeks:portfolio",)), "publish"),
    ],
    note="It also prunes its history tables once a day (02:30 UTC).",
))

DIAGRAMS.append(io_diagram(
    "component-analytics-engine", "analytics-engine: the slow models, off the hot path",
    ("engine", "analytics-engine", ("no IB session", "hourly + every 5 min")),
    [
        (("store", "Redis", ("latest_vol_surface",)), "surface"),
        (("store", "Postgres", ("feature + account history",)), "read"),
    ],
    [
        (("engine", "db-writer", ("PCA surface snapshot",)), "db_events"),
        (("store", "Redis", ("GMM regime model",)), "hourly fit"),
        (("store", "Postgres", ("portfolio rollups",)), "every 5 min"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-db-writer", "db-writer: the bus becomes rows",
    ("engine", "db-writer", ("no IB session", "batches, retries")),
    [
        (("store", "Redis channel", ("db_events",)), "subscribe"),
    ],
    [
        (("store", "Postgres", ("5 history tables",)), "batch INSERT"),
        (("stop", "Dead letter", ("a row that keeps failing",)), "park"),
    ],
    note="Only what the vol and analytics engines stream goes through it. Orders, fills and positions are written directly.",
))

DIAGRAMS.append(io_diagram(
    "component-postgres", "Postgres: the book and its history",
    ("store", "Postgres 16", ("35 tables", "Alembic migrations")),
    [
        (("engine", "execution-engine", ("orders, fills, positions",)), "write"),
        (("engine", "risk-engine", ("greeks, history",)), "write"),
        (("engine", "db-writer", ("surface, signals",)), "write"),
        (("app", "api", ("settings, previews",)), "read / write"),
    ],
    [
        (("external", "S3", ("nightly + pre-deploy dump",)), "backup"),
        (("actor", "Read-only analysis", ("role fxvol_reader",)), "SELECT"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-nginx", "nginx: the only container the internet reaches",
    ("edge", "nginx", ("ports 80 and 443", "TLS, CSP, limits")),
    [
        (("actor", "Browser", ("through CloudFront",)), "HTTPS"),
        (("external", "Let's Encrypt", ("certificate",)), "renewal"),
    ],
    [
        (("app", "desk", ("/ : static files",)), "proxy"),
        (("app", "api", ("/api : 30 req/s per IP",)), "proxy"),
        (("app", "api", ("/ws : 40 sockets per IP",)), "upgrade"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-observability", "observability: what is running, and what it said",
    ("obs", "Prometheus + Loki", ("metrics 7 d", "logs")),
    [
        (("engine", "6 engines + api", ("/metrics",)), "scrape"),
        (("obs", "cAdvisor", ("CPU, memory per container",)), "scrape"),
        (("obs", "alloy", ("container logs",)), "ship"),
    ],
    [
        (("obs", "Grafana", ("dashboards, 127.0.0.1:3000",)), "query"),
        (("obs", "Alertmanager", ("rules in obs/alerts.yml",)), "alerts"),
        (("external", "SNS → mailbox", ("fxvol-alarms",)), "notify"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-execution-engine", "execution-engine: the only one that sends an order",
    ("engine", "execution-engine", ("IB client 5, HTTP 8001", "owns the order lifecycle")),
    [
        (("app", "api", ("submit, cancel, close",)), "HTTP + token"),
        (("external", "IB gateway", ("fills, order status",)), "events"),
        (("external", "IB gateway", ("holdings, account",)), "position sync"),
    ],
    [
        (("external", "IB gateway", ("through one door",)), "placeOrder"),
        (("store", "Postgres", ("orders, fills, positions",)), "write"),
        (("store", "Redis", ("account, marks, positions",)), "publish"),
    ],
    note="Background loops: reaper (30 s), order reconcile and book-versus-broker check (60 s).",
))

DIAGRAMS.append(io_diagram(
    "component-ib-gateway", "IB gateway: the broker session",
    ("external", "IB gateway", ("paper account", "one session per login")),
    [
        (("engine", "market-data", ("client 1",)), "quotes"),
        (("engine", "vol-engine", ("client 2",)), "option chain"),
        (("engine", "risk-engine", ("client 3",)), "marks"),
        (("engine", "execution-engine", ("client 5",)), "orders"),
    ],
    [
        (("external", "Interactive Brokers", ("the market",)), "API session"),
    ],
    note="The four engines reach it through a relay on port 4004. It restarts itself every night (about 2 minutes).",
))

DIAGRAMS.append(io_diagram(
    "component-redis", "Redis: the latest value of everything, and the bus",
    ("store", "Redis 7", ("256 MB, volatile-lru", "keys with a TTL + channels")),
    [
        (("engine", "market-data", ("latest_spot, ticks",)), "set, publish"),
        (("engine", "vol-engine", ("latest_vol_surface",)), "set, publish"),
        (("engine", "risk + execution", ("greeks, account, marks",)), "set, publish"),
    ],
    [
        (("app", "api", ("reads + WebSocket bridge",)), "get, subscribe"),
        (("engine", "db-writer", ("db_events",)), "subscribe"),
        (("engine", "Engines", ("config:changed, halt",)), "subscribe"),
    ],
    note="A channel has no backlog: a message published while a reader is down is lost. The keys carry the state.",
))

DIAGRAMS.append(io_diagram(
    "component-desk", "desk: the trader's screen",
    ("app", "desk", ("React, static bundle", "8 views")),
    [
        (("actor", "Trader / visitor", ("reads are public",)), "clicks"),
        (("app", "api", ("REST /api/v1",)), "JSON"),
        (("app", "api", ("/ws streams",)), "live"),
        (("external", "GitHub", ("docs/ folder",)), "Docs view"),
    ],
    [
        (("app", "api", ("orders, settings",)), "writes (signed in)"),
    ],
))

# ── flows: a path across several containers ──────────────────────────────────
DIAGRAMS.append(chain(
    "flow-tick-to-signal",
    "From a quote to a signal on the desk",
    [
        ("external", "IB", ("spot + option quotes",)),
        ("engine", "market-data", ("latest_spot in Redis",)),
        ("engine", "vol-engine", ("fit the smile per tenor",)),
        ("step", "Surface", ("30 points: 6 tenors x 5",)),
        ("step", "Fair vol", ("realised vol + premium",)),
        ("step", "PCA z-scores", ("level, slope, curvature",)),
        ("store", "Redis + Postgres", ("latest + history",)),
        ("result", "Desk: Signal view", ("rich / cheap, per mode",)),
    ],
    ["ticks", "every 3 min", "PCHIP + SVI", "compare", "project", "publish", "REST + WS"],
))

DIAGRAMS.append(chain(
    "flow-fill-to-pnl",
    "From a fill to the P&L on the desk",
    [
        ("external", "IB", ("execution report",)),
        ("engine", "execution-engine", ("fill row, order state",)),
        ("store", "Postgres", ("order, fill, booked position",)),
        ("engine", "position sync", ("IB holdings, every sync",)),
        ("engine", "risk-engine", ("greeks + P&L per position",)),
        ("engine", "analytics-engine", ("daily + attribution rollups",)),
        ("app", "api", ("portfolio endpoints",)),
        ("result", "Desk: Portfolio, Risk", ("P&L, greeks, VaR",)),
    ],
    ["fill", "write", "open_position", "each cycle", "every 5 min", "read", "REST"],
))

DIAGRAMS.append(chain(
    "flow-config-change",
    "A setting saved on the desk reaches every engine",
    [
        ("actor", "Trader", ("Settings view, signed in",)),
        ("app", "api", ("validate the patch",)),
        ("store", "Postgres", ("a new config version",)),
        ("store", "Redis channel", ("config:changed",)),
        ("engine", "Engines", ("apply on the next cycle",)),
    ],
    ["PUT /admin/config", "append", "publish", "subscribe"],
    note="Invalid patch: 422 and nothing changes. Two saves at once: the second gets 409.",
))

DIAGRAMS.append(chain(
    "flow-order-overview",
    "An order, from the click to the fill",
    [
        ("actor", "Trader", ("ticket on the Trade view",)),
        ("app", "api", ("pre-trade gate",)),
        ("engine", "execution-engine", ("the door: halt, account",)),
        ("external", "IB gateway", ("placeOrder",)),
        ("external", "IB", ("fills or refuses",)),
        ("engine", "execution-engine", ("fill handler",)),
        ("store", "Postgres", ("order + fill rows",)),
        ("result", "Desk", ("blotter, positions",)),
    ],
    ["submit", "HTTP + token", "client 5", "route", "report", "write", "WS + REST"],
    note="A refusal can come from the gate (api), the door (engine) or IB. Each leaves a reason the desk shows.",
))

# ── decisions ────────────────────────────────────────────────────────────────
DIAGRAMS.append(chain(
    "decision-order-refusal",
    "What can refuse an order: facts, and the trader's own limits",
    [
        ("actor", "Order", ("placed by the trader",)),
        ("step", "Facts", ("halt off? data fresh?",)),
        ("step", "Trader's limits", ("only those typed",)),
        ("result", "Sent to the broker", ("no confirmation asked",)),
    ],
    ["submit", "pass", "pass"],
    note="A limit the code computed never refuses. A failed check stops the order and says why.",
))

DIAGRAMS.append(chain(
    "decision-docs-from-github",
    "A docs page, from the editor to the site",
    [
        ("actor", "Author", ("Markdown in docs/",)),
        ("external", "GitHub, main", ("the pushed file",)),
        ("app", "Desk: Docs view", ("reads at view time",)),
        ("result", "Rendered page", ("within 5 minutes",)),
    ],
    ["git push", "fetch", "render"],
    note="No build and no deploy: the trading stack is not touched by a docs change.",
))

DIAGRAMS.append(chain(
    "decision-host-loss",
    "One host: what a loss costs",
    [
        ("stop", "Host lost", ("everything stops",)),
        ("step", "New server", ("the setup script",)),
        ("store", "Latest dump", ("from S3: nightly or pre-deploy",)),
        ("result", "Running again", ("gateway + certificate by hand",)),
    ],
    ["rebuild", "restore", "deploy"],
))


def main() -> int:
    check = "--check" in sys.argv[1:]
    stale: list[str] = []
    names = [d.name for d in DIAGRAMS]
    assert len(names) == len(set(names)), "two diagrams share a name"
    for d in DIAGRAMS:
        path = OUT / f"{d.name}.svg"
        svg = d.svg()
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == svg:
            continue
        if check:
            stale.append(path.relative_to(ROOT).as_posix())
        else:
            path.write_text(svg, encoding="utf-8", newline="\n")
    if stale:
        print("stale diagrams, run python scripts/docs/gen_diagrams.py:\n  " + "\n  ".join(stale))
        return 1
    print(f"{len(DIAGRAMS)} diagrams {'current' if check else 'written'}")
    return 0


# kept importable for the helpers' callers
__all__ = ["DIAGRAMS", "chain", "io_diagram", "main"]

if __name__ == "__main__":
    sys.exit(main())
