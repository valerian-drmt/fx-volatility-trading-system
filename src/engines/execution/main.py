"""Execution engine — internal FastAPI service.

Owns :
  - The IB connection (clientId=5)
  - The position_sync_loop (1s by default)
  - The mutation endpoints (/internal/orders, /internal/positions/.../close)
  - Writing order_events (synchronous audit log on every action)

Not exposed via nginx — only called from the `api` container via
http://execution-engine:8001 on the internal fxvol-internal network.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator
from redis import asyncio as aioredis
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bus import keys
from engines.execution import door
from engines.execution.fills_handler import attach_fill_handlers, register_post_fill_hook
from engines.execution.halt_guard import cancel_all_open, require_not_halted
from engines.execution.ib_heartbeat import (
    heartbeat_loop,
    mark_disconnected,
    stuck_order_watcher_loop,
)
from engines.execution.ib_session import IbSessionSupervisor
from engines.execution.latency import note_submit_start
from engines.execution.lifecycle import lifecycle_loop
from engines.execution.live_submit import (
    LiveSubmitAlreadyClaimed,
    LiveSubmitError,
    submit_structure_live,
)
from engines.execution.live_submit import order_ref as structure_order_ref
from engines.execution.manual_tickets import book_manual_ticket, fail_manual_ticket, ticket_fields
from engines.execution.order_executor import (
    OrderExecutor,
    OrderExecutorUnavailable,
    OrderRequest,
    trade_to_dict,
)
from engines.execution.order_reconciler import reconcile_loop, reconcile_stuck_orders
from engines.execution.package_hedge import hedge_after_fill, hedge_retry_loop
from engines.execution.placement import (
    claim_submit,
    manual_order_ref,
    release_submit_claim,
    stamp_placement,
)
from engines.execution.position_sync import position_sync_loop, sync_positions_from_ib
from engines.execution.reaper import reap_stale_orders, reaper_loop
from engines.execution.reconciler import reconcile_positions, reconcile_positions_loop
from engines.execution.redis_state import set_client as set_redis_client
from engines.execution.rollback_runner import run_rollback
from engines.execution.settings import get_execution_settings
from engines.execution.spot_orders import (
    attach_spot_handlers,
    create_spot_order,
    mark_spot_failed,
    snap_spot_limit,
    spot_order_ref,
    stamp_ib_ids,
)
from persistence.db import get_sessionmaker
from persistence.models import StructureOrder, TradeEvent
from persistence.projection import rebuild_all
from shared.ib_connection import maintain_ib_connection
from shared.internal_auth import INTERNAL_TOKEN_HEADER, internal_token, token_matches
from shared.logging import configure_logging
from shared.observability import audit_write_failures_total, start_metrics_server
from shared.tasks import spawn_supervised
from shared.trace import current_trace_id
from shared.tracing import init_tracing

# T1 logs unification : structlog JSON output like the other engines.
# Replaces logging.basicConfig (which produced console-format lines that
# Alloy couldn't parse to extract `level` for Loki).
_settings = get_execution_settings()
configure_logging(service_name="execution_engine", level=_settings.LOG_LEVEL)
logger = logging.getLogger("execution")

# P0 obs : Prometheus /metrics endpoint port. Spec § Phase 0 step 3.
_METRICS_PORT = 9104

SYNC_INTERVAL_S = _settings.SYNC_INTERVAL_S
HEARTBEAT_INTERVAL_S = _settings.HEARTBEAT_INTERVAL_S
STUCK_WATCH_INTERVAL_S = _settings.STUCK_WATCH_INTERVAL_S
STUCK_AFTER_S = _settings.STUCK_AFTER_S
RECONCILE_INTERVAL_S = _settings.RECONCILE_INTERVAL_S
# IB reconnect watchdog cadence — how often the lifespan task polls
# ``executor.is_connected()`` and retries ``connect()`` while down.
IB_RECONNECT_INTERVAL_S = _settings.IB_RECONNECT_INTERVAL_S
# Ready gate (#321): each step of the startup / reconnect reconciliation pass
# (rehydrate, position sync, stuck-order reconcile) gets this budget; a step
# over budget is reported failed and the pass moves on.
SESSION_PASS_TIMEOUT_S = _settings.EXECUTION_SESSION_PASS_TIMEOUT_S

# Combo (BAG) execution : place combo-eligible option structures as a single IB
# BAG so multi-leg trades fill all-or-nothing (no naked half-fill). OFF by default
# — the per-leg path stays the tested fallback until validated on paper.
EXECUTION_USE_COMBO = _settings.execution_use_combo


def _scrub(value: Any) -> str:
    """Neutralise CR/LF in request-derived values before logging (CWE-117),
    so a crafted payload can't forge extra log lines in Loki."""
    return str(value).replace("\r", "\\r").replace("\n", "\\n")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # P0 obs : start the Prometheus /metrics HTTP server first thing so the
    # endpoint is reachable even during the rest of startup.
    start_metrics_server(_METRICS_PORT, engine="execution_engine")
    # P2 obs : OTel tracer init (post P2.1 validation).
    init_tracing(service_name="execution_engine")

    redis = aioredis.from_url(_settings.REDIS_URL, decode_responses=False)
    app.state.redis = redis
    set_redis_client(redis)

    # Must match the gateway's READ_ONLY_API: a writable handshake against a
    # read-only gateway fails outright rather than degrading (see
    # OrderExecutor.readonly). Prod trades, so it runs writable; read-only is
    # for a host that only watches the account.
    executor = OrderExecutor(
        host=_settings.IB_HOST,
        port=_settings.IB_PORT,
        client_id=_settings.IB_CLIENT_ID,
        readonly=_settings.ib_read_only,
    )
    try:
        # 5s is tight once IB replays open orders on connect; the handshake is
        # one-off at startup, so a longer ceiling costs nothing and avoids
        # leaving the engine disconnected until the watchdog's next sweep.
        await executor.connect(timeout=20.0)
    except Exception:
        logger.exception("ib_connect_failed_at_startup")
    logger.info("execution_ib_mode readonly=%s", _settings.ib_read_only)
    app.state.executor = executor

    sm = get_sessionmaker()
    app.state.sessionmaker = sm

    # Seed the forward projection (leg_position) from the fill log so the book is
    # current before the first fill event this session (I3). Best-effort — never
    # block startup on it.
    try:
        async with sm() as db:
            n_legs = await rebuild_all(db)
            await db.commit()
        logger.info("leg_projection_seeded legs=%s", n_legs)
    except Exception:
        logger.exception("leg_projection_seed_failed")

    # Session supervisor + ready gate (#321, audit 04#5 / 04#8 / 04#9). One pass
    # = handlers re-attached on every open IB order (options + spot), the
    # session executions replayed through the idempotent fill path, one
    # position sync and one stuck-order reconcile. Mutating routes answer 503
    # until it has completed on the current connection; a socket drop or a
    # 1100 closes the gate again and the watchdog reconnect re-runs the pass.
    async def _pass_sync_positions() -> dict[str, Any]:
        async with sm() as db:
            return await sync_positions_from_ib(db, executor, redis)

    session = IbSessionSupervisor(
        executor, sm,
        extra_steps={
            "sync_positions": _pass_sync_positions,
            "reconcile_stuck_orders": lambda: reconcile_stuck_orders(sm, executor),
        },
        pass_timeout_s=SESSION_PASS_TIMEOUT_S,
    )
    session.install()
    app.state.session = session
    # every order passes the kill switch, the ready gate (#491) and the
    # account-type check (audit 04, EX-17)
    door.configure(sm, session, trading_mode=_settings.trading_mode)
    if executor.is_connected():
        # The startup connect ran before install(): wire the hooks onto the
        # live IB object now, then run the first pass before serving.
        executor.wire_session_events()
        try:
            await session.on_connected()
        except Exception:
            logger.exception("session_startup_pass_failed")
    else:
        logger.warning("execution_startup_not_ready reason=ib_not_connected")

    # Every loop runs under run_supervised (#337): an unexpected exit is
    # logged, counted and restarted after a capped backoff; cancellation
    # (shutdown) passes through. docs/contributing/code-layout.md, "Error policy".
    _ENGINE = "execution_engine"
    sync_task = spawn_supervised(
        lambda: position_sync_loop(sm, executor, redis=redis, interval_s=SYNC_INTERVAL_S),
        name="position_sync_loop", engine=_ENGINE,
    )
    heartbeat_task = spawn_supervised(
        lambda: heartbeat_loop(sm, executor, interval_s=HEARTBEAT_INTERVAL_S),
        name="ib_heartbeat_loop", engine=_ENGINE,
    )
    stuck_task = spawn_supervised(
        lambda: stuck_order_watcher_loop(sm, interval_s=STUCK_WATCH_INTERVAL_S, stuck_after_seconds=STUCK_AFTER_S),
        name="stuck_order_watcher_loop", engine=_ENGINE,
    )
    # Backfill stuck combo legs from the live IB positions (gateway truth). Combo
    # BAG fills report on the combo conId → the per-leg router can miss them ; this
    # flips a submitted leg to filled once IB actually holds that contract.
    reconcile_task = spawn_supervised(
        lambda: reconcile_loop(sm, executor, interval_s=RECONCILE_INTERVAL_S),
        name="order_reconcile_loop", engine=_ENGINE,
    )
    # Liveness (I2 / D1) : terminalise stale orders IB does not hold to `expired`.
    # Guarded by account_is_reporting ; the filled backfill stays in reconcile_loop.
    reaper_task = spawn_supervised(lambda: reaper_loop(sm, executor), name="order_reaper_loop", engine=_ENGINE)
    # Reconciliation (I4 / D3) : materialise book (leg_position) vs broker (mirror)
    # breaks. Guarded by account_is_reporting. Setpoint = break 0.
    reconcile_pos_task = spawn_supervised(
        lambda: reconcile_positions_loop(sm, executor), name="position_reconcile_loop", engine=_ENGINE,
    )
    # Package hedge (#482): after each booked option fill, bring the trade's
    # futures hedge to the share of the options that has filled.
    register_post_fill_hook(lambda _sm, oid: hedge_after_fill(_sm, executor, oid))
    hedge_retry_task = spawn_supervised(
        lambda: hedge_retry_loop(sm, executor), name="hedge_retry_loop", engine=_ENGINE,
    )
    # Contract lifecycle (#463): an expired contract closes its book legs, a
    # trade whose legs are all flat is closed. Guarded by account_is_reporting.
    lifecycle_task = spawn_supervised(
        lambda: lifecycle_loop(sm, executor), name="lifecycle_loop", engine=_ENGINE,
    )
    # IB reconnect watchdog (ENG-1) : recovers from the nightly IB Gateway
    # restart AND retries a failed startup connect — ``OrderExecutor.connect``
    # is idempotent + failure-swallowing, so this loop is safe to run forever.
    ib_watchdog_stop = asyncio.Event()
    ib_watchdog_task = spawn_supervised(
        lambda: maintain_ib_connection(
            executor, ib_watchdog_stop, interval_s=IB_RECONNECT_INTERVAL_S,
            on_reconnected=session.on_connected, on_lost=session.on_disconnected,
        ),
        name="ib_reconnect_watchdog", engine=_ENGINE,
    )
    logger.info(
        "execution_startup ib_connected=%s ready=%s sync_interval=%.1fs heartbeat=%.1fs",
        executor.is_connected(), session.state.ready.is_set(), SYNC_INTERVAL_S, HEARTBEAT_INTERVAL_S,
    )
    try:
        yield
    finally:
        ib_watchdog_stop.set()
        for task in (sync_task, heartbeat_task, stuck_task, reconcile_task, reaper_task, reconcile_pos_task, lifecycle_task, hedge_retry_task, ib_watchdog_task):
            task.cancel()
        for task in (sync_task, heartbeat_task, stuck_task, reconcile_task, reaper_task, reconcile_pos_task, lifecycle_task, hedge_retry_task, ib_watchdog_task):
            try:
                await task
            except asyncio.CancelledError:
                pass
        try:
            async with sm() as db:
                await mark_disconnected(db, datetime.now(UTC))
                await db.commit()
        except Exception:
            logger.exception("mark_disconnected_failed")
        await executor.disconnect()
        await redis.aclose()
        logger.info("execution_shutdown")


