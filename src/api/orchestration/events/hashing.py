"""SHA-256 truncated to 16 hex chars — identity = (event_type, region, minute).

Why truncate to the minute (cf. spec §3): 2 sources can return
14:30:00 vs 14:30:15 for the same release; the seconds carry no semantic
value (central banks publish to the minute). Truncation = no false duplicates.
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from api.orchestration.events.sources.base import RawEvent


def identity_hash(event_type: str, region: str, scheduled_at: datetime) -> str:
    """The identity of an event from its three fields. The time is read in
    UTC, so a hand-typed "15:30+01:00" and a source's "14:30Z" are one event
    (migration 076 backfills with the same rule)."""
    at = scheduled_at if scheduled_at.tzinfo is not None else scheduled_at.replace(tzinfo=UTC)
    minute = at.astimezone(UTC).replace(second=0, microsecond=0).isoformat()
    key = f"{event_type}|{region}|{minute}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def event_hash(e: RawEvent) -> str:
    """Stable identity hash for an event row. 16 hex chars (~64 bits)."""
    return identity_hash(e.event_type, e.region, e.scheduled_at)
