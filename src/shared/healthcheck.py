"""Container healthcheck for the engines, one implementation (#344, OPS-13/14).

Used by every engine Dockerfile ``HEALTHCHECK`` and by the matching
``docker-compose.yml`` blocks, so the two can no longer drift: the image
checks used ``float(ts)`` on an ISO-8601 heartbeat and failed unconditionally
whenever a heartbeat existed; only the compose override worked.

    python -m shared.healthcheck heartbeat <engine> <max_age_s> [--tick SYMBOL MAX_AGE_S]

- ``heartbeat``: ``heartbeat:<engine>`` must exist and be younger than
  ``max_age_s`` (ISO-8601 as written by ``bus.publisher.set_heartbeat``; a
  bare epoch float is accepted too).
- ``--tick``: during FX market hours the engine must also have produced data:
  ``latest_spot:<SYMBOL>`` must be present (it carries a 30 s TTL, so presence
  is freshness) or, when ``MAX_AGE_S`` is given and the value cannot be aged,
  the key's remaining TTL must show it was written within ``MAX_AGE_S``.
  Outside market hours only the heartbeat counts (weekend-aware).

Exit 0 = healthy, 1 = unhealthy, with one line of reason on stdout so
``docker inspect`` shows why.

**Standard library only, on purpose.** Docker starts this as a NEW Python
process on every check. It used to import the Redis client and the settings
classes: about half a second of CPU each time, every 15 to 60 seconds, in
five containers. Measured on prod on 2026-12-01 that was the largest single
consumer of the host: the db-writer, which writes some 850 rows an hour,
used 7.4 % of a core, all of it this check; the whole host sat above its
CPU allowance day and night and AWS billed the difference. The check now
speaks to Redis over a plain socket (three commands) and imports nothing
outside the standard library and ``core.market_hours``.
"""
from __future__ import annotations

import os
import socket
import sys
from datetime import UTC, datetime
from urllib.parse import unquote, urlparse

HEARTBEAT_KEY = "heartbeat:{engine_name}"      # bus.keys.HEARTBEAT
LATEST_SPOT_KEY = "latest_spot:{symbol}"       # bus.keys.LATEST_SPOT
TTL_SPOT_S = 30                                # bus.keys.TTL_SPOT
DEFAULT_REDIS_URL = "redis://localhost:6379/0"  # shared.config.Settings.REDIS_URL


class RedisProbe:
    """The three Redis commands the check needs (GET, EXISTS, TTL), over a
    socket. Not a client: no pooling, no pub/sub, one short-lived connection."""

    def __init__(self, url: str, timeout: float = 3.0) -> None:
        u = urlparse(url)
        if u.scheme not in ("redis", ""):
            raise ValueError(f"unsupported REDIS_URL scheme {u.scheme!r}")
        self._sock = socket.create_connection((u.hostname or "localhost", u.port or 6379), timeout=timeout)
        self._buf = b""
        if u.password:
            user = unquote(u.username) if u.username else None
            self.command("AUTH", *([user] if user else []), unquote(u.password))
        db = (u.path or "").lstrip("/")
        if db and db != "0":
            self.command("SELECT", db)

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass

    def command(self, *args: str) -> str | int | None:
        parts = [f"*{len(args)}\r\n".encode()]
        for a in args:
            raw = str(a).encode()
            parts.append(f"${len(raw)}\r\n".encode() + raw + b"\r\n")
        self._sock.sendall(b"".join(parts))
        return self._reply()

    def _line(self) -> bytes:
        while b"\r\n" not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("redis closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\r\n", 1)
        return line

    def _reply(self) -> str | int | None:
        line = self._line()
        kind, rest = line[:1], line[1:]
        if kind == b"+":
            return rest.decode()
        if kind == b"-":
            raise RuntimeError(f"redis error: {rest.decode(errors='replace')}")
        if kind == b":":
            return int(rest)
        if kind == b"$":
            n = int(rest)
            if n < 0:
                return None
            while len(self._buf) < n + 2:
                chunk = self._sock.recv(4096)
                if not chunk:
                    raise ConnectionError("redis closed the connection")
                self._buf += chunk
            data, self._buf = self._buf[:n], self._buf[n + 2:]
            return data.decode(errors="replace")
        raise RuntimeError(f"unexpected redis reply {line[:40]!r}")


