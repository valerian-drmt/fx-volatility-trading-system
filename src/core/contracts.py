"""Per-symbol contract metadata (multiplier, exchange…) + IB localSymbol parsing.

Single source of truth used by execution-engine, risk-engine and the API
serialisation layer. Adding a new tradable symbol = one entry here, no
migration needed.

For a fully-pro setup one would persist this metadata via
``ib.qualifyContractsAsync`` at engine startup ; this static map is
sufficient for the current EURUSD-focused product.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

# IB ``contract.multiplier`` for each symbol the system can hold.
# - "EUR" : standard EUR FX future + FOP options (CME, multiplier 125 000)
# - "M6E" : mini EUR FX future (CME, multiplier 12 500)
_MULTIPLIERS: dict[str, float] = {
    "EUR": 125_000.0,
    "M6E":  12_500.0,
}

DEFAULT_MULTIPLIER = 125_000.0


def multiplier_for(symbol: str | None) -> float:
    """Return the contract multiplier for ``symbol``.

    Falls back to ``DEFAULT_MULTIPLIER`` if the symbol is unknown — better
    to expose a 10x error visible in the dashboard than to silently drop
    the row.
    """
    if not symbol:
        return DEFAULT_MULTIPLIER
    return _MULTIPLIERS.get(symbol, DEFAULT_MULTIPLIER)


_FUT_MONTH_LETTERS = "FGHJKMNQUVXZ"  # IB convention Jan→Dec
_OPT_RE = re.compile(r"^EUU([FGHJKMNQUVXZ])(\d) ([CP])(\d{4})$")
_FUT_RE = re.compile(r"^(M6E|6E)([FGHJKMNQUVXZ])(\d)$")

# Canonical ``instrument_type`` values — NOT the IB ``secType`` strings
# ("FUT"/"FOP"/...). Compare against these constants so the literal can
# never drift again (cf. the risk-engine "FUT" vs "FUTURE" bug).
InstrumentType = Literal["FUTURE", "OPTION", "SPOT"]
INSTRUMENT_FUTURE: Final = "FUTURE"
INSTRUMENT_OPTION: Final = "OPTION"
INSTRUMENT_SPOT: Final = "SPOT"
# Delta-one instruments: P&L and delta are linear in the underlying, every
# other greek is zero. A spot FX position is priced like a future of
# multiplier 1 (#460).
LINEAR_INSTRUMENTS: Final = frozenset({INSTRUMENT_FUTURE, INSTRUMENT_SPOT})
SPOT_MULTIPLIER: Final = 1.0
# IB localSymbol of a spot FX (CASH) position: "EUR.USD".
_SPOT_RE = re.compile(r"^(EUR)\.(USD)$")


def is_linear(instrument_type: str | None) -> bool:
    return instrument_type in LINEAR_INSTRUMENTS


def is_cash_symbol(local_symbol: str | None) -> bool:
    """True for an IB spot FX (CASH) local symbol, e.g. ``EUR.USD``."""
    return bool(local_symbol) and _SPOT_RE.match(local_symbol or "") is not None


@dataclass(frozen=True)
class ContractSpec:
    """Decoded view of an IB ``localSymbol``. ``maturity`` is intentionally
    NOT here — the DB ``positions`` table keeps it as a typed ``date`` column
    (cleaner for SQL queries than reparsing month-letter every time)."""
    symbol: str            # "EUR" or "M6E"
    instrument_type: str   # "FUTURE", "OPTION" or "SPOT"
    multiplier: float
    strike: float | None
    option_type: str | None  # "CALL" / "PUT" / None


def parse_local_symbol(ls: str | None) -> ContractSpec | None:
    """Decode the IB ``localSymbol`` into a :class:`ContractSpec`.

    Recognises the contract codes the system actually trades :
      - ``6E<M><Y>``    : standard EUR FX future on CME (multiplier 125 000).
      - ``M6E<M><Y>``   : Micro EUR FX future (multiplier 12 500).
      - ``EUU<M><Y> <C|P><strike×1000>`` : FOP option on EUR (multiplier 125 000).
      - ``EUR.USD``     : spot FX (IB secType CASH), quantity in EUR, multiplier 1.

    Returns None for unrecognised codes — caller handles fallback.
    """
    if not ls:
        return None
    m = _OPT_RE.match(ls)
    if m:
        right, strike_int = m.group(3), m.group(4)
        return ContractSpec(
            symbol="EUR",
            instrument_type=INSTRUMENT_OPTION,
            multiplier=multiplier_for("EUR"),
            strike=int(strike_int) / 1000.0,
            option_type="CALL" if right == "C" else "PUT",
        )
    m = _FUT_RE.match(ls)
    if m:
        cls = m.group(1)
        symbol = "EUR" if cls == "6E" else "M6E"
        return ContractSpec(
            symbol=symbol,
            instrument_type=INSTRUMENT_FUTURE,
            multiplier=multiplier_for(symbol),
            strike=None,
            option_type=None,
        )
    m = _SPOT_RE.match(ls)
    if m:
        return ContractSpec(
            symbol=m.group(1),
            instrument_type=INSTRUMENT_SPOT,
            multiplier=SPOT_MULTIPLIER,
            strike=None,
            option_type=None,
        )
    return None


def build_ib_local_symbol(
    contract_type: str | None,
    expiry: date | None,
    strike: float | None,
    symbol: str | None = "EUR",
) -> str | None:
    """Construct the IB ``localSymbol`` a leg WILL trade, from its contract fields —
    the inverse of :func:`parse_local_symbol`. Lets the UI show a not-yet-filled
    leg's contract (e.g. ``EUUV6 C1160``) BEFORE IB stamps ``ib_local_symbol`` on
    the first fill. Returns None when the fields are insufficient.

    Note: the calibrated strike may round to a slightly different IB tick than what
    IB ultimately picks, so this is a best-effort DISPLAY symbol; the authoritative
    value is still the one stamped on fill.
    """
    if expiry is None:
        return None
    try:
        month_letter = _FUT_MONTH_LETTERS[expiry.month - 1]
        year_digit = str(expiry.year)[-1]
    except (AttributeError, IndexError):
        return None
    ct = (contract_type or "").lower()
    if ct == "future":
        cls = "M6E" if symbol == "M6E" else "6E"
        return f"{cls}{month_letter}{year_digit}"
    if ct in ("call", "put") and strike:
        right = "C" if ct == "call" else "P"
        return f"EUU{month_letter}{year_digit} {right}{round(float(strike) * 1000):04d}"
    return None


def order_multiplier(contract_type: str | None, contract_symbol: str | None) -> float:
    """Price point -> USD for one unit of a booked leg (``trade_order``):
    1 for spot, the listed multiplier for futures and options on futures."""
    if (contract_type or "").lower() == "spot":
        return SPOT_MULTIPLIER
    return multiplier_for(contract_symbol)


_MONTH_CODE_RE = re.compile(r"^(?:EUU|M6E|6E)([FGHJKMNQUVXZ])(\d)")


def contract_month_end(local_symbol: str | None, today: date) -> date | None:
    """Last calendar day of the contract month coded in an IB localSymbol
    (``EUUZ6 P1075`` -> 2026-12-31). An UPPER bound on the expiry: every EUR
    future and option on it stops trading inside its contract month, so a
    contract is certainly dead after this date. Used only when the listed
    expiry is unknown (#463). The year digit resolves to the year nearest
    ``today``."""
    m = _MONTH_CODE_RE.match(local_symbol or "")
    if not m:
        return None
    month = _FUT_MONTH_LETTERS.index(m.group(1)) + 1
    digit = int(m.group(2))
    year = min(
        (y for y in range(today.year - 5, today.year + 5) if y % 10 == digit),
        key=lambda y: abs(y - today.year),
    )
    first_next = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return date.fromordinal(first_next.toordinal() - 1)


def _third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return date.fromordinal(first.toordinal() + (2 - first.weekday()) % 7 + 14)


def rule_expiry(local_symbol: str | None, today: date) -> date | None:
    """The last trading day CME's contract rules give for an IB localSymbol:

    * ``6E`` / ``M6E`` futures: two business days before the third Wednesday
      of the contract month (``6EH7`` -> Monday 2027-03-15);
    * ``EUU`` monthly options: two Fridays before that Wednesday
      (``EUUZ6`` -> 2026-12-04, ``EUUX6`` -> 2026-11-06).

    Exchange holidays are not modelled, so the date can be one business day
    late or early around one; the caller only acts on it for a contract the
    broker no longer holds. Checked against the expiries IB reports for the
    contracts held on 2026-11-12."""
    end = contract_month_end(local_symbol, today)
    if end is None:
        return None
    wed = _third_wednesday(end.year, end.month)
    if (local_symbol or "").startswith("EUU"):
        return date.fromordinal(wed.toordinal() - 12)   # the Friday of the week before the previous one
    return date.fromordinal(wed.toordinal() - 2)        # Monday


def contract_expiry(local_symbol: str | None, listed: date | None, today: date) -> date | None:
    """The listed expiry when the broker told us, else the one the contract
    rules give. The month end used to stand in here, which kept an option
    expired on the 6th "open" in the book until the 1st of the next month."""
    return listed if listed is not None else rule_expiry(local_symbol, today)
