"""The request-duration metric is labelled by route template, not by URL (audit 01, F-03)."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.middleware.timing import REQUEST_DURATION, UNMATCHED, TimingMiddleware


def _paths() -> set[str]:
    return {
        sample.labels["path"]
        for metric in REQUEST_DURATION.collect()
        for sample in metric.samples
    }


def _client() -> TestClient:
    app = FastAPI()
    app.add_middleware(TimingMiddleware)

    @app.get("/api/v1/things/{thing_id}")
    def thing(thing_id: str) -> dict[str, str]:
        return {"id": thing_id}

    return TestClient(app)


def test_a_parameterised_route_is_one_label_whatever_the_id():
    client = _client()
    before = _paths()
    for i in range(25):
        assert client.get(f"/api/v1/things/f03-{i}").status_code == 200
    added = _paths() - before
    assert added <= {"/api/v1/things/{thing_id}"}
    assert "/api/v1/things/{thing_id}" in _paths()


def test_urls_that_match_no_route_share_one_label():
    client = _client()
    for i in range(25):
        assert client.get(f"/no-such-route-f03/{i}").status_code == 404
    paths = _paths()
    assert UNMATCHED in paths
    assert not any("no-such-route-f03" in p for p in paths)