app = FastAPI(title="fxvol execution-engine", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def _trace_middleware(request: Request, call_next):
    """Bind the caller's correlation id (X-Trace-ID) for this request so IB order
    placement / fills logged here share the API's trace_id — one grep spans both
    services. Mints one if the caller didn't send it (direct /internal call)."""
    from shared.trace import (
        REQUEST_START_HEADER,
        TRACE_HEADER,
        bind_request_start,
        bind_trace_id,
        clear_request_start,
        clear_trace_id,
        new_trace_id,
    )
    trace_id = request.headers.get(TRACE_HEADER) or new_trace_id()
    bind_trace_id(trace_id)
    # The api forwards the operator's receive time so the submit latency
    # (#370) is measured from the click, not from this hop.
    bind_request_start(request.headers.get(REQUEST_START_HEADER))
    try:
        response = await call_next(request)
        response.headers[TRACE_HEADER] = trace_id
        return response
    finally:
        clear_trace_id()
        clear_request_start()


# The container healthcheck hits /health. It used to answer 200 with
# ib_connected=false in the body (audit OPS-14 / 08#2): the value was computed
# and ignored. Now: 503 when IB is not connected or the position-sync loop has
# not ticked within MAX_SYNC_AGE_S, so `docker ps`, the watchdog and compose
# see the engine's real state (#344).
_MAX_SYNC_AGE_S = _settings.max_sync_age_s


async def _sync_heartbeat_age_s(redis: aioredis.Redis | None) -> float | None:
    """Age of ``heartbeat:execution`` (written by position_sync_loop), None if unknown."""
    if redis is None:
        return None
    try:
        raw = await asyncio.wait_for(redis.get(keys.HEARTBEAT.format(engine_name=keys.ENGINE_EXECUTION)), 2.0)
    except Exception:
        return None
    if not raw:
        return None
    text = raw.decode() if isinstance(raw, bytes) else str(raw)
    try:
        ts = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0.0, (datetime.now(UTC) - ts).total_seconds())


