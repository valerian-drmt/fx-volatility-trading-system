/**
 * VOLDESK — Trade page. Ported from the prototype's `js/views_trade.jsx`.
 * Inline sub-components (IndicatorsPanel, HedgeStrip, HoldingsStrip, ClosePanel,
 * BudgetBar) stay local. The prototype's MarketDataBlock was exported but never
 * rendered by TradeView — dropped. Order entry is the WRITE path: it stays mock
 * until the auth boundary + backend wiring lands (IMPLEMENTATION.md §3bis/§5).
 */
import type { JSX } from "react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Panel } from "../components/common";
import { fmtCcySigned, gk$, pnlCls } from "../components/format";
import { FreshBadge } from "../components/FreshBadge";
import { WsChip } from "../components/WsChip";
import { OpenPositionsTable, type StructureCtx } from "../components/PositionsTable";
import { PRODUCT_NAMES, formatStructLabel } from "../components/tradeGrouping";
import { adaptIdent } from "../components/lineIdent";
import { refusalLine, refusalText } from "../components/refusal";
import { OrderBuilder } from "../components/OrderBuilder";
import { TickerChart } from "../components/TickerChart";
import { EMPTY_ACCOUNT, EMPTY_GREEKS, fmt } from "../data";
import type { AccountState, Cash, Greeks, Position } from "../data";
import { useDeskData, useTicks } from "../data/deskData";
import { WRITE_ENABLED } from "../data/writeEnabled";
import { useAuthStore } from "../../store/authStore";
import { cancelIbOrder, cancelTrade, closeContract, closeTrade, setTradeLegsApart, fetchRefusals, fetchSpotOrders, fetchStructuredPositions, fetchSubmitted, postSpotOrder, type Refusal, type StructuredPositions, type SubmittedLeg, type SubmittedTrade } from "../../api/endpoints";
import { adaptSpotOrders, spotLimitPrice } from "../data/live/spot";
import { patchSpotOrderRows } from "../data/live/patch";
import { useFetch } from "../../hooks/useFetch";
import { type SpotOrderChangedMsg, useOrdersStream, useSpotOrdersStream } from "../../hooks/streams";
import { asArray } from "../../utils/asArray";
import { useNow } from "../../hooks/useNow";

const GATE_TITLE = "write disabled — auth required (Phase 2)";

// Every reason the server gave, in words (components/refusal). It used to
// print "broker/API error 504" for anything that was not a plain string.
const closeErr = (e: unknown): string => refusalText(e);

interface TradeTweaks {
  density: string;
  showGreeks: boolean;
}

// One row of the session order blotter — an order the trader sent (open or close).
export interface OrderRecord {
  action: "open" | "close";
  label: string;
  side: string;
  qty: number;
  state: "sent" | "rejected";
  note?: string;
  recorded?: boolean; // the server keeps this refusal (/trade/refusals): not kept in memory too
}
interface BlotterRow {
  id: string;
  tradeNo?: number; // the assigned trade_structure id (DB rows only; session rejects have none)
  structureId?: number; // the ACTUAL structure id (for cancel actions; tradeNo may show the closed trade)
  tradeTag?: string; // spot orders have no trade #; shown as "S<id>" (#291)
  ibOrderId?: number; // spot rows: IB orderId -> DELETE /orders/{id} cancels it
  contract?: string; // IB localSymbol(s) of the legs ("EUUV6 C1130" / "… +N")
  ts: string;
  tsSort: number;
  action: "open" | "close";
  role: string; // desk order role : entry / closing / unwind / hedge
  label: string;
  qty: number;
  qtyFilled?: number; // contracts filled so far — shown as "filled/total" while in flight
  qtyTotal?: number; // total contracts (this leg, or the whole structure for 1-row entries)
  legIdx?: number; // leg position — keeps a structure's leg rows contiguous + ordered
  groupWaiting?: boolean; // is ANY leg of this structure still working (for the sort)
  orderId?: number; // trade_order id of this leg: Cancel acts on it alone
  state: string; // "sent"/"rejected" (session) or the DB state ("active", "closed", …)
  note?: string;
}
// Order role → the desk's professional label + open/close tone for the "Type" cell.
// The desk's word for an order state. A working order "waits" at IB;
// "rejected" is kept for what it means: IB refused the order.
function orderStateLabel(state: string): string {
  const s = (state || "").toLowerCase();
  if (s === "pending") return "sending";
  if (s === "submitted" || s === "presubmitted") return "waiting at IB";
  if (s === "partially_filled") return "partly filled";
  return state;
}

const ROLE_LABEL: Record<string, string> = { entry: "Entry", closing: "Closing", unwind: "Unwind", hedge: "Hedge", spot: "Spot" };
function roleLabel(role: string): string { return ROLE_LABEL[role] ?? "Entry"; }
function roleTone(role: string): "open" | "close" | "hedge" | "spot" {
  if (role === "closing" || role === "unwind") return "close";
  if (role === "hedge") return "hedge";
  return role === "spot" ? "spot" : "open";
}
// In-flight (waiting) order states — pinned above resolved rows in the blotter,
// since "submitted" / partial fills are pending, not final (fully_filled / *_fail).
const _WAITING_STATES = new Set([
  "submitted", "pending", "partially_filled", "submitting", "closing",
]);
const isWaitingState = (s: string | null | undefined): boolean =>
  _WAITING_STATES.has((s ?? "").toLowerCase());
// Blotter timestamp — date + time, so rows that span days (a still-open order
// from yesterday) are unambiguous, not just an hour:min:sec.
const fmtBlotterTs = (d: Date): string =>
  d.toLocaleString("en-GB", {
    day: "2-digit", month: "short",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  });
// map any order/position state → a distinct badge tone (one colour per lifecycle stage)
// Three buckets, by outcome — matches the operator's mental model:
//   red    = rejected / failed / expired (never became a live position)
//   green  = accepted (a fill, or an open live position / settled order)
//   orange = in progress (submitted / pending / acknowledged / partially filled)
// `partial_fail` hits the red rule first (contains "fail"); `partial_fill` is
// still working, so it must be caught by the orange rule before the green one.
function stateTone(s: string): string {
  const t = s.toLowerCase();
  if (/reject|refus|cancelled|fail|error|block|expire/.test(t)) return "rejected"; // red
  if (/cancelling/.test(t)) return "pending";                                    // orange: asked, not confirmed
  if (/partial|submit|pending|presubmit|sent|acknowledg|working/.test(t)) return "pending"; // orange
  if (/fill|open|active|live|done|settled|closed/.test(t)) return "filled";      // green
  return "pending";
}
// A working order that hasn't filled or been rejected after this long is "stale"
// — the desk should review/cancel it. Matches the backend stuck_order_watcher
// (STUCK_AFTER_S = 600 s). We flag it in the UI; we NEVER auto-cancel (a resting
// limit can be deliberate — that call stays with the operator).
const STALE_MS = 10 * 60 * 1000;
function fmtAge(ms: number): string {
  const m = Math.floor(ms / 60000);
  if (m < 60) return m + "m";
  const h = Math.floor(m / 60);
  return h + "h" + (m % 60 ? " " + (m % 60) + "m" : "");
}
// clean, consistent product name. Known structure_types map to a proper label;
// for "custom"/unknown types we fall back to the descriptive product_label so a
// freeform trade shows its real name instead of "Custom".

function prettyProduct(s: SubmittedTrade): string {
  const st = (s.structure_type ?? "").toLowerCase();
  if (PRODUCT_NAMES[st]) return PRODUCT_NAMES[st];
  // product_label is often empty for free-leg builds → format structure_type
  // (the classifier verdict) as the fallback, not "" (which would read Structure).
  return formatStructLabel(s.product_label) ?? formatStructLabel(s.structure_type) ?? "Structure";
}

