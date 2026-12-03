"""One module per economic-events data source.

Each module exports a single class implementing
:class:`api.orchestration.events.sources.base.EventSource`. All six are
written, tested (``tests/unit/api/orchestration/events``) and registered in
``api.main``:

    fred.py        FRED /releases/dates       (US, official releases; needs an API key,
                                               kept in a 24 h Redis cache, never in Postgres)
    ecb.py         ECB Governing Council      (EU, rate decisions)
    boe.py         Bank of England MPC        (GB, rate decisions)
    fomc.py        Fed FOMC calendar          (US, meetings)
    eurostat.py    Eurostat release calendar  (EU, HICP / GDP)
    ons.py         ONS release calendar       (GB, CPI / GDP)

Not written, and not planned: a BLS fallback for the US releases. FRED covers
them; when FRED is down its cache serves the last 24 hours.
"""
