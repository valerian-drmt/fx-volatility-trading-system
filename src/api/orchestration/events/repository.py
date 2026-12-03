"""Idempotent INSERT for events. Cf. spec §3 + migration 012."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.orchestration.events.sources.base import RawEvent
from persistence.models import Event

SessionFactory = Callable[[], Awaitable[AsyncSession]]


class EventsRepository:
    """Bulk-INSERT events with ``ON CONFLICT (event_hash) DO NOTHING``.

    The session_factory must yield an :class:`AsyncSession`. Used pattern :
        repo = EventsRepository(get_sessionmaker())
        await repo.upsert_many(hashed_events)
    """

    def __init__(self, sessionmaker: Callable[[], AsyncSession]):
        self._sessionmaker = sessionmaker

    async def upsert_many(
        self, hashed_events: list[tuple[str, RawEvent]],
    ) -> int:
        """Insert ``[(hash, event)]`` rows. Returns rows actually inserted
        (i.e. excludes ON CONFLICT skips).
        """
        if not hashed_events:
            return 0

        rows = [
            {
                "event_hash": h,
                "event_type": e.event_type,
                "region": e.region,
                "impact": e.impact,
                "scheduled_at": e.scheduled_at,
                "description": e.description,
                "source": e.source_name,
            }
            for h, e in hashed_events
        ]

        async with self._sessionmaker() as session:
            stmt = pg_insert(Event).values(rows).on_conflict_do_nothing(
                index_elements=["event_hash"],
            )
            result = await session.execute(stmt)
            await session.commit()
            return result.rowcount or 0

    async def delete_superseded(
        self, source_name: str, keep_hashes: set[str], now: datetime,
    ) -> int:
        """Remove a source's FUTURE rows that the source no longer lists.

        A rescheduled release has a new identity (the minute changed), so the
        insert adds a second row and the old date stayed in the calendar for
        good (audit 05, DI-12). Only called for a source that answered with a
        healthy count, and never for a past row: history is kept.
        """
        async with self._sessionmaker() as session:
            stmt = delete(Event).where(
                Event.source == source_name,
                Event.scheduled_at > now,
                Event.event_hash.not_in(sorted(keep_hashes)),
            )
            result = await session.execute(stmt)
            await session.commit()
            return result.rowcount or 0
