"""Tests for ``core.vol.ssvi`` — surface-level SSVI fit (Gatheral-Jacquier 2014).

Resurrected from ``tests/old/sandbox_r9/test_ssvi.py`` (git 14175622~1),
extended with an explicit calendar no-arbitrage (total-variance
monotonicity) check and a flag-consistency check.
"""
from __future__ import annotations

import numpy as np
import pytest

from core.vol.ssvi import fit_ssvi, ssvi_curve_for_tenor, ssvi_iv, ssvi_total_variance

pytestmark = pytest.mark.unit


def _synthetic_surface(forward: float = 1.17) -> tuple[list[tuple[float, float, float]], dict[float, float]]:
    """Generate observations from known SSVI parameters for a recovery test."""
    # Use gamma=0.5, rho=-0.2 so that 2γ=1.0 ≥ 1-ρ²=0.96 (calendar-arb free).
    eta_true, gamma_true, rho_true = 1.2, 0.5, -0.2
    tenors_years = [1 / 12, 3 / 12, 6 / 12]
    atm_by_T = {T: 0.06 + 0.002 * idx for idx, T in enumerate(tenors_years)}
    observations: list[tuple[float, float, float]] = []
    for T, atm_iv in atm_by_T.items():
        for k in (-0.05, -0.02, 0.0, 0.02, 0.05):
            strike = forward * np.exp(k)
            iv = ssvi_iv(np.array([k]), T, atm_iv, eta_true, gamma_true, rho_true)[0]
            observations.append((T, float(strike), float(iv)))
    return observations, atm_by_T


def test_ssvi_recovers_known_parameters() -> None:
    obs, atm = _synthetic_surface()
    fitted = fit_ssvi(obs, forward=1.17, atm_iv_by_tenor_years=atm)
    assert fitted is not None
    assert fitted["eta"] == pytest.approx(1.2, abs=0.5)
    assert fitted["gamma"] == pytest.approx(0.5, abs=0.2)
    assert fitted["rho"] == pytest.approx(-0.2, abs=0.3)
    assert fitted["rmse_fit"] < 0.01


def test_ssvi_returns_none_on_insufficient_observations() -> None:
    # Fewer than 5 observations.
    obs = [(1 / 12, 1.17, 0.06), (1 / 12, 1.18, 0.065)]
    assert fit_ssvi(obs, forward=1.17, atm_iv_by_tenor_years={1 / 12: 0.06}) is None


def test_ssvi_reports_calendar_arb_free_flag() -> None:
    obs, atm = _synthetic_surface()
    fitted = fit_ssvi(obs, forward=1.17, atm_iv_by_tenor_years=atm)
    assert fitted is not None
    # Our bounds enforce gamma ≥ 0.05 ; for modest |rho| this is calendar-free.
    assert fitted["calendar_arb_free"] is True


def test_ssvi_curve_returns_requested_points() -> None:
    curve = ssvi_curve_for_tenor(
        forward=1.17, tenor_years=1 / 12, atm_iv=0.06,
        eta=1.2, gamma=0.3, rho=-0.2, n_points=25,
    )
    assert len(curve) == 25
    assert all(p["strike"] > 0 and p["iv_pct"] > 0 for p in curve)


# ── new coverage (2026-07 remediation) ────────────────────────────────


def test_ssvi_calendar_total_variance_monotone_in_theta() -> None:
    """No calendar arbitrage ⇔ total variance non-decreasing in T at fixed k.

    Fit the synthetic surface, then evaluate ``w(k, θ(T))`` on an increasing
    θ grid built from a 1M→6M non-decreasing ATM term structure and assert
    monotonicity at every fixed log-moneyness.
    """
    obs, atm = _synthetic_surface()
    fitted = fit_ssvi(obs, forward=1.17, atm_iv_by_tenor_years=atm)
    assert fitted is not None
    eta, gamma, rho = fitted["eta"], fitted["gamma"], fitted["rho"]

    tenors = np.arange(1, 7) / 12.0                 # 1M .. 6M
    atm_ts = 0.06 + 0.002 * np.arange(6)            # non-decreasing ATM vols
    theta = atm_ts * atm_ts * tenors                # increasing total ATM variance

    for k in (-0.05, -0.02, 0.0, 0.02, 0.05):
        w = ssvi_total_variance(np.full_like(theta, k), theta, eta, gamma, rho)
        assert np.all(np.diff(w) >= -1e-10), f"calendar arb at k={k}: w={w}"


def test_ssvi_calendar_flag_matches_condition_on_returned_params() -> None:
    """``calendar_arb_free`` must equal ``2γ ≥ 1 − ρ²`` recomputed from the
    returned params — the fit's bounds keep the result in the safe region,
    and the flag must faithfully report the condition (not be hardcoded).
    """
    obs, atm = _synthetic_surface()
    fitted = fit_ssvi(obs, forward=1.17, atm_iv_by_tenor_years=atm)
    assert fitted is not None
    gamma, rho = fitted["gamma"], fitted["rho"]
    condition = (2.0 * gamma) >= (1.0 - rho * rho) - 1e-6
    assert fitted["calendar_arb_free"] is bool(condition)


def test_the_atm_vol_is_matched_with_a_tolerance_and_never_replaced_by_a_wing() -> None:
    """Audit 02, QM-05: an exact float lookup fell back to the observation's
    own vol, so a key one ulp away changed the fit without a word."""
    import numpy as np

    from core.vol.ssvi import fit_ssvi

    forward = 1.10
    tenors = {30 / 365: 0.080, 90 / 365: 0.085, 180 / 365: 0.090}
    obs = [
        (T, forward * m, atm + 0.01 * abs(m - 1.0) * 10)
        for T, atm in tenors.items() for m in (0.97, 0.985, 1.0, 1.015, 1.03)
    ]
    exact = fit_ssvi(obs, forward=forward, atm_iv_by_tenor_years=dict(tenors))
    drifted = fit_ssvi(obs, forward=forward, atm_iv_by_tenor_years={
        float(np.nextafter(T, 1.0)): iv for T, iv in tenors.items()
    })
    assert exact is not None and drifted is not None
    assert {k: exact[k] for k in ("eta", "gamma", "rho")} == {k: drifted[k] for k in ("eta", "gamma", "rho")}

    # A slice with no ATM vol is left out; with too few left there is no fit.
    assert fit_ssvi(obs, forward=forward, atm_iv_by_tenor_years={1.0: 0.09}) is None
