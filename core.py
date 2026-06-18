"""Pure TACoS scaling model.

No I/O, no framework dependencies. Safe to call from an API endpoint, a CLI,
an AIVA/Slack command, or a slide generator. See MODEL_SPEC.md for the math.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

__all__ = [
    "TacosInput",
    "ScenarioResult",
    "TacosModelError",
    "InvalidInputError",
    "InfeasibleTargetError",
    "solve_scenario",
    "run_model",
]

_BASELINE_TOL = 1e-9
_CONVERGENCE_TOL = 0.5
_MAX_ITERS = 200
_DAMPING = 0.5


class TacosModelError(Exception):
    """Base class for all model errors."""


class InvalidInputError(TacosModelError):
    """Raised when inputs violate the model's constraints."""


class InfeasibleTargetError(TacosModelError):
    """Raised when a target TACoS implies non-positive non-branded spend.

    This happens when branded spend (held fixed) already meets or exceeds the
    total budget implied by the target TACoS.
    """


@dataclass(frozen=True)
class TacosInput:
    """Validated inputs for the TACoS scaling model.

    Validation runs in __post_init__ so an invalid object can never exist.
    """

    base_revenue: float
    base_tacos: float
    nb_roas: float
    branded_roas: float
    nb_share: float
    km_multiple: float = 2.0
    halo_rate: float = 0.03

    def __post_init__(self) -> None:
        if self.base_revenue <= 0:
            raise InvalidInputError("base_revenue must be > 0")
        if not (0 < self.base_tacos < 1):
            raise InvalidInputError("base_tacos must be between 0 and 1 (exclusive)")
        if self.nb_roas < 0:
            raise InvalidInputError("nb_roas must be >= 0")
        if self.branded_roas < 0:
            raise InvalidInputError("branded_roas must be >= 0")
        if not (0 < self.nb_share <= 1):
            raise InvalidInputError("nb_share must be in (0, 1]")
        if self.km_multiple <= 0:
            raise InvalidInputError("km_multiple must be > 0")
        if self.halo_rate < 0:
            raise InvalidInputError("halo_rate must be >= 0")

        # Guard against ROAS/share combinations that over-attribute revenue.
        if self.base_organic < 0:
            raise InvalidInputError(
                "Implied organic revenue is negative: the supplied ROAS values and "
                "spend split attribute more revenue to ads than total revenue. "
                f"(base_organic={self.base_organic:.2f}) Check nb_roas, branded_roas, "
                "nb_share, and base_tacos."
            )

    # --- Derived baseline quantities (computed once, reused everywhere) ---

    @property
    def base_spend(self) -> float:
        return self.base_tacos * self.base_revenue

    @property
    def base_nb_spend(self) -> float:
        return self.nb_share * self.base_spend

    @property
    def base_b_spend(self) -> float:
        return (1.0 - self.nb_share) * self.base_spend

    @property
    def base_nb_ad_rev(self) -> float:
        return self.nb_roas * self.base_nb_spend

    @property
    def base_b_ad_rev(self) -> float:
        return self.branded_roas * self.base_b_spend

    @property
    def base_organic(self) -> float:
        return self.base_revenue - self.base_nb_ad_rev - self.base_b_ad_rev

    @property
    def km(self) -> float:
        return self.km_multiple * self.base_nb_spend

    @property
    def vmax(self) -> float:
        # Calibrated so nb_ad_rev(base_nb_spend) / base_nb_spend == nb_roas exactly.
        return self.nb_roas * (self.km + self.base_nb_spend)


@dataclass(frozen=True)
class ScenarioResult:
    """Output for a single target TACoS level."""

    target_tacos: float
    total_revenue: float
    total_spend: float
    nb_spend: float
    b_spend: float
    nb_ad_rev: float
    b_ad_rev: float
    organic: float
    nb_roas_actual: float
    incremental_spend: float
    incremental_rev: float
    incremental_roas: Optional[float]
    converged: bool = True


def _nb_ad_revenue(nb_spend: float, vmax: float, km: float) -> float:
    """Michaelis-Menten saturation curve for non-branded ad revenue."""
    return vmax * nb_spend / (km + nb_spend)


