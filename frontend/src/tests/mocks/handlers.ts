import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

// REST mocks reused across unit + store tests. Hooks/panels PRs extend this list.
export const handlers = [
  http.get("*/api/v1/health", () => HttpResponse.json({ status: "OK" })),

  // Auth (single-trader) — store/LoginModal tests drive these.
  http.get("*/api/v1/auth/me", () => HttpResponse.json({ authenticated: false })),
  http.post("*/api/v1/auth/login", () => HttpResponse.json({ authenticated: true })),
  http.post("*/api/v1/auth/logout", () => HttpResponse.json({ authenticated: false })),

  // Live-wiring defaults (regime gate, working orders, scenarios) — empty/neutral.
  http.get("*/api/v1/regime/state", () =>
    HttpResponse.json({ gate: { authorized: true, reason: "calm", size_mult: 1 } }),
  ),
  http.get("*/api/v1/orders", () => HttpResponse.json({ orders: [] })),
  http.get("*/api/v1/portfolio/pnl-attribution", () =>
    HttpResponse.json({
      lookback_hours: 24,
      totals: { actual_pnl_usd: 0, delta_pnl_usd: 0, gamma_pnl_usd: 0, vega_pnl_usd: 0, theta_pnl_usd: 0, residual_usd: 0 },
      per_position: [],
    }),
  ),
  http.get("*/api/v1/dev/cycle-progress", () =>
    HttpResponse.json({ cycle_started_at: null, stage: null, task: null, completed: [] }),
  ),
  http.get("*/api/v1/portfolio/scenarios", () =>
    HttpResponse.json({ by_spot: [], by_iv: [], n_positions: 0 }),
  ),

  http.get("*/api/v1/vol/surface", ({ request }) => {
    const url = new URL(request.url);
    return HttpResponse.json({
      // The shape the vol engine publishes: tenor -> pillar -> { iv, strike }.
      // This mock served a flat grid (tenors / strikes / vols) retired long
      // ago, so a test could pass on a payload the api never sends (audit 07, T7-09).
      symbol: url.searchParams.get("symbol") ?? "EURUSD",
      timestamp: "2026-04-20T12:00:00Z",
      as_of: "2026-04-20T12:00:00Z",
      source: "live",
      stale: false,
      age_s: 30,
      surface: {
        "1M": {
          "10dp": { iv: 0.0742, strike: 1.0544 },
          "25dp": { iv: 0.0668, strike: 1.0713 },
          atm: { iv: 0.0627, strike: 1.0866 },
          "25dc": { iv: 0.0626, strike: 1.1011 },
          "10dc": { iv: 0.0658, strike: 1.1158 },
        },
        "3M": {
          "10dp": { iv: 0.0781, strike: 1.0321 },
          "25dp": { iv: 0.0702, strike: 1.0607 },
          atm: { iv: 0.0655, strike: 1.0871 },
          "25dc": { iv: 0.0649, strike: 1.1124 },
          "10dc": { iv: 0.0684, strike: 1.1379 },
        },
      },
    });
  }),

  http.post("*/api/v1/price", async ({ request }) => {
    const body = (await request.json()) as { spot: number; volatility: number };
    return HttpResponse.json({ price: body.spot * body.volatility });
  }),

  // Desk live-data defaults (R11) — the voldesk provider fetches these on mount
  // in live mode. Minimal valid payloads; tests override with server.use(...).
  http.get("*/api/v1/vol/term-structure", () =>
    HttpResponse.json({ symbol: "EURUSD", timestamp: "2026-06-16T00:00:00Z", pillars: [] }),
  ),
  http.get("*/api/v1/signals/pca/state", () =>
    HttpResponse.json({ state: "stable", model_version: "test", signals: {} }),
  ),
  http.get("*/api/v1/signals/pca/model", () =>
    HttpResponse.json({ active: true, version: "test", variance_explained: null }),
  ),
  http.get("*/api/v1/signals/pca/history", () => HttpResponse.json([])),
  http.get("*/api/v1/health/extended", () =>
    HttpResponse.json({
      status: "OK",
      components: { redis: "OK", database: "OK", engines: { market_data: "OK", vol_engine: "OK", risk_engine: "OK" } },
    }),
  ),
  http.get("*/api/v1/dev/engines", () =>
    HttpResponse.json({ engines: [], ib_gateway: { status: "OK" } }),
  ),
  http.get("*/api/v1/admin/config", () =>
    HttpResponse.json({ version: 0, config: {}, updated_at: "2026-06-16T00:00:00Z", updated_by: null, comment: null }),
  ),
  http.get("*/api/v1/admin/config/history", () => HttpResponse.json([])),
  http.get("*/api/v1/positions/open", () => HttpResponse.json([])),
  http.get("*/api/v1/trade/limits", () => HttpResponse.json({})),
  http.get("*/api/v1/trade/spot-orders", () => HttpResponse.json([])),
  http.get("*/api/v1/trade/book", () => HttpResponse.json({ capital_total_usd: 0, margin_used_usd: 0 })),
  http.get("*/api/v1/regime/events", () => HttpResponse.json([])),
  http.get("*/api/v1/portfolio/cash", () =>
    HttpResponse.json({ currencies: [], total_usd: 0, eurusd_spot: null, freshness: "missing" }),
  ),
  http.get("*/api/v1/portfolio/account", () =>
    HttpResponse.json({ latest: null, prev_24h: null, freshness: "missing" }),
  ),
  http.get("*/api/v1/portfolio/vega-per-tenor", () => HttpResponse.json([])),
  http.get("*/api/v1/portfolio/stats", () =>
    HttpResponse.json({ sharpe: null, max_drawdown_pct: null, current_drawdown_pct: null, hit_rate: null, cum_realized_usd: 0, cum_unrealized_usd: 0, n_closed: 0, n_open: 0, n_days: 0 }),
  ),
  http.get("*/api/v1/portfolio/daily-pnl", () => HttpResponse.json({ days: 90, series: [], total_realized_usd: 0 })),
  http.get("*/api/v1/portfolio/pnl-attribution", () => HttpResponse.json({ totals: {}, per_position: [] })),
  http.get("*/api/v1/portfolio/equity-curve", () => HttpResponse.json([])),
  http.get("*/api/v1/portfolio/pin-risk", () => HttpResponse.json({ rows: [] })),
  http.get("*/api/v1/portfolio/stress-grid", () => HttpResponse.json({ grid: [] })),
  http.get("*/api/v1/portfolio/greek-pnl-history", () => HttpResponse.json([])),
  http.get("*/api/v1/portfolio/valuation-history", () => HttpResponse.json([])),
  http.get("*/api/v1/portfolio/var", () =>
    HttpResponse.json({ var_95_usd: null, var_99_usd: null, es_99_usd: null, n_days: 0, method: "historical", hist: [] }),
  ),
  http.get("*/api/v1/portfolio/risk-per-tenor", () => HttpResponse.json([])),
];

export const server = setupServer(...handlers);
