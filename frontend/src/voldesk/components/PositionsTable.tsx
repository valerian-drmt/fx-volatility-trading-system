/**
 * VOLDESK — OpenPositionsTable (rich net-strip + per-leg table) + CashHoldings.
 * Ported from the prototype's `js/positions_table.jsx`. Used by Trade and
 * Portfolio. Net greeks read the single reconciled store (DATA.greeks), so the
 * book foots identically to Risk.
 */
import type { JSX } from "react";
import { Fragment, useState } from "react";
import { pnlCls } from "./format";
import { GroupIdentityCells, IdentityCells, IdentityHead } from "./LineIdentity";
import { groupLines, identFrom } from "./lineIdent";
import { EMPTY_GREEKS, fmt } from "../data";
import type { Greeks, Position } from "../data";

// compact signed formatter for per-leg / net greek cells (±N · ±N.Nk · ±N.NNM).
// NOTE: distinct from common's gk$ — this one omits the "$" prefix by design.
function gkc(v: number | null | undefined): string {
  if (v == null) return "—";
  const s = v < 0 ? "-" : "+";
  const a = Math.abs(v);
  if (a >= 1e6) return s + (a / 1e6).toFixed(2) + "M";
  if (a >= 1e3) return s + (a / 1e3).toFixed(1) + "k";
  return s + Math.round(a);
}



const _gcd = (a: number, b: number): number => (b === 0 ? a : _gcd(b, a % b));

interface GroupAgg {
  qty: number;
  tenor: string;
  dte: number;
  delta: number;
  gamma: number;
  vega: number;
  theta: number;
  vanna: number;
  volga: number;
  nominal: number;
  pnl: number;
}

function aggregate(legs: Position[]): GroupAgg {
  const sum = (f: (p: Position) => number): number => legs.reduce((s, p) => s + f(p), 0);
  const qtys = legs.map((l) => Math.abs(l.qty)).filter((q) => q > 0);
  const baseQty = qtys.length ? qtys.reduce((a, b) => _gcd(a, b)) : 0;
  const tenors = new Set(legs.map((l) => l.tenor).filter(Boolean));
  return {
    qty: baseQty,
    tenor: tenors.size === 1 ? [...tenors][0]! : "—",
    dte: legs[0]!.dte,
    delta: sum((p) => p.delta),
    gamma: sum((p) => p.gamma),
    vega: sum((p) => p.vega),
    theta: sum((p) => p.theta),
    vanna: sum((p) => p.vanna),
    volga: sum((p) => p.volga),
    nominal: sum((p) => p.nominal),
    pnl: sum((p) => p.pnl),
  };
}




// Fill date in English format ("02 Jul 2026, 14:30"). Falls back to the raw value
// for the mock's pre-formatted strings, "" when absent.
function fmtFillDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })
    + ", " + d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
}

// Stable empty default for the `closing` prop (avoids a new Set each render).
const EMPTY_CLOSING: Set<string> = new Set();