def parse_heartbeat(raw: str | bytes | None) -> datetime | None:
    """ISO-8601 (``...Z`` or offset) or epoch seconds -> aware datetime; None if unusable."""
    if raw is None:
        return None
    text = raw.decode() if isinstance(raw, bytes) else str(raw)
    text = text.strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        pass
    try:
        return datetime.fromtimestamp(float(text), tz=UTC)
    except (ValueError, OverflowError, OSError):
        return None


def evaluate(
    *,
    heartbeat_raw: str | bytes | None,
    now: datetime,
    max_age_s: float,
    market_open: bool = False,
    tick_required: bool = False,
    tick_present: bool | None = None,
    tick_ttl_s: int | None = None,
    tick_key_ttl_s: int | None = None,
    tick_max_age_s: float | None = None,
) -> tuple[bool, str]:
    """Pure decision: (healthy, reason). Tested without Redis."""
    hb = parse_heartbeat(heartbeat_raw)
    if hb is None:
        return False, "no heartbeat"
    age = (now - hb).total_seconds()
    if age >= max_age_s:
        return False, f"heartbeat stale ({age:.0f}s >= {max_age_s:.0f}s)"
    if tick_required and market_open:
        if not tick_present:
            return False, f"heartbeat ok ({age:.0f}s) but no tick during market hours"
        # The tick key has a TTL; if we know both the configured TTL and the
        # remaining TTL, the write age is their difference.
        if (
            tick_max_age_s is not None
            and tick_ttl_s is not None
            and tick_key_ttl_s is not None
            and tick_key_ttl_s >= 0
        ):
            tick_age = tick_ttl_s - tick_key_ttl_s
            if tick_age > tick_max_age_s:
                return False, f"tick stale ({tick_age}s > {tick_max_age_s:.0f}s)"
        return True, f"heartbeat {age:.0f}s, tick fresh"
    return True, f"heartbeat {age:.0f}s"


def _main(argv: list[str]) -> int:
    """``heartbeat <engine> <max_age_s> [--tick SYMBOL MAX_AGE_S]``. Parsed by
    hand: even argparse is an import the check does not need."""
    usage = "usage: python -m shared.healthcheck heartbeat <engine> <max_age_s> [--tick SYMBOL MAX_AGE_S]"
    if len(argv) not in (3, 6) or argv[0] != "heartbeat" or (len(argv) == 6 and argv[3] != "--tick"):
        print(usage, file=sys.stderr)
        return 2
    try:
        engine, max_age_s = argv[1], float(argv[2])
        tick = (argv[4], float(argv[5])) if len(argv) == 6 else None
    except ValueError:
        print(usage, file=sys.stderr)
        return 2

    from core.market_hours import is_fx_market_open  # pure, standard library only

    now = datetime.now(UTC)
    try:
        probe = RedisProbe(os.environ.get("REDIS_URL") or DEFAULT_REDIS_URL)
    except (OSError, ValueError, RuntimeError) as e:
        print(f"{engine}: UNHEALTHY - redis unreachable ({type(e).__name__})")
        return 1
    try:
        heartbeat_raw = probe.command("GET", HEARTBEAT_KEY.format(engine_name=engine))
        tick_kwargs: dict[str, object] = {}
        if tick is not None:
            symbol, tick_max = tick
            tick_key = LATEST_SPOT_KEY.format(symbol=symbol)
            tick_kwargs = {
                "tick_required": True,
                "market_open": is_fx_market_open(now),
                "tick_present": bool(probe.command("EXISTS", tick_key)),
                "tick_ttl_s": TTL_SPOT_S,
                "tick_key_ttl_s": int(probe.command("TTL", tick_key) or 0),
                "tick_max_age_s": tick_max,
            }
    except (OSError, RuntimeError) as e:
        print(f"{engine}: UNHEALTHY - redis read failed ({type(e).__name__})")
        return 1
    finally:
        probe.close()

    healthy, reason = evaluate(
        heartbeat_raw=heartbeat_raw if isinstance(heartbeat_raw, str) else None,
        now=now, max_age_s=max_age_s, **tick_kwargs,  # type: ignore[arg-type]
    )
    print(f"{engine}: {'healthy' if healthy else 'UNHEALTHY'} - {reason}")
    return 0 if healthy else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(_main(sys.argv[1:]))
