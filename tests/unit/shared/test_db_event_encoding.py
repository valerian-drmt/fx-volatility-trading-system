"""Audit 05, DI-17: the frame sent to the db-writer names every type it
converts and refuses the rest."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

import numpy as np
import pytest

from shared.db_events import encode_value, publish_db_event

pytestmark = pytest.mark.unit


class _Side(Enum):
    BUY = "BUY"


class _Redis:
    def __init__(self) -> None:
        self.frames: list[str] = []

    async def publish(self, channel: str, frame: str) -> int:
        self.frames.append(frame)
        return 1


async def test_known_types_keep_their_type_in_the_frame() -> None:
    redis = _Redis()
    await publish_db_event(redis, "vol_surface_history", {  # type: ignore[arg-type]
        "iv": np.float64(0.0812), "n": np.int64(3), "ok": np.bool_(True),
        "grid": np.array([1.0, 2.0]), "px": Decimal("1.2300"),
        "at": datetime(2026, 12, 3, 12, 0, tzinfo=UTC), "day": date(2026, 12, 3), "side": _Side.BUY,
    })
    payload = json.loads(redis.frames[0])["payload"]
    assert payload == {
        "iv": 0.0812, "n": 3, "ok": True, "grid": [1.0, 2.0], "px": "1.2300",
        "at": "2026-12-03T12:00:00+00:00", "day": "2026-12-03", "side": "BUY",
    }
    assert isinstance(payload["iv"], float), "a numpy float used to arrive as a string"


@pytest.mark.parametrize("value", [object(), {1, 2}, b"bytes", lambda: None])
async def test_an_unknown_type_is_refused_and_nothing_is_sent(value: Any) -> None:
    redis = _Redis()
    with pytest.raises(TypeError, match="cannot be stored"):
        await publish_db_event(redis, "feature_history", {"x": value})  # type: ignore[arg-type]
    assert redis.frames == []
    with pytest.raises(TypeError):
        encode_value(value)