// Read a leg's TENOR bucket off its IB localSymbol's CME month code (e.g.
// "EUUU6 C1147" → U = Sep) as the whole-month distance from the trade's entry
// date → "2M". Lets a calendar's blotter rows show each leg's OWN tenor (near vs
// far, e.g. 2M / 4M) instead of the single structure tenor on both.
const CME_MONTH_CODES = "FGHJKMNQUVXZ"; // F=Jan … Z=Dec
function legTenor(contract: string | null | undefined, refIso: string | null | undefined): string | null {
  const sym = (contract ?? "").trim().split(/\s/)[0] ?? "";
  const m = /([FGHJKMNQUVXZ])(\d)$/.exec(sym); // month + year digit at the token end
  if (!m) return null;
  const monthIdx = CME_MONTH_CODES.indexOf(m[1]!);
  const ref = refIso ? new Date(refIso) : new Date();
  if (Number.isNaN(ref.getTime())) return null;
  const refYear = ref.getUTCFullYear();
  let year = Math.floor(refYear / 10) * 10 + Number(m[2]!); // single-digit year → full
  if (year < refYear - 1) year += 10;                       // decade wrap guard
  const months = (year - refYear) * 12 + (monthIdx - ref.getUTCMonth());
  return `${Math.max(1, months)}M`;
}

// Per-leg blotter label, e.g. "Butterfly 3M · Sell Call 1130". The structure
// name + tenor prefix keeps every leg row tied to its product; the suffix
// (side + Call/Put/Fut + strike) says which leg this row is. Single-leg orders
// (a vanilla, a future, a close) need no suffix — the product already says it.
// Wing tokens the structure itself declares ("Strangle 25Δ" → ["25Δ"],
// "Call Spread ATM/10Δ" → ["ATM","10Δ"]). This is AUTHORITATIVE — it's the delta
// the order was built against — unlike bucketing a live strike against the mock
// smile (spot 1.0842) which snaps every live strike to the outermost pillar.
function structureWings(s: SubmittedTrade): string[] {
  const shown = prettyProduct(s).match(/\d+Δ|ATM/g);
  if (shown) return shown;
  // The displayed name may carry no wing ("Risk Reversal") while the booked
  // type does ("risk reversal 25d"): read it there. Trade 109 (2026-12-02), a
  // 25Δ risk reversal, showed "10Δc" on its call from the guess below.
  const booked = (s.structure_type ?? "").match(/\d+(?=d\b)|atm/gi);
  return (booked ?? []).map((w) => (/atm/i.test(w) ? "ATM" : `${w}Δ`));
}

// Assign a two-wing structure's declared wings to a leg by strike rank. Tokens
// are ordered near→far (e.g. "ATM/10Δ"); the leg nearer the money (higher |Δ|)
// takes the first — for calls that's the lower strike, for puts the higher.
function assignLegWing(legs: SubmittedLeg[], leg: SubmittedLeg, wings: string[]): string {
  const isCall = (leg.contract_type ?? "").toLowerCase() === "call";
  const peers = legs
    .filter((l) => l.contract_type === leg.contract_type && l.strike != null)
    .sort((a, b) => (isCall ? a.strike! - b.strike! : b.strike! - a.strike!));
  const idx = peers.findIndex((l) => l.leg_idx === leg.leg_idx);
  return wings[Math.min(idx < 0 ? 0 : idx, wings.length - 1)]!;
}

// Exported for its test only.
// eslint-disable-next-line react-refresh/only-export-components
export function legBlotterLabel(s: SubmittedTrade, leg: SubmittedLeg): string {
  // Multi-expiry structures (calendar / diagonal) put their legs on DIFFERENT
  // contract months, so the single structure tenor ("Calendar 2M") mislabels both
  // legs as one tenor. When the legs span >1 month, tag each row with its OWN
  // expiry month (near vs far); single-expiry structures (RR, straddle, butterfly)
  // keep the shared reference tenor, which is correct for them.
  // Only the OPTION legs decide: a future hedge sits on its own quarterly month
  // (6EM7 = June against a May option) and is not a second tenor of the trade.
  // Counting it relabelled a hedged "6M" call as "5M" on its option row.
  const legTenors = (s.legs ?? [])
    .filter((l) => ["call", "put"].includes((l.contract_type ?? "").toLowerCase()))
    .map((l) => legTenor(l.contract, s.created_at)).filter(Boolean);
  const multiExpiry = new Set(legTenors).size > 1;
  const tenorPart = multiExpiry
    ? (legTenor(leg.contract, s.created_at) ?? s.reference_tenor ?? "")
    : (s.reference_tenor ?? "");
  const base = `${prettyProduct(s)}${tenorPart ? " " + tenorPart : ""}`;
  if ((s.legs?.length ?? 1) <= 1) return base;
  const verb = leg.side === "SELL" ? "Sell" : "Buy";
  const ct = (leg.contract_type ?? "").toLowerCase();
  const kind = ct === "call" ? "Call" : ct === "put" ? "Put" : "Fut";
  // The wing is the one the structure declares. When it declares none, the row
  // shows no wing: the old fallback bucketed the strike against a fixed sample
  // smile, not the live surface, and printed a delta the trade never had.
  const wings = structureWings(s);
  let wing: string | null;
  if (wings.length === 1) wing = wings[0]!;
  else if (wings.length >= 2 && s.legs) wing = assignLegWing(s.legs, leg, wings);
  else wing = null;
  // Tag the leg's Δ with its wing (c/p): a RR's two legs sit on OPPOSITE wings
  // even at the same |Δ|, so the structure reads "25Δ" but the legs read
  // "25Δc" (call) / "25Δp" (put). ATM has no wing → left as-is.
  const wingTag =
    wing && wing !== "ATM" && (kind === "Call" || kind === "Put")
      ? `${wing}${kind === "Call" ? "c" : "p"}`
      : wing;
  return `${base} · ${verb} ${kind}${wingTag ? " " + wingTag : ""}`;
}