// `main=false` renders it indented under its trade's summary line.
function legRow(
  p: Position,
  opts: { showGreeks: boolean; extended: boolean; onClose: ((p: Position) => void) | undefined; main: boolean; closing: Set<string>; onCancelClose?: ((structureIds: number[]) => void) | undefined; onLegsApart?: ((tradeId: string, apart: boolean) => void) | undefined },
): JSX.Element {
  const { showGreeks, extended, onClose, main, closing, onCancelClose, onLegsApart } = opts;
  const splitTrade = p.ident?.legsApart ? p.ident.tradeId : null;
  // A multi-leg trade with ONE line left has no header to carry the Split
  // button: the plain row "Straddle · 1/2 legs" carries it, and then reads
  // "Vanilla Put" (trades 100 and 60, 2026-12-03).
  const lastLegOf = main && !p.ident?.legsApart && (p.ident?.legsTotal ?? 1) > 1 ? p.ident?.tradeId ?? null : null;
  const inFlight = p.ident?.closing;
  // Locked while this leg (or its whole trade) has a close in flight.
  const isClosing = closing.has(p.id) || (p.tradeId != null && closing.has("t:" + p.tradeId));
  return (
    <tr key={p.lineId ?? p.id} className={main ? "pkg-start" : "pos-leg"} data-line-id={p.lineId}>
      <IdentityCells
        ident={p.ident ?? identFrom(p)}
        main={main}
        status={p.lineStatus}
        extra={fmtFillDate(p.opened) ? <span className="substruct">filled {fmtFillDate(p.opened)}</span> : null}
      />
      <td className="r mono dim">{p.iv ? p.dte + "d" : "—"}</td>
      <td className="r mono">{p.entry ? p.entry.toFixed(p.entry > 1.5 ? 4 : 5) : "—"}</td>
      <td className="r mono">{p.mark ? p.mark.toFixed(p.mark > 1.5 ? 4 : 5) : "—"}</td>
      <td className="r mono dim">{p.iv ? p.iv.toFixed(1) : "—"}</td>
      {showGreeks && (
        <>
          <td className={"r mono " + (p.unpriced ? "dim" : pnlCls(p.delta))}>{p.unpriced ? "—" : gkc(p.delta)}</td>
          <td className="r mono dim">{p.iv ? gkc(p.gamma) : "—"}</td>
          <td className="r mono dim">{p.iv ? gkc(p.vega) : "—"}</td>
          <td className="r mono dim">{p.iv ? gkc(p.theta) : "—"}</td>
        </>
      )}
      {showGreeks && extended && (
        <>
          <td className="r mono dim">{p.iv ? fmt.sgn(p.vanna, 0) + "k" : "—"}</td>
          <td className="r mono dim">{p.iv ? fmt.sgn(p.volga, 0) + "k" : "—"}</td>
        </>
      )}
      <td className="r mono dim">{p.unpriced ? "—" : (p.nominal / 1e6).toFixed(2) + "M"}</td>
      <td className={"r mono " + (p.unpriced ? "dim" : pnlCls(p.pnl))}>{p.unpriced ? "—" : fmt.usdk(p.pnl)}</td>
      <td className="r">
        {onLegsApart && splitTrade != null && (
          <button
            className="row-close row-group"
            title={`show trade #${splitTrade} as one line again`}
            onClick={() => onLegsApart(splitTrade, false)}
          >
            Group
          </button>
        )}
        {onLegsApart && lastLegOf != null && (
          <button
            className="row-close row-group"
            title="show this line as the option it is, not as the trade it was part of"
            onClick={() => onLegsApart(lastLegOf, true)}
          >
            Split
          </button>
        )}
        {inFlight ? (
          // A close order is on its way or waiting at IB: the action left is
          // to cancel it, not to send another one on top.
          <button
            className="row-close"
            disabled={!onCancelClose}
            title={`cancel the close order${inFlight.orders > 1 ? "s" : ""} working on this position`}
            onClick={() => onCancelClose && onCancelClose(inFlight.structureIds)}
          >
            Cancel close
          </button>
        ) : (
          <button
            className="row-close"
            disabled={isClosing || p.netted}
            title={
              p.netted ? "netted flat at IB (held opposite by another trade) — nothing to close on this contract"
                : isClosing ? "the close order is being sent" : undefined
            }
            onClick={() => onClose && onClose(p)}
          >
            {isClosing ? "Sending…" : "Close"}
          </button>
        )}
      </td>
    </tr>
  );
}

// Booking context per trade (from /positions/structured) : the real structure
// name + fill status, so a partially-filled multi-leg trade reads as e.g.
// "Risk Reversal · 1/2 filled ⚠ naked" instead of a bare filled leg.
export interface StructureCtx {
  name: string;
  filled: number;
  total: number;
  naked: boolean;
}

