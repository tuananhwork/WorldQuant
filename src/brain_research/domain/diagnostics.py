"""Mathematical Fitness Diagnostics Domain Module (ADR-216).

Flow Map:
  [Simulation Metrics: Sharpe, Fitness, Turnover, Returns]
                            │
                            ▼
      compute_fitness_mathematical_diagnostic()
                            │
      ┌─────────────────────┼─────────────────────┐
      ▼                     ▼                     ▼
[RETURN_DEFICIT]     [TURNOVER_CHURN]         [HEALTHY]
(TO <= 18%, R < R_req)  (TO > 25%, TO > TO_max)  (Fit >= 1.0, Sh >= 1.25)
      │                     │                     │
      ▼                     ▼                     ▼
[Exact R_req Target]  [Exact TO_max Limit]   [Signal Valid]
[Cấm Tăng Decay]      [Yêu Cầu Nén TO]
                            │
                            ▼
              MathematicalDiagnosticContext
"""

from __future__ import annotations

from enum import StrEnum

from brain_research.domain.models_core import StrictModel
from brain_research.domain.policy_thresholds import resolve_policy_thresholds


class FitnessBottleneckType(StrEnum):
    """Categorization of quantitative bottleneck preventing Fitness >= target."""

    RETURN_DEFICIT = "RETURN_DEFICIT"
    TURNOVER_CHURN = "TURNOVER_CHURN"
    DUAL_DEFICIT = "DUAL_DEFICIT"
    BALANCED_NEAR_PASS = "BALANCED_NEAR_PASS"
    HEALTHY = "HEALTHY"


class MathematicalDiagnosticContext(StrictModel):
    """Immutable DTO containing exact mathematical diagnostics for Fitness tradeoffs."""

    bottleneck: FitnessBottleneckType
    sharpe: float
    fitness: float
    turnover: float
    returns: float
    target_fitness: float
    target_sharpe: float
    required_returns: float
    return_deficit: float
    max_tolerable_turnover: float
    turnover_excess: float
    directive_title: str
    mathematical_directive: str


def _classify_fitness_bottleneck(
    *,
    sharpe: float,
    fitness: float,
    target_fitness: float,
    target_sharpe: float,
    safe_to: float,
    safe_ret: float,
    req_returns: float,
    ret_deficit: float,
    max_to: float,
    to_excess: float,
) -> tuple[FitnessBottleneckType, str, str]:
    """Classify the Fitness bottleneck and render its directive text."""
    is_healthy = fitness >= target_fitness and sharpe >= target_sharpe
    if is_healthy:
        b_type = FitnessBottleneckType.HEALTHY
        title = "QUALIFIED_FITNESS_AND_SHARPE"
        directive = (
            f"SIGNAL OPERATING WITHIN TARGET PARAMETERS: Observed Sharpe ({sharpe:.2f}) and "
            f"Fitness ({fitness:.2f}) meet or exceed policy requirements. Maintain core factor structure."
        )
    elif fitness >= target_fitness and sharpe < target_sharpe:
        b_type = FitnessBottleneckType.BALANCED_NEAR_PASS
        title = "NEAR_PASS_SHARPE_FINE_TUNING"
        directive = (
            f"QUANTITATIVE DIAGNOSTIC (NEAR PASS SHARPE): Observed Fitness ({fitness:.2f}) meets or exceeds policy requirement "
            f"(>= {target_fitness:.2f}) and Turnover ({safe_to * 100:.1f}%) is optimal. Sharpe ({sharpe:.2f}) is within near-pass "
            f"range of target ({target_sharpe:.2f}); the Sharpe shortfall is {target_sharpe - sharpe:.2f}. "
            "PRESERVE the core factor formula structure; do NOT restructure."
        )
    elif safe_to <= 0.18 and ret_deficit > 0:
        # Turnover is already controlled/optimal. Increasing decay further suppresses return magnitude.
        b_type = FitnessBottleneckType.RETURN_DEFICIT
        title = "RETURN_DEFICIT_TURNOVER_CONTROLLED"
        directive = (
            f"QUANTITATIVE DIAGNOSTIC (RETURN DEFICIT): Observed Turnover ({safe_to * 100:.1f}%) is controlled "
            f"(<= 18%), but Annualized Return ({safe_ret * 100:.1f}%) is below the required {req_returns * 100:.1f}% "
            f"needed to achieve Target Fitness >= {target_fitness:.2f} at current Sharpe ({sharpe:.2f}). "
            f"Trade-off analysis: Lower turnover tends to be accompanied by lower return magnitude. "
            f"Annualized Returns must rise from {safe_ret * 100:.1f}% to >= {req_returns * 100:.1f}%."
        )
    elif safe_to > 0.20 and to_excess > 0:
        if safe_ret < 0.04:
            b_type = FitnessBottleneckType.DUAL_DEFICIT
            title = "DUAL_RETURN_AND_TURNOVER_DEFICIT"
            directive = (
                f"QUANTITATIVE DIAGNOSTIC (DUAL DEFICIT): Both Annualized Return ({safe_ret * 100:.1f}%) "
                f"and Turnover ({safe_to * 100:.1f}% vs maximum {max_to * 100:.1f}%) are sub-optimal."
            )
        else:
            b_type = FitnessBottleneckType.TURNOVER_CHURN
            title = "EXCESS_TURNOVER_CHURN"
            directive = (
                f"QUANTITATIVE DIAGNOSTIC (TURNOVER CHURN): Observed Annualized Return ({safe_ret * 100:.1f}%) is healthy, "
                f"but Turnover ({safe_to * 100:.1f}%) excessively dampens Fitness via the square root denominator. "
                f"Reaching Target Fitness >= {target_fitness:.2f} requires turnover below "
                f"{max_to * 100:.1f}% at the observed return level."
            )
    else:
        b_type = FitnessBottleneckType.BALANCED_NEAR_PASS
        title = "NEAR_PASS_FINE_TUNING"
        directive = (
            f"QUANTITATIVE DIAGNOSTIC (NEAR PASS): Observed Sharpe ({sharpe:.2f}) and Fitness ({fitness:.2f}) "
            f"are within near-pass tolerances. Required Annualized Return is {req_returns * 100:.1f}% "
            f"against the observed {safe_ret * 100:.1f}%; the turnover ceiling is {max_to * 100:.1f}% "
            f"against the observed {safe_to * 100:.1f}%."
        )
    return b_type, title, directive


