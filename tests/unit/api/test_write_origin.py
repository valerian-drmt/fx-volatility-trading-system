"""Audit 01, F-09: a write sent by a browser from another site is refused,
whatever cookie it carries."""
from __future__ import annotations

from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api.auth import COOKIE_NAME, issue_token, require_write
from api.config import get_settings

pytestmark = pytest.mark.unit


def _client() -> tuple[TestClient, str, str]:
    app = FastAPI()

    @app.post("/write")
    def write(_: Any = Depends(require_write)) -> dict[str, bool]:  # noqa: B008
        return {"ok": True}

    settings = get_settings()
    token = issue_token("trader", settings.auth_secret, 60)
    allowed = next(iter(settings.cors_origins))
    return TestClient(app), token, allowed


def test_the_desk_origin_and_a_script_pass_another_site_does_not() -> None:
    client, token, allowed = _client()
    client.cookies.set(COOKIE_NAME, token)
    assert client.post("/write", headers={"Origin": allowed}).status_code == 200
    assert client.post("/write").status_code == 200, "no Origin: not a browser"
    r = client.post("/write", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json() == {"detail": "origin not allowed"}


def test_the_cookie_is_still_required() -> None:
    client, _token, allowed = _client()
    assert client.post("/write", headers={"Origin": allowed}).status_code == 401
