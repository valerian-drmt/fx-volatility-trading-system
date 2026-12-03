"""ib_async event handlers — order status + execution callbacks.

Wired by ``live_submit.attach_fill_handlers`` to a freshly-placed Trade.
The Trade object exposes two relevant events :
  * ``trade.statusEvent`` — fired on each `orderStatus` change (Submitted,
    PreSubmitted, Filled, Cancelled, ApiCancelled, Inactive, Rejected, ...).
  * ``trade.fillEvent`` — fired on each ``Execution`` (partial or full).

Persistence uses a fresh ``AsyncSession`` per event because ib_async events
fire from the asyncio loop and we don't want long-lived sessions across
arbitrary callback boundaries.

Cascade on full fill :
  * ``_on_execution`` writes the fill row + recomputes `structure_orders`
    aggregates with ``update_order_aggregates``.
  * If the order tips to ``fully_filled`` we mark it and call
    ``maybe_complete_structure`` which checks if ALL entry orders of the
    parent structure are filled — if so it creates the ``trade_positions``
    row + flips the structure to ``fully_filled`` (cf. STEP4 §7.2 step 5).
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bus.publisher import publish_order_event
from core.execution.fills import (
    FillEvent,
    apply_fill_idempotent,
    update_order_aggregates,
)
from core.execution.order_states import next_state
from engines.execution.ib_trade_log import ib_reason_from_trade, ib_why_held, is_notice_cancel
from engines.execution.latency import note_fill, observe_orders_publish, observe_submitted
from engines.execution.redis_state import get_client as _get_redis
from persistence.book_close import close_after_leg_change
from persistence.book_state import refresh_book_state
from persistence.instruments import instrument_from_ib_contract, upsert_instruments
from persistence.models import (
    BookedPosition,
    StructureFill,
    StructureOrder,
    TradeEvent,
    TradeStructure,
)
from persistence.order_state import (
    ENDED_STATES,
    EXPIRED_AT_BROKER,
    apply_fill_state,
    end_order,
    lock_order,
    mark_submitted,
    state_of_broker_cancel,
)
from persistence.projection import rebuild_leg
from persistence.reservation import recompute_reservation
from shared.tasks import log_task_result
from shared.trace import bind_trace_id, clear_trace_id

logger = logging.getLogger(__name__)


# The IB status -> state decision lives in core.execution.order_states
# (explicit transition table, terminal guards, Inactive = hold unless IB
# attached an error, PendingCancel mapped). #320.


# --------------------------------------------------------------------------
# Event handlers
# --------------------------------------------------------------------------

# One asyncio.Lock per order id (#322, audit 04#7 / DI-36): ib_async fires one
# task per event, and two fills of the same order used to recompute the
# aggregates concurrently, the second commit overwriting the first. Every DB
# touch of an order's row goes through its lock; the dict only grows by one
# entry per order the process has placed, which is bounded.
_ORDER_LOCKS: dict[int, asyncio.Lock] = {}
_BG: set[asyncio.Task[Any]] = set()


def _lock_for(order_id: int) -> asyncio.Lock:
    lock = _ORDER_LOCKS.get(order_id)
    if lock is None:
        lock = _ORDER_LOCKS[order_id] = asyncio.Lock()
    return lock


def _spawn(coro: Any) -> asyncio.Task[Any]:
    task = asyncio.create_task(coro)
    _BG.add(task)
    task.add_done_callback(_BG.discard)
    task.add_done_callback(lambda t: log_task_result(t, engine="execution_engine"))  # #337
    return task


def attach_fill_handlers(
    *, trade: Any, order_id: int,
    sessionmaker_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Wire the event callbacks. Called once per placed Trade.

    ``commissionReportEvent`` (#322): ib_async delivers the CommissionReport
    AFTER the fill event, so the report attached to the Fill at fillEvent time
    is empty and commission was permanently 0.0 (EX-03). The report handler
    updates the fill row and recomputes the order's aggregates."""
    trade.statusEvent += lambda t: _spawn(_on_order_status(t, order_id, sessionmaker_factory))
    trade.fillEvent += lambda t, fill: _spawn(_on_execution(t, fill, order_id, sessionmaker_factory))
    if hasattr(trade, "commissionReportEvent"):
        trade.commissionReportEvent += lambda t, fill, report: _spawn(
            _on_commission_report(fill, report, order_id, sessionmaker_factory)
        )


