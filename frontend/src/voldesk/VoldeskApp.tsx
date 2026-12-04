/**
 * VOLDESK — user-facing trading desk shell.
 *
 * Ported from the standalone prototype (`frontend/Option Trading System/`,
 * `js/app.jsx`) into the Vite/TS app. Lot 1 = shell only: Topbar + left Rail
 * (incl. the Dev tab) + hash routing. The five business views land in later
 * lots; for now each route renders a <ComingSoon> placeholder.
 *
 * Routing model:
 *   - internal views route by hash (#trade, #signals…) — cheap, no reload.
 *   - the "Dev" rail item is a FULL-PAGE nav to `${BASE_URL}dev` (the dev
 *     console is a separate path-routed root in main.tsx). Base-aware via
 *     import.meta.env.BASE_URL so it survives the deploy subpath.
 */
import type { JSX } from "react";
import { useEffect, useState, type ReactNode } from "react";
import "./voldesk.css";
import { useAuthStore } from "../store/authStore";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { LoginModal } from "./auth/LoginModal";
import { BuildStamp } from "./components/BuildStamp";
import { MarketDataAttribution } from "./components/DataAttribution";
import { useTicks } from "./data/deskData";
import { useTweaks } from "./useTweaks";
import { DashboardView } from "./views/DashboardView";
import { TradeView } from "./views/TradeView";
import { SignalsView } from "./views/SignalsView";
import { RiskView } from "./views/RiskView";
import { PortfolioView } from "./views/PortfolioView";
import { SystemView } from "./views/SystemView";
import { SettingsView } from "./views/SettingsView";
import { DocsView } from "./views/DocsView";
import { useMarketOpen } from "../hooks/useMarketOpen";
import { FEED_TONE_COLOR, feedState } from "../utils/marketHours";

const ICONS: Record<string, ReactNode> = {
  dashboard: (
    <g>
      <rect x="2" y="2" width="6" height="6" rx="1" />
      <rect x="10" y="2" width="6" height="6" rx="1" />
      <rect x="2" y="10" width="6" height="6" rx="1" />
      <rect x="10" y="10" width="6" height="6" rx="1" />
    </g>
  ),
  trade: (
    <g>
      <line x1="5" y1="2" x2="5" y2="16" />
      <rect x="3" y="5" width="4" height="7" />
      <line x1="13" y1="3" x2="13" y2="15" />
      <rect x="11" y="7" width="4" height="6" />
    </g>
  ),
  signals: (
    <g>
      <polyline points="2,2 2,16 16,16" fill="none" />
      <rect x="4" y="10" width="2.4" height="4" />
      <rect x="7.5" y="6" width="2.4" height="8" />
      <rect x="11" y="8" width="2.4" height="6" />
    </g>
  ),
  risk: (
    <g>
      <rect x="2" y="2" width="14" height="14" rx="1" fill="none" />
      <line x1="2" y1="7" x2="16" y2="7" />
      <line x1="2" y1="11" x2="16" y2="11" />
      <line x1="7" y1="2" x2="7" y2="16" />
      <line x1="11" y1="2" x2="11" y2="16" />
    </g>
  ),
  portfolio: (
    <g>
      <circle cx="9" cy="9" r="7" fill="none" />
      <path d="M9 9 L9 2 A7 7 0 0 1 15 12 Z" />
    </g>
  ),
  system: (
    <g>
      <rect x="2" y="2" width="14" height="3.5" rx="1" />
      <rect x="2" y="7.5" width="14" height="3.5" rx="1" />
      <rect x="2" y="13" width="14" height="3.5" rx="1" />
    </g>
  ),
  docs: (
    <g>
      <path d="M9 4 C7 2.6 4.5 2.4 2 3 V14.5 C4.5 13.9 7 14.1 9 15.5 C11 14.1 13.5 13.9 16 14.5 V3 C13.5 2.4 11 2.6 9 4 Z" />
      <line x1="9" y1="4" x2="9" y2="15.5" />
    </g>
  ),
  settings: (
    <g>
      <line x1="2" y1="5" x2="16" y2="5" />
      <circle cx="12" cy="5" r="2" fill="var(--bg)" />
      <line x1="2" y1="13" x2="16" y2="13" />
      <circle cx="6" cy="13" r="2" fill="var(--bg)" />
    </g>
  ),
};

interface NavItem {
  id: string;
  label: string;
}

const NAV: NavItem[] = [
  { id: "dashboard", label: "Dashboard" },
  { id: "trade", label: "Trade" },
  { id: "signals", label: "Signal" },
  { id: "risk", label: "Risk" },
  { id: "portfolio", label: "Portfolio" },
];

