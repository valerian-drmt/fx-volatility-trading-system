"""Audit 04, Medium and Low findings closed on 2026-12-03 (EX-17, EX-20,
EX-21, EX-28)."""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi import HTTPException

from engines.execution import door
from engines.execution import main as engine_main
from engines.execution.reaper import reap_stale_orders
from shared.observability import audit_write_failures_total

pytestmark = pytest.mark.unit


class _IB:
    def __init__(self, accounts: list[str]) -> None:
        self._accounts = accounts
        self.sent: list[Any] = []

    def managedAccounts(self) -> list[str]:
        return self._accounts

    def placeOrder(self, contract: Any, order: Any) -> str:
        self.sent.append((contract, order))
        return "trade"


class _Session:
    def __init__(self) -> None:
        self.state = type("S", (), {})()
        self.state.ready = asyncio.Event()
        self.state.ready.set()
        self.state.ready_reason = None


@pytest.fixture(autouse=True)
def _reset_door() -> Any:
    yield
    door.configure(None, None)


@pytest.mark.parametrize(
    ("mode", "accounts", "passes"),
    [
        ("paper", ["DU1234567"], True),
        ("paper", ["U1234567"], False),
        ("live", ["DU1234567"], False),
        ("live", ["U1234567"], True),
        ("paper", [], False),                       # the kind cannot be read
        ("paper", ["DU1234567", "U7654321"], False),  # one account of the other kind
        ("paper", ["X999"], False),
    ],
)
async def test_every_order_is_refused_on_the_wrong_kind_of_account(
    sqlite_sessionmaker: Any, mode: str, accounts: list[str], passes: bool,
) -> None:
    """EX-17: the check sat on the structure submit only."""
    door.configure(sqlite_sessionmaker, _Session(), trading_mode=mode)
    ib = _IB(accounts)
    if passes:
        assert await door.place_at_broker(ib, "c", "o") == "trade"
        return
    with pytest.raises(HTTPException) as e:
        await door.place_at_broker(ib, "c", "o")
    assert e.value.status_code == 409 and e.value.detail["code"] == "account_type_mismatch"
    assert ib.sent == []


class _ReadOnlyExecutor:
    readonly = True

    def account_is_reporting(self) -> bool:
        return True

    async def list_all_trades(self) -> list[dict[str, Any]]:
        raise AssertionError("a read-only session must not be asked for its trades")


async def test_the_reaper_does_nothing_on_a_read_only_session() -> None:
    """EX-20: a read-only session is not sent its open orders, so their
    absence proves nothing. ``sm`` is never opened: None is enough."""
    out = await reap_stale_orders(None, _ReadOnlyExecutor())  # type: ignore[arg-type]
    assert out == {"reaped": 0, "expired": [], "skipped": "read_only_session"}


@pytest.mark.parametrize(
    ("ended", "raises"),
    [
        (None, False),
        ({"status": "Cancelled", "filled": 0}, False),
        ({"status": "Inactive", "filled": 0.0}, False),
        ({"status": "Filled", "filled": 2.0}, True),
        ({"status": "Cancelled", "filled": 1.0}, True),   # partly filled, then cancelled
    ],
)
def test_an_order_that_filled_is_not_reported_as_not_open(ended: dict | None, raises: bool) -> None:
    """EX-21: the api wrote "cancelled" on any 404."""
    if not raises:
        engine_main._raise_if_filled(ended)
        return
    with pytest.raises(HTTPException) as e:
        engine_main._raise_if_filled(ended)
    assert e.value.status_code == 409 and e.value.detail["code"] == "order_filled"


async def test_a_failed_audit_write_is_counted() -> None:
    """EX-28: it left a log line only."""
    def broken() -> Any:
        raise RuntimeError("database down")

    before = audit_write_failures_total.labels(action="cancel")._value.get()
    await engine_main._log_event(
        broken, action_type="CANCEL", request_payload={}, response_payload=None, success=False,
    )
    assert audit_write_failures_total.labels(action="cancel")._value.get() == before + 1


def test_every_audit_action_is_exported_at_zero_before_any_failure() -> None:
    """Prometheus reads no increase on a series born at 1 (EX-28 alert)."""
    import re
    from pathlib import Path

    from prometheus_client import REGISTRY

    from shared.observability import AUDIT_ACTIONS

    src = Path(__file__).resolve().parents[4] / "src" / "engines" / "execution" / "main.py"
    used = {a.lower() for a in re.findall(r'action_type="([A-Z_]+)"', src.read_text(encoding="utf-8"))}
    assert used == set(AUDIT_ACTIONS)
    for action in AUDIT_ACTIONS:
        assert REGISTRY.get_sample_value("audit_write_failures_total", {"action": action}) is not None