interface OpenPositionsTableProps {
  showGreeks?: boolean;
  extended?: boolean;
  onClose?: (p: Position) => void;
  /** Close a whole multi-leg trade at once (main summary line). */
  onCloseTrade?: (legs: Position[]) => void;
  /** Cancel the close order(s) in flight on a position (their trade ids). */
  onCancelClose?: (structureIds: number[]) => void;
  /** Show a trade as its legs, one line each (true), or grouped again
   *  (false). Omitted on a read-only desk: the buttons are not drawn. */
  onLegsApart?: (tradeId: string, apart: boolean) => void;
  /** trade_id → booking context (name + fill status), keyed as a string. */
  structureContext?: Record<string, StructureCtx>;
  /** Keys with a close in flight → lock the matching Close button. Key = a
   *  position id, or "t:<tradeId>" for a whole-trade close. */
  closing?: Set<string>;
  dense?: boolean;
  /** Live positions + book greeks (PR 6r). Default to the mock when omitted. */
  positions?: Position[];
  greeks?: Greeks;
  /** Render the "Book net" aggregate strip. Trade moves it into the Indicators
   * panel (showNet=false) so "open positions" vs "book state" read distinctly. */
  showNet?: boolean;
}

export function OpenPositionsTable({
  showGreeks = true,
  extended = false,
  onClose,
  onCloseTrade,
  onCancelClose,
  onLegsApart,
  structureContext,
  closing = EMPTY_CLOSING,
  dense = false,
  positions = [],
  greeks = EMPTY_GREEKS,
  showNet = true,
}: OpenPositionsTableProps): JSX.Element {
  const rows = positions;
  const g = greeks;
  const total = g.netUnreal,
    tNom = g.netNominal;
  // Which multi-leg trades are EXPANDED (legs shown). Default = empty → every
  // trade lands collapsed (caret ▸, legs hidden) ; the operator opens the ones
  // they care about.
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const toggle = (key: string): void =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  return (
    <div className="positions-wrap">
      {showNet && (
      <div className="net-strip">
        <div className="net-id">
          <span className="dim small">Book net</span>
          <span className="net-id-val mono">{rows.length} legs</span>
          <span className="dim small mono">one engine · = Risk</span>
        </div>
        <div className="net-tiles">
          <div className="metric">
            <span className="metric-label">
              Delta net <em className="unit">$</em>
            </span>
            <span className={"metric-value mono " + pnlCls(g.netDelta)}>{gkc(g.netDelta)}</span>
          </div>
          <div className="metric">
            <span className="metric-label">
              Gamma net <em className="unit">$/pip</em>
            </span>
            <span className={"metric-value mono " + pnlCls(g.netGamma)}>{gkc(g.netGamma)}</span>
          </div>
          <div className="metric">
            <span className="metric-label">
              Vega net <em className="unit">$/vp</em>
            </span>
            <span className={"metric-value mono " + pnlCls(g.netVega)}>{gkc(g.netVega)}</span>
          </div>
          <div className="metric">
            <span className="metric-label">
              Vanna net <em className="unit">$k/vp·fig</em>
            </span>
            <span className={"metric-value mono " + pnlCls(g.netVanna)}>{fmt.sgn(g.netVanna, 0)}k</span>
          </div>
          <div className="metric">
            <span className="metric-label">
              Volga net <em className="unit">$k/vp</em>
            </span>
            <span className={"metric-value mono " + pnlCls(g.netVolga)}>{fmt.sgn(g.netVolga, 0)}k</span>
          </div>
          <div className="metric">
            <span className="metric-label">
              Theta net <em className="unit">$/day</em>
            </span>
            <span className={"metric-value mono " + pnlCls(g.netTheta)}>{gkc(g.netTheta)}</span>
          </div>
          <div className="metric">
            <span className="metric-label">
              Nominal <em className="unit">€</em>
            </span>
            <span className="metric-value mono">{(tNom / 1e6).toFixed(1)}M</span>
          </div>
          <div className="metric">
            <span className="metric-label">Unrealized P&L</span>
            <span className={"metric-value mono " + pnlCls(total)}>{fmt.usdk(total)}</span>
          </div>
        </div>
      </div>
      )}
      <div className="table-scroll">
        <table className={"dt positions-table" + (dense ? " dense" : "")}>
          <thead>
            <tr>
              <IdentityHead />
              <th className="r">DTE</th>
              <th className="r">Entry</th>
              <th className="r">Mark</th>
              <th className="r">IV</th>
              {showGreeks && (
                <>
                  <th className="r" title="USD">
                    Delta
                  </th>
                  <th className="r" title="USD/pip">
                    Gamma
                  </th>
                  <th className="r" title="USD/vol pt">
                    Vega
                  </th>
                  <th className="r" title="USD/day">
                    Theta
                  </th>
                </>
              )}
              {showGreeks && extended && (
                <>
                  <th className="r" title="$k per 1vp·1 big-fig">
                    Vanna
                  </th>
                  <th className="r" title="$k/vp">
                    Volga
                  </th>
                </>
              )}
              <th className="r">Nominal €</th>
              <th className="r">P&L</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {groupLines(rows).map((grp) => {
              const ctx = grp.tradeId ? structureContext?.[grp.tradeId] : undefined;
              // A trade is "multi" if it has >1 filled leg OR the booking says it's
              // a multi-leg structure (so a partially-filled RR still reads as an RR,
              // not the one leg that happened to fill).
              // ONE grouping rule for the three position panels: a header only
              // when the trade has several open lines. A trade with one line left
              // is a plain row that says "1/2 legs" (components/LineIdentity).
              const isMulti = grp.legs.length > 1;
              if (!isMulti) {
                return legRow(grp.legs[0]!, { showGreeks, extended, onClose, main: true, closing, onCancelClose, onLegsApart });
              }
              const tradeClosing = grp.tradeId != null && closing.has("t:" + grp.tradeId);
              const a = aggregate(grp.legs);
              const isOpen = expanded.has(grp.key);
              return (
                <Fragment key={grp.key}>
                  <tr className={"pkg-start pos-main" + (isOpen ? " open" : "")} onClick={() => toggle(grp.key)}>
                    <GroupIdentityCells
                      idents={grp.legs.map((p) => p.ident ?? identFrom(p))}
                      isOpen={isOpen}
                      onToggle={() => toggle(grp.key)}
                      extra={ctx?.naked ? (
                        <span className="pos-naked" title="a sold leg filled but its long hedge leg hasn't — unbounded tail until it fills or is cancelled"> ⚠ naked</span>
                      ) : null}
                    />
                    <td className="r mono dim">{a.dte ? a.dte + "d" : "—"}</td>
                    <td className="r mono dim">—</td>
                    <td className="r mono dim">—</td>
                    <td className="r mono dim">—</td>
                    {showGreeks && (
                      <>
                        <td className={"r mono " + pnlCls(a.delta)}>{gkc(a.delta)}</td>
                        <td className={"r mono " + pnlCls(a.gamma)}>{gkc(a.gamma)}</td>
                        <td className={"r mono " + pnlCls(a.vega)}>{gkc(a.vega)}</td>
                        <td className={"r mono " + pnlCls(a.theta)}>{gkc(a.theta)}</td>
                      </>
                    )}
                    {showGreeks && extended && (
                      <>
                        <td className="r mono dim">{fmt.sgn(a.vanna, 0) + "k"}</td>
                        <td className="r mono dim">{fmt.sgn(a.volga, 0) + "k"}</td>
                      </>
                    )}
                    <td className="r mono dim">{(a.nominal / 1e6).toFixed(2)}M</td>
                    <td className={"r mono " + pnlCls(a.pnl)}>{fmt.usdk(a.pnl)}</td>
                    <td className="r">
                      {onLegsApart && grp.tradeId != null && (
                        <button
                          className="row-close row-group"
                          title="show the legs of this trade as separate lines"
                          onClick={(e) => { e.stopPropagation(); onLegsApart(grp.tradeId!, true); }}
                        >
                          Split
                        </button>
                      )}
                      <button
                        className="row-close"
                        disabled={tradeClosing}
                        title={tradeClosing ? "a close for this trade is already in flight" : `close all ${grp.legs.length} legs of this trade`}
                        onClick={(e) => { e.stopPropagation(); onCloseTrade?.(grp.legs); }}
                      >
                        {tradeClosing ? "Closing…" : "Close all"}
                      </button>
                    </td>
                  </tr>
                  {isOpen && grp.legs.map((p) => legRow(p, { showGreeks, extended, onClose, main: false, closing, onCancelClose }))}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