@app.get("/health")
async def health(request: Request) -> Any:
    ex: OrderExecutor = request.app.state.executor
    ib_ok = ex.is_connected()
    sync_age = await _sync_heartbeat_age_s(getattr(request.app.state, "redis", None))
    # No Redis handle at all (tests / degraded boot): the IB socket is the only
    # thing we can assert. With Redis, the sync loop must be ticking too.
    sync_ok = sync_age is not None and sync_age <= _MAX_SYNC_AGE_S
    if getattr(request.app.state, "redis", None) is None:
        sync_ok = True
    # Upstream (1100) outage: the socket is up, so ib_ok stays True. Tolerate it
    # for the same window as a stalled sync (the nightly IBC restart is ~2 min);
    # longer than that the engine is as useless as disconnected (#321).
    session = getattr(request.app.state, "session", None)
    upstream_down_s = session.state.upstream_down_s() if session is not None else None
    upstream_ok = upstream_down_s is None or upstream_down_s <= _MAX_SYNC_AGE_S
    body = {
        "status": "OK" if (ib_ok and sync_ok and upstream_ok) else "DEGRADED",
        "ib_connected": ib_ok,
        "sync_age_s": None if sync_age is None else round(sync_age, 1),
        "max_sync_age_s": _MAX_SYNC_AGE_S,
        "sync_interval_s": SYNC_INTERVAL_S,
        "ready": session.state.ready.is_set() if session is not None else None,
        "ready_reason": session.state.ready_reason if session is not None else None,
        "ib_upstream_ok": upstream_down_s is None,
        "upstream_down_s": None if upstream_down_s is None else round(upstream_down_s, 1),
    }
    if body["status"] != "OK":
        return JSONResponse(body, status_code=503)
    return body