const TITLES: Record<string, [string, string]> = {
  dashboard: ["Dashboard", ""],
  trade: ["Trade", ""],
  signals: ["Signal", "IV surface · PCA modes · fair vol gate"],
  risk: ["Risk", ""],
  portfolio: ["Portfolio", ""],
  system: ["System", "Infrastructure & diagnostics"],
  docs: ["Docs", "How the system is built and why · read from the repo's docs/ folder"],
  settings: ["Settings", "Versioned configuration"],
};

interface TickerView {
  mid: number | null;
  bid: number | null;
  ask: number | null;
  dir: number;
  status: "live" | "stale" | "missing";
}

// The clock shows the viewer's local time — label it with the real UTC offset
// (a hard-coded "UTC+1" was wrong half the year and for non-CET visitors).
const TZ_LABEL = (() => {
  const mins = -new Date().getTimezoneOffset();
  const sign = mins >= 0 ? "+" : "−";
  const h = Math.floor(Math.abs(mins) / 60);
  const m = Math.abs(mins) % 60;
  return `UTC${sign}${h}${m ? ":" + String(m).padStart(2, "0") : ""}`;
})();

function Topbar({
  ticker,
  clock,
  authed,
  onAuthClick,
}: {
  ticker: TickerView;
  clock: string;
  authed: boolean;
  onAuthClick: () => void;
}): JSX.Element {
  const { mid, bid, ask, dir, status } = ticker;
  const has = mid !== null;
  // dir is 0 until a second tick gives a direction: no arrow, no colour.
  const arrow = dir > 0 ? "▲" : dir < 0 ? "▼" : "";
  // "no feed" only while the market is open: on a weekend the quiet stream
  // is the calendar, not an outage, and the badge says so.
  const marketOpen = useMarketOpen();
  const feed = feedState(status, marketOpen);
  const dotColor = FEED_TONE_COLOR[feed.tone];
  const stateLabel = feed.label;
  return (
    <header className="topbar">
      <div className="brand">
        <span className="brand-mark">◤</span> VOLDESK <span className="brand-sub mono">FX VOL</span>
      </div>
      <div className="pair-sel">
        <select defaultValue="EURUSD" aria-label="Currency pair">
          <option>EURUSD</option>
        </select>
      </div>
      <div className="ticker">
        <span className={"ticker-mid mono " + (dir > 0 ? "pos" : dir < 0 ? "neg" : "")}>
          {has ? mid.toFixed(5) : "—"} {has ? arrow : ""}
        </span>
        <span className="ticker-ba mono dim">
          {bid !== null && ask !== null ? `${bid.toFixed(5)} / ${ask.toFixed(5)}` : "— / —"}
        </span>
      </div>
      <div className="tb-spacer" />
      <span className={"tb-badge " + (status === "live" ? "open" : "")} data-feed={feed.tone}>
        <span className="status-dot" style={{ background: dotColor }} />
        {stateLabel}
      </span>
      <span className="tb-badge paper">PAPER</span>
      {authed ? (
        <>
          <span className="tb-badge auth in">● Trader</span>
          <button className="tb-badge auth-out" onClick={onAuthClick} title="Sign out" data-testid="auth-btn">
            Sign out
          </button>
        </>
      ) : (
        <button className="tb-badge auth" onClick={onAuthClick} title="Sign in" data-testid="auth-btn">
          Sign in
        </button>
      )}
      <span className="tb-clock mono">
        {clock} <span className="dim">{TZ_LABEL}</span>
      </span>
    </header>
  );
}

function NavIcon({ id, fill = "currentColor" }: { id: string; fill?: string }): JSX.Element {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" stroke="currentColor" strokeWidth="1.5" fill={fill}>
      {ICONS[id]}
    </svg>
  );
}

function Rail({
  route,
  go,
  labels,
}: {
  route: string;
  go: (r: string) => void;
  labels: boolean;
}): JSX.Element {
  // Dev console lives at a separate path-routed root (main.tsx). Full-page nav,
  // base-aware so it stays correct under the deploy subpath.
  const openDev = (): void => {
    window.location.href = `${import.meta.env.BASE_URL}dev`;
  };
  return (
    <nav className={"rail " + (labels ? "" : "rail-icons")}>
      {NAV.map((n) => (
        <button
          key={n.id}
          className={"rail-item " + (route === n.id ? "on" : "")}
          onClick={() => go(n.id)}
          title={n.label}
        >
          <NavIcon id={n.id} />
          {labels && <span>{n.label}</span>}
          {route === n.id && <span className="rail-active" />}
        </button>
      ))}
      <div className="rail-sep" />
      <button
        className={"rail-item " + (route === "docs" ? "on" : "")}
        onClick={() => go("docs")}
        title="Docs"
      >
        <NavIcon id="docs" fill="none" />
        {labels && <span>Docs</span>}
        {route === "docs" && <span className="rail-active" />}
      </button>
      <button
        className={"rail-item " + (route === "settings" ? "on" : "")}
        onClick={() => go("settings")}
        title="Settings"
      >
        <NavIcon id="settings" fill="none" />
        {labels && <span>Settings</span>}
      </button>
      <button className="rail-item" onClick={openDev} title="Dev console">
        <NavIcon id="system" />
        {labels && <span>Dev</span>}
      </button>
      <MarketDataAttribution />
      <BuildStamp />
    </nav>
  );
}

