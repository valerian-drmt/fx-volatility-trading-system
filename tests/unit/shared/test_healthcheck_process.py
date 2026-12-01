"""The engine health check as Docker runs it: a new process, the standard
library, a plain socket to Redis.

Docker starts the check every 15 to 60 seconds in five containers. With the
Redis client and the settings classes each run cost about half a second of
CPU, and on prod (2026-12-01) that was the largest consumer of the host.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from shared import healthcheck

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


class FakeRedis:
    """A Redis that answers AUTH, SELECT, GET, EXISTS and TTL from a dict."""

    def __init__(self, data: dict[str, str], ttl: dict[str, int] | None = None, password: str | None = None) -> None:
        self.data, self.ttl, self.password = data, ttl or {}, password
        self.commands: list[list[str]] = []
        self._srv = socket.create_server(("127.0.0.1", 0))
        self.port = self._srv.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def url(self, password: str | None = None, db: int = 0) -> str:
        auth = f":{password}@" if password else ""
        return f"redis://{auth}127.0.0.1:{self.port}/{db}"

    def close(self) -> None:
        self._srv.close()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn: socket.socket) -> None:
        f = conn.makefile("rwb")
        authed = self.password is None
        try:
            while True:
                head = f.readline()
                if not head:
                    return
                args = []
                for _ in range(int(head[1:])):
                    n = int(f.readline()[1:])
                    args.append(f.read(n + 2)[:n].decode())
                self.commands.append(args)
                cmd = args[0].upper()
                if cmd == "AUTH":
                    authed = args[-1] == self.password
                    out = b"+OK\r\n" if authed else b"-WRONGPASS invalid password\r\n"
                elif not authed:
                    out = b"-NOAUTH Authentication required.\r\n"
                elif cmd == "SELECT":
                    out = b"+OK\r\n"
                elif cmd == "GET":
                    v = self.data.get(args[1])
                    out = b"$-1\r\n" if v is None else f"${len(v.encode())}\r\n{v}\r\n".encode()
                elif cmd == "EXISTS":
                    out = f":{int(args[1] in self.data)}\r\n".encode()
                elif cmd == "TTL":
                    out = f":{self.ttl.get(args[1], -2)}\r\n".encode()
                else:
                    out = b"-ERR unknown command\r\n"
                f.write(out)
                f.flush()
        except (OSError, ValueError):
            return
        finally:
            conn.close()


@pytest.fixture
def fake_redis() -> Iterator[Callable[..., FakeRedis]]:
    servers: list[FakeRedis] = []

    def make(data: dict[str, str], **kw: Any) -> FakeRedis:
        srv = FakeRedis(data, **kw)
        servers.append(srv)
        return srv

    yield make
    for s in servers:
        s.close()


def _iso(age_s: float = 0) -> str:
    return (datetime.now(UTC) - timedelta(seconds=age_s)).isoformat().replace("+00:00", "Z")


def test_the_probe_reads_what_redis_holds(
    fake_redis: Callable[..., FakeRedis], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    srv = fake_redis({"heartbeat:db_writer": _iso(3)})
    monkeypatch.setenv("REDIS_URL", srv.url())
    assert healthcheck._main(["heartbeat", "db_writer", "30"]) == 0
    assert "healthy - heartbeat" in capsys.readouterr().out
    assert [c[0] for c in srv.commands] == ["GET"]

    assert healthcheck._main(["heartbeat", "risk_engine", "30"]) == 1      # no such heartbeat
    assert "no heartbeat" in capsys.readouterr().out


def test_a_stale_heartbeat_fails_the_check(fake_redis: Callable[..., FakeRedis], monkeypatch: pytest.MonkeyPatch) -> None:
    srv = fake_redis({"heartbeat:risk_engine": _iso(120)})
    monkeypatch.setenv("REDIS_URL", srv.url())
    assert healthcheck._main(["heartbeat", "risk_engine", "30"]) == 1


def test_password_and_database_of_the_url_are_used(
    fake_redis: Callable[..., FakeRedis], monkeypatch: pytest.MonkeyPatch,
) -> None:
    srv = fake_redis({"heartbeat:vol_engine": _iso(1)}, password="s3cr3t")
    monkeypatch.setenv("REDIS_URL", srv.url(password="s3cr3t", db=2))
    assert healthcheck._main(["heartbeat", "vol_engine", "300"]) == 0
    assert [c[0] for c in srv.commands] == ["AUTH", "SELECT", "GET"]
    monkeypatch.setenv("REDIS_URL", srv.url(password="wrong"))
    assert healthcheck._main(["heartbeat", "vol_engine", "300"]) == 1      # refused, not a crash


def test_the_tick_check_reads_presence_and_ttl(
    fake_redis: Callable[..., FakeRedis], monkeypatch: pytest.MonkeyPatch,
) -> None:
    srv = fake_redis({"heartbeat:market_data": _iso(1), "latest_spot:EURUSD": "1.16"},
                     ttl={"latest_spot:EURUSD": 28})
    monkeypatch.setenv("REDIS_URL", srv.url())
    monkeypatch.setattr("core.market_hours.is_fx_market_open", lambda _now: True)
    assert healthcheck._main(["heartbeat", "market_data", "60", "--tick", "EURUSD", "120"]) == 0
    assert [c[0] for c in srv.commands] == ["GET", "EXISTS", "TTL"]
    del srv.data["latest_spot:EURUSD"]
    assert healthcheck._main(["heartbeat", "market_data", "60", "--tick", "EURUSD", "120"]) == 1


def test_redis_down_or_bad_arguments_never_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                           # nothing listens there
    monkeypatch.setenv("REDIS_URL", f"redis://127.0.0.1:{port}/0")
    assert healthcheck._main(["heartbeat", "db_writer", "30"]) == 1
    assert healthcheck._main(["heartbeat", "db_writer"]) == 2
    assert healthcheck._main(["heartbeat", "db_writer", "soon"]) == 2
    assert healthcheck._main(["heartbeat", "md", "60", "--tock", "EURUSD", "120"]) == 2


def test_the_check_is_a_cheap_process(fake_redis: Callable[..., FakeRedis]) -> None:
    srv = fake_redis({"heartbeat:db_writer": _iso(1)})
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "REDIS_URL": srv.url()}
    cmd = [sys.executable, "-X", "importtime", "-m", "shared.healthcheck", "heartbeat", "db_writer", "30"]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr[-400:]
    imported = {line.rsplit("|", 1)[-1].strip().split(".")[0] for line in r.stderr.splitlines() if "|" in line}
    for heavy in ("redis", "pydantic", "pydantic_settings", "sqlalchemy", "argparse", "bus"):
        assert heavy not in imported, f"the health check imports {heavy}"

    plain = [sys.executable, "-m", "shared.healthcheck", "heartbeat", "db_writer", "30"]
    took = []
    for _ in range(3):
        t0 = time.perf_counter()
        subprocess.run(plain, env=env, capture_output=True, timeout=30)
        took.append(time.perf_counter() - t0)
    print(f"health check process: {min(took):.3f}s")


def test_the_keys_it_reads_are_the_keys_the_engines_write() -> None:
    from bus import keys
    from shared.config import Settings

    assert healthcheck.HEARTBEAT_KEY == keys.HEARTBEAT
    assert healthcheck.LATEST_SPOT_KEY == keys.LATEST_SPOT
    assert healthcheck.TTL_SPOT_S == keys.TTL_SPOT
    assert Settings.model_fields["REDIS_URL"].default == healthcheck.DEFAULT_REDIS_URL
