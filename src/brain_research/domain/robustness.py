"""Robustness and portfolio evaluation hooks and anti-overfitting metrics.

Provides explicit contracts, parameter perturbation AST analyzers,
Deflated Sharpe Ratio (DSR) anti-overfitting calculations, decay/neutralization
testing, and multi-evidence synthesis.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import Field

from brain_research.config import Settings
from brain_research.domain.alpha import EVENT_TYPE_FIELDS, ExpressionCompiler
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.ledger import (
    GlobalExperimentLedger,
    LedgerEntry,
    TrialAccountingPolicy,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment, Experiment
from brain_research.domain.models_core import StrictModel, utc_now
from brain_research.domain.portfolio import PortfolioEvaluator
from brain_research.domain.portfolio_correlation import CapabilityStatus
from brain_research.domain.portfolio_fit import (
    LocalPortfolioNoveltyHook,
    PortfolioAssessment,
    PortfolioNoveltyCheck,
)
from brain_research.domain.robustness_analysis import (
    DeflatedSharpeCalculator,
    RobustnessEvidence,
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
    _RobustnessAnalysis,
)


class RobustnessSpec(StrictModel):
    """Specification for a robustness evaluation run."""

    test_type: RobustnessTestType
    candidate_id: str = Field(min_length=1, max_length=128)
    base_expression: str = Field(min_length=1, max_length=16_384)
    parameters: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


def check_cross_correlation_decorrelation(
    candidate_pnl: list[float],
    submitted_alphas: dict[str, list[float]] | list[Any] | Any = None,
    threshold: float | None = None,
    settings: Settings | None = None,
) -> tuple[bool, float, str | None, list[str]]:
    """Cross-Correlation Decorrelation Guard against Submitted Alphas.
    Flags any candidate with correlation > threshold against existing submitted alphas.
    Returns tuple of (is_pass, max_correlation, correlated_alpha_id, rejection_reasons).
    """
    from brain_research.domain.correlation_proxy import LocalCorrelationProxy

    eff_threshold = (
        threshold
        if threshold is not None
        else (settings.evaluation_max_correlation if settings is not None else 0.70)
    )
    proxy = LocalCorrelationProxy()
    if isinstance(submitted_alphas, dict):
        proxy.os_pnl = submitted_alphas
    elif submitted_alphas is not None:
        if hasattr(submitted_alphas, "list_submitted"):
            proxy.load_os_pnl_from_submission_store(submitted_alphas)
        else:
            proxy.load_os_pnl_from_records(submitted_alphas)

    is_pass, max_corr, corr_id = proxy.check_candidate_correlation(
        candidate_pnl, threshold=eff_threshold, settings=settings
    )
    rejection_reasons: list[str] = []
    if not is_pass:
        rejection_reasons.append(
            f"SELF_CORRELATION_EXCEEDED: correlation {max_corr:.3f} > {eff_threshold:.2f} against submitted alpha {corr_id or 'UNKNOWN'}"
        )
    return is_pass, max_corr, corr_id, rejection_reasons


class RobustnessAnalyzer:
    """Synthesizes evidence from multiple robustness test variants and computes DSR.

    Enforces the rule: an alpha is NEVER declared ROBUST from a single test.
    Requires multi-evidence across configurations with pass rate >= 75%
    and DSR >= 0.85.
    """

    def check_decorrelation(
        self,
        candidate_pnl: list[float],
        submitted_alphas: dict[str, list[float]] | list[Any] | Any = None,
        threshold: float | None = None,
        settings: Settings | None = None,
    ) -> tuple[bool, float, str | None, list[str]]:
        """Check correlation of candidate returns/signals against existing submitted alphas."""
        return check_cross_correlation_decorrelation(
            candidate_pnl=candidate_pnl,
            submitted_alphas=submitted_alphas,
            threshold=threshold,
            settings=settings,
        )

    def analyze(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType,
        experiments: list[CandidateExperiment] | list[Experiment] | Any,
        total_trials: int = 1,
        all_trial_sharpes: list[float] | None = None,
        base_sharpe: float | None = None,
        max_drop_tolerance: float = 0.30,
        min_configurations: int = 2,
        min_pass_rate: float = 0.75,
        ledger: GlobalExperimentLedger | Sequence[LedgerEntry] | None = None,
        trial_policy: TrialAccountingPolicy | None = None,
        scope_run_id: str | None = None,
    ) -> RobustnessReport:
        return _RobustnessAnalysis(self).run(
            candidate_id=candidate_id,
            base_expression=base_expression,
            test_type=test_type,
            experiments=experiments,
            total_trials=total_trials,
            all_trial_sharpes=all_trial_sharpes,
            base_sharpe=base_sharpe,
            max_drop_tolerance=max_drop_tolerance,
            min_configurations=min_configurations,
            min_pass_rate=min_pass_rate,
            ledger=ledger,
            trial_policy=trial_policy,
            scope_run_id=scope_run_id,
        )


def derive_compatible_smoothing_operators(
    catalog: BrainCatalog,
    operator: str | Sequence[str] | None = None,
    context: dict[str, Any] | None = None,
) -> list[str]:
    """Derive compatible smoothing/decay operators from catalog and context.

    Preserves explicit caller choices while avoiding hardcoded creative priors.
    """
    if operator is not None:
        if isinstance(operator, str):
            return [operator]
        return [op for op in operator if op]

    eff_context = context or {}
    ctx_op = (
        eff_context.get("smoothing_operator")
        or eff_context.get("decay_operator")
        or eff_context.get("operator")
    )
    if ctx_op:
        if isinstance(ctx_op, str):
            if ctx_op in catalog.operator_map:
                return [ctx_op]
        elif isinstance(ctx_op, Sequence) and not isinstance(ctx_op, (str, bytes)):
            matched = [op for op in ctx_op if op in catalog.operator_map]
            if matched:
                return matched

    # Catalog metadata and explicit context are the only sources of selection.
    # 2. Generic smoothing/decay operators in catalog
    for op in catalog.operators:
        if op.min_args <= 2 <= op.max_args:
            cat_text = str(op.category or "").lower()
            name_text = op.name.lower()
            desc_text = str(op.description or "").lower()
            if "time" in cat_text or "ts_" in name_text:
                if any(
                    k in name_text or k in desc_text
                    for k in ("decay", "mean", "smooth", "average")
                ):
                    return [op.name]

    raise ValueError("no catalog-supported smoothing operator is available")


def derive_compatible_group_operators(
    catalog: BrainCatalog,
    operator: str | Sequence[str] | None = None,
    context: dict[str, Any] | None = None,
) -> list[str]:
    """Derive compatible group neutralization/demorphing operators from catalog and context."""
    if operator is not None:
        if isinstance(operator, str):
            return [operator]
        return [op for op in operator if op]

    eff_context = context or {}
    ctx_op = (
        eff_context.get("neutralization_operator")
        or eff_context.get("group_operator")
        or eff_context.get("operator")
    )
    if ctx_op:
        if isinstance(ctx_op, str):
            if ctx_op in catalog.operator_map:
                return [ctx_op]
        elif isinstance(ctx_op, Sequence) and not isinstance(ctx_op, (str, bytes)):
            matched = [op for op in ctx_op if op in catalog.operator_map]
            if matched:
                return matched

    # 2. Generic group operators in catalog
    for op in catalog.operators:
        if op.min_args <= 2 <= op.max_args:
            cat_text = str(op.category or "").lower()
            name_text = op.name.lower()
            if name_text.startswith("group_") or "group" in cat_text:
                return [op.name]

    return ["group_neutralize"]


def derive_compatible_group_fields(
    catalog: BrainCatalog,
    groups: Sequence[str] | str | None = None,
    context: dict[str, Any] | None = None,
) -> list[str]:
    """Derive compatible group classification fields from catalog and context.

    Preserves explicit caller choices while prioritizing active catalog group fields
    over static creative priors.
    """
    if groups is not None:
        if isinstance(groups, str):
            candidate_groups = [groups]
        else:
            candidate_groups = list(groups)

        return [g for g in candidate_groups if g]

    eff_context = context or {}

    # Check explicit group fields in context
    ctx_groups = eff_context.get("groups") or eff_context.get("group_fields")
    if ctx_groups:
        if isinstance(ctx_groups, str):
            ctx_groups = [ctx_groups]
        matched = [g for g in ctx_groups if g in catalog.field_names]
        if matched:
            return matched

    ctx_single = eff_context.get("group") or eff_context.get("group_field")
    if ctx_single and isinstance(ctx_single, str) and ctx_single in catalog.field_names:
        return [ctx_single]

    # Check neutralization in context or settings
    neut = eff_context.get("neutralization")
    if not neut and isinstance(eff_context.get("settings"), dict):
        neut = eff_context["settings"].get("neutralization")
    prioritized_neut: str | None = None
    if isinstance(neut, str):
        neut_lower = neut.strip().lower()
        if neut_lower in catalog.field_names:
            prioritized_neut = neut_lower

    catalog_groups = sorted(
        field.name
        for field in catalog.fields
        if (field.data_type or "").lower() in {"group", "classification"}
    )
    if catalog_groups:
        if prioritized_neut and prioritized_neut in catalog_groups:
            return [prioritized_neut] + [
                g for g in catalog_groups if g != prioritized_neut
            ]
        return catalog_groups

    if prioritized_neut:
        return [prioritized_neut]

    # Discover group fields from catalog metadata
    discovered: list[str] = []
    for field in catalog.fields:
        if field.name in EVENT_TYPE_FIELDS or getattr(field, "is_event", False):
            continue
        cat_lower = str(getattr(field, "category", "") or "").lower()
        role_lower = str(getattr(field, "field_role", "") or "").lower()
        dt_lower = str(getattr(field, "data_type", "") or "").lower()
        if (
            dt_lower == "group"
            or cat_lower in ("group", "grouping", "classification", "classifier")
            or role_lower in ("group", "classifier")
            or field.name.startswith("group_")
        ):
            if field.name not in discovered:
                discovered.append(field.name)

    if discovered:
        return discovered

    return ["subindustry", "sector", "industry"]


def derive_compatible_windows(
    catalog: BrainCatalog,
    candidate: AlphaCandidate | None = None,
    windows: Sequence[int] | None = None,
    context: dict[str, Any] | None = None,
) -> list[int]:
    """Derive compatible lookback windows for time-series smoothing."""
    if windows is not None:
        return [int(w) for w in windows if int(w) > 0]

    eff_context = context or {}
    ctx_win = (
        eff_context.get("windows")
        or eff_context.get("decay_windows")
        or eff_context.get("smoothing_windows")
    )
    if ctx_win:
        return [int(w) for w in ctx_win if int(w) > 0]

    # Check candidate expression for field-level supported_horizons
    if candidate is not None:
        field_names = catalog.field_names
        candidate_fields = [f for f in field_names if f in candidate.expression]
        for fname in candidate_fields:
            field_obj = next((f for f in catalog.fields if f.name == fname), None)
            if field_obj and field_obj.supported_horizons:
                valid_horizons = [h for h in field_obj.supported_horizons if h > 0]
                if valid_horizons:
                    return sorted(valid_horizons)[:4]

    raise ValueError("no catalog-supported positive robustness horizon is available")


class RobustnessSuite:
    """Generates structured robustness candidate variants."""

    def __init__(
        self,
        catalog: BrainCatalog,
        context: dict[str, Any] | None = None,
    ) -> None:
        self.catalog = catalog
        self.compiler = ExpressionCompiler(catalog)
        self.context = dict(context) if context else {}

    def derive_compatible_smoothing_operators(
        self,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[str]:
        return derive_compatible_smoothing_operators(
            catalog=self.catalog,
            operator=operator,
            context={**self.context, **(context or {})},
        )

    def derive_compatible_group_operators(
        self,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[str]:
        return derive_compatible_group_operators(
            catalog=self.catalog,
            operator=operator,
            context={**self.context, **(context or {})},
        )

    def derive_compatible_group_fields(
        self,
        groups: Sequence[str] | str | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[str]:
        return derive_compatible_group_fields(
            catalog=self.catalog,
            groups=groups,
            context={**self.context, **(context or {})},
        )

    def derive_compatible_windows(
        self,
        candidate: AlphaCandidate | None = None,
        windows: Sequence[int] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[int]:
        return derive_compatible_windows(
            catalog=self.catalog,
            candidate=candidate,
            windows=windows,
            context={**self.context, **(context or {})},
        )

    def generate_smoothing_variants(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] | None = None,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Generate time-series smoothing variations for decay/smoothing robustness testing.

        Derives compatible smoothing operators and windows from catalog and context
        while preserving explicit caller choices and robustness safety semantics.
        """
        eff_context = {**self.context, **(context or {})}
        operators = self.derive_compatible_smoothing_operators(
            operator=operator, context=eff_context
        )
        eff_windows = self.derive_compatible_windows(
            candidate=candidate, windows=windows, context=eff_context
        )

        variants: list[AlphaCandidate] = []
        for op in operators:
            for window in eff_windows:
                expr = f"{op}({candidate.expression}, {window})"
                val = self.compiler.validate(expr)
                if val.valid:
                    op_tag = (
                        "decay" if op == "ts_decay_linear" else op.removeprefix("ts_")
                    )
                    cid = (
                        f"{candidate.candidate_id}-decay-{window}"
                        if op == "ts_decay_linear"
                        else f"{candidate.candidate_id}-decay-{op_tag}-{window}"
                    )
                    ltag = (
                        f"decay-{window}"
                        if op == "ts_decay_linear"
                        else f"decay-{op_tag}-{window}"
                    )
                    compiled = self.compiler.compile(
                        candidate_id=cid,
                        expression=val.normalized_expression,
                        lineage=[
                            *candidate.lineage,
                            candidate.candidate_id,
                            ltag,
                        ],
                    )
                    variants.append(compiled)
        return variants

    def generate_decay_variants(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] | None = None,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Generate time-series decay variations for decay robustness testing."""
        eff_context = {**self.context, **(context or {})}
        if (
            "decay_operator" not in eff_context
            and "smoothing_operator" not in eff_context
        ):
            eff_context["decay_operator"] = "ts_decay_linear"
        return self.generate_smoothing_variants(
            candidate=candidate,
            windows=windows,
            operator=operator,
            context=eff_context,
        )

    def generate_neutralization_variants(
        self,
        candidate: AlphaCandidate,
        groups: Sequence[str] | str | None = None,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Generate group neutralization variations.

        Derives compatible group classification fields and operators from catalog
        and context while preserving explicit caller choices and robustness safety semantics.
        """
        eff_context = {**self.context, **(context or {})}
        operators = self.derive_compatible_group_operators(
            operator=operator, context=eff_context
        )
        eff_groups = self.derive_compatible_group_fields(
            groups=groups, context=eff_context
        )

        variants: list[AlphaCandidate] = []
        for op in operators:
            for group in eff_groups:
                if (
                    op == "group_neutralize"
                    and group.upper()
                    == str(eff_context.get("neutralization", "SUBINDUSTRY")).upper()
                ):
                    continue
                expr = f"{op}({candidate.expression}, {group})"
                val = self.compiler.validate(expr)
                if val.valid:
                    op_tag = (
                        "neut"
                        if op == "group_neutralize"
                        else f"neut-{op.removeprefix('group_')}"
                    )
                    cid = (
                        f"{candidate.candidate_id}-neut-{group}"
                        if op == "group_neutralize"
                        else f"{candidate.candidate_id}-{op_tag}-{group}"
                    )
                    ltag = (
                        f"neut-{group}"
                        if op == "group_neutralize"
                        else f"{op_tag}-{group}"
                    )
                    compiled = self.compiler.compile(
                        candidate_id=cid,
                        expression=val.normalized_expression,
                        lineage=[
                            *candidate.lineage,
                            candidate.candidate_id,
                            ltag,
                        ],
                    )
                    variants.append(compiled)
        return variants

    def generate_parameter_perturbations(
        self,
        candidate: AlphaCandidate,
        perturbation_factors: Sequence[float] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Perturb integer constant lookbacks and numeric parameters."""
        eff_context = {**self.context, **(context or {})}
        factors = (
            perturbation_factors
            if perturbation_factors is not None
            else eff_context.get("perturbation_factors", (0.8, 1.2))
        )
        expr = candidate.expression
        # Find all integer parameters in expression
        matches = list(re.finditer(r"\b(\d+)\b", expr))
        if not matches:
            return []

        variants: list[AlphaCandidate] = []
        for match in matches:
            orig_val = int(match.group(1))
            if orig_val <= 1:
                continue
            for factor in factors:
                new_val = max(2, int(round(orig_val * factor)))
                if new_val == orig_val:
                    continue
                start, end = match.span(1)
                new_expr = expr[:start] + str(new_val) + expr[end:]
                val = self.compiler.validate(new_expr)
                if val.valid:
                    compiled = self.compiler.compile(
                        candidate_id=f"{candidate.candidate_id}-p-{orig_val}to{new_val}",
                        expression=val.normalized_expression,
                        lineage=[
                            *candidate.lineage,
                            candidate.candidate_id,
                            f"perturb-{orig_val}-{new_val}",
                        ],
                    )
                    variants.append(compiled)

        return variants


__all__ = [
    "CapabilityStatus",
    "DeflatedSharpeCalculator",
    "LocalPortfolioNoveltyHook",
    "PortfolioAssessment",
    "PortfolioEvaluator",
    "PortfolioNoveltyCheck",
    "RobustnessAnalyzer",
    "RobustnessEvidence",
    "RobustnessReport",
    "RobustnessSpec",
    "RobustnessStatus",
    "RobustnessSuite",
    "RobustnessTestType",
    "derive_compatible_group_fields",
    "derive_compatible_group_operators",
    "derive_compatible_smoothing_operators",
    "derive_compatible_windows",
]
