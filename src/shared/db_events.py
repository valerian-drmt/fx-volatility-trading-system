"""Publisher helper : engines push DB events onto a Redis channel, the
db-writer subscribes and batches them into Postgres.

The "queue" between engines and Postgres is a Redis pub/sub channel
(engines run in separate containers). Payload shape : ``(table_name,
row_dict)`` so ``db_writer`` can keep its bulk-insert logic unchanged.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from redis import asyncio as aioredis

from bus.channels import CH_DB_EVENTS

# The name lives in ``bus.channels`` (#327); kept here for the import sites.
DB_EVENTS_CHANNEL = CH_DB_EVENTS


def encode_value(value: Any) -> Any:
    """JSON form of the non-JSON values a row may carry. Every case is named;
    anything else raises.

    It used to be ``default=str``: a numpy float inside a surface became the
    string ``"0.0812"`` in a JSON column, an object became its ``repr``, and
    Postgres stored both without a word (audit 05, DI-17). A ``Decimal`` still
    travels as a string on purpose: a NUMERIC column reads it back exactly."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    # numpy scalars and arrays, without importing numpy here
    if type(value).__module__ == "numpy" and hasattr(value, "tolist"):
        return value.tolist()
    raise TypeError(f"db event: a {type(value).__name__} cannot be stored")


async def publish_db_event(redis: aioredis.Redis, table: str, payload: dict[str, Any]) -> int:
    """Publish a single ``{"table": …, "payload": …}`` JSON frame.

    Returns the number of subscribers that received the message — useful
    in dev to detect "no db_writer running" silently. The caller should
    log a warning when the return is 0 for more than a handful of cycles.
    """
    frame = json.dumps({"table": table, "payload": payload}, default=encode_value)
    return await redis.publish(DB_EVENTS_CHANNEL, frame)
