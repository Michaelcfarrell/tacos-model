# TACoS Scaling Model — Specification

## Purpose

A pure computation module that projects total revenue, revenue decomposition, and
advertising efficiency as Total Advertising Cost of Sale (TACoS) scales from a known
baseline to one or more target levels. Lives under the Advertising section of Polaris.

This document is the source of truth for the math. The implementation must match it
exactly; the golden-value tests in `test_core.py` enforce that.

---

## Inputs

| Field | Type | Constraints | Notes |
|---|---|---|---|
| `base_revenue` | float | > 0 | Total gross revenue at the baseline TACoS |
| `base_tacos` | float | 0 < x < 1 | Baseline TACoS (e.g. 0.30) |
| `nb_roas` | float | >= 0 | Non-branded ROAS at baseline spend |
| `branded_roas` | float | >= 0 | Branded ROAS at baseline spend |
| `nb_share` | float | 0 < x <= 1 | Non-branded share of total ad spend |
| `km_multiple` | float | > 0 | Diminishing-returns severity. Km = km_multiple x baseline NB spend. Default 2.0 |
| `halo_rate` | float | >= 0 | Organic lift per 100% increase in NB spend. Default 0.03 |
| `target_tacos_levels` | list[float] | each 0 < x < 1 | One or more target TACoS levels to project |

---

## Core assumptions (fixed model behavior)

1. **Branded spend is held constant in absolute dollars** across all TACoS targets.
   It does not scale. All incremental spend is routed to non-branded.
2. **Branded ad revenue is non-incremental** — it is treated as cannibalizing branded
   organic sales, so branded ad revenue stays fixed at its baseline value and does not
   contribute incremental topline as TACoS scales.
3. **Non-branded ad revenue follows a Michaelis-Menten saturation curve**, calibrated
   so the curve reproduces `nb_roas` exactly at baseline NB spend.
4. **Organic revenue receives a small halo** proportional to the increase in NB spend.

---

## Formulas

### Baseline decomposition

```
base_spend     = base_tacos * base_revenue
base_nb_spend  = nb_share * base_spend
base_b_spend   = (1 - nb_share) * base_spend

base_nb_ad_rev = nb_roas * base_nb_spend
base_b_ad_rev  = branded_roas * base_b_spend
base_organic   = base_revenue - base_nb_ad_rev - base_b_ad_rev
```

### Michaelis-Menten calibration

The non-branded ad revenue as a function of NB spend S:

```
nb_ad_rev(S) = Vmax * S / (Km + S)
```

Calibrated so that at S = base_nb_spend, nb_ad_rev / S = nb_roas:

```
Km   = km_multiple * base_nb_spend
Vmax = nb_roas * (Km + base_nb_spend)
```

Interpretation: Km is the NB spend level at which non-branded ad revenue reaches half
of its theoretical ceiling (Vmax). A higher km_multiple => milder diminishing returns
(more headroom). A lower km_multiple => the account is closer to saturation.

### Scaling to a target TACoS

Because TACoS is a percentage of total revenue and total revenue itself changes with
spend, each target is solved iteratively to equilibrium:

```
R = base_revenue                      # initial guess
repeat up to 200 times:
    total_spend = target_tacos * R
    nb_spend    = total_spend - base_b_spend     # branded fixed
    if nb_spend <= 0: break (see edge cases)
    nb_ad_rev   = Vmax * nb_spend / (Km + nb_spend)
    organic     = base_organic * (1 + halo_rate * (nb_spend / base_nb_spend - 1))
    R_new       = organic + nb_ad_rev + base_b_ad_rev
    if |R_new - R| < 0.5: R = R_new; break
    R = 0.5 * R + 0.5 * R_new          # damped fixed-point iteration
```

The damping factor of 0.5 is part of the spec — it guarantees stable convergence and
is what the golden values were generated with. Do not change it without regenerating
the golden values.

### Outputs (per target level)

```
total_revenue     = R
total_spend       = target_tacos * R
nb_spend          = total_spend - base_b_spend
b_spend           = base_b_spend
nb_ad_rev         = Vmax * nb_spend / (Km + nb_spend)
b_ad_rev          = base_b_ad_rev
organic           = base_organic * (1 + halo_rate * (nb_spend / base_nb_spend - 1))
nb_roas_actual    = nb_ad_rev / nb_spend
incremental_spend = total_spend - base_spend
incremental_rev   = R - base_revenue
incremental_roas  = incremental_rev / incremental_spend   (None when incremental_spend == 0)
```

When a target level equals the baseline TACoS, return the baseline decomposition
directly with `incremental_*` set to 0 / None.

---

## Edge cases (must be handled explicitly)

1. **Target TACoS below the branded-spend floor.** If `target_tacos * R <= base_b_spend`,
   non-branded spend is zero or negative — the target is infeasible because branded
   spend alone already exceeds the budget. Raise a clear, typed error
   (e.g. `InfeasibleTargetError`) naming the offending level rather than returning NaN.

2. **Negative implied organic.** If `base_organic < 0`, the supplied ROAS values and
   spend split over-attribute revenue (ad-attributed revenue exceeds total revenue).
   Raise a validation error at construction time; do not silently model negative organic.

3. **Sub-breakeven NB ROAS (nb_roas < 1).** This is VALID and must be supported — it
   occurred in real use (Prime Day case, nb_roas = 0.9). The model should compute
   normally; the consumer is responsible for interpreting sub-1.0 incremental ROAS.

4. **halo_rate = 0.** Valid — organic stays flat. No special handling beyond the formula.

5. **Single target equal to baseline.** Return baseline with zero incrementals.

6. **Convergence failure.** If the loop exhausts 200 iterations without meeting the
   tolerance, that is acceptable (the damped iteration is numerically stable for valid
   inputs), but the implementation may optionally flag non-convergence in the result.

---

## Golden values (Prime Day calibration)

Inputs: `base_revenue=861313, base_tacos=0.30, nb_roas=0.9, branded_roas=4.5,
nb_share=0.8, km_multiple=2.0, halo_rate=0.03`

Baseline (30%):
- total_revenue = 861313.0
- total_spend   = 258393.9
- nb_spend      = 206715.12
- b_spend       = 51678.78
- nb_ad_rev     = 186043.608
- b_ad_rev      = 232554.51
- organic       = 442714.882
- nb_roas_actual = 0.9

Target 40%:
- total_revenue    ~ 925291.83
- total_spend      ~ 370116.73
- nb_spend         ~ 318437.95
- nb_ad_rev        ~ 242844.32
- organic          ~ 449893.07
- nb_roas_actual   ~ 0.76261
- incremental_rev  ~ 63978.83
- incremental_spend ~ 111722.83
- incremental_roas ~ 0.57266

Tests assert these to a tolerance of 1e-2 (dollar fields) / 1e-5 (ratios).

---

## What this module does NOT do

- No seasonality or day-of-week effects.
- No competitor dynamics or category-level demand modeling.
- No SKU/ASIN-level mix; operates at account level only.
- No Subscribe & Save reorder modeling.
- It is a spend-efficiency model, not a demand forecast.

---

## Integration notes (interface layer — out of scope for the core)

- The core (`core.py`, `schemas.py`) must have zero framework/I-O dependencies so it can
  be called from an API endpoint, a Slack/AIVA command, a CLI, or a slide generator.
- The Polaris Advertising view supplies `base_revenue` and the ROAS/share inputs (likely
  pre-filled from the selected brand + date range), exposes `km_multiple` and `halo_rate`
  as the two tunable controls (matching the artifact sliders), and renders the per-target
  results as metric cards + a decomposition bar + an NB ROAS decay curve.
