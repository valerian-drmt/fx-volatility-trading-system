"""A trade can be shown as its legs, one line each (migration 075).

The desk's button on Open positions: a straddle becomes two lines, a call and
a put. Display only: the choice is a flag on the trade, the three panels read
it from each line's identity, nothing is sent to IB.
"""
from __future__ import annotations

from typing import Any

import pytest
from fastapi import HTTPException

from api.routers.positions import list_open
from api.routers.trades import LegsApartRequest, set_legs_apart
from persistence.models import TradeStructure
from tests.unit.api.orchestration.test_position_lines_parity import _seed

pytestmark = pytest.mark.unit


async def test_the_legs_of_a_trade_shown_apart_say_so_on_every_line_and_can_be_grouped_again(
    sqlite_sessionmaker: Any,
) -> None:
    async with sqlite_sessionmaker() as db:
        t = await _seed(db)
        strangle = [f"EUUZ6 C1210|T{t['t60']}", f"EUUZ6 P1075|T{t['t60']}"]
        before = {r["line_id"]: r["identity"] for r in await list_open(db)}
        assert [before[k]["legs_apart"] for k in strangle] == [False, False]

        out = await set_legs_apart(t["t60"], LegsApartRequest(apart=True), db)
        assert out == {"trade_id": t["t60"], "legs_apart": True}
        after = {r["line_id"]: r["identity"] for r in await list_open(db)}
        assert [after[k]["legs_apart"] for k in strangle] == [True, True]
        # the trade is unchanged: same number, same type, same legs
        assert after[strangle[0]]["trade_id"] == t["t60"]
        assert after[strangle[0]]["structure_type"] == "long strangle 10d"
        assert after[strangle[0]]["legs_total"] == 2
        # another trade is not touched
        assert after[f"EUUG7 C1110|T{t['t79']}"]["legs_apart"] is False

        await set_legs_apart(t["t60"], LegsApartRequest(apart=False), db)
        assert (await db.get(TradeStructure, t["t60"])).legs_apart is False


async def test_an_unknown_trade_is_a_404(sqlite_sessionmaker: Any) -> None:
    async with sqlite_sessionmaker() as db:
        with pytest.raises(HTTPException) as exc:
            await set_legs_apart(999_999, LegsApartRequest(apart=True), db)
        assert exc.value.status_code == 404