def compute_fitness_mathematical_diagnostic(
    sharpe: float,
    fitness: float,
    turnover: float,
    returns: float,
    *,
    target_fitness: float | None = None,
    target_sharpe: float | None = None,
) -> MathematicalDiagnosticContext:
    """Compute analytical target requirements for WorldQuant Brain Fitness mechanics (ADR-216).

    WorldQuant Brain defines:
        Fitness = Sharpe * sqrt(|Returns| / max(Turnover, 0.125))

    Solving for required Annualized Return:
        R_req = (Target_Fitness^2 * max(Turnover, 0.125)) / max(Sharpe, 0.01)^2

    Solving for maximum tolerable Turnover:
        TO_max = (Sharpe^2 * max(|Returns|, 0.001)) / Target_Fitness^2
    """
    thresholds = resolve_policy_thresholds()
    target_fitness = (
        thresholds.min_fitness if target_fitness is None else target_fitness
    )
    target_sharpe = thresholds.min_sharpe if target_sharpe is None else target_sharpe
    safe_sharpe = max(float(sharpe), 0.01)
    safe_to = max(float(turnover), 0.001)
    effective_to = max(safe_to, 0.125)
    safe_ret = max(float(returns), 0.0)

    # 1. Exact analytical calculations
    req_returns = (target_fitness**2 * effective_to) / (safe_sharpe**2)
    ret_deficit = max(req_returns - safe_ret, 0.0)

    max_to = (safe_sharpe**2 * max(safe_ret, 0.001)) / (target_fitness**2)
    to_excess = max(safe_to - max_to, 0.0)

    b_type, title, directive = _classify_fitness_bottleneck(
        sharpe=sharpe,
        fitness=fitness,
        target_fitness=target_fitness,
        target_sharpe=target_sharpe,
        safe_to=safe_to,
        safe_ret=safe_ret,
        req_returns=req_returns,
        ret_deficit=ret_deficit,
        max_to=max_to,
        to_excess=to_excess,
    )

    return MathematicalDiagnosticContext(
        bottleneck=b_type,
        sharpe=sharpe,
        fitness=fitness,
        turnover=turnover,
        returns=returns,
        target_fitness=target_fitness,
        target_sharpe=target_sharpe,
        required_returns=round(req_returns, 4),
        return_deficit=round(ret_deficit, 4),
        max_tolerable_turnover=round(max_to, 4),
        turnover_excess=round(to_excess, 4),
        directive_title=title,
        mathematical_directive=directive,
    )
