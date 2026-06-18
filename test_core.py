"""Tests for the TACoS scaling model core.

Run with:  pytest test_core.py -v

Golden values were generated from the Prime Day calibration documented in
MODEL_SPEC.md. They lock the math so future refactors can't silently drift.
"""

import math

import pytest

from core import (
    TacosInput,
    InvalidInputError,
    InfeasibleTargetError,
    solve_scenario,
    run_model,
)


# --- Shared fixture: the Prime Day calibration ---

PRIME_DAY = dict(
    base_revenue=861313.0,
    base_tacos=0.30,
    nb_roas=0.9,
    branded_roas=4.5,
    nb_share=0.8,
    km_multiple=2.0,
    halo_rate=0.03,
)


@pytest.fixture
def prime_day_input():
    return TacosInput(**PRIME_DAY)


# --- Golden value tests ---

def test_baseline_decomposition(prime_day_input):
    r = solve_scenario(prime_day_input, 0.30)
    assert r.total_revenue == pytest.approx(861313.0, abs=1e-2)
    assert r.total_spend == pytest.approx(258393.9, abs=1e-2)
    assert r.nb_spend == pytest.approx(206715.12, abs=1e-2)
    assert r.b_spend == pytest.approx(51678.78, abs=1e-2)
    assert r.nb_ad_rev == pytest.approx(186043.608, abs=1e-2)
    assert r.b_ad_rev == pytest.approx(232554.51, abs=1e-2)
    assert r.organic == pytest.approx(442714.882, abs=1e-2)
    assert r.nb_roas_actual == pytest.approx(0.9, abs=1e-9)
    assert r.incremental_rev == 0.0
    assert r.incremental_spend == 0.0
    assert r.incremental_roas is None


def test_scaled_target_40pct(prime_day_input):
    r = solve_scenario(prime_day_input, 0.40)
    assert r.total_revenue == pytest.approx(925291.83, abs=1e-2)
    assert r.total_spend == pytest.approx(370116.73, abs=1e-2)
    assert r.nb_spend == pytest.approx(318437.95, abs=1e-2)
    assert r.nb_ad_rev == pytest.approx(242844.32, abs=1e-2)
    assert r.organic == pytest.approx(449893.07, abs=1e-2)
    assert r.nb_roas_actual == pytest.approx(0.76261, abs=1e-5)
    assert r.incremental_rev == pytest.approx(63978.83, abs=1e-2)
    assert r.incremental_spend == pytest.approx(111722.83, abs=1e-2)
    assert r.incremental_roas == pytest.approx(0.57266, abs=1e-5)
    assert r.converged


def test_branded_spend_held_constant(prime_day_input):
    base = solve_scenario(prime_day_input, 0.30)
    scaled = solve_scenario(prime_day_input, 0.40)
    assert scaled.b_spend == pytest.approx(base.b_spend, abs=1e-6)
    assert scaled.b_ad_rev == pytest.approx(base.b_ad_rev, abs=1e-6)


def test_calibration_reproduces_nb_roas_at_baseline(prime_day_input):
    # By construction, the MM curve must return exactly nb_roas at baseline NB spend.
    r = solve_scenario(prime_day_input, 0.30)
    assert r.nb_ad_rev / r.nb_spend == pytest.approx(PRIME_DAY["nb_roas"], abs=1e-9)


# --- Monotonicity / directional sanity ---

def test_nb_roas_decays_as_tacos_rises(prime_day_input):
    roas_levels = [solve_scenario(prime_day_input, t).nb_roas_actual
                   for t in (0.30, 0.35, 0.40)]
    assert roas_levels[0] > roas_levels[1] > roas_levels[2]


def test_higher_km_means_milder_decay():
    severe = TacosInput(**{**PRIME_DAY, "km_multiple": 0.5})
    mild = TacosInput(**{**PRIME_DAY, "km_multiple": 5.0})
    severe_roas = solve_scenario(severe, 0.40).nb_roas_actual
    mild_roas = solve_scenario(mild, 0.40).nb_roas_actual
    assert mild_roas > severe_roas