// Single source of truth for Open positions : turn the server-joined
// /positions/structured payload into the panel's rows + per-structure context.
// Identity + terms come from the DB structure (trade_structure), the live values
// from the IB mirror it already joined — NO client-side inference of what a
// structure "is" (that would let the broker feed define our own booking). Only
// legs IB actually holds (`linked`) become rows ; unlinked IB holdings still
// show as their own singletons so nothing the broker reports disappears.
function structuredToRows(
  data: StructuredPositions | null,
): { positions: Position[]; ctx: Record<string, StructureCtx> } {
  const positions: Position[] = [];
  const ctx: Record<string, StructureCtx> = {};
  if (!data) return { positions, ctx };
  const now = Date.now();
  const dteOf = (e: string): number => {
    const t = Date.parse(e);
    return Number.isNaN(t) ? 0 : Math.max(0, Math.round((t - now) / 86_400_000));
  };
  const legProduct = (ct: string): string =>
    ct === "call" ? "Vanilla Call" : ct === "put" ? "Vanilla Put" : ct === "future" ? "Future" : ct;
  // A leg is shown/counted on the BOOK ("open"), not the netted IB mirror
  // ("linked") — so a leg netted-away at IB (its contract held opposite by another
  // trade) still shows instead of vanishing / collapsing the trade to a lone
  // "Vanilla Call". Falls back to `linked` when the backend didn't send `open`.
  const isOpen = (l: StructuredPositions["structures"][number]["legs"][number]): boolean =>
    l.open ?? l.linked;
  for (const s of asArray(data.structures)) {
    const tid = String(s.structure_id);
    const filled = s.legs.filter(isOpen).length;
    const naked =
      s.legs.some((l) => l.side === "SELL" && isOpen(l)) &&
      s.legs.some((l) => l.side === "BUY" && !isOpen(l));
    ctx[tid] = {
      // Identity from the DB structure : the canonical type, else the stored
      // product_label, else the classifier's structure_type verdict formatted
      // (e.g. "long strangle 25d" → "Strangle 25Δ"). Never leg-inference.
      name: PRODUCT_NAMES[s.structure_type]
        ?? formatStructLabel(s.product_label)
        ?? formatStructLabel(s.structure_type)
        ?? "Structure",
      filled, total: s.legs.length, naked,
    };
    for (const l of s.legs) {
      if (!isOpen(l)) continue; // render every leg the BOOK holds (not just IB-linked)
      const nominal = l.nominal_eur ?? 0, pnl = l.pnl_usd ?? 0;
      // Netted leg: open per book but no IB mirror row → no position_id to close by.
      const netted = l.position_id == null;
      positions.push({
        id: netted ? `${tid}-l${l.leg_idx}` : String(l.position_id),
        packageId: "", tradeId: tid, conId: l.con_id ?? 0,
        product: legProduct(l.contract_type), structure: l.ib_local_symbol ?? "—",
        // What the LINE holds: the broker's part when held, else the book
        // quantity of the line (after opposite trades on the contract cancel
        // out), never the leg's raw quantity.
        side: l.held_side ?? l.side,
        qty: l.held_qty ?? (Math.abs(l.book_qty ?? l.open_qty ?? 0) || l.qty),
        tenor: l.tenor ?? s.tenor ?? "", expiry: l.expiry ?? "", strike: l.strike ?? 0,
        entry: l.entry ?? 0, mark: l.mark ?? 0, iv: (l.iv ?? 0) * 100, pnl, nominal,
        delta: l.delta_usd ?? 0, gamma: l.gamma_usd ?? 0, vega: l.vega_usd ?? 0, theta: l.theta_usd ?? 0,
        vanna: (l.vanna_usd ?? 0) / 1000, volga: (l.volga_usd ?? 0) / 1000,
        updated: l.updated ?? "", opened: l.opened ?? "",
        pnlPct: nominal ? (pnl / nominal) * 100 : 0, dte: dteOf(l.expiry ?? ""),
        netted,
        lineId: l.line_id ?? undefined, lineStatus: l.line_status ?? undefined,
        unpriced: l.delta_usd == null, ident: adaptIdent(l.identity),
      });
    }
  }
  for (const u of asArray(data.unlinked)) {
    // A spot FX balance is cash, not a contract: it is not a position row.
    if (u.line_status === "cash") continue;
    const pnl = u.pnl_usd ?? 0;
    positions.push({
      id: String(u.id), packageId: "", tradeId: "", conId: 0,
      product: u.product_label ?? "—", structure: u.symbol ?? "—",
      side: u.side ?? "BUY", qty: u.qty ?? 0, tenor: u.tenor ?? "", expiry: u.expiry ?? "",
      strike: 0, entry: u.entry ?? 0, mark: u.mark ?? 0, iv: (u.iv ?? 0) * 100, pnl, nominal: 0,
      delta: u.delta_usd ?? 0, gamma: u.gamma_usd ?? 0, vega: u.vega_usd ?? 0, theta: u.theta_usd ?? 0,
      vanna: (u.vanna_usd ?? 0) / 1000, volga: (u.volga_usd ?? 0) / 1000,
      updated: "", opened: "", pnlPct: 0, dte: dteOf(u.expiry ?? ""),
      lineId: u.line_id ?? undefined, lineStatus: u.line_status ?? undefined,
      unpriced: u.delta_usd == null, ident: adaptIdent(u.identity),
    });
  }
  return { positions, ctx };
}

// ---------------- ClosePanel ----------------
// A close request : one leg (contract) or a whole multi-leg trade (all legs).
type CloseReq =
  | { kind: "contract"; pos: Position }
  | { kind: "trade"; legs: Position[] };