def require_internal_token(request: Request) -> None:
    """Shared-secret gate on every ``/internal/*`` route (#300, audit 01#1).
    503 when the engine has no token configured (fail closed), 403 when the
    caller's ``X-Internal-Token`` does not match. ``/health`` stays open for
    the container healthcheck."""
    if not internal_token():
        raise HTTPException(
            status_code=503,
            detail={"code": "internal_token_unconfigured",
                    "reason": "EXECUTION_INTERNAL_TOKEN is not set on the execution engine"},
        )
    if not token_matches(request.headers.get(INTERNAL_TOKEN_HEADER)):
        raise HTTPException(status_code=403, detail={"code": "internal_token_invalid"})


@app.get("/internal/session", dependencies=[Depends(require_internal_token)])
async def session_state(request: Request) -> Any:
    """Session supervisor state: gate, last reconciliation pass, event counts (#321)."""
    session = getattr(request.app.state, "session", None)
    if session is None:
        return {"ready": None, "ready_reason": "no_supervisor"}
    return session.state.snapshot()


# --- Audit helpers ---------------------------------------------------------

async def _log_event(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    action_type: Literal["SUBMIT", "CANCEL", "CLOSE_POSITION", "CLOSE_POSITION_BY_SYMBOL",
                         "SYNC_POSITIONS", "HALT_CANCEL_ALL"],
    request_payload: dict,
    response_payload: dict | None,
    success: bool,
    error_message: str | None = None,
) -> None:
    try:
        async with sessionmaker() as db:
            db.add(TradeEvent(
                event_type=f"order_action_{action_type.lower()}",
                severity="info" if success else "error",
                description=error_message[:500] if error_message else None,
                payload={
                    "action_type": action_type,
                    "request_payload": request_payload,
                    "response_payload": response_payload,
                    "success": success,
                },
            ))
            await db.commit()
    except Exception:
        # The order itself is not affected; the row that says it happened is
        # missing. Counted, so it shows on a graph and not only in the logs
        # (audit 04, EX-28).
        audit_write_failures_total.labels(action=action_type.lower()).inc()
        logger.exception("order_event_log_failed action=%s", action_type)


# --- Mutation endpoints ----------------------------------------------------

router = APIRouter(prefix="/internal", tags=["execution"], dependencies=[Depends(require_internal_token)])


def _executor_dep(request: Request) -> OrderExecutor:
    ex: OrderExecutor = request.app.state.executor
    if not ex.is_connected():
        raise HTTPException(status_code=503, detail="IB Gateway not connected")
    return ex


