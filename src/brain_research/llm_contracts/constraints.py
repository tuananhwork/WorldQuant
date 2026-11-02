"""Shared, validator-aligned constraint blocks rendered into LLM prompts.

All numbers are read from ``domain.expression_limits`` (structural limits) or from the active
``EvaluationPolicy`` (metric thresholds); no prompt may carry a literal copy of either.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from brain_research.domain.expression_limits import (
    DENOMINATOR_GUARD_RULE,
    FITNESS_TURNOVER_FLOOR,
    MAX_AST_DEPTH,
    MAX_GROUP_OPERATOR_NESTING,
    MAX_PARALLEL_RANKS,
    MAX_RANK_NESTING,
    MAX_RAW_ADD_OPERATORS,
    NUMERIC_LITERAL_BOUND,
)
from brain_research.domain.platform_checks import (
    MAX_SINGLE_INSTRUMENT_WEIGHT,
    SELF_CORRELATION_LIMIT,
    SELF_CORRELATION_SHARPE_MARGIN,
    SUB_UNIVERSE_SHARPE_FACTOR,
    submission_minima,
)
from brain_research.llm_contracts.base import StrictContractModel

OBJECTIVE_HIERARCHY = (
    "OBJECTIVE HIERARCHY (Strict Priority Order):\n"
    "1. HYPOTHESIS FIDELITY: Every generated expression must directly embody the economic mechanism "
    "and empirical insight provided in the context.\n"
    "2. FASTEXPR VALIDITY: Expressions must satisfy FASTEXPR syntax, operator arity bounds, "
    "and catalog field constraints.\n"
    "3. DECORRELATION: Avoid the forbidden motifs listed in the context and denominators that "
    "saturate (a divisor whose cross-section is nearly constant).\n"
    "4. DIVERSITY: Explore mathematically distinct candidate variations across the batch without "
    "deviating from the core economic mechanism."
)

_POLICY_LABELS: tuple[tuple[str, str, str], ...] = (
    ("min_sharpe", "Sharpe", ">="),
    ("min_fitness", "Fitness", ">="),
    ("max_turnover", "Turnover", "<="),
    ("min_turnover", "Turnover", ">="),
    ("max_concentration", "Max single-asset weight", "<="),
    ("max_self_correlation", "Self-correlation", "<="),
)


class PolicyRequirements(StrictContractModel):
    """Metric thresholds of the active evaluation policy; absent means unconstrained."""

    min_sharpe: float | None = None
    min_fitness: float | None = None
    max_turnover: float | None = None
    min_turnover: float | None = None
    max_concentration: float | None = None
    max_self_correlation: float | None = None

    @classmethod
    def from_policy(cls, policy: Any | None) -> PolicyRequirements | None:
        """Project an ``EvaluationPolicy`` (or compatible object) onto prompt thresholds."""
        if policy is None:
            return None
        values: dict[str, float | None] = {}
        for name in cls.model_fields:
            raw = getattr(policy, name, None)
            values[name] = (
                float(raw)
                if isinstance(raw, (int, float)) and not isinstance(raw, bool)
                else None
            )
        return cls(**values)

    @classmethod
    def resolve(cls, policy: Any | None, settings: Any) -> PolicyRequirements:
        """Prefer the explicit policy; otherwise use the configured evaluation thresholds."""
        explicit = cls.from_policy(policy)
        if explicit is not None and any(
            value is not None for value in explicit.model_dump().values()
        ):
            return explicit
        return (
            cls.from_policy(
                _SettingsView(
                    min_sharpe=getattr(settings, "evaluation_min_sharpe", None),
                    min_fitness=getattr(settings, "evaluation_min_fitness", None),
                    max_turnover=getattr(settings, "evaluation_max_turnover", None),
                    min_turnover=getattr(settings, "evaluation_min_turnover", None),
                )
            )
            or cls()
        )


class _SettingsView:
    """Attribute bag adapting settings fields to policy threshold names."""

    def __init__(self, **values: Any) -> None:
        for name, value in values.items():
            setattr(self, name, value)


class ExpressionConstraints(StrictContractModel):
    """Structural FASTEXPR limits enforced by the preflight validator."""

    max_ast_depth: int = Field(default=MAX_AST_DEPTH, ge=1)
    max_group_nesting: int = Field(default=MAX_GROUP_OPERATOR_NESTING, ge=1)
    max_rank_nesting: int = Field(default=MAX_RANK_NESTING, ge=1)
    max_parallel_ranks: int = Field(default=MAX_PARALLEL_RANKS, ge=1)
    max_raw_adds: int = Field(default=MAX_RAW_ADD_OPERATORS, ge=0)
    numeric_literal_bound: int = Field(default=NUMERIC_LITERAL_BOUND, ge=1)


def render_policy_requirements(policy: PolicyRequirements | None) -> str:
    """Render active policy thresholds plus the Fitness mechanics that depend on them."""
    lines = ["EVALUATION POLICY (active thresholds):"]
    rendered = 0
    if policy is not None:
        for field_name, label, op in _POLICY_LABELS:
            value = getattr(policy, field_name)
            if value is not None:
                lines.append(f"- {label} {op} {value:g}")
                rendered += 1
    if rendered == 0:
        lines.append(
            "- No numeric thresholds supplied; do not assume fixed metric targets."
        )
    lines.append(
        f"- Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, {FITNESS_TURNOVER_FLOOR:g})): "
        f"turnover below {FITNESS_TURNOVER_FLOOR:g} earns no additional Fitness benefit."
    )
    return "\n".join(lines)


def render_expression_constraints(
    constraints: ExpressionConstraints | None = None,
) -> str:
    """Render structural limits that the preflight validator rejects when violated."""
    c = constraints or ExpressionConstraints()
    return (
        "EXPRESSION STRUCTURE LIMITS (rejected by preflight when violated):\n"
        f"- AST depth <= {c.max_ast_depth}.\n"
        f"- Group operators (group_*) nested at most {c.max_group_nesting} levels deep.\n"
        f"- rank nested at most {c.max_rank_nesting} levels; at most {c.max_parallel_ranks} rank "
        "operations per expression.\n"
        f"- At most {c.max_raw_adds} accumulated add operators (denominator offset guards excluded).\n"
        f"- Numeric literals within [0, {c.numeric_literal_bound}].\n"
        "- All operator arguments positional (no keyword '=' arguments). Arithmetic uses prefix "
        "functional operators (add, subtract, multiply, divide) with signatures exactly as listed "
        "in the operator catalog; infix symbols are not accepted in nested expressions."
    )


SEMANTIC_PRINCIPLES = (
    "QUANTITATIVE PRINCIPLES:\n"
    "1. Scale Invariance: extensive accounting, volume and price quantities carry heterogeneous units; "
    "relate them to an appropriate scale anchor before cross-sectional standardization and never "
    "add or subtract operands of different dimension.\n"
    f"2. Denominator safety: {DENOMINATOR_GUARD_RULE}.\n"
    "3. Cadence: align lookback horizons with the reporting frequency of each datafield and the "
    "hypothesis holding horizon; low-frequency disclosures form step functions when used as levels.\n"
    "4. Distribution: combine terms that share a distribution space; multiplying normalized "
    "variables compresses tail breadth, so verify that both portfolio tails stay populated.\n"
    "5. Breadth and concentration: keep weight spread across many instruments on every "
    "trading day; sparse or "
    "event-driven fields reduce the number of instruments that hold weight.\n"
    "6. Direction: underreaction drift and overreaction reversal imply opposite signs; the sign "
    "of the expression must follow the hypothesis direction.\n"
    "7. Group hierarchy: pick a grouping granularity that preserves sub-universe stability for the "
    "coverage of the fields involved.\n"
    "8. Level versus change: a static level of a slowly updating series carries little "
    "time-series information; changes, acceleration or dispersion relative to history are "
    "alternatives when the mechanism supports them.\n"
    "9. Regimes: conditioning on a market regime is permitted when the hypothesis implies the "
    "effect is state dependent; it is never required.\n"
    "10. Size and liquidity: multipliers or transformations tied to company size or liquidity, "
    "in either direction, move weight toward the more or the less liquid names and change "
    "sub-universe performance."
)


def render_platform_checks(
    policy: PolicyRequirements | None = None, delay: int | None = None
) -> str:
    """Render how the platform submission checks are computed (official documentation)."""
    correlation = (
        policy.max_self_correlation
        if policy is not None and policy.max_self_correlation is not None
        else SELF_CORRELATION_LIMIT
    )
    lines = [
        "PLATFORM SUBMISSION CHECKS (how the platform computes them):",
        "- Sub-universe test (LOW_SUB_UNIVERSE_SHARPE): the alpha is re-scored on the next more liquid, smaller universe "
        "(its values outside that universe are dropped, the rest are market-neutralized and "
        "rescaled). It passes when that Sharpe is at least "
        f"{SUB_UNIVERSE_SHARPE_FACTOR:g} * sqrt(sub-universe size / universe size) * the alpha's "
        "own Sharpe, so a gain in overall Sharpe earned in illiquid names raises the bar it "
        "must clear.",
        "- Weight test (CONCENTRATED_WEIGHT): it fails when any instrument carries more than "
        f"{MAX_SINGLE_INSTRUMENT_WEIGHT:.0%} of the weight, and also when too few instruments "
        "hold weight on a significant number of days, for example on days where the inputs "
        "have little coverage.",
        f"- Self-correlation test (SELF_CORRELATION): PnL correlation with the user's submitted alphas must stay "
        f"below {correlation:g}, unless the Sharpe exceeds that of every correlated alpha by at "
        f"least {SELF_CORRELATION_SHARPE_MARGIN:.0%}.",
    ]
    minima = submission_minima(delay) if delay is not None else None
    if minima is not None:
        lines.append(
            f"- Delay-{delay} platform minima: Sharpe above {minima.sharpe:g} and Fitness above "
            f"{minima.fitness:g}."
        )
    return "\n".join(lines)


POLARITY_CONVENTION = (
    "SIMULATOR POLARITY: the backtest allocates long capital to the highest algebraic scores and "
    "short capital to the lowest. Encode the hypothesis direction in the sign of the expression "
    "exactly once."
)


GENERATION_DIVERSITY = (
    "BATCH DIVERSITY: candidates must differ in mathematical structure and economic angle, not "
    "only in lookback values or field substitution. Do not follow a predefined archetype; derive "
    "the formulation from the hypothesis mechanism and the catalog metadata."
)


def render_output_contract(
    fields: str,
) -> str:
    """Describe the exact JSON keys expected back; ``fields`` is a one-line key description."""
    return f"OUTPUT CONTRACT: respond with a single JSON object. {fields}"
