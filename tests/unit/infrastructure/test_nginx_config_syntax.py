"""Parse-level validation of the Nginx configs shipped in ``infrastructure/nginx/``.

Live ``nginx -t`` runs behind a Docker image in the CI job
(``nginx-config``). This test stays offline: it reads the files and
asserts the primitives we rely on (proxy_pass, Upgrade header, SPA fallback,
TLS) are present, so a typo or an accidental deletion is caught at pytest
time without needing a Docker daemon.
"""
from __future__ import annotations

from pathlib import Path

import pytest


def _repo_root() -> Path:
    """Walk up until we find the dir holding ``pyproject.toml`` — keeps the
    config path correct regardless of where this test lives in the tree."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    raise RuntimeError("repo root (with pyproject.toml) not found")


CONF_DIR = _repo_root() / "infrastructure" / "nginx"


def _read(name: str) -> str:
    return (CONF_DIR / name).read_text(encoding="utf-8")


@pytest.mark.unit
def test_frontend_conf_has_spa_fallback_and_immutable_assets():
    conf = _read("frontend.conf")
    assert "listen 8080" in conf
    assert "try_files $uri $uri/ /index.html" in conf, "SPA fallback missing"
    assert "/assets/" in conf
    assert 'Cache-Control "public, immutable"' in conf
    assert "X-Content-Type-Options" in conf
    assert "X-Frame-Options" in conf


@pytest.mark.unit
def test_nginx_dev_routes_api_and_ws_upgrade():
    conf = _read("nginx-dev.conf")
    # Variable-resolver form (runtime DNS) so ``nginx -t`` passes without the
    # docker network present in CI.
    assert 'set $api_upstream "api:8000"' in conf
    assert 'set $frontend_upstream "frontend:8080"' in conf
    # The whole project is served under the deploy subpath (UI + API + WS).
    assert "location /fx-volatility-trading-system/api/" in conf
    assert "location /fx-volatility-trading-system/ws/" in conf
    assert "Upgrade $http_upgrade" in conf, "WS upgrade header missing"
    assert 'Connection "upgrade"' in conf
    assert "proxy_read_timeout 3600s" in conf, "WS needs long read timeout"


@pytest.mark.unit
def test_nginx_prod_redirects_http_and_terminates_tls():
    conf = _read("nginx.conf")
    assert "listen 443 ssl" in conf
    assert "return 301 https://$host" in conf, "HTTP→HTTPS redirect missing"
    assert "ssl_protocols TLSv1.2 TLSv1.3" in conf
    assert "Strict-Transport-Security" in conf
    assert "limit_req_zone" in conf, "rate limit zone missing"
    # API + WS live under the project subpath (apex is the CloudFront/S3 CV).
    assert "location /fx-volatility-trading-system/ws/" in conf
    assert "location /fx-volatility-trading-system/api/" in conf
    assert "Upgrade $http_upgrade" in conf


@pytest.mark.unit
def test_nginx_prod_follows_a_recreated_upstream():
    """A container recreated by hand gets a new address: each upstream is
    re-resolved through Docker's DNS (audit 08, OPS-15)."""
    conf = _read("nginx.conf")
    assert "resolver 127.0.0.11" in conf
    for name, target in (("frontend_upstream", "frontend:8080"), ("api_upstream", "api:8000")):
        block = conf.split(f"upstream {name}", 1)[1].split("}", 1)[0]
        assert f"zone {name}" in block, name
        assert f"server {target} resolve" in block, name


def test_frontend_conf_refuses_source_maps() -> None:
    """#349: the build keeps maps hidden, the image drops them, nginx refuses any stray .map."""
    root = Path(__file__).resolve().parents[3]
    conf = (root / "infrastructure/nginx/frontend.conf").read_text(encoding="utf-8")
    assert r"location ~* \.map$" in conf and "return 404;" in conf
    assert "find dist -name '*.map' -delete" in (root / "infrastructure/docker/web.Dockerfile").read_text(encoding="utf-8")
    assert 'sourcemap: "hidden"' in (root / "frontend/vite.config.ts").read_text(encoding="utf-8")