def solve_scenario(inp: TacosInput, target_tacos: float) -> ScenarioResult:
    """Solve the model for a single target TACoS level.

    Raises:
        InvalidInputError: if target_tacos is out of range.
        InfeasibleTargetError: if branded spend alone exceeds the target budget.
    """
    if not (0 < target_tacos < 1):
        raise InvalidInputError("target_tacos must be between 0 and 1 (exclusive)")

    # Baseline target: return decomposition directly, zero incrementals.
    if abs(target_tacos - inp.base_tacos) < _BASELINE_TOL:
        return ScenarioResult(
            target_tacos=target_tacos,
            total_revenue=inp.base_revenue,
            total_spend=inp.base_spend,
            nb_spend=inp.base_nb_spend,
            b_spend=inp.base_b_spend,
            nb_ad_rev=inp.base_nb_ad_rev,
            b_ad_rev=inp.base_b_ad_rev,
            organic=inp.base_organic,
            nb_roas_actual=inp.nb_roas,
            incremental_spend=0.0,
            incremental_rev=0.0,
            incremental_roas=None,
            converged=True,
        )

    vmax, km = inp.vmax, inp.km
    base_b_spend = inp.base_b_spend
    base_organic = inp.base_organic
    base_nb_spend = inp.base_nb_spend
    base_b_ad_rev = inp.base_b_ad_rev

    # Feasibility check at the baseline revenue guess. Because branded spend is
    # fixed, if target budget <= branded spend the non-branded allocation is
    # non-positive and the target is infeasible.
    if target_tacos * inp.base_revenue <= base_b_spend:
        raise InfeasibleTargetError(
            f"target_tacos={target_tacos:.4f} implies a total budget at or below the "
            f"fixed branded spend (${base_b_spend:,.0f}); no non-branded budget remains."
        )

    # Damped fixed-point iteration to equilibrium.
    r = inp.base_revenue
    converged = False
    for _ in range(_MAX_ITERS):
        total_spend = target_tacos * r
        nb_spend = total_spend - base_b_spend
        if nb_spend <= 0:
            raise InfeasibleTargetError(
                f"target_tacos={target_tacos:.4f} drove non-branded spend non-positive "
                "during iteration; target is infeasible for these inputs."
            )
        nb_ad_rev = _nb_ad_revenue(nb_spend, vmax, km)
        organic = base_organic * (1.0 + inp.halo_rate * (nb_spend / base_nb_spend - 1.0))
        r_new = organic + nb_ad_rev + base_b_ad_rev
        if abs(r_new - r) < _CONVERGENCE_TOL:
            r = r_new
            converged = True
            break
        r = _DAMPING * r + (1.0 - _DAMPING) * r_new

    # Final quantities at the converged revenue.
    total_spend = target_tacos * r
    nb_spend = total_spend - base_b_spend
    nb_ad_rev = _nb_ad_revenue(nb_spend, vmax, km)
    organic = base_organic * (1.0 + inp.halo_rate * (nb_spend / base_nb_spend - 1.0))
    incremental_spend = total_spend - inp.base_spend
    incremental_rev = r - inp.base_revenue
    incremental_roas = (
        incremental_rev / incremental_spend if incremental_spend != 0 else None
    )

    return ScenarioResult(
        target_tacos=target_tacos,
        total_revenue=r,
        total_spend=total_spend,
        nb_spend=nb_spend,
        b_spend=base_b_spend,
        nb_ad_rev=nb_ad_rev,
        b_ad_rev=base_b_ad_rev,
        organic=organic,
        nb_roas_actual=nb_ad_rev / nb_spend,
        incremental_spend=incremental_spend,
        incremental_rev=incremental_rev,
        incremental_roas=incremental_roas,
        converged=converged,
    )


def run_model(inp: TacosInput, target_tacos_levels: list[float]) -> list[ScenarioResult]:
    """Solve the model across multiple target TACoS levels.

    Targets are returned in the order supplied. Infeasible targets raise rather
    than being silently skipped, so the caller can decide how to surface them.
    """
    return [solve_scenario(inp, t) for t in target_tacos_levels]
