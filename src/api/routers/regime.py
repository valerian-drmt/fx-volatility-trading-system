"""Step 1 — Regime gating API.

Endpoints :
  GET /api/v1/regime/state              dernier snapshot + gate decision
  GET /api/v1/regime/history?n=N        N derniers snapshots
  GET /api/v1/regime/events             events high-impact futurs
  POST /api/v1/regime/events            insert event (manuel, MVP feed)
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_write
from api.dependencies import get_db_session, get_redis_client_or_none
from api.orchestration.events.hashing import identity_hash
from api.orchestration.regime_features import build_features_payload
from api.schemas import route_models as rm
from api.schemas.reads import MacroEvent, RegimeSnapshotRow
from bus.fred_cache import load_fred_events
from core.calendar_merge import merge_events, next_event
from core.vol.regime_engine import gate_decision
from persistence.models import Event, RegimeSnapshot

router = APIRouter(prefix="/api/v1/regime", tags=["regime"])

DbDep = Annotated[AsyncSession, Depends(get_db_session)]


class GateOut(BaseModel):
    authorized: bool
    reason: str
    size_mult: float


class NextEventOut(BaseModel):
    event_type: str
    impact: str
    region: str
    scheduled_at: datetime
    days_remaining: float
    description: str | None = None


class RegimeStateOut(BaseModel):
    timestamp: datetime
    symbol: str
    label: str
    method: str
    event_dampener: bool
    days_to_next_event: float | None = None
    next_event_type: str | None = None
    next_event_high: NextEventOut | None = None
    next_event_any: NextEventOut | None = None
    features: dict[str, dict[str, Any]]
    gate: GateOut


class EventIn(BaseModel):
    event_type: str = Field(..., max_length=40)
    impact: str = Field(..., pattern="^(high|medium|low)$")
    region: str = Field(..., max_length=10)
    scheduled_at: datetime
    description: str | None = None


@router.get("/state", response_model=RegimeStateOut)
async def state(
    db: DbDep, symbol: str = Query("EURUSD", min_length=3, max_length=20),
) -> RegimeStateOut:
    """Current volatility regime (calm / stressed / pre-event) and the trade gate it implies, from the latest snapshots."""
    rows = (await db.execute(
        select(RegimeSnapshot)
        .where(RegimeSnapshot.symbol == symbol)
        .order_by(desc(RegimeSnapshot.timestamp))
        .limit(3)
    )).scalars().all()
    if not rows:
        raise HTTPException(404, f"no regime snapshots for {symbol}")
    latest = rows[0]
    history_labels = [r.label for r in rows]
    decision = gate_decision(latest.label, latest.event_dampener, history_labels)
    next_any, next_high = await _fetch_next_events(db)
    return RegimeStateOut(
        timestamp=latest.timestamp, symbol=latest.symbol, label=latest.label,
        method=latest.method, event_dampener=latest.event_dampener,
        days_to_next_event=float(latest.days_to_next_event) if latest.days_to_next_event is not None else None,
        next_event_type=latest.next_event_type,
        features={
            "vol_level": {
                "value": _f(latest.vol_level_pct), "z": _f(latest.vol_level_z),
            },
            "vol_of_vol": {
                "value": _f(latest.vol_of_vol_pct), "z": _f(latest.vol_of_vol_z),
            },
            "term_slope": {
                "value": _f(latest.term_slope_pct), "z": _f(latest.term_slope_z),
            },
        },
        gate=GateOut(
            authorized=decision.authorized, reason=decision.reason,
            size_mult=decision.size_mult,
        ),
        next_event_any=next_any,
        next_event_high=next_high,
    )


@router.get("/features", response_model=rm.RegimeFeatures, response_model_exclude_unset=True)
async def features(
    db: DbDep,
    symbol: str = Query("EURUSD", min_length=3, max_length=20),
) -> dict[str, Any]:
    """Step 2 dashboard feed : 3 features × 8 columns + synthesis row.

    Cf. ``api.orchestration.regime_features.build_features_payload``.
    """
    payload = await build_features_payload(db, symbol=symbol)
    if payload is None:
        raise HTTPException(404, f"no regime_snapshot for symbol={symbol}")
    return payload


def _event_row(e: Event) -> dict[str, Any]:
    return {
        "id": e.id, "event_type": e.event_type, "impact": e.impact, "region": e.region,
        "scheduled_at": e.scheduled_at if e.scheduled_at.tzinfo else e.scheduled_at.replace(tzinfo=UTC),
        "description": e.description, "source": e.source,
    }


async def _calendar(db: AsyncSession, since: datetime) -> list[dict[str, Any]]:
    """The whole calendar after ``since``: the database rows and the FRED
    releases cached in Redis (#307: FRED content is not stored in Postgres)."""
    rows = (await db.execute(
        select(Event).where(Event.scheduled_at > since).order_by(Event.scheduled_at)
    )).scalars().all()
    cached = [e for e in await load_fred_events(get_redis_client_or_none()) if e["scheduled_at"] > since]
    return merge_events([_event_row(e) for e in rows], cached)


async def _fetch_next_events(
    db: AsyncSession,
) -> tuple[NextEventOut | None, NextEventOut | None]:
    """Return (next_any_impact, next_high_impact)."""
    now = datetime.now(UTC)
    events = await _calendar(db, now)

    def _to_out(e: dict[str, Any] | None) -> NextEventOut | None:
        if e is None:
            return None
        days = (e["scheduled_at"] - now).total_seconds() / 86400.0
        return NextEventOut(
            event_type=e["event_type"], impact=e["impact"], region=e["region"],
            scheduled_at=e["scheduled_at"],
            days_remaining=round(days, 4),
            description=e["description"],
        )
    return _to_out(next_event(events, now)), _to_out(next_event(events, now, impact="high"))


@router.get("/history", response_model=list[RegimeSnapshotRow])
async def history(
    db: DbDep,
    symbol: str = Query("EURUSD", min_length=3, max_length=20),
    n: int = Query(50, ge=1, le=500),
) -> list[dict[str, Any]]:
    """Regime snapshots for one symbol, newest first."""
    rows = (await db.execute(
        select(RegimeSnapshot)
        .where(RegimeSnapshot.symbol == symbol)
        .order_by(desc(RegimeSnapshot.timestamp))
        .limit(n)
    )).scalars().all()
    return [
        {
            "timestamp": r.timestamp, "label": r.label, "method": r.method,
            "vol_level_pct": _f(r.vol_level_pct), "vol_of_vol_pct": _f(r.vol_of_vol_pct),
            "term_slope_pct": _f(r.term_slope_pct), "event_dampener": r.event_dampener,
            "days_to_next_event": _f(r.days_to_next_event),
            "next_event_type": r.next_event_type,
        } for r in rows
    ]


@router.get("/events", response_model=list[MacroEvent])
async def list_events(
    db: DbDep, n: int = Query(10, ge=1, le=100),
    past_days: int = Query(0, ge=0, le=60),
) -> list[dict[str, Any]]:
    """Upcoming events; `past_days > 0` extends the window backwards so charts
    can plot recent past events too (default 0 keeps the future-only contract)."""
    since = datetime.now(UTC) - timedelta(days=past_days)
    return (await _calendar(db, since))[:n]


@router.get("/transitions", response_model=rm.RegimeTransitions, response_model_exclude_unset=True)
async def transitions(
    db: DbDep,
    symbol: str = Query("EURUSD", min_length=3, max_length=20),
    days: int = Query(7, ge=1, le=90),
) -> dict[str, Any]:
    """Count label transitions over the last N days.

    Goal: detect whether the heuristic threshold (vov > 0.4 → pre_event) is
    too close to the measurement noise. If > 5 calm↔pre_event transitions
    per day, that is a signal to add hysteresis or a dynamic threshold
    (``docs/concepts/regime.md``).

    Returns:
      - by_day : dict {YYYY-MM-DD: {transition_type: count}}
      - total : sum across all days/transitions
      - calm_pre_event_per_day : average flips calm↔pre_event per day
      - threshold_warning : True if average > 5/day
    """
    from datetime import UTC, datetime, timedelta
    cutoff = datetime.now(UTC) - timedelta(days=days)
    rows = (await db.execute(
        select(RegimeSnapshot.timestamp, RegimeSnapshot.label)
        .where(RegimeSnapshot.symbol == symbol)
        .where(RegimeSnapshot.timestamp > cutoff)
        .order_by(RegimeSnapshot.timestamp)
    )).all()

    by_day: dict[str, dict[str, int]] = {}
    total = 0
    calm_pe_count = 0
    prev_label: str | None = None
    for ts, label in rows:
        if prev_label is not None and prev_label != label:
            day = ts.strftime("%Y-%m-%d")
            transition = f"{prev_label}->{label}"
            bucket = by_day.setdefault(day, {})
            bucket[transition] = bucket.get(transition, 0) + 1
            total += 1
            if {prev_label, label} == {"calm", "pre_event"}:
                calm_pe_count += 1
        prev_label = label

    avg_per_day = calm_pe_count / max(days, 1)
    return {
        "symbol": symbol,
        "window_days": days,
        "n_snapshots": len(rows),
        "by_day": by_day,
        "total_transitions": total,
        "calm_pre_event_count": calm_pe_count,
        "calm_pre_event_per_day": round(avg_per_day, 2),
        "threshold_warning": avg_per_day > 5,
        "hint": (
            "vov>0.4 threshold too close to the noise — consider hysteresis "
            "(enter 0.4, exit 0.35) or a dynamic threshold μ + 1.5σ"
            if avg_per_day > 5 else "OK"
        ),
    }


@router.post("/events/sync", response_model=dict[str, int], response_model_exclude_unset=True, dependencies=[Depends(require_write)])
async def sync_events_from_feed(request: Request) -> dict[str, Any]:
    """Trigger one full events sync cycle on demand (admin tool).

    Same code path as the daily background loop : every configured Source
    is hit in parallel with isolation, results are deduped by hash, then
    INSERT ON CONFLICT DO NOTHING. Returns the per-source counts so you
    can immediately see which sources are healthy.
    """
    scheduler = getattr(request.app.state, "events_scheduler", None)
    if scheduler is None:
        raise HTTPException(503, "events scheduler not initialised")
    try:
        report = await scheduler.run_once()
    except Exception as e:
        raise HTTPException(500, f"sync cycle failed: {e}") from e
    return report


@router.post("/events", response_model=rm.EventInserted, response_model_exclude_unset=True, dependencies=[Depends(require_write)])
async def insert_event(payload: EventIn, db: DbDep) -> dict[str, Any]:
    """Add a macro event by hand (source `manual`) to the events calendar the regime gate reads."""
    # Same identity as a synced event (type, region, minute): a hand-typed row
    # used to carry no hash, so it could duplicate a source's row and could be
    # typed twice (audit 05, DI-12).
    digest = identity_hash(payload.event_type, payload.region, payload.scheduled_at)
    existing = (await db.execute(select(Event.id).where(Event.event_hash == digest))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(409, f"this event is already in the calendar (id {existing})")
    e = Event(
        event_hash=digest,
        event_type=payload.event_type, impact=payload.impact, region=payload.region,
        scheduled_at=payload.scheduled_at, description=payload.description,
        source="manual",
    )
    db.add(e)
    await db.commit()
    await db.refresh(e)
    return {"id": e.id, "scheduled_at": e.scheduled_at}


def _f(x: Any) -> float | None:
    return float(x) if x is not None else None
