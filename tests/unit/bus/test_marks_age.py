"""Mark hashes are written with their time and read with their age (audit 05,
DI-15): a stalled execution engine's marks are not served as current, and the
last position's mark leaves the hash with the position."""
from __future__ import annotations

from typing import Any

import pytest

from bus import keys
from bus.marks import fresh_marks, marks_age_s, stamped


def test_a_fresh_hash_reads_and_the_time_field_is_not_a_position() -> None:
    raw = stamped({"7": "0.0123", "9": "1.1701"}, now=1_000.0)
    assert fresh_marks(raw, now=1_005.0) == {7: 0.0123, 9: 1.1701}
    assert marks_age_s(raw, now=1_005.0) == 5.0


def test_bytes_from_redis_read_the_same() -> None:
    raw = {k.encode(): v.encode() for k, v in stamped({"7": "0.0123"}, now=1_000.0).items()}
    assert fresh_marks(raw, now=1_001.0) == {7: 0.0123}


def test_a_hash_older_than_the_limit_reads_as_nothing() -> None:
    raw = stamped({"7": "0.0123"}, now=1_000.0)
    assert fresh_marks(raw, now=1_000.0 + keys.MARKS_MAX_AGE_S + 1) == {}


def test_a_hash_without_a_time_reads_as_nothing() -> None:
    assert fresh_marks({"7": "0.0123"}, now=1_000.0) == {}
    assert fresh_marks({}, now=1_000.0) == {}
    assert fresh_marks(None) == {}


class _Redis:
    def __init__(self) -> None:
        self.h: dict[str, dict[str, str]] = {}

    async def hkeys(self, key: str) -> list[str]:
        return list(self.h.get(key, {}))

    async def hset(self, key: str, mapping: dict[str, Any]) -> None:
        self.h.setdefault(key, {}).update(mapping)

    async def hdel(self, key: str, *fields: str) -> None:
        for f in fields:
            self.h.get(key, {}).pop(f, None)

    async def expire(self, key: str, ttl: int) -> None:
        return None


@pytest.mark.asyncio
async def test_the_last_position_leaves_the_hash_with_its_mark() -> None:
    from engines.execution.position_sync import _replace_hash

    redis = _Redis()
    await _replace_hash(redis, "k", {"7": "0.0123"})
    assert set(redis.h["k"]) == {"7", keys.MARKS_AS_OF_FIELD}
    await _replace_hash(redis, "k", {})
    assert set(redis.h["k"]) == {keys.MARKS_AS_OF_FIELD}
    assert fresh_marks(redis.h["k"]) == {}
