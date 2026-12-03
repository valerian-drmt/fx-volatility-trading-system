"""Every event carries its identity, and a rescheduled one does not stay twice
(audit 05, DI-12)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from api.orchestration.events.deduplicator import EventDeduplicator
from api.orchestration.events.hashing import event_hash, identity_hash
from api.orchestration.events.repository import EventsRepository
from api.orchestration.events.scheduler import EventsScheduler
from api.orchestration.events.sources.base import EventSource, RawEvent
from persistence.models import Event
from tests.fixtures.db import make_sqlite_sessionmaker

FUTURE = datetime.now(UTC).replace(microsecond=0, second=0) + timedelta(days=30)


def _raw(event_type: str, at: datetime, source: str = "ECB") -> RawEvent:
    return RawEvent(event_type=event_type, region="EU", impact="high", scheduled_at=at,
                    description=event_type, source_name=source)


def _row(event_type: str, at: datetime, source: str) -> Event:
    return Event(event_hash=identity_hash(event_type, "EU", at), event_type=event_type, impact="high",
                 region="EU", scheduled_at=at, description=event_type, source=source)


class _Source(EventSource):
    def __init__(self, name: str, events: list[RawEvent], expected_min: int = 1) -> None:
        self.name = name
        self.expected_min_events = expected_min
        self._events = events

    async def fetch(self) -> list[RawEvent]:
        return self._events


def test_the_same_minute_in_another_time_zone_is_the_same_event() -> None:
    utc = datetime(2026, 12, 17, 13, 15, tzinfo=UTC)
    paris = utc.astimezone(timezone(timedelta(hours=1)))
    assert identity_hash("ECB_RATE", "EU", utc) == identity_hash("ECB_RATE", "EU", paris)
    assert identity_hash("ECB_RATE", "EU", utc) == event_hash(_raw("ECB_RATE", utc))


@pytest.mark.asyncio
async def test_a_rescheduled_event_replaces_its_old_row_and_nothing_else() -> None:
    maker, engine = await make_sqlite_sessionmaker()
    try:
        old_date, new_date = FUTURE, FUTURE + timedelta(days=7)
        past = datetime.now(UTC) - timedelta(days=30)
        async with maker() as db:
            db.add_all([
                _row("ECB_RATE", old_date, "ECB"),         # the date the source no longer lists
                _row("ECB_RATE", past, "ECB"),             # history: kept
                _row("BOE_RATE", old_date, "BoE"),         # another source: kept
                _row("ECB_SPEECH", old_date, "manual"),    # typed by hand: kept
            ])
            await db.commit()
        repo = EventsRepository(maker)
        removed = await repo.delete_superseded(
            "ECB", {identity_hash("ECB_RATE", "EU", new_date)}, datetime.now(UTC),
        )
        assert removed == 1
        async with maker() as db:
            left = (await db.execute(select(Event.event_type, Event.source).order_by(Event.id))).all()
        assert [tuple(r) for r in left] == [("ECB_RATE", "ECB"), ("BOE_RATE", "BoE"), ("ECB_SPEECH", "manual")]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_only_a_healthy_source_removes_rows() -> None:
    calls: list[str] = []

    class _Repo:
        async def upsert_many(self, hashed):
            return len(hashed)

        async def delete_superseded(self, source_name, keep, now):
            calls.append(source_name)
            return 2

    healthy = _Source("ECB", [_raw("ECB_RATE", FUTURE)], expected_min=1)
    thin = _Source("BoE", [_raw("BOE_RATE", FUTURE, "BoE")], expected_min=4)   # under its expected count
    silent = _Source("ONS", [], expected_min=1)
    report = await EventsScheduler([healthy, thin, silent], _Repo(), EventDeduplicator()).run_once()
    assert calls == ["ECB"]
    assert report["_removed"] == 2


@pytest.mark.asyncio
async def test_an_event_typed_by_hand_gets_its_hash_and_cannot_be_typed_twice() -> None:
    from api.routers.regime import EventIn, insert_event

    maker, engine = await make_sqlite_sessionmaker()
    try:
        payload = EventIn(event_type="ECB_SPEECH", impact="medium", region="EU", scheduled_at=FUTURE)
        async with maker() as db:
            await insert_event(payload, db)
            row = (await db.execute(select(Event))).scalar_one()
            assert row.event_hash == identity_hash("ECB_SPEECH", "EU", FUTURE)
            with pytest.raises(HTTPException) as refused:
                await insert_event(payload, db)
            assert refused.value.status_code == 409
            assert (await db.execute(select(func.count()).select_from(Event))).scalar_one() == 1
    finally:
        await engine.dispose()
