"""Trade 117 (2026-12-02): a butterfly that ended as two legs out of three.

The short lower call was sent first. IB answered Inactive at once, with no
reason on the status, and the two other legs filled. The order then read as
"held" for 57 minutes before it was ended without a reason.

Two rules follow:
  * the BUY legs go to the broker first and get a moment to fill, then the
    SELL legs;
  * a refusal message that reaches the trade's log after the Inactive status
    ends the order as rejected, with IB's words.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from engines.execution import fills_handler, live_submit
from engines.execution.live_submit import buys_first
from tests.fixtures.db import make_sqlite_sessionmaker as _make_session
from tests.unit.engines.execution.test_fills_handler import _fake_trade, _seed_structure

pytestmark = pytest.mark.asyncio


def _leg(idx: int, side: str) -> tuple[SimpleNamespace, None, bool]:
    return (SimpleNamespace(leg_idx=idx, side=side), None, False)


async def test_buy_legs_are_sent_before_sell_legs_in_their_booked_order() -> None:
    fly = [_leg(0, "SELL"), _leg(1, "BUY"), _leg(2, "SELL")]
    assert [t[0].leg_idx for t in buys_first(fly)] == [1, 0, 2]
    long_fly = [_leg(0, "BUY"), _leg(1, "SELL"), _leg(2, "BUY")]
    assert [t[0].leg_idx for t in buys_first(long_fly)] == [0, 2, 1]
    one_side = [_leg(0, "sell"), _leg(1, "sell")]
    assert [t[0].leg_idx for t in buys_first(one_side)] == [0, 1]


async def test_the_wait_ends_as_soon_as_the_buy_legs_are_filled() -> None:
    filled = SimpleNamespace(orderStatus=SimpleNamespace(status="Filled"))
    loop_time = __import__("asyncio").get_running_loop().time
    t0 = loop_time()
    await live_submit._wait_buys_done([filled, filled], timeout_s=5.0)
    assert loop_time() - t0 < 0.5


async def test_the_wait_never_holds_the_sell_legs_past_its_timeout() -> None:
    working = SimpleNamespace(orderStatus=SimpleNamespace(status="Submitted"))
    loop_time = __import__("asyncio").get_running_loop().time
    t0 = loop_time()
    await live_submit._wait_buys_done([working], timeout_s=0.3)
    assert 0.25 <= loop_time() - t0 < 1.0


async def test_a_refusal_that_arrives_after_the_inactive_status_ends_the_order_with_ibs_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from persistence.models import StructureOrder

    monkeypatch.setattr(fills_handler, "HELD_RECHECK_S", 0.05)
    maker, engine = await _make_session()
    try:
        _struct_id, order_ids = await _seed_structure(maker)
        trade = _fake_trade(status="Inactive")
        await fills_handler._on_order_status(trade, order_ids[0], maker)
        async with maker() as db:
            assert (await db.get(StructureOrder, order_ids[0])).state == "submitted"   # read as a hold

        # IB's message lands on the trade's log; no second status event follows.
        trade.log.append(SimpleNamespace(
            status="Inactive", errorCode=201,
            message="Error 201, reqId 343: Order rejected - reason: insufficient margin",
        ))
        for task in list(fills_handler._HELD_RECHECKS):
            await task
        async with maker() as db:
            order = await db.get(StructureOrder, order_ids[0])
        assert order.state == "rejected"
        assert "insufficient margin" in (order.rejection_text or "")
    finally:
        await engine.dispose()


async def test_a_hold_with_no_reason_stays_a_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """IB also holds orders it will work later (outside hours): with no
    message, nothing changes (#485)."""
    from persistence.models import StructureOrder

    monkeypatch.setattr(fills_handler, "HELD_RECHECK_S", 0.05)
    maker, engine = await _make_session()
    try:
        _struct_id, order_ids = await _seed_structure(maker)
        await fills_handler._on_order_status(_fake_trade(status="Inactive"), order_ids[0], maker)
        for task in list(fills_handler._HELD_RECHECKS):
            await task
        async with maker() as db:
            assert (await db.get(StructureOrder, order_ids[0])).state == "submitted"
    finally:
        await engine.dispose()


async def test_a_butterfly_reaches_the_broker_long_leg_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole submit: legs booked SELL, BUY, SELL are placed BUY, SELL, SELL."""
    from sqlalchemy import update

    from persistence.models import StructureOrder
    from tests.unit.engines.execution import test_live_submit as h

    h._install_ibinsync_stub(monkeypatch)
    monkeypatch.setattr(live_submit, "BUY_FIRST_WAIT_S", 0.0)
    maker, engine = await _make_session()
    try:
        struct_id, order_ids = await h._seed(maker, legs=3)
        async with maker() as db:
            await db.execute(update(StructureOrder).where(StructureOrder.id.in_([order_ids[0], order_ids[2]])).values(side="SELL"))
            await db.commit()
        ib = h._FakeIB()
        out = await live_submit.submit_structure_live(
            sessionmaker_factory=maker, executor=h._FakeExecutor(ib), structure_id=struct_id,
        )
        assert out["n_orders_placed"] == 3
        assert [p.order.action for p in ib.placed] == ["BUY", "SELL", "SELL"]
        assert [p.order.orderRef for p in ib.placed] == [
            f"fxvol:{struct_id}:{order_ids[1]}", f"fxvol:{struct_id}:{order_ids[0]}", f"fxvol:{struct_id}:{order_ids[2]}",
        ]
    finally:
        await engine.dispose()
