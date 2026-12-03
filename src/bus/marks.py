"""The per-position mark hashes: written with their time, read with their age.

``contract_marks:EUR``, ``option_marks:EUR`` and ``unrealized_pnl:EUR`` map a
position id to a number. They used to be bare numbers under a 600 s TTL, so a
reader could not tell a mark written a second ago from one left by an
execution engine that stalled nine minutes earlier (audit 05, DI-15). The
writer now adds one field, ``_as_of`` (epoch seconds), and both readers go
through :func:`fresh_marks`, which returns nothing for a hash that is too old
or carries no time.
"""
from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

from bus import keys


def stamped(marks: Mapping[str, str], now: float | None = None) -> dict[str, str]:
    """The mapping to write: the marks plus the time of writing."""
    out = dict(marks)
    out[keys.MARKS_AS_OF_FIELD] = repr(time.time() if now is None else now)
    return out


def _text(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def marks_age_s(raw: Mapping[Any, Any] | None, now: float | None = None) -> float | None:
    """Seconds since the hash was written; None when it carries no time."""
    if not raw:
        return None
    for field, value in raw.items():
        if _text(field) == keys.MARKS_AS_OF_FIELD:
            try:
                return max(0.0, (time.time() if now is None else now) - float(_text(value)))
            except ValueError:
                return None
    return None


def fresh_marks(
    raw: Mapping[Any, Any] | None,
    now: float | None = None,
    max_age_s: float = keys.MARKS_MAX_AGE_S,
) -> dict[int, float]:
    """``{position_id: value}`` from a mark hash, or ``{}`` when the hash is
    empty, carries no time, or is older than ``max_age_s``."""
    age = marks_age_s(raw, now)
    if raw is None or age is None or age > max_age_s:
        return {}
    out: dict[int, float] = {}
    for field, value in raw.items():
        name = _text(field)
        if name == keys.MARKS_AS_OF_FIELD:
            continue
        try:
            out[int(name)] = float(_text(value))
        except (ValueError, TypeError):
            continue
    return out