function ClosePanel({
  req,
  onDone,
  onOrder,
  onClosing,
  positions,
  greeks,
  ctx,
}: {
  req: CloseReq | null;
  onDone: () => void;
  onOrder: (rec: OrderRecord) => void;
  /** Signal that a close was accepted for this key so the panel/table can lock
   *  its Close button until the position clears. Key = position id, or
   *  "t:<tradeId>" for a whole-trade close. */
  onClosing: (key: string) => void;
  positions: Position[];
  greeks: Greeks;
  ctx: Record<string, StructureCtx>;
}): JSX.Element {
  const [type, setType] = useState<"contract" | "trade">("contract");
  const [contractId, setContractId] = useState("");
  const [tradeId, setTradeId] = useState("");
  const [qty, setQty] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null); // "Position closed" confirmation
  // Write gate = real login state (auth cookie) OR the local-dev build bypass.
  const canWrite = useAuthStore((s) => s.authenticated) || WRITE_ENABLED;
  useEffect(() => {
    if (!req) return;
    // A fresh close request (Close / Close all clicked in Open positions) always
    // returns to the form, clearing any leftover confirmation / error.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- push / poll / close request from outside the component (external event)
    setDone(null);
    setErr(null);
    if (req.kind === "contract") {
      setType("contract");
      setContractId(req.pos.id);
      setQty(req.pos.qty);
    } else {
      // whole trade → "all legs" mode, keyed by the group's real trade_id
      setType("trade");
      setTradeId(req.legs[0]?.tradeId ?? "");
    }
  }, [req]);

  // Trades are keyed by the real trade_id (what Open positions + Orders show as
  // "#135"), so a "Close all" selection matches the dropdown and the backend.
  const trades = [...new Set(positions.map((p) => p.tradeId).filter(Boolean))].map((id) => ({
    id,
    // the trade's PRODUCT name ("Risk Reversal 25Δ"), not a leg's contract symbol
    struct: ctx[id]?.name ?? positions.find((p) => p.tradeId === id)?.structure ?? "",
  }));
  const g = greeks;
  let sel: Position | { trade: true } | null = null;
  const c = { pnl: 0, d: 0, g: 0, v: 0, vn: 0, vg: 0, t: 0 };
  if (type === "contract" && contractId) {
    const p = positions.find((x) => x.id === contractId);
    if (p) {
      const f = Math.min(1, (qty || 0) / p.qty);
      sel = p;
      c.pnl = p.pnl * f; c.d = p.delta * f; c.g = p.gamma * f; c.v = p.vega * f;
      c.vn = p.vanna * f; c.vg = p.volga * f; c.t = p.theta * f;
    }
  } else if (type === "trade" && tradeId) {
    const legs = positions.filter((x) => x.tradeId === tradeId);
    if (legs.length) {
      sel = { trade: true };
      legs.forEach((p) => {
        c.pnl += p.pnl; c.d += p.delta; c.g += p.gamma; c.v += p.vega;
        c.vn += p.vanna; c.vg += p.volga; c.t += p.theta;
      });
    }
  }
  // Same table as the Order builder. Closing removes the position's greeks from the
  // book → the "Value" (book impact) is −c, and Book after = before − c.
  const kfmt = (x: number): string => fmt.sgn(x, 1) + "k";
  const closeContracts = type === "contract" ? (qty || 0) : positions.filter((x) => x.tradeId === tradeId).reduce((s, p) => s + p.qty, 0);
  const closeComm = sel ? Math.round(closeContracts * 2.1) : 0;
  const closeNetCash = c.pnl - closeComm;
  const impactRows = [
    { name: "Delta", unit: "USD", val: -c.d, before: g.netDelta, after: g.netDelta - c.d, f: gk$ },
    { name: "Gamma", unit: "USD/pip", val: -c.g, before: g.netGamma, after: g.netGamma - c.g, f: gk$ },
    { name: "Vega", unit: "$/vp", val: -c.v, before: g.netVega, after: g.netVega - c.v, f: gk$ },
    { name: "Theta", unit: "$/day", val: -c.t, before: g.netTheta, after: g.netTheta - c.t, f: gk$ },
    { name: "Vanna", unit: "$k/vp·fig", val: -c.vn, before: g.netVanna, after: g.netVanna - c.vn, f: kfmt },
    { name: "Volga", unit: "$k/vp", val: -c.vg, before: g.netVolga, after: g.netVolga - c.vg, f: kfmt },
  ];

  // Real close → IB paper account. Contract = one leg (OpenPosition.id, partial
  // via qty); trade = every leg sharing the trade_id. Parent refreshes on poll.
  // A synchronous guard, like the spot ticket: React state is set on the
  // next render, so two clicks in the same frame both passed the busy
  // check and sent two closes (#486).
  const closingRef = useRef(false);
  const onExec = async (): Promise<void> => {
    if (!sel || !canWrite || busy || closingRef.current) return;
    closingRef.current = true;
    setBusy(true);
    setErr(null);
    const label = type === "contract"
      ? (positions.find((x) => x.id === contractId)?.structure ?? `contract #${contractId}`)
      : `trade #${tradeId}`;
    const oqty = type === "contract" ? qty : positions.filter((x) => x.tradeId === tradeId).length;
    try {
      if (type === "contract") {
        await closeContract(Number(contractId), qty);
        onClosing(String(contractId));
      } else {
        if (!tradeId || Number.isNaN(Number(tradeId))) throw new Error("no backend trade id for this trade");
        const out = await closeTrade(Number(tradeId));
        // The answer is 200 even when legs failed: a half-closed trade must
        // not read "Close submitted" (#492).
        const failed = out.failed_legs ?? 0;
        if (failed > 0) {
          const closed = out.closed_legs ?? 0;
          if (closed > 0) onClosing("t:" + String(tradeId));
          throw new Error(
            closed > 0
              ? `only ${closed} of ${closed + failed} legs are closing: ${failed} could not be sent. The trade is partly closed.`
              : `none of the ${failed} legs could be sent`,
          );
        }
        onClosing("t:" + String(tradeId));
      }
      onOrder({ action: "close", label, side: "—", qty: oqty, state: "sent" });
      setDone(`${type === "contract" ? qty + " ct" : "all legs"} · ${label} · realized ${gk$(c.pnl)} · IB paper account`);
      setContractId(""); setTradeId(""); setQty(0); // reset the form for the next close
      onDone();
    } catch (e) {
      const m = closeErr(e);
      setErr(m);
      onOrder({ action: "close", label, side: "—", qty: oqty, state: "rejected", note: m });
    } finally {
      closingRef.current = false;
      setBusy(false);
    }
  };

  return (
    <div className="close-draft">
      <div className="close-fields">
        <label className="field">
          <span>Type</span>
          <select value={type} onChange={(e) => setType(e.target.value as "contract" | "trade")}>
            <option value="contract">Contract (1 leg)</option>
            <option value="trade">Trade (all legs)</option>
          </select>
        </label>
        <label className="field">
          <span>Contract number</span>
          <select
            value={contractId}
            disabled={type === "trade"}
            onChange={(e) => {
              setContractId(e.target.value);
              const p = positions.find((x) => x.id === e.target.value);
              if (p) setQty(p.qty);
            }}
          >
            <option value="">— pick a contract —</option>
            {positions.map((p) => (
              <option key={p.id} value={p.id}>
                {p.conId} · {p.structure}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Trade number</span>
          <select value={tradeId} disabled={type === "contract"} onChange={(e) => setTradeId(e.target.value)}>
            <option value="">— pick a trade —</option>
            {trades.map((p) => (
              <option key={p.id} value={p.id}>
                #{p.id} · {p.struct}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>
            Qty to close <em className="unit">contracts</em>
          </span>
          <div className="field-input">
            <input type="number" value={qty} disabled={type === "trade"} onChange={(e) => setQty(+e.target.value)} />
            <em>ct</em>
          </div>
        </label>
      </div>
      <table className="dt bi-table impact-table">
        <thead><tr><th className="l">Item</th><th className="r">Value</th><th className="r">Book before</th><th className="r after-col">Book after</th></tr></thead>
        <tbody>
          {impactRows.map((r) => (
            <tr key={r.name}>
              <td className="l">{r.name} <em className="unit mono">{r.unit}</em></td>
              <td className={"r mono " + (sel ? pnlCls(r.val) : "dim")}>{sel ? r.f(r.val) : "—"}</td>
              <td className={"r mono " + pnlCls(r.before)}>{r.f(r.before)}</td>
              <td className={"r mono after-col " + (sel ? pnlCls(r.after) : "dim")}>{sel ? r.f(r.after) : "—"}</td>
            </tr>
          ))}
          <tr className="impact-sep">
            <td className="l">Realized P&amp;L</td>
            <td className={"r mono " + (sel ? pnlCls(c.pnl) : "dim")}>{sel ? gk$(c.pnl) : "—"}</td>
            <td className="r mono dim">—</td>
            <td className="r mono dim after-col">—</td>
          </tr>
          <tr>
            <td className="l">Commission</td>
            <td className={"r mono " + (sel ? "neg" : "dim")}>{sel ? "−" + fmt.usd(closeComm) : "—"}</td>
            <td className="r mono dim">—</td>
            <td className="r mono dim after-col">—</td>
          </tr>
          <tr className="impact-total">
            <td className="l">Net cash</td>
            <td className={"r mono " + (sel ? (closeNetCash >= 0 ? "pos" : "neg") : "dim")}>{sel ? gk$(closeNetCash) : "—"}</td>
            <td className="r mono dim">—</td>
            <td className="r mono dim after-col">—</td>
          </tr>
        </tbody>
      </table>
      {err && <div className="ob-error mono small">⚠ {err}</div>}
      {done ? (
        // Close accepted → the confirmation takes the Close button's place ; the
        // form stays visible, but the operator must Dismiss before closing again
        // (no accidental re-close on a stale selection).
        <div className="book-result close-result">
          <div>
            <b className="close-result-title">Close submitted ✓</b>
            <span className="mono">{done}</span>
          </div>
          <button className="btn-ghost" onClick={() => setDone(null)}>Dismiss</button>
        </div>
      ) : (
        <button
          className="btn-close-exec"
          disabled={!sel || !canWrite || busy}
          title={canWrite ? "submit close to IB paper account" : GATE_TITLE}
          onClick={onExec}
        >
          {busy ? "Closing…" : sel ? (type === "trade" ? "Close trade" : `Close ${qty} ct`) : "Close"}
        </button>
      )}
      {!canWrite && <div className="dim small ob-readonly-note">Read-only desk · log in to close positions.</div>}
    </div>
  );
}

// ---------------- SpotTicket ----------------
// Linked EUR⇄USD spot ticket inside the Cash holdings block — market orders on
// EUR.USD (IDEALPRO). Editing one volume recomputes the other at the live mid.
// A fill moves IB's per-currency CashBalance, which flows back into the
// holdings lines above via the account snapshot (→ /portfolio/cash).
function SpotTicket({ bid, ask, ticksLive, onOrder, onSent }: {
  bid: number; ask: number;
  ticksLive: boolean; // live EUR.USD quote present: the limit is derived from it
  onOrder: (rec: OrderRecord) => void;
  onSent?: () => void; // IB accepted -> refetch the Orders blotter (spot rows)
}): JSX.Element {
  const canWrite = useAuthStore((s) => s.authenticated) || WRITE_ENABLED;
  const mid = (bid + ask) / 2 || NaN; // NaN when no quote: the conversions below guard it
  const [eurQty, setEurQty] = useState(100_000);
  const [usdQty, setUsdQty] = useState(() => Math.round(100_000 * ((bid + ask) / 2)));
  const [busy, setBusy] = useState(false);
  // Synchronous re-entrancy guard: `busy` is React state and only flips on the
  // next render, so two clicks ~70 ms apart both passed the check and placed
  // two live orders (prod rows S1 and S2, 2026-11-05, #376).
  const sendingRef = useRef(false);
  const [done, setDone] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const valid = eurQty > 0 && eurQty <= 5_000_000;
  // Marketable limit (#290): SELL crosses the bid, BUY crosses the ask, 2 pips
  // through. A pure market order is simulated by IDEALPRO and was parked in
  // PreSubmitted on the paper account; a limit through the touch is a real
  // Submitted order. No live quote -> no price -> the ticket refuses to send.
  const canSend = canWrite && ticksLive;
  const onEur = (v: number): void => {
    setEurQty(v);
    setUsdQty(Math.round(v * mid) || 0);
  };
  const onUsd = (v: number): void => {
    setUsdQty(v);
    setEurQty(Math.round(v / mid) || 0);
  };
  // IB quantifies EUR.USD in EUR base units for both directions :
  // BUY = buy EUR / sell USD, SELL = buy USD / sell EUR.
  const send = async (side: "BUY" | "SELL"): Promise<void> => {
    if (busy || sendingRef.current || !canSend || !valid) return;
    const limit = spotLimitPrice(side, bid, ask);
    if (limit == null) {
      setErr("no live EUR.USD quote — spot order not sent");
      return;
    }
    sendingRef.current = true;
    setBusy(true);
    setErr(null);
    setDone(null);
    const label = side === "BUY" ? "spot buy EUR/USD" : "spot buy USD/EUR";
    try {
      const res = await postSpotOrder({ symbol: "EUR", sec_type: "CASH", side, qty: Math.round(eurQty), exchange: "IDEALPRO", currency: "USD", limit_price: limit });
      const tag = res?.spot_order_id != null ? ` · S${res.spot_order_id}` : "";
      setDone(`${label} · ${eurQty.toLocaleString()} EUR @ ${limit.toFixed(5)} lmt${tag} — see Orders`);
      onOrder({ action: "open", label, side, qty: eurQty, state: "sent" });
      onSent?.();
    } catch (e) {
      const note = closeErr(e);
      setErr(note);
      onOrder({ action: "open", label, side, qty: eurQty, state: "rejected", note });
    } finally {
      sendingRef.current = false;
      setBusy(false);
    }
  };
  const sub = { fontSize: "0.82em", lineHeight: 1.25 };
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 8 }} data-pp="ind-spot-ticket">
      <div style={{ display: "flex", gap: 8 }}>
        <label className="field" style={{ flex: 1 }}>
          <span className="field-label">Volume <em className="unit">EUR</em></span>
          <div className="field-input">
            <input type="number" min={0} step={25_000} value={eurQty} disabled={busy} onChange={(e) => onEur(+e.target.value)} />
            <em>EUR</em>
          </div>
        </label>
        <label className="field" style={{ flex: 1 }}>
          <span className="field-label">Volume <em className="unit">USD</em></span>
          <div className="field-input">
            <input type="number" min={0} step={25_000} value={usdQty} disabled={busy} onChange={(e) => onUsd(+e.target.value)} />
            <em>USD</em>
          </div>
        </label>
      </div>
      <div style={{ display: "flex", gap: 8 }}>
        <button
          className="spot-btn"
          disabled={!canSend || busy || !valid}
          title={!canWrite ? GATE_TITLE : !ticksLive ? NO_TICK_TITLE : `limit ${spotLimitPrice("BUY", bid, ask)?.toFixed(5) ?? "—"} (ask + 2p) · EUR.USD ${bid.toFixed(5)}/${ask.toFixed(5)} · IDEALPRO`}
          onClick={() => send("BUY")}
        >
          <span style={{ color: "var(--text)" }}>Buy <b style={{ fontSize: "1.3em" }}>EUR</b><span style={{ fontSize: "0.8em" }}>/usd</span></span>
          {/* nominal legs — same format/colors as the Order builder's Nominal row */}
          <b className="mono" style={sub}>
            <span className="pos">{fmtCcySigned(eurQty, "€")}</span> <span className="dim">/</span> <span className="neg">{fmtCcySigned(-usdQty, "$")}</span>
          </b>
        </button>
        <button
          className="spot-btn"
          disabled={!canSend || busy || !valid}
          title={!canWrite ? GATE_TITLE : !ticksLive ? NO_TICK_TITLE : `limit ${spotLimitPrice("SELL", bid, ask)?.toFixed(5) ?? "—"} (bid − 2p) · EUR.USD ${bid.toFixed(5)}/${ask.toFixed(5)} · IDEALPRO`}
          onClick={() => send("SELL")}
        >
          <span style={{ color: "var(--text)" }}>Buy <b style={{ fontSize: "1.3em" }}>USD</b><span style={{ fontSize: "0.8em" }}>/eur</span></span>
          <b className="mono" style={sub}>
            <span className="pos">{fmtCcySigned(usdQty, "$")}</span> <span className="dim">/</span> <span className="neg">{fmtCcySigned(-eurQty, "€")}</span>
          </b>
        </button>
      </div>
      {/* always-rendered status line — reserves its height so a sent/error
          message doesn't grow the panel */}
      <div className={"mono small spot-status " + (err ? "neg" : done ? "pos" : "dim")}>
        {err ? `⚠ ${err}` : done ? `Sent ✓ ${done}` : " "}
      </div>
      {!canWrite && <div className="dim small ob-readonly-note">Read-only desk · log in to trade spot.</div>}
      {canWrite && !ticksLive && <div className="dim small ob-readonly-note">No live EUR.USD quote · spot ticket paused.</div>}
    </div>
  );
}
const NO_TICK_TITLE = "no live EUR.USD quote — the marketable limit can't be priced";

// ---------------- HoldingsStrip ----------------
// Two lines, one per currency: "<CCY> <native amount> (<share of book>%)".
function HoldingsStrip({ cash }: { cash: Cash[] }): JSX.Element {
  const eur = cash.find((c) => c.ccy === "EUR");
  const usd = cash.find((c) => c.ccy === "USD");
  const total = (eur ? eur.usd : 0) + (usd ? usd.usd : 0) || 1;
  const rows = [
    { ccy: "EUR", amount: eur ? eur.settled + eur.unsettled : 0, share: eur ? (eur.usd / total) * 100 : 0 },
    { ccy: "USD", amount: usd ? usd.settled + usd.unsettled : 0, share: usd ? (usd.usd / total) * 100 : 0 },
  ];
  return (
    <div className="hold-lines">
      {rows.map((r) => (
        <div className="hold-line" key={r.ccy}>
          <span className="hl-dash dim">—</span>
          <span className="hl-ccy">{r.ccy}</span>
          <b className="mono">{fmt.num(r.amount, 0)}</b>
          <span className="dim mono hl-share">({r.share.toFixed(0)}%)</span>
        </div>
      ))}
    </div>
  );
}

// ---------------- Indicators ----------------
// ▲/▼ change pill + parenthetical note — same helpers as the Portfolio tab's
// Cash & margin table (classes .acct-delta / .acct-sub are global).
function deltaPill(d: number | null | undefined): JSX.Element | null {
  if (d == null || !Number.isFinite(d)) return null;
  const neg = d < 0;
  return (
    <span className={"acct-delta " + (neg ? "neg" : "pos")}>
      {neg ? "▼" : "▲"} {Math.abs(d).toFixed(2)}%
    </span>
  );
}
function acctNote(note: ReactNode): JSX.Element | null {
  return note ? <span className="acct-sub"> ({note})</span> : null;
}

function IndicatorsPanel({
  greeks,
  account,
  cash,
  spotBid,
  spotAsk,
  ticksLive,
  onOrder,
  onSpotSent,
}: {
  greeks: Greeks;
  account: AccountState;
  cash: Cash[];
  spotBid: number;
  spotAsk: number;
  ticksLive: boolean;
  onOrder: (rec: OrderRecord) => void;
  onSpotSent: () => void;
}): JSX.Element {
  const g = greeks;
  // Cash & margin — same table (and same live source) as the Portfolio tab's
  // Account & capital panel : the /portfolio/account snapshot, which carries the
  // real IB values (the trade slice's account fills only margin fields and pads
  // the rest with mock). Fall back to the prop, then mock, while loading.
  const { portfolio } = useDeskData();
  const a = portfolio.data?.account ?? account;

  return (
    <div className="ind-grid">
      {/* cash & margin — above the ticker */}
      <div className="ind-fam" data-pp="ind-cash-margin">
        <div className="ind-fam-head">Cash &amp; margin</div>
        <table className="dt greeks-table">
          <thead><tr><th className="l">Cash &amp; margin</th><th className="r">Value</th></tr></thead>
          <tbody>
            <tr>
              <td className="l">Net liquidation</td>
              <td className="r mono">{fmt.usd(a.netLiq)}{acctNote(deltaPill(a.dNetLiq))}</td>
            </tr>
            <tr>
              <td className="l">Cash</td>
              <td className="r mono">{fmt.usd(a.cash)}{acctNote(deltaPill(a.dCash))}</td>
            </tr>
            <tr>
              <td className="l">Init margin</td>
              <td className="r mono">{fmt.usd(a.marginInit)}{acctNote(`${a.marginInitPct}% used`)}</td>
            </tr>
            <tr>
              <td className="l">Maint margin</td>
              <td className="r mono">{fmt.usd(a.marginMaint)}{acctNote(`${a.marginMaintPct}% used`)}</td>
            </tr>
            <tr>
              <td className="l">Excess liquidity</td>
              <td className="r mono pos">{fmt.usd(a.excessLiq)}</td>
            </tr>
            <tr>
              <td className="l">Cushion</td>
              <td className="r mono">{(a.cushion * 100).toFixed(1)}%{acctNote(`${a.nPositions} positions`)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      {/* EUR/USD ticker with market-session overlay */}
      <div className="ind-fam" data-pp="ind-ticker">
        <div className="ind-fam-head">Ticker <span className="dim">· EUR/USD</span></div>
        <TickerChart spot={(spotBid + spotAsk) / 2} />
      </div>

      {/* cash holdings — below the ticker, with the spot EUR⇄USD ticket */}
      <div className="ind-fam" data-pp="ind-cash-holdings">
        <div className="ind-fam-head">Cash holdings</div>
        <HoldingsStrip cash={cash} />
        <SpotTicket bid={spotBid} ask={spotAsk} ticksLive={ticksLive} onOrder={onOrder} onSent={onSpotSent} />
      </div>

      {/* portfolio greeks — same table as the Risk tab's "Portfolio greeks" */}
      <div className="ind-fam" data-pp="ind-greeks">
        <div className="ind-fam-head">Portfolio greeks</div>
        <table className="dt greeks-table">
          <thead><tr><th className="l">Greek</th><th className="r">Net value</th></tr></thead>
          <tbody>
            <tr><td className="l">Delta <em className="unit">USD</em></td><td className={"r mono " + pnlCls(g.netDelta)}>{gk$(g.netDelta)}</td></tr>
            <tr><td className="l">Gamma <em className="unit">USD/pip</em></td><td className={"r mono " + pnlCls(g.netGamma)}>{gk$(g.netGamma)}</td></tr>
            <tr><td className="l">Vega <em className="unit">$/vp</em></td><td className={"r mono " + pnlCls(g.netVega)}>{gk$(g.netVega)}</td></tr>
            <tr><td className="l">Theta <em className="unit">$/day</em></td><td className={"r mono " + pnlCls(g.netTheta)}>{gk$(g.netTheta)}</td></tr>
            <tr><td className="l">Vanna <em className="unit">$k/vp·fig</em></td><td className={"r mono " + pnlCls(g.netVanna)}>{fmt.sgn(g.netVanna, 1)}k</td></tr>
            <tr><td className="l">Volga <em className="unit">$k/vp</em></td><td className={"r mono " + pnlCls(g.netVolga)}>{fmt.sgn(g.netVolga, 1)}k</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function TradeView({ tweaks }: { tweaks: TradeTweaks }): JSX.Element {
  // A 1 s clock for the blotter's stale-order age (#404: no Date.now in render).
  const nowMs = useNow(true, 1_000);
  const [closeReq, setCloseReq] = useState<CloseReq | null>(null);
  // Keys with a close in flight (accepted by IB but the position hasn't cleared
  // yet). Key = position id, or "t:<tradeId>" for a whole-trade close → maps to
  // epoch ms fired. Locks the matching Close button so a slow fill can't be
  // re-clicked into a stack of duplicate orders (the backend also 409s, this is
  // the UX layer). Pruned when the position clears or after a TTL safety net.
  const [closingKeys, setClosingKeys] = useState<Record<string, number>>({});
  // On a close request (from Open positions), scroll the pre-filled Close panel
  // into view and flash it, so the operator just confirms with one click.
  useEffect(() => {
    if (!closeReq) return;
    const el = document.querySelector('[data-pp="trade-close"]');
    if (!el) return;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.add("panel-flash");
    const t = setTimeout(() => el.classList.remove("panel-flash"), 1300);
    return () => clearTimeout(t);
  }, [closeReq]);
  // Desk trade data (Open positions mirror + greeks/account) — pushed by the
  // execution engine, reconciled by the provider's 60 s poll (#367). Grabbed
  // here (above addOrder) so a send can force an immediate refetch.
  const { trade, reloadTrade, streams } = useDeskData();
  // Order blotter: persisted submitted structures from the DB (survive refresh) +
  // ephemeral session rejects (failed sends aren't persisted server-side).
  // 60 s = reconciliation; the per-structure order sockets below reload it on
  // each event for the structures still working.
  const submitted = useFetch<SubmittedTrade[]>(() => fetchSubmitted(50), 120_000, true, 60_000);
  // Spot (CASH) orders from the cash ticket: own table, merged into the same
  // blotter so a spot send shows its IB lifecycle (submitted -> filled) and can
  // be cancelled from here (#291). Rows are patched in place from the
  // `spot_orders` push; the 60 s poll reconciles (#367).
  const spotOrders = useFetch(() => fetchSpotOrders(30), 120_000, true, 60_000);
  const reloadSpot = spotOrders.reload;
  const spotStream = useSpotOrdersStream();
  const [spotOverlay, setSpotOverlay] = useState<{ msg: SpotOrderChangedMsg; at: number }[]>([]);
  useEffect(() => {
    if (spotStream.data && spotStream.asOf !== null) {
      const entry = { msg: spotStream.data, at: spotStream.asOf };
      // eslint-disable-next-line react-hooks/set-state-in-effect -- push / poll / close request from outside the component (external event)
      setSpotOverlay((prev) => [...prev.slice(-49), entry]);
    }
  }, [spotStream.data, spotStream.asOf]);
  useEffect(() => {
    const landed = spotOrders.asOf;
    if (landed === null) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- push / poll / close request from outside the component (external event)
    setSpotOverlay((prev) => {
      const kept = prev.filter((e) => e.at > landed - 3_000);
      return kept.length === prev.length ? prev : kept;
    });
  }, [spotOrders.asOf]);
  const spotRowsRaw = useMemo(
    () => spotOverlay.reduce((acc, e) => patchSpotOrderRows(acc, e.msg), spotOrders.data),
    [spotOrders.data, spotOverlay],
  );
  // IB acks a spot order in well under a second and fills a marketable limit
  // within a few; re-poll on a short ladder after a send instead of waiting for
  // the 30 s cycle, then let the regular poll take over.
  const onSpotSent = useCallback((): void => {
    reloadSpot();
    [2_000, 6_000, 15_000].forEach((ms) => setTimeout(reloadSpot, ms));
  }, [reloadSpot]);
  const [cancellingSpot, setCancellingSpot] = useState<Set<number>>(new Set());
  const onCancelSpot = async (ibOrderId: number): Promise<void> => {
    setCancellingSpot((s) => new Set(s).add(ibOrderId));
    try {
      await cancelIbOrder(ibOrderId);
      onSpotSent();
    } catch (e) {
      addOrder({ action: "open", label: `cancel spot IB#${ibOrderId}`, side: "—", qty: 0, state: "rejected", note: closeErr(e) });
    } finally {
      setCancellingSpot((s) => { const n = new Set(s); n.delete(ibOrderId); return n; });
    }
  };
  // Open positions = a SINGLE server-joined read (/positions/structured). It
  // carries the DB structure (identity + terms) already joined to the live IB
  // mirror, so the panel renders straight from it — no second fetch, no
  // client-side inference of what a structure is (the broker feed never defines
  // our own booking). `structuredToRows` yields both the leg rows and the
  // per-structure context (name / N-of-M / naked).
  // 60 s = reconciliation (#367); a positions push reloads it at once, debounced
  // so a burst of syncs (a multi-leg fill) costs one read.
  const structured = useFetch<StructuredPositions>(() => fetchStructuredPositions(), 90_000, true, 60_000);
  const reloadStructured = structured.reload;
  useEffect(() => {
    if (streams.positionsAsOf === null) return;
    const t = setTimeout(reloadStructured, 300);
    return () => clearTimeout(t);
  }, [streams.positionsAsOf, reloadStructured]);
  const structRows = useMemo(() => structuredToRows(structured.data), [structured.data]);
  const structureCtx = structRows.ctx;
  const [rejects, setRejects] = useState<BlotterRow[]>([]);
  const [cancelling, setCancelling] = useState<Set<number>>(new Set());
  // Cancels IB accepted and has not confirmed: "o<order id>" or "s<trade id>".
  const [cancelAsked, setCancelAsked] = useState<Set<string>>(new Set());
  // Orders our own checks refused, read from the server so they survive a reload.
  const refusals = useFetch<Refusal[]>(() => fetchRefusals(20), 120_000, true, 60_000);
  const canWrite = useAuthStore((s) => s.authenticated) || WRITE_ENABLED;
  const seq = useRef(0);
  const addOrder = (rec: OrderRecord): void => {
    if (rec.state === "rejected" && rec.recorded) {
      refusals.reload();   // the server has it: read it back
    } else if (rec.state === "rejected") {
      // eslint-disable-next-line react-hooks/purity -- event handler (an order came back), not render
      const now = Date.now();
      setRejects((prev) => [{
        id: "r" + seq.current++, ts: fmtBlotterTs(new Date()), tsSort: now,
        action: rec.action, role: rec.action === "close" ? "closing" : "entry",
        label: rec.label, qty: rec.qty, state: "rejected", ...(rec.note ? { note: rec.note } : {}),
      }, ...prev].slice(0, 10));
    } else {
      // Success → refetch every source the Open positions panel reads, together,
      // so a new trade appears in one coherent step instead of staggering in as
      // each source's own timer fires (blotter now, then legs, then labels later).
      submitted.reload();     // DB order list (blotter)
      structured.reload();    // structure labels / naked flags
      reloadTrade();          // open_position mirror (leg rows)
    }
  };
  // Split a trade into its legs on the position panels, or group it again.
  // Display only (a flag on the trade): nothing is sent to IB.
  const onLegsApart = async (tradeId: string, apart: boolean): Promise<void> => {
    try {
      await setTradeLegsApart(Number(tradeId), apart);
      structured.reload();
      reloadTrade();
    } catch (e) {
      addOrder({ action: "close", label: `${apart ? "split" : "group"} #${tradeId}`, side: "—", qty: 0, state: "rejected", note: closeErr(e) });
    }
  };
  // Cancel a stuck order/structure at IB + terminalise it, then refresh the
  // blotter + positions. Failures surface as a session reject row.
  const onCancelOrder = async (structureId: number, orderId?: number): Promise<void> => {
    setCancelling((s) => new Set(s).add(structureId));
    try {
      const out = await cancelTrade(structureId, orderId);
      // IB took the request and has not confirmed yet: the row reads
      // "cancelling" until its state changes (#487).
      if ((out.cancel_requested ?? 0) > 0) {
        setCancelAsked((s) => new Set(s).add(orderId != null ? `o${orderId}` : `s${structureId}`));
      }
      submitted.reload();
      structured.reload();    // the position's "closing" tag
      reloadTrade();
    } catch (e) {
      addOrder({ action: "close", label: `cancel #${structureId}`, side: "—", qty: 0, state: "rejected", note: closeErr(e) });
    } finally {
      setCancelling((s) => { const n = new Set(s); n.delete(structureId); return n; });
    }
  };
  // One blotter row PER LEG: a butterfly = 3 rows sharing the trade #, each with
  // its own contract, volume (filled/total), and state. Single-leg orders stay one
  // row. groupWaiting (any leg still working) sorts the whole structure, keeping
  // its legs contiguous.
  const dbRows: BlotterRow[] = asArray(submitted.data).flatMap((s) => {
    const legs = s.legs && s.legs.length > 0 ? s.legs : null;
    const groupWaiting = legs
      ? legs.some((l) => isWaitingState(l.state))
      : isWaitingState(s.position_state ?? s.state ?? "");
    const common = {
      // a close shows the trade it closes (#30), not this closing structure (#31)
      tradeNo: s.closes_trade_id ?? s.id,
      structureId: s.id, // the real structure — cancel targets THIS, not the display #
      ts: fmtBlotterTs(new Date(s.created_at)),
      tsSort: Date.parse(s.created_at) || 0,
      action: (s.order_role === "closing" || s.order_role === "unwind" ? "close" : "open") as "open" | "close",
      role: s.order_role ?? "entry",
      groupWaiting,
      ...(s.execution_mode === "mock" ? { note: "paper" } : {}),
    };
    if (!legs) {
      return [{
        id: "s" + s.id,
        ...common,
        ...(s.contract ? { contract: s.contract } : {}),
        label: `${prettyProduct(s)}${s.reference_tenor ? " " + s.reference_tenor : ""}`,
        qty: s.base_qty ?? 0,
        ...(s.qty_total != null ? { qtyTotal: s.qty_total } : {}),
        ...(s.qty_filled != null ? { qtyFilled: s.qty_filled } : {}),
        legIdx: 0,
        state: s.position_state ?? s.state ?? "—",
      }];
    }
    return legs.map((leg) => ({
      id: "s" + s.id + "-" + leg.leg_idx,
      ...common,
      // Each leg shows its OWN contract — never the structure's rolled-up symbol,
      // which would make an unfilled leg borrow a filled sibling's localSymbol (a
      // spread's two strikes would then read identical). "—" until IB assigns one.
      ...(leg.contract ? { contract: leg.contract } : {}),
      // the leg's own type: the future of a hedged package reads "Hedge"
      role: leg.order_role ?? common.role,
      label: legBlotterLabel(s, leg),
      qty: leg.qty,
      qtyTotal: leg.qty,
      qtyFilled: leg.qty_filled,
      legIdx: leg.leg_idx,
      ...(leg.order_id != null ? { orderId: leg.order_id } : {}),
      state: leg.state,
      // IB's own reason on a refused or cancelled order, not just the word.
      ...(leg.rejection_text ? { note: leg.rejection_text } : {}),
    }));
  });
  const spotRows: BlotterRow[] = adaptSpotOrders(spotRowsRaw).map((r) => ({
    id: r.id,
    tradeTag: r.tradeTag,
    ...(r.ibOrderId != null ? { ibOrderId: r.ibOrderId } : {}),
    ts: fmtBlotterTs(r.ts),
    tsSort: r.ts.getTime() || 0,
    action: "open" as const,
    role: "spot",
    contract: r.contract,
    label: r.label,
    qty: r.qty,
    qtyTotal: r.qty,
    qtyFilled: r.qtyFilled,
    legIdx: 0,
    groupWaiting: isWaitingState(r.state),
    state: r.state,
    ...(r.note ? { note: r.note } : {}),
  }));
  // Per-structure order events for the structures still working: each one
  // reloads the blotter (debounced), so a fill shows without waiting for the poll.
  const workingIds = useMemo(
    () => [...new Set(dbRows.filter((r) => r.groupWaiting && r.structureId != null).map((r) => r.structureId as number))],
    [dbRows],
  );
  const ordersStream = useOrdersStream(workingIds);
  const reloadSubmitted = submitted.reload;
  useEffect(() => {
    if (ordersStream.asOf === null) return;
    const t = setTimeout(reloadSubmitted, 300);
    return () => clearTimeout(t);
  }, [ordersStream.asOf, reloadSubmitted]);
  // Refused by our own checks before the broker: "refused", with the reasons.
  // "Rejected" is kept for the broker refusing an order.
  const refusedRows: BlotterRow[] = asArray(refusals.data).map((r) => ({
    id: "b" + r.id,
    ts: fmtBlotterTs(new Date(r.ts)),
    tsSort: Date.parse(r.ts) || 0,
    action: "open" as const,
    role: "entry",
    label: r.kind.replace(/_/g, " "),
    qty: 0,
    state: "refused",
    note: refusalLine(r.failures, r.details),
  }));
  const orders = [...rejects, ...refusedRows, ...dbRows, ...spotRows]
    .sort((a, b) => {
      // working structures first, newest-first; a structure's legs stay together
      // (same structureId) and in leg order.
      const wa = a.groupWaiting ? 0 : 1;
      const wb = b.groupWaiting ? 0 : 1;
      if (wa !== wb) return wa - wb;
      if (b.tsSort !== a.tsSort) return b.tsSort - a.tsSort;
      const sa = a.structureId ?? -1, sb = b.structureId ?? -1;
      if (sa !== sb) return sb - sa;
      return (a.legIdx ?? 0) - (b.legIdx ?? 0);
    })
    .slice(0, 120);
  const ticks = useTicks();
  const td = trade.data;
  // Open positions render from the structured read. Fall back to the raw IB
  // mirror only when there are no structures at all — a flat or unreachable
  // book shows empty rows, never fabricated ones (remediation 05 WI-2).
  // Memoized so the `?? []` default keeps a stable identity for the effect below.
  const positions = useMemo(
    () => (structRows.positions.length ? structRows.positions : (td?.positions ?? [])),
    [structRows.positions, td?.positions],
  );
  const greeks = td?.greeks ?? EMPTY_GREEKS;
  // Drop a "closing" lock once its position has cleared from the panel (fill +
  // sync ~30 s) or after a 90 s TTL (safety net so a close that never fills
  // doesn't lock the button forever — the operator can retry / cancel). Runs on
  // each positions poll (~15 s), which also covers the TTL check.
  useEffect(() => {
    const now = Date.now();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- push / poll / close request from outside the component (external event)
    setClosingKeys((prev) => {
      const next: Record<string, number> = {};
      let changed = false;
      for (const [k, ts] of Object.entries(prev)) {
        const gone = k.startsWith("t:")
          ? !positions.some((p) => "t:" + p.tradeId === k)
          : !positions.some((p) => p.id === k);
        if (gone || now - ts > 90_000) { changed = true; continue; }
        next[k] = ts;
      }
      return changed ? next : prev;
    });
  }, [positions]);
  const closing = useMemo(() => new Set(Object.keys(closingKeys)), [closingKeys]);
  const account = td?.account ?? EMPTY_ACCOUNT;
  const cash = td?.cash ?? [];
  // Live EURUSD bid/ask (RT.1) ; fallback to a synthetic spread around the reference spot.
  // No tick -> 0: the chart draws no last-price line and the spot ticket is
  // paused (ticksLive), never a synthetic spread around the preview constant (#369).
  const spotBid = ticks.data?.bid ?? 0;
  const spotAsk = ticks.data?.ask ?? 0;

  return (
    <div className={"trade-grid " + (tweaks.density || "regular")}>
      <div className="trade-top">
        <Panel title="Indicators" dataPp="trade-indicators" right={<FreshBadge fresh={trade} label="" />} className="trade-block">
          <IndicatorsPanel greeks={greeks} account={account} cash={cash} spotBid={spotBid} spotAsk={spotAsk} ticksLive={ticks.data != null && ticks.status === "live"} onOrder={addOrder} onSpotSent={onSpotSent} />
        </Panel>
        <Panel title="Order" dataPp="trade-builder" className="trade-block">
          <OrderBuilder onOrder={addOrder} />
        </Panel>
        <Panel title="Close position" dataPp="trade-close" className="trade-block">
          <ClosePanel req={closeReq} onDone={() => setCloseReq(null)} onOrder={addOrder} onClosing={(k) => setClosingKeys((p) => ({ ...p, [k]: Date.now() }))} positions={positions} greeks={greeks} ctx={structureCtx} />
        </Panel>
      </div>
      <Panel title="Open positions" dataPp="trade-open" pad={false} className="trade-block open-pos-panel" right={<WsChip status={streams.positions} />}>
        <OpenPositionsTable
          showGreeks={tweaks.showGreeks}
          extended={tweaks.showGreeks}
          onClose={(p) => setCloseReq({ kind: "contract", pos: p })}
          onCloseTrade={(legs) => setCloseReq({ kind: "trade", legs })}
          onCancelClose={(ids) => { for (const id of ids) void onCancelOrder(id); }}
          {...(canWrite ? { onLegsApart: (id: string, apart: boolean) => void onLegsApart(id, apart) } : {})}
          structureContext={structureCtx}
          closing={closing}
          dense={tweaks.density === "compact"}
          positions={positions}
          greeks={greeks}
          showNet={false}
        />
      </Panel>
      <Panel title="Orders" dataPp="trade-orders" right={<><WsChip status={spotStream.wsStatus} /> <FreshBadge fresh={submitted} label="from DB" /></>} className="trade-block" pad={false}>
        {orders.length === 0 ? (
          <div className="dim small mono orders-empty">No submitted orders — Place order to book one (persisted in the DB).</div>
        ) : (
          <div className="table-scroll orders-scroll">
            <table className="dt orders-table">
              <thead>
                <tr><th>Time</th><th>Trade</th><th>Contract</th><th>Product</th><th>Type</th><th>Contracts</th><th>State</th><th></th></tr>
              </thead>
              <tbody>
                {orders.map((o) => {
                  const tone = stateTone(o.state);
                  const ageMs = nowMs - o.tsSort;
                  const stale = tone === "pending" && ageMs > STALE_MS;
                  return (
                    <tr key={o.id}>
                      <td className="mono dim">{o.ts}</td>
                      <td className="mono dim">{o.tradeNo != null ? "#" + o.tradeNo : (o.tradeTag ?? "—")}</td>
                      <td className="mono dim">{o.contract ?? "—"}</td>
                      <td className="ord-product" title={o.note ? `${o.label} · ${o.note}` : o.label}>
                        {o.label}
                        {o.note && <span className="dim small"> · {o.note}</span>}
                      </td>
                      <td><span className={"ord-dir " + roleTone(o.role)}>{roleLabel(o.role)}</span></td>
                      <td className="mono">
                        {isWaitingState(o.state) && o.qtyTotal != null
                          ? `${o.qtyFilled ?? 0}/${o.qtyTotal}`
                          : o.qty}
                      </td>
                      <td>
                        <span className={"ord-state " + tone} title={`state: ${o.state}`}>
                          {isWaitingState(o.state) && (cancelAsked.has(`o${o.orderId}`) || cancelAsked.has(`s${o.structureId}`))
                            ? "cancelling"
                            : orderStateLabel(o.state)}
                        </span>
                        {stale && (
                          <span className="ord-stale mono" title="working > 10 min with no fill — review or cancel">
                            ⏱ {fmtAge(ageMs)}
                          </span>
                        )}
                      </td>
                      <td className="right">
                        {canWrite && o.ibOrderId != null && isWaitingState(o.state) && (
                          <button
                            className="row-close"
                            disabled={cancellingSpot.has(o.ibOrderId)}
                            title="Cancel this spot order at IB"
                            onClick={() => o.ibOrderId != null && void onCancelSpot(o.ibOrderId)}
                          >
                            {cancellingSpot.has(o.ibOrderId) ? "…" : "Cancel"}
                          </button>
                        )}
                        {canWrite && o.structureId != null && isWaitingState(o.state) && (
                          <button
                            className="row-close"
                            disabled={cancelling.has(o.structureId)}
                            title="Cancel this order at IB"
                            onClick={() => o.structureId != null && onCancelOrder(o.structureId, o.orderId)}
                          >
                            {cancelling.has(o.structureId) ? "…" : "Cancel"}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
