"""Medium and Low audit findings closed on 2026-12-04 (the second batch)."""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from api.routers import admin, cockpit, portfolio_panel
from api.schemas.admin import ConfigPatchRequest, ConfigRevertRequest
from core.contracts import build_ib_local_symbol
from persistence.writer import IDEMPOTENT_TABLES, TABLE_MODELS


class _Db:
    def __init__(self) -> None:
        self.rolled_back = 0

    async def rollback(self) -> None:
        self.rolled_back += 1


def _conflict(*_a: Any, **_k: Any) -> Any:
    raise IntegrityError("INSERT INTO vol_config", {}, Exception("duplicate key"))


async def test_two_config_saves_at_once_answer_409_not_500(monkeypatch: pytest.MonkeyPatch) -> None:
    """DI-25: the version is MAX(version)+1; the loser of a race hit the primary key."""
    async def boom(*a: Any, **k: Any) -> Any:
        _conflict()

    monkeypatch.setattr(admin.config_service, "update", boom)
    monkeypatch.setattr(admin.config_service, "revert", boom)
    db = _Db()
    with pytest.raises(HTTPException) as exc:
        await admin.update_config(ConfigPatchRequest(patch={}), db, object())  # type: ignore[arg-type]
    assert exc.value.status_code == 409 and exc.value.detail["code"] == "config_version_conflict"
    with pytest.raises(HTTPException) as exc:
        await admin.revert_config(3, ConfigRevertRequest(), db, object())  # type: ignore[arg-type]
    assert exc.value.status_code == 409
    assert db.rolled_back == 2


async def test_the_cockpit_preview_refuses_a_tenor_it_cannot_price() -> None:
    """EX-18: an unknown tenor returned zeros and ``bootstrap: true``."""
    body = cockpit.TradePreviewRequest(structure="StraddleATM", tenor="7Y")
    with pytest.raises(HTTPException) as exc:
        await cockpit.trade_preview(body, object())  # type: ignore[arg-type]
    assert exc.value.status_code == 400 and "7Y" in str(exc.value.detail)


@pytest.mark.parametrize(("strike", "digits"), [(1.001, "1001"), (1.085, "1085"), (1.16, "1160"), (1.009, "1009")])
def test_the_display_symbol_rounds_the_strike(strike: float, digits: str) -> None:
    """R3-24: ``int(1.009 * 1000)`` is 1008 in floating point."""
    assert build_ib_local_symbol("call", date(2026, 12, 4), strike) == f"EUUZ6 C{digits}"


async def test_var_by_factor_names_its_sign_convention(monkeypatch: pytest.MonkeyPatch) -> None:
    """R3-14: /marginal-var and /var said which sign they serve; /var-factors did not."""
    async def empty(*_a: Any, **_k: Any) -> Any:
        return portfolio_panel.ResolvedBook(None, [], None, [], {})

    monkeypatch.setattr(portfolio_panel, "_resolve_book", empty)
    out = await portfolio_panel.var_factors(object(), object())  # type: ignore[arg-type]
    assert out["convention"] == "loss"


def test_the_writer_routes_only_what_engines_stream() -> None:
    """DI-30: three tables were listed and nothing sent them."""
    assert set(TABLE_MODELS) == {"feature_history", "pca_signal_history", "regime_snapshot_history",
                                 "pca_surface_snapshot_history", "vol_surface_history"}
    assert set(IDEMPOTENT_TABLES) == set(TABLE_MODELS)