export default function VoldeskApp(): JSX.Element {
  const [t, setTweak] = useTweaks();
  const [route, setRoute] = useState<string>(() => location.hash.slice(1) || "dashboard");
  const [clock, setClock] = useState<string>("");
  // Live EURUSD ticks via the shared desk domain (/ws/ticks, one WS connection).
  const tick = useTicks();
  // setTweak is wired for the (not-yet-ported) Settings/Tweaks UI.
  void setTweak;

  // Auth — probe /me once on mount; the topbar control toggles login/logout.
  const authenticated = useAuthStore((s) => s.authenticated);
  const refreshAuth = useAuthStore((s) => s.refresh);
  const logout = useAuthStore((s) => s.logout);
  const [loginOpen, setLoginOpen] = useState(false);
  useEffect(() => {
    void refreshAuth();
  }, [refreshAuth]);
  const onAuthClick = (): void => {
    if (authenticated) void logout();
    else setLoginOpen(true);
  };

  const go = (r: string): void => {
    setRoute(r);
    location.hash = r;
  };

  // Clock — always ticking (1s), independent of the price feed.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- wall clock: show the time at mount, then every second (external clock)
    setClock(new Date().toLocaleTimeString("en-GB"));
    const id = setInterval(() => setClock(new Date().toLocaleTimeString("en-GB")), 1000);
    return () => clearInterval(id);
  }, []);

  // Track previous mid to colour the up/down arrow.
  const liveMid = tick.data?.mid ?? null;
  const [mids, setMids] = useState<{ cur: number | null; prev: number | null }>({ cur: null, prev: null });
  if (liveMid !== null && liveMid !== mids.cur) setMids({ cur: liveMid, prev: mids.cur });
  const prevMid = liveMid === mids.cur ? mids.prev : mids.cur;

  const ticker: TickerView = {
    mid: liveMid,
    bid: tick.data?.bid ?? null,
    ask: tick.data?.ask ?? null,
    dir: liveMid === null || prevMid === null ? 0 : liveMid >= prevMid ? 1 : -1,
    status: tick.status,
  };

  useEffect(() => {
    const h = (): void => setRoute(location.hash.slice(1) || "dashboard");
    window.addEventListener("hashchange", h);
    return () => window.removeEventListener("hashchange", h);
  }, []);

  useEffect(() => {
    document.documentElement.style.setProperty("--accent", t.accent);
  }, [t.accent]);

  // "docs/start-here/what-it-does.md" is the Docs view on that page: the view is
  // the part before the first slash, the rest is the page.
  const slash = route.indexOf("/");
  const view = slash === -1 ? route : route.slice(0, slash);
  const docPath = view === "docs" && slash !== -1 ? route.slice(slash + 1) : "";
  const [title, sub] = TITLES[view] ?? (["Dashboard", ""] as [string, string]);
  const tweaks = { density: t.density, showGreeks: t.showGreeks };

  return (
    <div className={"shell density-" + t.density}>
      <Topbar ticker={ticker} clock={clock} authed={authenticated} onAuthClick={onAuthClick} />
      <div className="body">
        <Rail route={view} go={go} labels={t.railLabels} />
        <main className="content">
          <div className="page-head">
            <div>
              <h1>{title}</h1>
              <span className="page-sub">{sub}</span>
            </div>
          </div>
          <div className="page-body">
            {/* One boundary per view (#348, audit 09#7): a throw in one view
                shows an inline error there and leaves the shell, the rail and
                the other views usable; keyed on the route so navigating away
                and back retries. */}
            <ErrorBoundary key={view} label={title}>
              {view === "dashboard" && <DashboardView go={go} />}
              {view === "trade" && <TradeView tweaks={tweaks} />}
              {view === "signals" && <SignalsView />}
              {view === "risk" && <RiskView />}
              {view === "portfolio" && <PortfolioView />}
              {view === "system" && <SystemView />}
              {view === "settings" && <SettingsView />}
              {view === "docs" && <DocsView path={docPath} go={go} />}
            </ErrorBoundary>
          </div>
        </main>
      </div>
      {loginOpen && <LoginModal onClose={() => setLoginOpen(false)} />}
    </div>
  );
}
