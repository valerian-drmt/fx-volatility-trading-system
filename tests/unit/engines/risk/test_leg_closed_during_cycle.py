"""A leg closed while the risk engine writes does not lose the cycle for the
other legs (audit 05, DI-10). The execution engine's position sync deletes
``open_position`` rows; the risk engine used to write through the loaded
object, so the flush failed on the vanished row and nothing was written."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select

from engines.risk.engine import RiskEngine
from persistence.models import OpenPosition, OpenPositionHistory
from tests.fixtures.db import make_sqlite_sessionmaker

pytestmark = pytest.mark.asyncio


class _Redis:
    async def hgetall(self, _name: str) -> dict:
        return {}


def _leg(pid: int) -> dict:
    return {"id": pid, "symbol": "EUR", "instrument_type": "OPTION", "quantity": 10.0, "strike": 1.17,
            "option_type": "C", "T": 0.25, "tenor": "3M", "cost_per_unit": 0.01, "multiplier": 125_000}


async def test_the_other_leg_is_written_and_the_closed_one_is_skipped() -> None:
    maker, engine = await make_sqlite_sessionmaker()
    try:
        now = datetime.now(UTC)
        async with maker() as db:
            for pid in (1, 2):
                db.add(OpenPosition(
                    id=pid, timestamp=now, entry_timestamp=now, structure=f"EUUH7 C117{pid}", side="BUY",
                    quantity=10, expiry=date.today() + timedelta(days=90),
                ))
            await db.commit()

        class _SyncDeletesLegTwo:
            """A session whose read of leg 2 is followed by position sync closing it."""

            def __init__(self) -> None:
                self._cm = maker()

            async def __aenter__(self):
                db = await self._cm.__aenter__()
                real_get = db.get

                async def get(model, ident):
                    row = await real_get(model, ident)
                    if ident == 2:
                        async with maker() as other:
                            await other.execute(delete(OpenPosition).where(OpenPosition.id == 2))
                            await other.commit()
                    return row

                db.get = get
                return db

            async def __aexit__(self, *exc):
                return await self._cm.__aexit__(*exc)

        risk = RiskEngine(ib=object(), redis=_Redis(), symbol="EURUSD", ib_host="h", ib_port=1,
                          client_id=3, sessionmaker=lambda: _SyncDeletesLegTwo())
        written = await risk._persist_position_snapshots([_leg(1), _leg(2)], 1.17, None)

        assert written == 1
        assert risk._closed_during_cycle == 1
        async with maker() as db:
            kept = (await db.execute(select(OpenPosition))).scalars().all()
            assert [p.id for p in kept] == [1]
            assert kept[0].delta_usd is not None and kept[0].iv is not None
            assert (await db.execute(select(func.count()).select_from(OpenPositionHistory))).scalar_one() == 1
    finally:
        await engine.dispose()
