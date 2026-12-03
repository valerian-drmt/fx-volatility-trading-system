"""Prometheus histogram on request duration — labels : method, path_template, status."""
from __future__ import annotations

import time

from prometheus_client import Histogram
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

REQUEST_DURATION = Histogram(
    "fxvol_http_request_duration_seconds",
    "HTTP request duration by method/path/status.",
    labelnames=("method", "path", "status"),
)


class TimingMiddleware(BaseHTTPMiddleware):
    """Populate REQUEST_DURATION histogram on every response."""

    async def dispatch(self, request: Request, call_next):
        start = time.monotonic()
        response = await call_next(request)
        REQUEST_DURATION.labels(
            method=request.method,
            path=route_template(request),
            status=response.status_code,
        ).observe(time.monotonic() - start)
        return response


UNMATCHED = "unmatched"


def route_template(request: Request) -> str:
    """The route's template (``/api/v1/trades/{trade_id}``), never the URL.

    The label used to be the concrete path: every distinct URL an anonymous
    client asked for, 404s included, became a new time series held in the
    api's memory for good (audit 01, F-03). The router writes the matched
    route into the scope; a request that matched nothing shares one label.
    """
    route = request.scope.get("route")
    return getattr(route, "path", None) or UNMATCHED