# IB can send its refusal message a moment AFTER the Inactive status. The
# status alone reads as a hold, and no second status event follows, so the
# order waited as "held" until the reaper ended it with no reason (trade 117,
# 2026-12-02: 57 minutes). One look at the trade's log shortly after.
HELD_RECHECK_S = 3.0
_HELD_RECHECKS: set[asyncio.Task[None]] = set()


async def _recheck_held(trade: Any, order_id: int, sm: async_sessionmaker[AsyncSession]) -> None:
    await asyncio.sleep(HELD_RECHECK_S)
    status = str(getattr(getattr(trade, "orderStatus", None), "status", "") or "")
    if status == "Inactive" and ib_reason_from_trade(trade) is not None:
        # Same handler: Inactive WITH a reason is a rejection, with IB's words.
        await _on_order_status(trade, order_id, sm)


def _recheck_held_later(trade: Any, order_id: int, sm: async_sessionmaker[AsyncSession]) -> None:
    task = asyncio.get_running_loop().create_task(_recheck_held(trade, order_id, sm))
    _HELD_RECHECKS.add(task)
    task.add_done_callback(_HELD_RECHECKS.discard)


async def _on_order_status(
    trade: Any, order_id: int,
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Persist state transitions on ``structure_orders`` + audit log."""
    try:
        status = trade.orderStatus.status
        if is_notice_cancel(trade):
            # Not a cancel: IB sent a notice, the order is live (ib_trade_log).
            logger.info("order_status_notice_ignored order_id=%s ib_status=%s", order_id, status)
            return
        reason = ib_reason_from_trade(trade)
        why_held = ib_why_held(trade)
        async with _lock_for(order_id), sm() as db:
            order = await db.get(StructureOrder, order_id)
            if order is None:
                logger.warning("order_status_event_for_missing_order id=%s", order_id)
                return
            if order.trace_id:  # this status event's logs share the request's id
                bind_trace_id(order.trace_id)
            await lock_order(db, order)   # the api writes this row too (#489)
            old_state = order.state
            now = datetime.now(UTC)
            ws_event: dict | None = None
            tr = next_state(old_state, status, has_error_reason=reason is not None)
            if tr.kind == "unknown":
                # Never silent (EX-06): a new IB status is a thing to look at.
                logger.warning("order_status_unknown order_id=%s state=%s ib_status=%r",
                               order_id, old_state, status)
                return
            if tr.kind == "ignored_terminal":
                logger.info("order_status_on_terminal order_id=%s state=%s ib_status=%s",
                            order_id, old_state, status)
                return
            if tr.kind == "held":
                # Inactive with no error: IB holds the order (outside RTH, halt,
                # price-cap). Still working — record why, do not reject (EX-05).
                _audit(db, order, "order_held", "warning",
                       f"ib status={status} why_held={why_held or '-'}", {"why_held": why_held})
                ws_event = {"event_type": "order_held", "why_held": why_held}
                _recheck_held_later(trade, order_id, sm)
            elif tr.new_state == "submitted":
                observe_submitted(("trade_order", order_id))
                await mark_submitted(db, order, now=now)
                _audit(db, order, "order_acknowledged", "info",
                       f"ib status={status}", {"old_state": old_state})
                ws_event = {"event_type": "order_acknowledged"}
            elif tr.kind == "noop" and old_state == "submitted" and order.acknowledged_at is None:
                order.acknowledged_at = now
                observe_submitted(("trade_order", order_id))
                _audit(db, order, "order_acknowledged", "info",
                       f"ib status={status}", {})
                ws_event = {"event_type": "order_acknowledged"}
            elif tr.new_state == "rejected":
                # IB's reason (error text off the trade log), not the status word.
                # end_order: the order, the leg it reserved, and its trade (#489).
                await end_order(db, order, "rejected", reason=(reason or status or ""), now=now)
                _audit(db, order, "order_rejected", "error",
                       f"ib status={status} reason={order.rejection_text}", {"old_state": old_state})
                ws_event = {"event_type": "order_rejected", "reason": order.rejection_text}
            elif tr.new_state == "cancelled":
                # Cancelled by the desk, or ended by the broker on its own
                # (the close of the day for a DAY order): one rule (#485).
                ended = state_of_broker_cancel(order)
                await end_order(db, order, ended, now=now,
                                reason=EXPIRED_AT_BROKER if ended == "expired" else None)
                _audit(db, order, f"order_{ended}", "warning",
                       f"ib status={status}", {"old_state": old_state})
                ws_event = {"event_type": f"order_{ended}"}
            # Filled is handled in _on_execution after fill aggregates ; we
            # don't transition here to avoid races (tr.kind == fill_pending).
            await db.commit()

            if ws_event is not None:
                ws_event.update({
                    "order_id": order.id, "leg_idx": order.leg_idx,
                    "state": order.state, "ib_status": status,
                })
                await _publish_order_safe(order.structure_id, ws_event)
    except Exception:
        logger.exception("on_order_status_failed order_id=%s", order_id)
    finally:
        clear_trace_id()  # don't leak this order's trace_id to the next event


async def _on_execution(
    trade: Any, fill: Any, order_id: int,
    sm: async_sessionmaker[AsyncSession],
) -> None:
    """Per-leg fill callback (one order per Trade)."""
    try:
        async with _lock_for(order_id):
            await _persist_fill(fill, order_id, sm)
    except Exception:
        logger.exception("on_execution_failed order_id=%s", order_id)
    finally:
        clear_trace_id()  # _persist_fill bound the order's trace_id; don't leak it


async def _persist_fill(
    fill: Any, order_id: int, sm: async_sessionmaker[AsyncSession],
) -> None:
    """Persist a single fill (idempotent on ib_execution_id) + cascade. Shared by
    the per-leg and combo paths — the executed contract is read from ``fill``."""
    exec_id = str(fill.execution.execId)
    qty = int(fill.execution.shares)
    price = float(fill.execution.price)
    # Usually 0.0 here: the report arrives later on commissionReportEvent (#322).
    commission = float(getattr(fill.commissionReport, "commission", 0.0) or 0.0)
    currency = _fill_currency(fill)
    ts = getattr(fill.execution, "time", None) or datetime.now(UTC)
    side = str(fill.execution.side).upper()  # 'BOT' / 'SLD' on IB
    side = "BUY" if side in ("BOT", "BUY") else "SELL"
    exchange = getattr(fill.execution, "exchange", None)

    async with sm() as db:
        # Idempotence : skip if ib_execution_id already persisted.
        existing_ids = (await db.execute(
            select(StructureFill.ib_execution_id).where(StructureFill.order_id == order_id)
        )).scalars().all()
        if not apply_fill_idempotent(existing_ids, exec_id):
            logger.info("fill_skipped_duplicate exec_id=%s", exec_id)
            return

        fill_row = StructureFill(
            order_id=order_id, ib_execution_id=exec_id,
            timestamp=ts if isinstance(ts, datetime) else datetime.now(UTC),
            qty_filled=qty, fill_price=price, commission_usd=commission,
            currency=currency, exchange=exchange, side=side,
            spot_at_fill=None, bid_at_fill=None, ask_at_fill=None,
        )
        db.add(fill_row)
        await db.flush()

        order = await db.get(StructureOrder, order_id)
        if order is None:
            await db.commit()
            return
        # Re-bind the originating request's correlation id so THIS async fill's
        # logs carry the same trace_id as the Submit that created the order — one
        # grep spans request → placement → fill. Also stamp it on the fill row.
        if order.trace_id:
            bind_trace_id(order.trace_id)
            fill_row.trace_id = order.trace_id
        # Record the IB localSymbol of the FILLED contract on first fill.
        # ``fill.contract`` is the executed leg contract for BOTH the per-leg
        # trade and a BAG combo leg (the combo Trade's own contract is the BAG).
        if order.ib_local_symbol is None:
            ls = getattr(getattr(fill, "contract", None), "localSymbol", None)
            if ls:
                order.ib_local_symbol = str(ls)[:20]
        if order.con_id is None:
            item = instrument_from_ib_contract(getattr(fill, "contract", None))
            if item is not None:
                order.con_id = item["con_id"]
                try:
                    async with db.begin_nested():
                        await upsert_instruments(db, [item])
                except Exception:
                    logger.warning("instrument_upsert_failed order_id=%s", order_id, exc_info=True)
        await lock_order(db, order)   # the api writes this row too (#489)
        agg = await _recompute_aggregates(db, order)
        ended_before = order.state in ENDED_STATES
        written = apply_fill_state(order, fully_filled=agg.fully_filled)
        full_fill = written == "filled"
        if full_fill:
            _audit(db, order, "order_filled", "info",
                   f"qty={agg.qty_filled} avg={agg.avg_fill_price}",
                   {"slippage_per_contract": agg.slippage_per_contract})
        elif written is None and ended_before:
            # A fill on a row that already ended (cancelled after a partial
            # fill, or expired by the reaper while IB still had it): the
            # execution is booked and the leg rebuilt, the row stays ended.
            _audit(db, order, "fill_on_ended_order", "warning",
                   f"fill of {qty} booked on an order already {order.state}", {"state": order.state})
        # Keep the forward projection (the book) current: this leg's position is
        # a pure fold of its fills (I3). Single writer = persistence.projection.
        await rebuild_leg(db, order_id=order_id)
        # Release the entry leg's reservation as this close fills (I5).
        if order.order_role == "closing" and order.closes_order_id is not None:
            await recompute_reservation(db, entry_order_id=order.closes_order_id)
        structure_id = order.structure_id
        local_symbol = order.ib_local_symbol
        await db.commit()

        await _publish_order_safe(structure_id, {
            "event_type": "order_filled" if full_fill else "order_partial_fill",
            "order_id": order_id, "qty_filled": agg.qty_filled,
            "avg_fill_price": agg.avg_fill_price, "state": order.state,
        })
        # Desk latency (#370): fill -> orders channel now; the positions
        # channel closes when the next sync carries this symbol.
        observe_orders_publish(ts)
        note_fill(local_symbol, ts)
        if agg.fully_filled:
            await maybe_complete_structure(sm, structure_id)
        await settle_book(sm, order_id)
        await _run_post_fill_hooks(sm, order_id)


# What must follow a booked fill and needs more than the database: the engine
# registers the package hedger here (it holds the IB connection, this module
# does not). A hook never breaks the fill path: the fill is already booked.
PostFillHook = Callable[[async_sessionmaker[AsyncSession], int], Awaitable[Any]]
_POST_FILL_HOOKS: list[PostFillHook] = []


def register_post_fill_hook(hook: PostFillHook) -> None:
    if hook not in _POST_FILL_HOOKS:
        _POST_FILL_HOOKS.append(hook)


def clear_post_fill_hooks() -> None:
    _POST_FILL_HOOKS.clear()


async def _run_post_fill_hooks(sm: async_sessionmaker[AsyncSession], order_id: int) -> None:
    for hook in list(_POST_FILL_HOOKS):
        try:
            await hook(sm, order_id)
        except Exception:
            logger.exception("post_fill_hook_failed order_id=%s", order_id)


async def settle_book(sm: async_sessionmaker[AsyncSession], order_id: int) -> None:
    """Close the trade this fill left flat, and the trade of the leg it
    closes (#462). After ``maybe_complete_structure`` so an entry that fills
    is ``fully_filled`` before it can be ``closed``. Never raises: the fill
    is already booked, a missed close is picked up by the lifecycle sweep."""
    try:
        async with sm() as db:
            closed = await close_after_leg_change(db, order_id=order_id)
            if closed:
                await db.commit()
    except Exception:
        logger.exception("settle_book_failed order_id=%s", order_id)


async def persist_fill(
    fill: Any, order_id: int, sm: async_sessionmaker[AsyncSession],
) -> None:
    """Public entry for the reconnect replay (#321): a fill from ``reqExecutions``
    goes through the same idempotent path as a live ``fillEvent``."""
    async with _lock_for(order_id):
        await _persist_fill(fill, order_id, sm)


def _fill_currency(fill: Any) -> str | None:
    rep = getattr(fill, "commissionReport", None)
    cur = getattr(rep, "currency", None) or getattr(getattr(fill, "contract", None), "currency", None)
    cur = str(cur or "").strip().upper()
    return cur[:5] or None


async def _recompute_aggregates(db: AsyncSession, order: StructureOrder) -> Any:
    """Fold every persisted fill of ``order`` into its aggregates (qty, VWAP,
    commission, slippage). Single implementation for fills and commission
    reports; callers hold the order's lock."""
    all_fills = (await db.execute(
        select(StructureFill).where(StructureFill.order_id == order.id)
    )).scalars().all()
    agg = update_order_aggregates(
        [FillEvent(ib_execution_id=f.ib_execution_id, qty_filled=f.qty_filled,
                   fill_price=f.fill_price, commission_usd=f.commission_usd)
         for f in all_fills],
        target_qty=order.qty, side=order.side, preview_price=order.preview_price,
    )
    order.qty_filled = agg.qty_filled
    order.avg_fill_price = agg.avg_fill_price
    order.total_commission_usd = agg.total_commission_usd
    order.slippage_per_contract = agg.slippage_per_contract
    order.total_slippage_usd = agg.total_slippage_usd
    return agg


async def _on_commission_report(
    fill: Any, report: Any, order_id: int, sm: async_sessionmaker[AsyncSession],
) -> None:
    """ib_async ``commissionReportEvent(trade, fill, report)``: the commission
    for one execution, delivered after the fill. Updates the fill row by
    ``execId`` and re-folds the order's aggregates (#322)."""
    try:
        exec_id = str(getattr(getattr(fill, "execution", None), "execId", "") or
                      getattr(report, "execId", "") or "")
        if not exec_id:
            return
        commission = float(getattr(report, "commission", 0.0) or 0.0)
        currency = str(getattr(report, "currency", "") or "").strip().upper()[:5] or None
        async with _lock_for(order_id), sm() as db:
            row = (await db.execute(
                select(StructureFill)
                .where(StructureFill.order_id == order_id)
                .where(StructureFill.ib_execution_id == exec_id)
            )).scalar_one_or_none()
            if row is None:
                # Report before the fill row exists (ordering is not guaranteed):
                # the fill handler reads fill.commissionReport, which ib_async
                # has populated by then, so nothing is lost.
                logger.info("commission_report_before_fill order_id=%s exec_id=%s", order_id, exec_id)
                return
            row.commission_usd = commission
            if currency:
                row.currency = currency
            order = await db.get(StructureOrder, order_id)
            if order is not None:
                if order.trace_id:
                    bind_trace_id(order.trace_id)
                await _recompute_aggregates(db, order)
            await db.commit()
            logger.info("fill_commission_recorded order_id=%s exec_id=%s commission=%s %s",
                        order_id, exec_id, commission, currency or "")
    except Exception:
        logger.exception("on_commission_report_failed order_id=%s", order_id)
    finally:
        clear_trace_id()


# --------------------------------------------------------------------------
# Combo (BAG) fill routing — one Trade covers all legs; route by conId
# --------------------------------------------------------------------------

def attach_combo_fill_handlers(
    *, trade: Any, conid_to_order: dict[int, int],
    sessionmaker_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Wire a single BAG Trade's events to the per-leg orders. Fills arrive one
    ``Execution`` per underlying leg; we route each to its order by ``conId``.
    A combo cancel/reject applies to every leg (all-or-nothing)."""
    order_ids = list(conid_to_order.values())
    trade.statusEvent += lambda t: _spawn(_on_combo_status(t, order_ids, sessionmaker_factory))

    def _leg_for(fill: Any) -> int | None:
        conid = getattr(getattr(fill, "contract", None), "conId", None)
        return conid_to_order.get(int(conid)) if conid else None

    def _route(_t: Any, fill: Any) -> Any:
        # Per-leg executions route by leg conId. A BAG-level fill (combo's own
        # conId) can't match — it's booked instead via the Filled status handler
        # (_book_combo_filled), so here we just note it and move on.
        oid = _leg_for(fill)
        if oid is None:
            conid = getattr(getattr(fill, "contract", None), "conId", None)
            logger.info("combo_fill_on_bag_conid conId=%s (booked via status)", conid)
            return None
        return _spawn(_persist_fill_safe(fill, oid, sessionmaker_factory))

    trade.fillEvent += _route
    if hasattr(trade, "commissionReportEvent"):
        def _route_commission(_t: Any, fill: Any, report: Any) -> Any:
            oid = _leg_for(fill)
            return _spawn(_on_commission_report(fill, report, oid, sessionmaker_factory)) if oid else None

        trade.commissionReportEvent += _route_commission


async def _persist_fill_safe(
    fill: Any, order_id: int, sm: async_sessionmaker[AsyncSession],
) -> None:
    try:
        async with _lock_for(order_id):
            await _persist_fill(fill, order_id, sm)
    except Exception:
        logger.exception("combo_persist_fill_failed order_id=%s", order_id)
    finally:
        clear_trace_id()  # _persist_fill bound the order's trace_id; don't leak it


async def _on_combo_status(
    trade: Any, order_ids: list[int], sm: async_sessionmaker[AsyncSession],
) -> None:
    """Combo-level status → cancel/reject applies to all legs, and a terminal
    ``Filled`` books every leg.

    IB frequently reports a BAG fill on the combo's OWN conId (tradingClass
    ``COMB``), not per leg — so the conId router can't match it and drops it
    (``combo_fill_unmatched``). We therefore book the legs off the combo's
    terminal ``Filled`` status instead, using each leg's ``preview_price`` as the
    fill price (live marks come from position_sync). Idempotent : legs already
    filled by real per-leg executions are skipped."""
    try:
        status = getattr(trade.orderStatus, "status", "")
        if is_notice_cancel(trade):
            logger.info("combo_status_notice_ignored order_ids=%s ib_status=%s", order_ids, status)
            return
        reason = ib_reason_from_trade(trade)
        probe = next_state("submitted", status, has_error_reason=reason is not None)
        if probe.kind == "fill_pending":
            await _book_combo_filled(trade, order_ids, sm)
            return
        if probe.kind == "unknown":
            logger.warning("combo_status_unknown ib_status=%r order_ids=%s", status, order_ids)
            return
        if probe.new_state not in ("cancelled", "rejected"):
            return
        async with sm() as db:
            for oid in order_ids:
                o = await db.get(StructureOrder, oid)
                if o is None:
                    continue
                tr = next_state(o.state, status, has_error_reason=reason is not None)
                if tr.new_state not in ("cancelled", "rejected"):
                    continue  # terminal guard per leg
                # end_order: the row, the leg it reserved and its trade (#489).
                # This path used to write the state alone.
                if tr.new_state == "rejected":
                    ended = "rejected"
                    done = await end_order(db, o, ended, reason=(reason or status or ""))
                else:
                    ended = state_of_broker_cancel(o)
                    done = await end_order(
                        db, o, ended, reason=EXPIRED_AT_BROKER if ended == "expired" else None)
                if not done:
                    continue
                _audit(db, o, f"order_{ended}", "warning",
                       f"combo ib status={status} reason={reason or '-'}", {})
            await db.commit()
    except Exception:
        logger.exception("on_combo_status_failed")


async def _book_combo_filled(
    trade: Any, order_ids: list[int], sm: async_sessionmaker[AsyncSession],
) -> None:
    """Mark every not-yet-filled leg of a filled BAG as filled, then cascade.

    Fill price = the leg's ``preview_price`` (the aggregate BAG fill carries only a
    NET price, not per-leg) ; a synthetic idempotent ``ib_execution_id`` keyed on
    the combo permId + leg id keeps re-fires from double-booking."""
    now = datetime.now(UTC)
    perm = str(getattr(trade.order, "permId", "") or getattr(trade.order, "orderId", "") or "combo")
    structure_id: int | None = None
    async with sm() as db:
        for oid in order_ids:
            o = await db.get(StructureOrder, oid)
            if o is None:
                continue
            structure_id = o.structure_id
            if o.state == "filled":
                continue
            exec_id = f"combo-{perm}-{oid}"
            existing = (await db.execute(
                select(StructureFill.ib_execution_id).where(StructureFill.order_id == oid)
            )).scalars().all()
            price = float(o.preview_price) if o.preview_price is not None else 0.0
            if exec_id not in existing:
                db.add(StructureFill(
                    order_id=oid, ib_execution_id=exec_id, timestamp=now,
                    qty_filled=int(o.qty), fill_price=price, commission_usd=0.0,
                    exchange=o.contract_exchange, side=o.side,
                    spot_at_fill=None, bid_at_fill=None, ask_at_fill=None,
                ))
            o.qty_filled = int(o.qty)
            if o.avg_fill_price is None:
                o.avg_fill_price = price
            await lock_order(db, o)
            apply_fill_state(o, fully_filled=True, now=now)
            _audit(db, o, "order_filled", "info",
                   f"combo BAG filled (aggregate) status={getattr(trade.orderStatus, 'status', '')}", {})
            await rebuild_leg(db, order_id=oid)  # keep the book current (I3)
            if o.order_role == "closing" and o.closes_order_id is not None:
                await recompute_reservation(db, entry_order_id=o.closes_order_id)
        await db.commit()
    if structure_id is not None:
        await maybe_complete_structure(sm, structure_id)
        for oid in order_ids:
            await settle_book(sm, oid)


# --------------------------------------------------------------------------
# Structure cascade — fully_filled → trade_positions
# --------------------------------------------------------------------------

async def maybe_complete_structure(
    sm: async_sessionmaker[AsyncSession], structure_id: int,
) -> None:
    """If all orders of a single role are filled, finalise the structure.

    * Entry structure  → flip to fully_filled + create the trade_positions row.
    * Closing structure → flip to fully_filled + delegate to
      ``api.orchestration.position_close.finalise_position_close`` (which
      stamps ``trade_positions.closed_at`` + P&L).
    """
    async with sm() as db:
        struct = await db.get(TradeStructure, structure_id)
        if struct is None or struct.state == "fully_filled":
            return
        # Inspect the dominant role on this structure.
        all_orders = (await db.execute(
            select(StructureOrder).where(StructureOrder.structure_id == structure_id)
        )).scalars().all()
        if not all_orders:
            return
        roles = {o.order_role for o in all_orders}
        is_closing_only = roles == {"closing"}
        primary_role = "closing" if is_closing_only else "entry"
        orders = [o for o in all_orders if o.order_role == primary_role]
        if not orders:
            return
        if not all(o.state == "filled" for o in orders):
            return

        # Cross-leg aggregates : signed premium, total commission, total slippage.
        # Order-level prices (avg_fill_price / total_slippage_usd) are in IB
        # price points — × the contract multiplier here so the structure-level
        # ``*_usd`` aggregates are REAL USD at notional (core.units), on the
        # same scale as the monitor's live mark + the entry greeks.
        from core.units import EUR_FOP_MULTIPLIER, FUTURE_MULTIPLIERS

        total_premium = 0.0
        total_commission = 0.0
        total_slippage = 0.0
        first_fill_at: datetime | None = None
        last_fill_at: datetime | None = None
        for o in orders:
            if o.contract_type == "future":
                # A future carries no premium (margin, not a cash outlay) ;
                # its slippage is still a real $ cost at the future notional.
                leg_mult = float(FUTURE_MULTIPLIERS[
                    "micro" if (o.contract_symbol or "") == "M6E" else "full"
                ])
            else:
                leg_mult = EUR_FOP_MULTIPLIER
                sign = +1 if o.side == "BUY" else -1
                avg = float(o.avg_fill_price or 0.0)
                total_premium += sign * avg * float(o.qty_filled or 0) * leg_mult
            total_commission += float(o.total_commission_usd or 0.0)
            total_slippage += float(o.total_slippage_usd or 0.0) * leg_mult
            if o.fully_filled_at:
                first_fill_at = (
                    o.fully_filled_at if first_fill_at is None
                    else min(first_fill_at, o.fully_filled_at)
                )
                last_fill_at = (
                    o.fully_filled_at if last_fill_at is None
                    else max(last_fill_at, o.fully_filled_at)
                )

        now = datetime.now(UTC)
        struct.state = "fully_filled"
        struct.first_fill_at = first_fill_at or now
        struct.fully_filled_at = last_fill_at or now
        struct.total_premium_paid_usd = round(total_premium, 4)
        struct.total_slippage_usd = round(total_slippage, 4)
        struct.total_commission_usd = round(total_commission, 2)
        struct.total_entry_cost_usd = round(total_slippage + total_commission, 2)

        if primary_role == "entry":
            # Idempotent : skip if a position row already exists.
            existing = (await db.execute(
                select(func.count())
                .select_from(BookedPosition)
                .where(BookedPosition.structure_id == structure_id)
            )).scalar_one()
            if existing == 0:
                db.add(BookedPosition(
                    structure_id=structure_id,
                    opened_at=now,
                    entry_premium_usd=struct.total_premium_paid_usd or 0.0,
                    entry_total_cost_usd=struct.total_entry_cost_usd or 0.0,
                    state="open",
                ))
            db.add(TradeEvent(
                structure_id=structure_id,
                event_type="structure_filled", severity="info",
                description="all entry legs filled, position created",
                payload={"premium_usd": struct.total_premium_paid_usd},
            ))
            # The sizing gate reads book_state_snapshots; it was refreshed on
            # the mock-fill path only, so live books sized against 0.0 (#315).
            try:
                await refresh_book_state(db)
            except Exception:
                logger.exception("refresh_book_state_failed structure_id=%s", structure_id)
            await db.commit()
            await _publish_order_safe(structure_id, {
                "event_type": "structure_filled",
                "premium_usd": struct.total_premium_paid_usd,
            })
        else:
            # Closing structure : audit the fully_filled then delegate to
            # api.orchestration.position_close which flips trade_positions.
            db.add(TradeEvent(
                structure_id=structure_id,
                event_type="closing_structure_filled", severity="info",
                description="all closing legs filled",
                payload={"premium_usd": struct.total_premium_paid_usd},
            ))
            await db.commit()
            await _publish_order_safe(structure_id, {
                "event_type": "closing_structure_filled",
                "premium_usd": struct.total_premium_paid_usd,
            })
            try:
                from engines.execution.position_close_finaliser import (
                    finalise_position_close,
                )
                await finalise_position_close(
                    sessionmaker_factory=sm, closing_structure_id=structure_id,
                )
            except Exception:
                logger.exception(
                    "finalise_position_close_failed structure_id=%s", structure_id,
                )


# --------------------------------------------------------------------------
# Audit-log helper
# --------------------------------------------------------------------------

def _audit(
    db: AsyncSession, order: StructureOrder, event_type: str,
    severity: str, message: str, payload: dict[str, Any],
) -> None:
    db.add(TradeEvent(
        structure_id=order.structure_id,
        order_id=order.id,
        event_type=event_type,
        severity=severity,
        description=message[:500],
        payload=payload,
    ))


async def _publish_order_safe(structure_id: int, event: dict[str, Any]) -> None:
    """Best-effort PUBLISH on ``orders:<structure_id>`` — silent on Redis down."""
    redis = _get_redis()
    if redis is None:
        return
    try:
        await publish_order_event(redis, structure_id, event)
    except Exception:
        logger.warning("publish_order_event_failed", exc_info=True)
