"""The block diagrams of the docs, as data. Writes docs/diagrams/<name>.svg.

    python scripts/docs/gen_diagrams.py           # (re)write the SVG files
    python scripts/docs/gen_diagrams.py --check   # exit 1 when a file is stale

To add a diagram: append a ``Diagram``, an ``io_diagram`` or a ``chain`` to
``DIAGRAMS`` below, run the script, embed the file in the page.

Two rules, enforced by a test:

- A box drawn as a container is named exactly as its service in
  ``docker-compose.yml`` (``frontend``, not "desk"; ``postgres``, not
  "the database").
- What is not a container takes another shape: a person, an external system,
  a piece of data, a step. The shapes and colours are in
  ``scripts/docs/blocks.py``.

A test runs ``--check``, so a diagram edited by hand, or a spec changed
without regenerating, fails CI.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blocks import Diagram, Edge, Node, Zone, chain, io_diagram

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "diagrams"

DIAGRAMS: list[Diagram] = []

OBS = ("prometheus", "alertmanager", "grafana", "loki", "alloy", "tempo", "otel-collector", "cadvisor", "docker-socket-proxy")

# ── the map: every container of docker-compose.yml ───────────────────────────
DIAGRAMS.append(Diagram(
    "map-system",
    "The system: every container, and who talks to whom",
    nodes=[
        Node("trader", 0, 2, "person", "Trader", ("a browser",), width=150),
        Node("nginx", 1, 2, "edge", "nginx", ("TLS, rate limits",), width=150),
        Node("frontend", 2, 0.7, "app", "frontend", ("the desk: static files",), width=150),
        Node("api", 2, 2, "app", "api", ("REST + WebSocket",), width=150),
        Node("redis", 3, 0, "store", "redis", ("latest values + bus",), width=150),
        Node("db-writer", 3, 1.25, "engine", "db-writer", ("bus → rows",), width=150),
        Node("postgres", 3, 4, "store", "postgres", ("the book, the history",), width=150),
        Node("market-data", 4, 0, "engine", "market-data", ("spot ticks, bars",), width=150),
        Node("vol-engine", 4, 1, "engine", "vol-engine", ("surface, signals",), width=150),
        Node("risk-engine", 4, 2, "engine", "risk-engine", ("greeks, P&L",), width=150),
        Node("execution-engine", 4, 3, "engine", "execution-engine", ("orders, fills",), width=150),
        Node("analytics-engine", 4, 4, "engine", "analytics-engine", ("hourly models",), width=150),
        Node("ib-gateway", 5, 1.5, "third", "ib-gateway", ("broker session",), width=150),
        Node("ib", 5, 3.1, "external", "Interactive Brokers", ("the broker",), width=150),
        # the obs profile: nine containers, on no request path
        *(Node(name, (i % 3) * 0.83, 4.15 + (i // 3) * 0.5, "obs", name, width=138) for i, name in enumerate(OBS)),
    ],
    edges=[
        Edge("trader", "nginx", "HTTPS"),
        Edge("nginx", "frontend"),
        Edge("nginx", "api", "/api /ws"),
        Edge("api", "redis", "read", shift=0.55),
        Edge("api", "postgres", "read / write", shift=0.6),
        Edge("api", "execution-engine", "orders (HTTP)", shift=0.5),
        Edge("market-data", "redis"),
        Edge("vol-engine", "redis", both=True),
        Edge("risk-engine", "redis", both=True),
        Edge("redis", "db-writer", "db_events"),
        Edge("db-writer", "postgres"),
        Edge("risk-engine", "postgres"),
        Edge("execution-engine", "postgres"),
        Edge("analytics-engine", "postgres", both=True),
        Edge("market-data", "ib-gateway"),
        Edge("vol-engine", "ib-gateway"),
        Edge("risk-engine", "ib-gateway"),
        Edge("execution-engine", "ib-gateway", "orders"),
        Edge("ib-gateway", "ib"),
    ],
    zones=[Zone("observability · obs profile", OBS)],
    col_w=175,
    note="The observability containers scrape and collect from all the others; none is on a request path.",
))

# ── how to read the docs ─────────────────────────────────────────────────────
DIAGRAMS.append(chain(
    "map-three-levels",
    "Three levels: from the whole to the detail",
    [
        ("person", "A question", ("\"an order to IB fails\"",)),
        ("step", "1. The map", ("which boxes, which arrow",)),
        ("step", "2. A part or a path", ("components/ and flows/",)),
        ("step", "3. The detail", ("reference/, runbooks, code",)),
    ],
    ["start", "pick the arrow", "go deeper"],
))

# ── components: what comes in, the container, what goes out ──────────────────
DIAGRAMS.append(io_diagram(
    "component-api", "api: the one door for the frontend",
    ("app", "api", ("FastAPI, port 8000", "REST /api/v1 + /ws")),
    [
        (("edge", "nginx", ("every browser request",)), "HTTP, WS"),
        (("store", "redis", ("latest values, channels",)), "read, subscribe"),
        (("store", "postgres", ("book, history, settings",)), "read / write"),
    ],
    [
        (("app", "frontend", ("JSON and live streams",)), "answers"),
        (("engine", "execution-engine", ("the only order sender",)), "orders (HTTP)"),
        (("data", "config:changed", ("Redis channel",)), "publish"),
    ],
    note="The api never talks to the broker: an order goes to execution-engine, which owns the broker session.",
))

DIAGRAMS.append(io_diagram(
    "component-market-data", "market-data: the spot price, alive",
    ("engine", "market-data", ("IB client 1", "poll 4x / s when open")),
    [
        (("third", "ib-gateway", ("EUR/USD quote stream",)), "ticks"),
        (("third", "ib-gateway", ("historical bars",)), "every 15 min"),
    ],
    [
        (("data", "latest_spot:EURUSD", ("Redis key, lives 30 s",)), "every change"),
        (("data", "ticks", ("Redis channel, throttled",)), "publish"),
        (("data", "bars:EURUSD:*", ("Redis key",)), "cache"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-vol-engine", "vol-engine: from option quotes to a surface and signals",
    ("engine", "vol-engine", ("IB client 2", "one cycle every 3 min")),
    [
        (("data", "latest_spot:EURUSD", ("Redis key",)), "spot"),
        (("third", "ib-gateway", ("EUR/USD option chain",)), "quotes"),
        (("data", "analytics:pc3_history", ("Redis key",)), "PC3 history"),
    ],
    [
        (("data", "latest_vol_surface", ("Redis key, lives 10 min",)), "surface"),
        (("data", "vol_update", ("Redis channel",)), "publish"),
        (("data", "db_events", ("Redis channel → db-writer",)), "4 history tables"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-risk-engine", "risk-engine: greeks and P&L of every open position",
    ("engine", "risk-engine", ("IB client 3", "5 s open, 15 s closed")),
    [
        (("data", "latest_spot:EURUSD", ("Redis key",)), "spot"),
        (("data", "latest_vol_surface", ("Redis key",)), "vols"),
        (("data", "open_position", ("Postgres table",)), "the book"),
    ],
    [
        (("data", "open_position", ("greek columns",)), "each cycle"),
        (("data", "open_position_history", ("Postgres table",)), "every minute"),
        (("data", "latest_greeks:portfolio", ("Redis key",)), "publish"),
    ],
    note="It also prunes its history tables once a day (02:30 UTC).",
))

DIAGRAMS.append(io_diagram(
    "component-analytics-engine", "analytics-engine: the slow models, off the hot path",
    ("engine", "analytics-engine", ("no IB session", "hourly + every 5 min")),
    [
        (("data", "latest_vol_surface", ("Redis key",)), "surface"),
        (("data", "pca_surface_snapshot_history", ("Postgres table",)), "read"),
        (("data", "account_history", ("Postgres table",)), "read"),
    ],
    [
        (("data", "db_events", ("Redis channel → db-writer",)), "PCA snapshot"),
        (("data", "analytics:pc3_history", ("Redis key",)), "hourly"),
        (("data", "portfolio_daily", ("Postgres table",)), "every 5 min"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-db-writer", "db-writer: the bus becomes rows",
    ("engine", "db-writer", ("no IB session", "batches, retries")),
    [
        (("data", "db_events", ("Redis channel",)), "subscribe"),
    ],
    [
        (("data", "5 history tables", ("Postgres",)), "batch INSERT"),
        (("data", "db_writer_dead_letter", ("a row that keeps failing",)), "park"),
    ],
    note="Only what vol-engine and analytics-engine stream goes through it. Orders, fills and positions are written directly.",
))

DIAGRAMS.append(io_diagram(
    "component-postgres", "postgres: the book and its history",
    ("store", "postgres", ("Postgres 16, 35 tables", "Alembic migrations")),
    [
        (("engine", "execution-engine", ("orders, fills, positions",)), "write"),
        (("engine", "risk-engine", ("greeks, history",)), "write"),
        (("engine", "db-writer", ("surface, signals",)), "write"),
        (("app", "api", ("settings, previews",)), "read / write"),
    ],
    [
        (("external", "S3", ("nightly + pre-deploy dump",)), "backup"),
        (("person", "Analyst", ("role fxvol_reader",)), "SELECT"),
    ],
))

DIAGRAMS.append(io_diagram(
    "component-nginx", "nginx: the only container the internet reaches",
    ("edge", "nginx", ("ports 80 and 443", "TLS, CSP, limits")),
    [
        (("person", "Browser", ("through CloudFront",)), "HTTPS"),
        (("external", "Let's Encrypt", ("certificate",)), "renewal"),
    ],
    [
        (("app", "frontend", ("/ : static files",)), "proxy"),
        (("app", "api", ("/api : 30 req/s per IP",)), "proxy"),
        (("app", "api", ("/ws : 40 sockets per IP",)), "upgrade"),
    ],
))

DIAGRAMS.append(Diagram(
    "component-observability",
    "observability: nine containers that watch the others",
    nodes=[
        Node("scraped", 0, 0.5, "group", "api + 6 engines", ("/metrics, traces",), width=150),
        Node("all", 0, 2.5, "group", "every container", ("stdout, CPU, memory",), width=150),
        Node("cadvisor", 1, 2, "obs", "cadvisor", ("CPU, memory",), width=150),
        Node("docker-socket-proxy", 1, 3, "obs", "docker-socket-proxy", ("read-only Docker API",), width=150),
        Node("otel-collector", 1, 0, "obs", "otel-collector", ("receives traces",), width=150),
        Node("prometheus", 2, 1, "obs", "prometheus", ("metrics, 7 days",), width=150),
        Node("alloy", 2, 3, "obs", "alloy", ("ships the logs",), width=150),
        Node("alertmanager", 3, 1, "obs", "alertmanager", ("rules → alerts",), width=150),
        Node("loki", 3, 3, "obs", "loki", ("logs",), width=150),
        Node("tempo", 3, 0, "obs", "tempo", ("traces",), width=150),
        Node("grafana", 4, 2, "obs", "grafana", ("127.0.0.1:3000",), width=150),
        Node("sns", 5, 1, "external", "SNS → mailbox", ("fxvol-alarms",), width=150),
        Node("operator", 5, 2, "person", "Operator", ("dashboards",), width=150),
    ],
    edges=[
        Edge("scraped", "prometheus", "scrape", shift=0.35),
        Edge("all", "cadvisor"),
        Edge("cadvisor", "prometheus"),
        Edge("all", "docker-socket-proxy"),
        Edge("docker-socket-proxy", "alloy"),
        Edge("alloy", "loki", "logs"),
        Edge("scraped", "otel-collector", "traces"),
        Edge("otel-collector", "tempo"),
        Edge("prometheus", "alertmanager", "alerts"),
        Edge("alertmanager", "sns"),
        Edge("prometheus", "grafana"),
        Edge("loki", "grafana"),
        Edge("tempo", "grafana"),
        Edge("grafana", "operator"),
    ],
    zones=[Zone("observability · obs profile", OBS)],
    col_w=175,
))

DIAGRAMS.append(io_diagram(
    "component-execution-engine", "execution-engine: the only one that sends an order",
    ("engine", "execution-engine", ("IB client 5, HTTP 8001", "owns the order lifecycle")),
    [
        (("app", "api", ("submit, cancel, close",)), "HTTP + token"),
        (("third", "ib-gateway", ("fills, order status",)), "events"),
        (("third", "ib-gateway", ("holdings, account",)), "position sync"),
    ],
    [
        (("third", "ib-gateway", ("through one door",)), "placeOrder"),
        (("data", "trade_order, trade_fill", ("Postgres tables",)), "write"),
        (("data", "account_snapshot", ("Redis key + channels",)), "publish"),
    ],
    note="Background loops: reaper (30 s), order reconcile and book-versus-broker check (60 s).",
))

DIAGRAMS.append(io_diagram(
    "component-ib-gateway", "ib-gateway: the broker session",
    ("third", "ib-gateway", ("paper account", "one session per login")),
    [
        (("engine", "market-data", ("client 1",)), "quotes"),
        (("engine", "vol-engine", ("client 2",)), "option chain"),
        (("engine", "risk-engine", ("client 3",)), "marks"),
        (("engine", "execution-engine", ("client 5",)), "orders"),
    ],
    [
        (("external", "Interactive Brokers", ("the broker",)), "API session"),
    ],
    note="The four engines reach it through a relay on port 4004. It restarts itself every night (about 2 minutes).",
))

DIAGRAMS.append(io_diagram(
    "component-redis", "redis: the latest value of everything, and the bus",
    ("store", "redis", ("Redis 7, 256 MB", "keys with a TTL + channels")),
    [
        (("engine", "market-data", ("latest_spot, ticks",)), "set, publish"),
        (("engine", "vol-engine", ("latest_vol_surface",)), "set, publish"),
        (("engine", "risk-engine", ("latest_greeks",)), "set, publish"),
        (("engine", "execution-engine", ("account, marks",)), "set, publish"),
    ],
    [
        (("app", "api", ("reads + WebSocket bridge",)), "get, subscribe"),
        (("engine", "db-writer", ("db_events",)), "subscribe"),
        (("group", "the engines", ("config:changed, halt",)), "subscribe"),
    ],
    note="A channel has no backlog: a message published while a reader is down is lost. The keys carry the state.",
))

DIAGRAMS.append(io_diagram(
    "component-frontend", "frontend: the desk, the trader's screen",
    ("app", "frontend", ("React, static bundle", "8 views")),
    [
        (("person", "Trader", ("reads are public",)), "clicks"),
        (("app", "api", ("REST /api/v1 and /ws",)), "JSON, live"),
        (("external", "GitHub", ("the docs/ folder",)), "Docs view"),
    ],
    [
        (("app", "api", ("orders, settings",)), "writes (signed in)"),
    ],
    note="The frontend container only serves files; everything the screen shows comes from api, through nginx.",
))

# ── flows: a path across several containers ──────────────────────────────────
DIAGRAMS.append(chain(
    "flow-tick-to-signal",
    "From a quote to a signal on the Signal view",
    [
        ("external", "Interactive Brokers", ("spot + option quotes",)),
        ("engine", "market-data", ("writes latest_spot",)),
        ("engine", "vol-engine", ("fits the smile per tenor",)),
        ("step", "Surface", ("30 points: 6 tenors x 5",)),
        ("step", "Fair vol", ("realised vol + premium",)),
        ("step", "PCA z-scores", ("level, slope, curvature",)),
        ("data", "latest_vol_surface", ("Redis key + history tables",)),
        ("app", "frontend", ("Signal view: rich / cheap",)),
    ],
    ["ticks", "every 3 min", "PCHIP + SVI", "compare", "project", "publish", "via api"],
    note="Surface, fair vol and z-scores are steps inside vol-engine, not containers.",
))

DIAGRAMS.append(chain(
    "flow-fill-to-pnl",
    "From a fill to the P&L on the Portfolio view",
    [
        ("external", "Interactive Brokers", ("execution report",)),
        ("engine", "execution-engine", ("fill handler",)),
        ("data", "trade_order, trade_fill", ("Postgres tables",)),
        ("data", "open_position", ("mirrored from the broker",)),
        ("engine", "risk-engine", ("greeks + P&L per position",)),
        ("engine", "analytics-engine", ("daily + attribution rollups",)),
        ("app", "api", ("portfolio routes",)),
        ("app", "frontend", ("Portfolio and Risk views",)),
    ],
    ["fill", "write", "position sync", "each cycle", "every 5 min", "read", "REST"],
))

DIAGRAMS.append(chain(
    "flow-config-change",
    "A setting saved on the Settings view reaches every engine",
    [
        ("person", "Trader", ("signed in",)),
        ("app", "frontend", ("Settings view",)),
        ("app", "api", ("validates the patch",)),
        ("data", "config_vol_engine", ("Postgres: a new version",)),
        ("data", "config:changed", ("Redis channel",)),
        ("group", "the engines", ("apply the new version",)),
    ],
    ["edit", "PUT /admin/config", "append", "publish", "subscribe"],
    note="Invalid patch: 422 and nothing changes. Two saves at once: the second gets 409.",
))

DIAGRAMS.append(chain(
    "flow-order-overview",
    "An order, from the click to the fill",
    [
        ("person", "Trader", ("a ticket",)),
        ("app", "frontend", ("Trade view",)),
        ("app", "api", ("pre-trade gate",)),
        ("engine", "execution-engine", ("the door: halt, account",)),
        ("third", "ib-gateway", ("placeOrder",)),
        ("external", "Interactive Brokers", ("fills or refuses",)),
        ("engine", "execution-engine", ("fill handler",)),
        ("data", "trade_order, trade_fill", ("Postgres tables",)),
    ],
    ["submit", "POST", "HTTP + token", "client 5", "route", "report", "write"],
    note="A refusal can come from the gate (api), the door (execution-engine) or the broker. Each leaves a reason.",
))

# ── decisions ────────────────────────────────────────────────────────────────
DIAGRAMS.append(chain(
    "decision-order-refusal",
    "What can refuse an order: facts, and the trader's own limits",
    [
        ("person", "Trader", ("places an order",)),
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
        ("person", "Author", ("Markdown in docs/",)),
        ("external", "GitHub", ("the file on main",)),
        ("app", "frontend", ("Docs view, reads at view time",)),
        ("result", "Rendered page", ("within 5 minutes",)),
    ],
    ["git push", "fetch", "render"],
    note="No build and no deploy: no container is rebuilt for a docs change.",
))

DIAGRAMS.append(chain(
    "decision-host-loss",
    "One host: what a loss costs",
    [
        ("stop", "Host lost", ("every container stops",)),
        ("step", "New server", ("the setup script",)),
        ("external", "S3", ("latest postgres dump",)),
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


__all__ = ["DIAGRAMS", "main"]

if __name__ == "__main__":
    sys.exit(main())