def test_revenue_increases_with_tacos(prime_day_input):
    revs = [solve_scenario(prime_day_input, t).total_revenue
            for t in (0.30, 0.35, 0.40)]
    assert revs[0] < revs[1] < revs[2]


# --- Edge cases ---

def test_sub_breakeven_nb_roas_is_valid():
    # nb_roas = 0.9 < 1.0 is the real Prime Day case; must compute normally.
    inp = TacosInput(**PRIME_DAY)
    r = solve_scenario(inp, 0.40)
    assert r.incremental_roas is not None
    assert r.incremental_roas < 1.0  # economically underwater, but a valid number


def test_halo_zero_keeps_organic_flat():
    inp = TacosInput(**{**PRIME_DAY, "halo_rate": 0.0})
    base = solve_scenario(inp, 0.30)
    scaled = solve_scenario(inp, 0.40)
    assert scaled.organic == pytest.approx(base.organic, abs=1e-6)


def test_positive_halo_lifts_organic():
    inp = TacosInput(**PRIME_DAY)
    base = solve_scenario(inp, 0.30)
    scaled = solve_scenario(inp, 0.40)
    assert scaled.organic > base.organic


def test_negative_implied_organic_rejected():
    # branded_roas absurdly high so ad-attributed revenue exceeds total revenue.
    with pytest.raises(InvalidInputError, match="organic"):
        TacosInput(**{**PRIME_DAY, "branded_roas": 100.0, "nb_roas": 50.0})


def test_infeasible_target_below_branded_floor():
    # Construct a case where branded spend alone exceeds a low target budget.
    inp = TacosInput(
        base_revenue=1_000_000.0,
        base_tacos=0.30,
        nb_roas=2.0,
        branded_roas=3.0,   # low enough to keep implied organic positive
        nb_share=0.2,       # 80% of spend is branded -> high fixed branded floor
    )
    # base_b_spend = 0.8 * 0.30 * 1e6 = 240,000. A 0.20 target -> budget 200,000 < floor.
    # Implied organic = 1e6 * (1 - 0.06*2.0 - 0.24*3.0) = 160,000 > 0, so construction passes.
    with pytest.raises(InfeasibleTargetError):
        solve_scenario(inp, 0.20)


def test_target_out_of_range_rejected(prime_day_input):
    with pytest.raises(InvalidInputError):
        solve_scenario(prime_day_input, 1.5)
    with pytest.raises(InvalidInputError):
        solve_scenario(prime_day_input, 0.0)


# --- Input validation ---

@pytest.mark.parametrize("bad", [
    {"base_revenue": 0},
    {"base_revenue": -100},
    {"base_tacos": 0},
    {"base_tacos": 1},
    {"nb_roas": -1},
    {"branded_roas": -1},
    {"nb_share": 0},
    {"nb_share": 1.5},
    {"km_multiple": 0},
    {"km_multiple": -2},
    {"halo_rate": -0.1},
])
def test_invalid_inputs_rejected(bad):
    with pytest.raises(InvalidInputError):
        TacosInput(**{**PRIME_DAY, **bad})


# --- Multi-target runner ---

def test_run_model_preserves_order(prime_day_input):
    results = run_model(prime_day_input, [0.30, 0.35, 0.40])
    assert [round(r.target_tacos, 2) for r in results] == [0.30, 0.35, 0.40]


def test_run_model_single_baseline(prime_day_input):
    results = run_model(prime_day_input, [0.30])
    assert len(results) == 1
    assert results[0].incremental_roas is None


# --- Convergence ---

def test_all_results_converge(prime_day_input):
    for t in (0.31, 0.33, 0.35, 0.37, 0.40):
        assert solve_scenario(prime_day_input, t).converged


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