def _sm_dep(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.sessionmaker


def require_ready(request: Request) -> None:
    """Ready gate (#321, audit 04#5): no order leaves the engine while its book
    is knowingly behind IB. 503 with the gate's reason until the reconciliation
    pass on the current connection has completed. Reads stay open."""
    session = getattr(request.app.state, "session", None)
    if session is None:  # tests that build the app without a lifespan
        return
    if not session.state.ready.is_set():
        raise HTTPException(
            status_code=503,
            detail={"code": "reconciliation_in_progress", "reason": session.state.ready_reason},
        )


class PlaceOrderBody(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    sec_type: Literal["FUT", "FOP", "CASH"]
    side: Literal["BUY", "SELL"]
    # qty is CONTRACTS for FUT/FOP but base-currency NOTIONAL for CASH
    # (spot EUR.USD : qty=100_000 = 100k EUR) — hence the per-secType bound
    # in the validator below instead of a single ``le=``.
    qty: int = Field(gt=0)
    # None ⇒ MarketOrder. Only CASH may omit it (spot cash management);
    # FUT/FOP keep the mandatory limit (IB's option price-cap hangs markets).
    limit_price: float | None = Field(None, gt=0)
    expiry: str | None = Field(None, pattern=r"^\d{8}$")
    strike: float | None = Field(None, gt=0)
    right: Literal["C", "P"] | None = None
    exchange: str = "CME"
    currency: str = "USD"
    trading_class: str | None = None

    @model_validator(mode="after")
    def _per_sec_type_bounds(self) -> PlaceOrderBody:
        if self.sec_type == "CASH":
            if self.qty > 5_000_000:
                raise ValueError("spot qty must be <= 5,000,000 (base-ccy notional)")
        else:
            if self.qty > 1000:
                raise ValueError("qty must be <= 1000 contracts")
            if self.limit_price is None:
                raise ValueError("limit_price is required for FUT/FOP orders")
        return self


class ClosePositionBody(BaseModel):
    limit_price: float = Field(gt=0)


class ClosePositionBySymbolBody(BaseModel):
    local_symbol: str = Field(min_length=1, max_length=20)
    qty: int | None = Field(default=None, gt=0)  # None = close full open qty
    # limit_price=None ⇒ MarketOrder (default for closes). Explicit value
    # ⇒ LimitOrder (operator override).
    limit_price: float | None = Field(default=None, gt=0)
    # True when the operator typed ``limit_price``: it is then sent as it is.
    # False: it is the api's estimate off the mark, and the engine replaces it
    # with the live quote when it has one.
    limit_is_operator: bool = False
    # Optional DB ``trade_order.id`` so the execution-engine can wire
    # fills_handler callbacks (status / execution events → DB updates).
    # When omitted, the close still goes through to IB but qty_filled
    # won't be reflected in the DB row.
    db_order_id: int | None = Field(default=None, gt=0)


@router.post("/orders", dependencies=[Depends(require_not_halted), Depends(require_ready)])
async def place_order(
    body: PlaceOrderBody,
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    payload = body.model_dump()
    spot_id: int | None = None
    manual: tuple[int, int] | None = None
    try:
        if body.sec_type == "CASH":
            # IDEALPRO refuses a limit off its 0.00005 tick (error 110) and the
            # order died as a silent "cancelled" (#376). Snap toward the
            # aggressive side so the limit stays marketable, and persist the
            # price that is actually sent.
            snapped = snap_spot_limit(body.limit_price, body.side)
            if snapped != body.limit_price:
                logger.info("spot_limit_snapped side=%s requested=%s sent=%s",
                            body.side, body.limit_price, snapped)
                payload["limit_price"] = snapped
            # Spot cash ticket (#291): persist FIRST, then place with the row id
            # as orderRef, then wire IB status/fill events onto the row so the
            # Orders blotter follows the real IB lifecycle.
            spot_id = await create_spot_order(
                sm, symbol=body.symbol, currency=body.currency, exchange=body.exchange,
                side=body.side, qty=body.qty, limit_price=snapped,
            )
            note_submit_start(("spot_order", spot_id))
            trade = await ex.place_order_trade(
                OrderRequest(**payload), order_ref=spot_order_ref(spot_id),
            )
            attach_spot_handlers(trade=trade, spot_order_id=spot_id, sessionmaker_factory=sm)
            await stamp_ib_ids(sm, spot_id, trade)
            result = trade_to_dict(trade)
            result["spot_order_id"] = spot_id
        else:
            # Operator one-shot, booked like any trade (#466): the rows exist
            # before the order reaches IB, the fill handlers keep them
            # current. It used to place with no row at all, so the position
            # it opened was "unbooked at IB" by construction.
            manual = await book_manual_ticket(sm, **ticket_fields(body), reduce_only=True)
            ref = structure_order_ref(manual[0], manual[1])
            await claim_submit(sm, StructureOrder, manual[1])
            trade = await ex.place_order_trade(OrderRequest(**payload), order_ref=ref)
            await stamp_placement(sm, StructureOrder, manual[1], trade)
            attach_fill_handlers(trade=trade, order_id=manual[1], sessionmaker_factory=sm)
            result = trade_to_dict(trade)
            result["order_ref"] = ref
            result["structure_id"], result["db_order_id"] = manual
        await _log_event(sm, action_type="SUBMIT", request_payload=payload,
                         response_payload=result, success=True)
        return result
    except (OrderExecutorUnavailable, ValueError) as e:
        if spot_id is not None:
            await mark_spot_failed(sm, spot_id, str(e))
        if manual is not None:
            await fail_manual_ticket(sm, structure_id=manual[0], order_id=manual[1], reason=str(e))
        await _log_event(sm, action_type="SUBMIT", request_payload=payload,
                         response_payload=None, success=False, error_message=str(e)[:500])
        raise HTTPException(status_code=400, detail=str(e)) from e


def _raise_if_filled(ended: dict[str, Any] | None) -> None:
    """An order that is not open because it FILLED is not a cancelled order
    (audit 04, EX-21): answer 409 with what IB reports, so the caller does not
    write "cancelled" over a fill whose event has not been handled yet."""
    if ended is not None and (ended.get("status") == "Filled" or float(ended.get("filled") or 0) > 0):
        raise HTTPException(status_code=409, detail={
            "code": "order_filled", "status": ended.get("status"), "filled": ended.get("filled"),
        })


@router.delete("/orders/{order_id}")
async def cancel_order(
    order_id: int,
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    payload = {"order_id": order_id}
    try:
        result = await ex.cancel_order(order_id)
        if result is None:
            await _log_event(sm, action_type="CANCEL", request_payload=payload,
                             response_payload=None, success=False,
                             error_message=f"order {order_id} not in open trades")
            _raise_if_filled(ex.ended_trade(order_id=order_id))
            raise HTTPException(status_code=404, detail=f"order {order_id} not open")
        await _log_event(sm, action_type="CANCEL", request_payload=payload,
                         response_payload=result, success=True)
        return result
    except OrderExecutorUnavailable as e:
        await _log_event(sm, action_type="CANCEL", request_payload=payload,
                         response_payload=None, success=False, error_message=str(e)[:500])
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.delete("/orders/by-ref/{structure_id}/{db_order_id}")
async def cancel_order_by_ref(
    structure_id: int,
    db_order_id: int,
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Cancel an order by the reference it was sent with (#487). 404 when IB
    has no open order carrying it: the order is then not working there."""
    ref = structure_order_ref(structure_id, db_order_id)
    payload = {"order_ref": ref}
    try:
        result = await ex.cancel_order_by_ref(ref)
    except OrderExecutorUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    if result is None:
        _raise_if_filled(ex.ended_trade(order_ref=ref))
        raise HTTPException(status_code=404, detail=f"no open order with ref {ref}")
    await _log_event(sm, action_type="CANCEL", request_payload=payload, response_payload=result, success=True)
    return result


@router.get("/orders")
async def list_orders(ex: Annotated[OrderExecutor, Depends(_executor_dep)]) -> dict[str, Any]:
    orders = await ex.list_open_orders()
    return {"orders": orders, "count": len(orders)}


@router.get("/trades")
async def list_trades(ex: Annotated[OrderExecutor, Depends(_executor_dep)]) -> dict[str, Any]:
    """All trades in the current IB session (open + done + rejected).

    Diagnostic endpoint : when an order disappears from ``/orders`` it
    can mean filled, cancelled or rejected. Each row here carries
    ``status`` + ``last_log`` which contains IB's reject reason.
    """
    trades = await ex.list_all_trades()
    return {"trades": trades, "count": len(trades)}


@router.get("/positions")
async def live_positions(ex: Annotated[OrderExecutor, Depends(_executor_dep)]) -> dict[str, Any]:
    positions = await ex.list_positions()
    return {"positions": positions, "count": len(positions)}


@router.post("/positions/{con_id}/close", dependencies=[Depends(require_not_halted), Depends(require_ready)])
async def close_position(
    con_id: int,
    body: ClosePositionBody,
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    payload = {"con_id": con_id, "limit_price": body.limit_price}
    try:
        ref = manual_order_ref()
        result = await ex.close_position(con_id=con_id, limit_price=body.limit_price, order_ref=ref)
        result["order_ref"] = ref
        await _log_event(sm, action_type="CLOSE_POSITION", request_payload=payload,
                         response_payload=result, success=True)
        return result
    except (OrderExecutorUnavailable, ValueError) as e:
        await _log_event(sm, action_type="CLOSE_POSITION", request_payload=payload,
                         response_payload=None, success=False, error_message=str(e)[:500])
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/positions/close-by-symbol", dependencies=[Depends(require_not_halted), Depends(require_ready)])
async def close_position_by_symbol(
    body: ClosePositionBySymbolBody,
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Partial / full close keyed on IB ``localSymbol`` (no con_id needed).

    Called by the API ``POST /api/v1/positions/{id}/close`` so the
    operator can close from the DB ``position.id`` without round-tripping
    to IB to resolve a ``conId``.

    After submitting the reverse LimitOrder, SCHEDULES one
    ``sync_positions_from_ib`` cycle so a fill that lands instantly
    (paper / marketable orders) is reflected on the DB row without
    waiting for the next 30 s background tick. The sync runs after the
    response is sent (#319, EX-01): it used to run inside the request,
    and a slow IB round trip pushed the api past its client timeout
    while the order was already live, which the api then stamped
    'rejected' and let a retry close the position a second time.
    """
    payload = {
        "local_symbol": body.local_symbol,
        "qty": body.qty,
        "limit_price": body.limit_price,
        "db_order_id": body.db_order_id,
    }
    # Idempotency (#318): when the api passes its closing trade_order row, claim
    # it before touching IB so a retried close (EX-01's retry, a double click)
    # cannot place a second live close; the orderRef makes the order adoptable
    # by the reaper. Operator closes without a row get a manual key.
    order_ref: str | None = None
    if body.db_order_id is not None:
        async with sm() as db:
            row = await db.get(StructureOrder, body.db_order_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"trade_order {body.db_order_id} not found")
        if not await claim_submit(sm, StructureOrder, body.db_order_id):
            raise HTTPException(
                status_code=409,
                detail=f"close order {body.db_order_id} already placed (claimed) — not re-placing",
            )
        order_ref = structure_order_ref(int(row.structure_id), int(body.db_order_id))
    else:
        order_ref = manual_order_ref()
    try:
        try:
            trade = await ex.close_position_by_symbol(
                local_symbol=body.local_symbol,
                qty=body.qty,
                limit_price=body.limit_price,
                order_ref=order_ref,
                limit_is_operator=body.limit_is_operator,
            )
        except Exception:
            if body.db_order_id is not None:
                await release_submit_claim(sm, StructureOrder, body.db_order_id)
            raise
        if body.db_order_id is not None:
            await stamp_placement(sm, StructureOrder, body.db_order_id, trade)
        # Wire fills_handler so IB status / execution events flow back
        # to the DB ``trade_order`` row — keeps qty_filled / state in sync.
        if body.db_order_id is not None:
            attach_fill_handlers(
                trade=trade,
                order_id=body.db_order_id,
                sessionmaker_factory=sm,
            )
        result = trade_to_dict(trade)
        await _log_event(sm, action_type="CLOSE_POSITION_BY_SYMBOL",
                         request_payload=payload,
                         response_payload=result, success=True)
    except (OrderExecutorUnavailable, ValueError) as e:
        await _log_event(sm, action_type="CLOSE_POSITION_BY_SYMBOL",
                         request_payload=payload, response_payload=None,
                         success=False, error_message=str(e)[:500])
        raise HTTPException(status_code=400, detail=str(e)) from e

    # Best-effort immediate sync, OFF the request path: the caller gets IB's
    # ack now; the sync runs right after and the background loop covers it
    # anyway. Errors are logged, never returned (CWE-209).
    _spawn_background(_post_close_sync(sm, ex, body.local_symbol), name="post_close_sync")
    return {**result, "post_close_sync": {"scheduled": True}}


_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()


def _spawn_background(coro: Any, *, name: str) -> asyncio.Task[Any]:
    """Fire-and-forget with a strong reference (a bare create_task can be
    garbage-collected mid-flight) and the exception logged, never lost."""
    task = asyncio.create_task(coro, name=name)
    _BACKGROUND_TASKS.add(task)

    def _done(t: asyncio.Task[Any]) -> None:
        _BACKGROUND_TASKS.discard(t)
        if not t.cancelled() and t.exception() is not None:
            logger.error("background_task_failed name=%s exc_type=%s",
                         name, type(t.exception()).__name__)

    task.add_done_callback(_done)
    return task


async def _post_close_sync(
    sm: async_sessionmaker[AsyncSession], ex: OrderExecutor, local_symbol: str,
) -> None:
    try:
        async with sm() as db:
            await sync_positions_from_ib(db, ex)
    except Exception:
        logger.exception("post_close_sync_failed local_symbol=%s", _scrub(local_symbol))


@router.post("/positions/sync")
async def trigger_position_sync(
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Run one ``sync_positions_from_ib`` cycle on demand.

    Convenience for the dev UI / operator. The same function runs
    every 30 s in the background, so calling this is only useful
    when you need a fresh snapshot right now (e.g. after a manual
    close that hasn't yet bubbled through the background loop).
    """
    try:
        async with sm() as db:
            result = await sync_positions_from_ib(db, ex)
        await _log_event(sm, action_type="SYNC_POSITIONS",
                         request_payload={}, response_payload=result, success=True)
        return result
    except OrderExecutorUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:
        await _log_event(sm, action_type="SYNC_POSITIONS",
                         request_payload={}, response_payload=None,
                         success=False, error_message=str(e)[:500])
        raise HTTPException(status_code=500, detail=str(e)) from e


# ---- Structure-level endpoints (Step 4 phase 2) -------------------------

class SubmitStructureBody(BaseModel):
    structure_id: int = Field(gt=0)


class RollbackStructureBody(BaseModel):
    structure_id: int = Field(gt=0)





@router.post("/reconcile")
async def reconcile_now(
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
) -> dict[str, Any]:
    """Run one reconciliation pass NOW (on top of the 60s loop): settle stuck
    orders from their own recorded fills and from the executions IB reports
    for them. Nothing is inferred from positions (#484)."""
    return await reconcile_stuck_orders(sm, ex)


@router.post("/reap")
async def reap_now(
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Run one reaper pass NOW (on top of the 30s loop) — terminalise stale
    orders IB does not hold to `expired` (liveness / I2). Guarded by
    account_is_reporting, so a dead feed is a no-op."""
    return await reap_stale_orders(sm, ex)


@router.post("/reconcile-positions")
async def reconcile_positions_now(
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Run one position-reconciliation pass NOW (on top of the loop) —
    materialise book (leg_position) vs broker (mirror) breaks (I4). Guarded by
    account_is_reporting, so a dead feed is a no-op."""
    return await reconcile_positions(sm, ex)


@router.post("/structure/submit", dependencies=[Depends(require_not_halted), Depends(require_ready)])
async def submit_structure(
    body: SubmitStructureBody,
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Live-submit all entry orders of a previously-persisted structure.

    Called by ``api.routers.trade.submit_preview`` when ``execution_mode='live'``.
    The structure + structure_orders rows are already in the DB (state='pending').
    All failures are logged with event=``live_submit_failed`` so Grafana /
    Loki picks them up (``{container="fxvol-execution"} |= "live_submit_failed"``).
    """
    logger.info(
        "live_submit_received structure_id=%s ib_connected=%s",
        _scrub(body.structure_id), ex.is_connected(),
    )
    try:
        result = await submit_structure_live(
            sessionmaker_factory=sm, executor=ex,
            structure_id=body.structure_id,
            use_combo=EXECUTION_USE_COMBO,
        )
        logger.info(
            "live_submit_ok structure_id=%s body=%s",
            _scrub(body.structure_id), _scrub(str(result)[:300]),
        )
        return result
    except LiveSubmitAlreadyClaimed as e:
        # Idempotent replay (EXEC-1): a previous call owns the claim. 409 —
        # distinct from 400 so the API layer can treat it as in-progress.
        logger.warning(
            "live_submit_already_claimed structure_id=%s",
            _scrub(body.structure_id),
        )
        raise HTTPException(status_code=409, detail=str(e)) from e
    except LiveSubmitError as e:
        logger.error(
            "live_submit_failed structure_id=%s reason=%s",
            _scrub(body.structure_id), _scrub(str(e)[:300]),
        )
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        import traceback as _tb
        # Opaque 500 + correlation id for the caller; the detail stays in the
        # log, which the logging pipeline redacts (audit 01 #6, #297).
        tb = _tb.format_exc()
        trace_id = current_trace_id()
        logger.error(
            "live_submit_failed structure_id=%s trace_id=%s exc_type=%s exc=%s\n%s",
            _scrub(body.structure_id), trace_id, type(e).__name__, _scrub(str(e)[:300]), tb,
        )
        raise HTTPException(
            status_code=500,
            detail={
                "error": "live_submit_unhandled_exception",
                "trace_id": trace_id,
            },
        ) from e


@router.post("/structure/rollback", dependencies=[Depends(require_not_halted), Depends(require_ready)])
async def rollback_structure(
    body: RollbackStructureBody,
    ex: Annotated[OrderExecutor, Depends(_executor_dep)],
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Cancel + unwind a structure (called by api after a rejection or
    user-triggered abort)."""
    try:
        return await run_rollback(
            sessionmaker_factory=sm, executor=ex, structure_id=body.structure_id,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.post("/halt")
async def halt_cancel_all(
    request: Request,
    sm: Annotated[async_sessionmaker[AsyncSession], Depends(_sm_dep)],
) -> dict[str, Any]:
    """Kill switch, engine side (#315): cancel every working order of this IB
    session. Called by the api right after it set the durable flag; usable on
    its own from the host. Does not need IB to be 'connected' per the executor
    dependency: if the socket is gone there is nothing to cancel, and we say so."""
    ex: OrderExecutor = request.app.state.executor
    ib = ex._ib if ex.is_connected() else None
    result = await cancel_all_open(ib) if ib is not None else {"cancelled": 0, "failed": 0, "global_cancel": 0, "ib": "disconnected"}
    if ib is not None:
        # the desk asked for these cancels: the rows end "cancelled" (#485)
        async with sm() as db:
            await db.execute(
                update(StructureOrder)
                .where(StructureOrder.state.in_(("pending", "submitted", "partially_filled")))
                .values(cancel_requested_at=datetime.now(UTC)))
            await db.commit()
    await _log_event(sm, action_type="HALT_CANCEL_ALL", request_payload={}, response_payload=result, success=True)
    logger.error("trading_halted_cancel_all result=%s", result)
    return result


app.include_router(router)
