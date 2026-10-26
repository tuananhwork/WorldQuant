"""Diagnostic formatting, prior feedback synthesis, prompt compliance linting, and remediation feedback."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import Any

from brain_research.application.context_compiler import compress_correlation_feedback
from brain_research.domain.field_roles import GROUP_FIELDS_WITH_CURRENCY
from brain_research.domain.memory_items import RelevantMemoryItem
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.policy_thresholds import resolve_policy_thresholds

logger = logging.getLogger(__name__)


def _extract_experiment_details(exp: Any) -> tuple[str, Any, Any, list[str]]:
    """Extract expression, simulation, evaluation, and rejection reasons safely."""
    if isinstance(exp, dict):
        cand = exp.get("candidate", {})
        if isinstance(cand, dict):
            expr = cand.get("expression", "")
        else:
            expr = getattr(cand, "expression", str(exp.get("expression", "")))
        sim = exp.get("simulation")
        eval_dec = exp.get("evaluation")
        reasons = list(exp.get("rejection_reasons", []))
    else:
        cand = getattr(exp, "candidate", None) or getattr(exp, "alpha", None)
        if cand is not None:
            expr = getattr(cand, "expression", str(cand))
        else:
            expr = getattr(exp, "expression", str(exp))
        sim = getattr(exp, "simulation", None) or getattr(
            exp, "simulation_result", None
        )
        eval_dec = getattr(exp, "evaluation", None)
        reasons = list(getattr(exp, "rejection_reasons", []) or [])

    if not reasons and eval_dec is not None:
        reasons = list(getattr(eval_dec, "rejection_reasons", []) or [])

    return expr, sim, eval_dec, reasons


def _build_correlation_feedback(
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None,
    catalog: Any | None = None,
) -> str:
    """Format known self-correlated alpha expressions into structural fingerprints and negative factor patterns."""
    return compress_correlation_feedback(known_correlations, catalog=catalog)


def _build_cartography_feedback(
    cartography: Any | None,
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
    catalog: Any | None = None,
) -> str:
    """Build diversity guidelines from factor space cartography and known correlations."""
    if cartography is None and not known_correlations:
        return ""

    lines: list[str] = []
    if cartography is not None:
        lines.append("Cartography & Diversity Directives:")
        high_fail_categories = (
            list(getattr(cartography, "saturated_categories", []))
            if hasattr(cartography, "saturated_categories")
            else []
        )
        if not high_fail_categories:
            cat_counts = getattr(cartography, "category_experiment_counts", {})
            if isinstance(cat_counts, dict) and cat_counts:
                total_exp = sum(cat_counts.values())
                for cat_key, count in cat_counts.items():
                    fail_rate = (
                        cartography.get_failure_rate(cat_key)
                        if hasattr(cartography, "get_failure_rate")
                        else 0.0
                    )
                    ratio = (count / total_exp) if total_exp > 0 else 0.0
                    if (
                        count >= 20
                        and (ratio >= 0.30 or count >= 20)
                        and fail_rate >= 0.85
                    ):
                        high_fail_categories.append(str(cat_key))
        if high_fail_categories:
            lines.append(
                f"- Saturated Categories (Observed high failure rate across >= 20 iterations): "
                f"{', '.join(high_fail_categories)}."
            )
        explored_fields = getattr(cartography, "explored_field_tokens", [])
        if isinstance(explored_fields, list) and explored_fields:
            _skip_grp = GROUP_FIELDS_WITH_CURRENCY
            clean_explored = [
                str(f)
                for f in explored_fields
                if not str(f).lower().startswith("pv13_")
                and str(f).lower() not in _skip_grp
            ]
            if clean_explored:
                lines.append(
                    f"- Explored fields so far: {', '.join(clean_explored[:8])}"
                )
        lines.append(
            "- Prioritize orthogonal signals across diverse catalog domains tailored to the hypothesis."
        )

    corr_data = known_correlations
    if corr_data is None and hasattr(cartography, "known_correlations"):
        corr_data = getattr(cartography, "known_correlations", None)
    if corr_data is None and hasattr(cartography, "memory"):
        corr_data = getattr(getattr(cartography, "memory"), "known_correlations", None)

    if corr_data:
        corr_feedback = _build_correlation_feedback(corr_data, catalog=catalog)
        if corr_feedback:
            lines.append(corr_feedback)

    return "\n".join(lines)


LOOKBACK_POSITIVE_DIRECTIVE = "Observed temporal lookback or lag constraint failure; review the active catalog signature and research-horizon contract before generating the next candidate."

EVENT_TYPE_BACKFILL_DIRECTIVE = "Observed event-type compatibility failure; review the active catalog field type and downstream operator contract before generating the next candidate."


def lint_prompt_compliance(prompt: str) -> list[str]:
    """Return policy violations found in an LLM prompt string."""
    violations: list[str] = []
    if any(
        0x00C0 <= ord(char) <= 0x024F or 0x1E00 <= ord(char) <= 0x1EFF
        for char in prompt
    ):
        violations.append("non-English diacritic")
    if (
        "HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY" in prompt
        or "Historical High-Sharpe / High-PnL Exemplars" in prompt
    ):
        violations.append("hardcoded formula exemplars or topology block")
    forbidden_patterns = (
        r"\bformula_patterns\b",
        r"add\(abs\([^)]*\),\s*0\.001\)",
        r"rank\(volume\)",
        r"rank\(cap\)",
        r"ts_decay_linear\([^)]*,\s*\d+\)",
        r"(?:apply|use|incorporate)\s+(?:the\s+)?[a-z_]+(?:\s+or\s+[a-z_]+)?\s+to\s+",
        r"e\.g\.\s*multiply\(",
        r"e\.g\.\s*if_else\(",
        r"subtract\(a,\s*b\)",
        r"multiply\(0\.7",
        r"rank\(a\)\s*\+\s*rank\(b\)",
        r"max\(abs\([^)]*\),\s*epsilon\)",
        r"subuniverse_sharpe\s*>=",
        # Sample-call literals: any operator-style call carrying a numeric argument.
        r"\b(?:winsorize|scale|truncate|rank|group_[a-z_]+|ts_[a-z_]+|add|subtract|multiply|divide|max|min|abs)\s*\((?!\s*Turnover\b)[^()]*\b\d+(?:\.\d+)?\b[^()]*\)",
        r"rank\s*\(\s*rank\s*\(",
        r"\b\d(?:\.\d+)?e-?\d+\b",
        # Fixed lookback or turnover recipes typed into prose.
        r"\b\d+\s*-\s*\d+\s*days\b",
    )
    for pattern in forbidden_patterns:
        if re.search(pattern, prompt, flags=re.IGNORECASE):
            violations.append(pattern)
    if "CORE_PROMPT_FIELDS" in prompt:
        violations.append("static prompt field list")
    return violations


lint_prompt_text = lint_prompt_compliance


def synthesize_remediation_directives(
    errors_or_directives: list[str] | None = None,
) -> list[str]:
    """Synthesize objective English diagnostics without prescribing operators or formulas."""
    if not errors_or_directives:
        return []

    directives: list[str] = []
    seen: set[str] = set()

    def _add(d: str) -> None:
        clean = d.strip()
        if clean and clean not in seen:
            seen.add(clean)
            directives.append(clean)

    for item in errors_or_directives:
        text = str(item).strip()
        if not text:
            continue
        text_lower = text.lower()
        matched = False

        # Lookback constraint violation
        if (
            'attribute "lookback"' in text
            or "attribute 'lookback'" in text
            or (
                "lookback" in text_lower
                and ("positive integer" in text_lower or "invalid value" in text_lower)
            )
            or "semantic_lookback_positive_required" in text_lower
        ):
            _add(LOOKBACK_POSITIVE_DIRECTIVE)
            matched = True

        # Event type input error
        if (
            "does not support event inputs" in text_lower
            or "not support event inputs" in text_lower
            or ("event" in text_lower and "support event" in text_lower)
            or "semantic_event_type_incompatible" in text_lower
        ):
            _add(EVENT_TYPE_BACKFILL_DIRECTIVE)
            matched = True

        if not matched:
            # Preserve actionable technical guidance sentences from AnalyzeNode / reflection_directives
            is_descriptive_directive = (
                len(text.split()) >= 4
                and not text.startswith("HIGH_TURNOVER:")
                and not text.startswith("LOW_SHARPE:")
                and not text.startswith("LOW_FITNESS:")
                and not text.startswith("HIGH_CONCENTRATED_WEIGHT:")
                and not text.startswith("Screening rejected:")
            )
            if is_descriptive_directive:
                _add(text)
                matched = True

        if not matched:
            if "turnover" in text_lower or "churn" in text_lower:
                _add("Observed turnover is high and exceeds active policy limits.")
            elif any(
                token in text_lower for token in ("concentration", "weight", "exposure")
            ):
                _add(
                    "Observed portfolio concentration or exposure imbalance conflicts with the active policy; review field coverage and cross-sectional dispersion."
                )
            elif "sharpe" in text_lower or "return drift" in text_lower:
                _add(
                    "Observed return quality is below the active objective; reassess the empirical mechanism and structural diversity."
                )
            elif "fitness" in text_lower:
                _add(
                    "Observed fitness is below the active objective; assess signal redundancy, field coverage, and structural trade-offs."
                )
            else:
                _add(
                    "Observed remediation signal requires review against active policy metrics and catalog contracts; select any valid structure that preserves the research hypothesis."
                )

    return directives


def abstract_diagnostic_culprit(culprit: str) -> str:
    """Describe a failed FASTEXPR culprit by its structural traits without prescribing a fix."""
    s = str(culprit).strip()
    if not s:
        return ""
    if "(" not in s or ")" not in s:
        return s

    traits: list[str] = []
    if "if_else" in s or "greater" in s or "less" in s:
        traits.append("hard conditional thresholding")
    if "group_neutralize" in s or "multiply" in s:
        traits.append("multiplicative interaction under group neutralization")
    if "divide" in s or "ts_mean" in s:
        traits.append("ratio or rolling-mean structure")
    if not traits:
        return "Review the failed structural topology against catalog contracts and observed portfolio trade-offs."
    return "Failed structure involved: " + "; ".join(traits) + "."


def build_remediation_feedback(
    reflection_directives: list[str] | None = None,
    diagnostic_culprits: list[str] | None = None,
    simulation_errors: list[str] | None = None,
    contract_fields: list[str] | set[str] | None = None,
) -> str:
    """Format structural remediation directives and diagnostic culprits into prompt guidance."""
    raw_directives = list(reflection_directives or [])
    if simulation_errors:
        raw_directives.extend(simulation_errors)

    contract_set = {str(f).strip() for f in (contract_fields or []) if str(f).strip()}
    clean_directives = synthesize_remediation_directives(raw_directives)
    clean_culprits = [
        str(c).strip()
        for c in (diagnostic_culprits or [])
        if str(c).strip() and str(c).strip() not in contract_set
    ]
    if not clean_directives and not clean_culprits:
        return ""

    lines = ["STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:"]
    if clean_directives:
        lines.append("- Remediation Directives:")
        for directive in clean_directives:
            lines.append(f"  * {directive}")
    if clean_culprits:
        lines.append("- Diagnostic Culprits to Avoid or Constrain:")
        abstracted_seen = set()
        for culprit in clean_culprits:
            abstracted = abstract_diagnostic_culprit(culprit)
            if abstracted and abstracted not in abstracted_seen:
                abstracted_seen.add(abstracted)
                lines.append(f"  * {abstracted}")
    lines.append(
        "Use these observations as diagnostic context; select any catalog-valid structure that preserves the research hypothesis."
    )
    return "\n".join(lines)


class _CompactExperimentFeedback:
    """Method-object form of `_format_compact_experiment_feedback`: locals become attributes, phases become methods."""

    def __init__(
        self,
        expr: str,
        sharpe: float,
        turnover: float,
        fitness: float,
        reasons: list[str],
        sim_status: str | None,
        error_code: str | None,
        max_turnover: float,
        min_turnover: float,
        min_sharpe: float,
        min_fitness: float,
        is_positive: bool,
        category: str | None,
        returns: float | None,
        margin: float | None,
        drawdown: float | None,
        long_count: int | float | None,
        short_count: int | float | None,
        concentration: float | None,
        concentration_limit: float | None,
        fields_used: list[str] | None,
    ) -> None:
        self.expr = expr
        self.sharpe = sharpe
        self.turnover = turnover
        self.fitness = fitness
        self.reasons = reasons
        self.sim_status = sim_status
        self.error_code = error_code
        self.max_turnover = max_turnover
        self.min_turnover = min_turnover
        self.min_sharpe = min_sharpe
        self.min_fitness = min_fitness
        self.is_positive = is_positive
        self.category = category
        self.returns = returns
        self.margin = margin
        self.drawdown = drawdown
        self.long_count = long_count
        self.short_count = short_count
        self.concentration = concentration
        self.concentration_limit = concentration_limit
        self.fields_used = fields_used

    def run(self) -> str:
        early = self._summarize_telemetry()
        if early is not None:
            return early

        early = self._format_backend_error()
        if early is not None:
            return early

        early = self._format_turnover_failure()
        if early is not None:
            return early

        early = self._format_risk_failure()
        if early is not None:
            return early

        early = self._format_threshold_failure()
        if early is not None:
            return early

        return (
            f"- [FAILED - Unverified ({self.metrics_summary_str})]: {self.masked_target} -> "
            "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
        )

    def _summarize_telemetry(self) -> str | None:
        """Mask the signal and format the metrics; return the passed-line when positive."""
        if self.fields_used:
            self.masked_target = (
                f"(Prior signal using fields: [{', '.join(self.fields_used[:6])}])"
            )
        else:
            self.topic_desc = f"in {self.category}" if self.category else ""
            self.masked_target = f"(Prior signal {self.topic_desc})".strip()

        # Full-spectrum metrics telemetry formatting
        self.metrics_parts = [
            f"Sharpe: {self.sharpe:.2f}",
            f"Fitness: {self.fitness:.2f}",
        ]
        if self.returns is not None:
            self.metrics_parts.append(f"Return: {self.returns:.2%}")
        if self.margin is not None:
            self.margin_bps = (
                self.margin * 10000 if abs(self.margin) < 0.1 else self.margin
            )
            self.metrics_parts.append(f"Margin: {self.margin_bps:.1f} bps")
        if self.drawdown is not None:
            self.metrics_parts.append(f"MaxDD: {self.drawdown:.1%}")
        if self.long_count is not None and self.short_count is not None:
            self.metrics_parts.append(
                f"Holdings: {int(self.long_count)}L/{int(self.short_count)}S"
            )
        if self.concentration is not None:
            self.conc_str = f"Concentration: {self.concentration:.1%}"
            if self.concentration_limit is not None:
                self.conc_str += f" (Limit: {self.concentration_limit:.1%})"
            self.metrics_parts.append(self.conc_str)
        self.metrics_summary_str = ", ".join(self.metrics_parts)

        if self.is_positive:
            return (
                f"- [PASSED ({self.metrics_summary_str})]: '[Masked Formula]' -> "
                "Diagnostic: Candidate met the active policy requirements."
            )
        return None

    def _format_backend_error(self) -> str | None:
        """Format simulations that failed on the backend without metrics."""
        self.reasons_upper = [r.upper() for r in self.reasons]
        self.reasons_combined = " ".join(self.reasons_upper)

        # Some adapters retain usable metrics while marking the transport/result
        # envelope as failed.  Prefer metric diagnostics whenever at least one
        # metric is present; reserve the syntax/error branch for metric-less
        # failures so policy comparisons are not discarded.
        self.has_metric_signal = any(
            value != 0.0 for value in (self.sharpe, self.turnover, self.fitness)
        )
        if (
            self.sim_status == "FAILED" or self.error_code
        ) and not self.has_metric_signal:
            self.reason = self.error_code or (
                self.reasons[0] if self.reasons else "Simulation error on backend"
            )
            self.reason_str = str(self.reason)
            self.reason_lower = self.reason_str.lower()
            if (
                'attribute "lookback"' in self.reason_str
                or "attribute 'lookback'" in self.reason_str
                or (
                    "lookback" in self.reason_lower
                    and "positive integer" in self.reason_lower
                )
            ):
                return (
                    f"- [FAILED - Lookback Constraint ({self.metrics_summary_str})]: {self.masked_target} -> "
                    f"Diagnostic: {LOOKBACK_POSITIVE_DIRECTIVE}"
                )
            if (
                "does not support event inputs" in self.reason_lower
                or "event inputs" in self.reason_lower
            ):
                return (
                    f"- [FAILED - Event Type Mismatch ({self.metrics_summary_str})]: {self.masked_target} -> "
                    f"Diagnostic: {EVENT_TYPE_BACKFILL_DIRECTIVE}"
                )
            return (
                f"- [FAILED - {self.reason} ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
            )
        return None

    def _format_turnover_failure(self) -> str | None:
        """Format high or low turnover failures."""
        if (
            self.turnover > self.max_turnover
            or "HIGH_TURNOVER" in self.reasons_combined
            or any(
                "TURNOVER" in r
                for r in self.reasons_upper
                if "HIGH" in r or "THRESHOLD" in r
            )
        ):
            self.to_bound = (
                self.max_turnover
                if math.isinf(self.max_turnover) is False
                else resolve_policy_thresholds().max_turnover
            )
            self.delta = (
                self.turnover - self.to_bound if self.turnover > self.to_bound else 0.0
            )
            self.delta_str = f" by delta +{self.delta:.4f}" if self.delta > 0 else ""
            return (
                f"- [FAILED - High Turnover ({self.turnover:.2f}) (HIGH_TURNOVER, {self.turnover:.2f} > {self.to_bound:.2f}) (Sharpe: {self.sharpe:.2f}, Fitness: {self.fitness:.2f})]: {self.masked_target} -> "
                f"Diagnostic: Turnover exceeded policy limit ({self.to_bound:.2f}){self.delta_str}."
            )

        if (
            (0.0 < self.turnover <= self.min_turnover)
            or "LOW_TURNOVER" in self.reasons_combined
            or (
                "THRESHOLD_FAILED:TURNOVER" in self.reasons_combined
                and self.turnover <= self.min_turnover
            )
        ):
            return (
                f"- [FAILED - Low Turnover ({self.turnover:.2f})]: {self.masked_target} -> "
                "Diagnostic: Observed turnover is below the active lower bound."
            )
        return None

    def _format_risk_failure(self) -> str | None:
        """Format sub-universe, concentration, divisor and negative-drift failures."""
        if "SUB_UNIVERSE" in self.reasons_combined:
            return (
                f"- [FAILED - Sub-Universe Sharpe ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Sub-universe Sharpe is below the active requirement. This check does not "
                "establish concentration failure or identify a causal field."
            )

        if "CONCENTRATED_WEIGHT" in self.reasons_combined:
            return (
                f"- [FAILED - Concentrated Weight ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Signal failed CONCENTRATED_WEIGHT limits. "
                "Field sparsity is unverified, so no cause is established."
            )

        if "UNCONSTRAINED_DIVIDE" in self.reasons_combined:
            return (
                f"- [FAILED - Unconstrained Divisor ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Ratio division operation contains raw unbounded divisor; ensure denominator is mathematically bounded against extreme leverage."
            )

        if self.sharpe <= -0.50:
            return (
                f"- [FAILED - Severe Negative Return Drift (Sharpe: {self.sharpe:.2f})]: {self.masked_target} -> "
                "Diagnostic: The signal generated persistent inverse cross-sectional returns with significant negative drift."
            )
        return None

    def _format_threshold_failure(self) -> str | None:
        """Format Sharpe, fitness and first-reason failures."""
        if self.sharpe < self.min_sharpe or "LOW_SHARPE" in self.reasons_combined:
            self.telemetry_suffix = (
                f" ({self.metrics_summary_str})" if self.returns is not None else ""
            )
            return (
                f"- [FAILED - Low Sharpe ({self.sharpe:.2f})]{self.telemetry_suffix}: {self.masked_target} -> "
                "Diagnostic: Observed Sharpe is below the active policy requirement."
            )

        if self.fitness < self.min_fitness or "LOW_FITNESS" in self.reasons_combined:
            return (
                f"- [FAILED - Low Fitness ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Observed fitness is below the active policy threshold."
            )

        if self.reasons:
            self.reason = self.reasons[0]
            return (
                f"- [FAILED - {self.reason} ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
            )
        return None


def _format_compact_experiment_feedback(
    expr: str,
    sharpe: float,
    turnover: float,
    fitness: float,
    reasons: list[str],
    sim_status: str | None,
    error_code: str | None,
    max_turnover: float,
    min_turnover: float,
    min_sharpe: float,
    min_fitness: float,
    is_positive: bool = False,
    category: str | None = None,
    *,
    returns: float | None = None,
    margin: float | None = None,
    drawdown: float | None = None,
    long_count: int | float | None = None,
    short_count: int | float | None = None,
    concentration: float | None = None,
    concentration_limit: float | None = None,
    fields_used: list[str] | None = None,
) -> str:
    """Format a single experiment into a concise directive with full-spectrum telemetry (ADR-174 & ADR-177)."""
    return _CompactExperimentFeedback(
        expr=expr,
        sharpe=sharpe,
        turnover=turnover,
        fitness=fitness,
        reasons=reasons,
        sim_status=sim_status,
        error_code=error_code,
        max_turnover=max_turnover,
        min_turnover=min_turnover,
        min_sharpe=min_sharpe,
        min_fitness=min_fitness,
        is_positive=is_positive,
        category=category,
        returns=returns,
        margin=margin,
        drawdown=drawdown,
        long_count=long_count,
        short_count=short_count,
        concentration=concentration,
        concentration_limit=concentration_limit,
        fields_used=fields_used,
    ).run()


class _PriorFeedbackBuild:
    """Method-object form of `_build_prior_feedback`: locals become attributes, phases become methods."""

    def __init__(
        self,
        prior_experiments: list[CandidateExperiment] | list[Any] | None,
        policy: Any | None,
        relevant_items: list[RelevantMemoryItem] | None,
        current_hypothesis: str | None,
        target_fields: list[str] | None,
        category: str | None,
        memory: Any | None,
        catalog_version: str | None,
        settings: dict[str, str] | None,
        regime: str | None,
    ) -> None:
        self.prior_experiments = prior_experiments
        self.policy = policy
        self.relevant_items = relevant_items
        self.current_hypothesis = current_hypothesis
        self.target_fields = target_fields
        self.category = category
        self.memory = memory
        self.catalog_version = catalog_version
        self.settings = settings
        self.regime = regime

    def run(self) -> str:
        self._resolve_thresholds()

        self._select_memory_items()

        self.formatted_lines: list[str] = []
        self.seen_fingerprints: set[str] = set()

        if self.items_to_format:
            for self.item in self.items_to_format:
                if len(self.formatted_lines) >= 2:
                    break
                self.expr = getattr(self.item, "expression", "").strip()
                if not self.expr:
                    continue

                # AST deduplication key: normalized whitespace + lower
                self.fp = re.sub(r"\s+", "", self.expr.lower())
                if (
                    self.fp in self.seen_fingerprints
                    or self.expr in self.seen_fingerprints
                ):
                    continue
                self.seen_fingerprints.add(self.fp)
                self.seen_fingerprints.add(self.expr)

                self.line = _format_compact_experiment_feedback(
                    expr=self.expr,
                    sharpe=getattr(self.item, "sharpe", 0.0),
                    turnover=getattr(self.item, "turnover", 0.0),
                    fitness=getattr(self.item, "fitness", 0.0),
                    reasons=getattr(self.item, "rejection_reasons", []) or [],
                    sim_status=getattr(self.item, "sim_status", None),
                    error_code=getattr(self.item, "error_code", None),
                    max_turnover=self.max_turnover,
                    min_turnover=self.min_turnover,
                    min_sharpe=self.min_sharpe,
                    min_fitness=self.min_fitness,
                    is_positive=getattr(self.item, "is_positive", False),
                )
                self.formatted_lines.append(self.line)
        elif self.prior_experiments:
            for self.exp in reversed(self.prior_experiments):
                if self._format_prior_experiment():
                    break

        if not self.formatted_lines:
            return ""

        self.header = "Prior Simulation Telemetry - Relevant Historical Experiments for this Signal Category:"
        return "\n".join([self.header, *self.formatted_lines])

    def _resolve_thresholds(self) -> None:
        """Resolve policy thresholds from the policy or the settings mapping."""
        self.max_turnover = float("inf")
        self.min_turnover = float("-inf")
        self.min_sharpe = float("-inf")
        self.min_fitness = float("-inf")
        if self.policy is not None:
            # Optional policy thresholds may be explicitly unset; retain safe defaults.
            self.threshold_values = {
                "max_turnover": self.max_turnover,
                "min_turnover": self.min_turnover,
                "min_sharpe": self.min_sharpe,
                "min_fitness": self.min_fitness,
            }
            for self.attr, self.default in self.threshold_values.items():
                self.value = getattr(self.policy, self.attr, None)
                if self.value is not None:
                    try:
                        self.threshold_values[self.attr] = float(self.value)
                    except TypeError, ValueError:
                        pass
            self.max_turnover = self.threshold_values["max_turnover"]
            self.min_turnover = self.threshold_values["min_turnover"]
            self.min_sharpe = self.threshold_values["min_sharpe"]
            self.min_fitness = self.threshold_values["min_fitness"]
        elif self.settings is not None and isinstance(self.settings, dict):
            if "evaluation_max_turnover" in self.settings:
                try:
                    self.max_turnover = float(self.settings["evaluation_max_turnover"])
                except Exception:
                    logger.debug(
                        "Suppressed exception in _build_prior_feedback()", exc_info=True
                    )
                    pass
            if "evaluation_min_sharpe" in self.settings:
                try:
                    self.min_sharpe = float(self.settings["evaluation_min_sharpe"])
                except Exception:
                    logger.debug(
                        "Suppressed exception in _build_prior_feedback()", exc_info=True
                    )
                    pass
            if "evaluation_min_fitness" in self.settings:
                try:
                    self.min_fitness = float(self.settings["evaluation_min_fitness"])
                except Exception:
                    logger.debug(
                        "Suppressed exception in _build_prior_feedback()", exc_info=True
                    )
                    pass

    def _select_memory_items(self) -> None:
        """Select relevant memory items, preferring explicit prior experiments."""
        self.items_to_format: list[RelevantMemoryItem] = []

        # Current-run experiments are authoritative.  Do not let a semantically
        # similar item from persisted memory hide the metrics produced by the
        # simulation that just completed.  Memory remains the fallback for a new
        # run with no local experiment history.
        if self.prior_experiments:
            self.items_to_format = []
        elif self.relevant_items is not None and len(self.relevant_items) > 0:
            self.items_to_format = list(self.relevant_items)
        elif self.memory is not None and hasattr(
            self.memory, "query_relevant_feedback"
        ):
            try:
                self.items_to_format = self.memory.query_relevant_feedback(
                    current_hypothesis=self.current_hypothesis or "",
                    target_fields=self.target_fields or [],
                    category=self.category or "",
                    top_k=2,
                    catalog_version=self.catalog_version,
                    settings=self.settings,
                    regime=self.regime,
                )
            except Exception:
                self.items_to_format = []

    def _format_prior_experiment(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        if len(self.formatted_lines) >= 2:
            return True
        self.expr, self.sim, self.eval_dec, self.reasons = _extract_experiment_details(
            self.exp
        )
        if not self.expr:
            return False
        self.expr = self.expr.strip()
        self.fp = re.sub(r"\s+", "", self.expr.lower())
        if self.fp in self.seen_fingerprints or self.expr in self.seen_fingerprints:
            return False
        self.seen_fingerprints.add(self.fp)
        self.seen_fingerprints.add(self.expr)

        self.sim_status = None
        self.error_code = None
        self.sharpe = 0.0
        self.turnover = 0.0
        self.fitness = 0.0
        if self.sim is not None:
            self.status_val = getattr(self.sim, "status", None)
            self.sim_status = (
                getattr(self.status_val, "value", str(self.status_val))
                if self.status_val is not None
                else None
            )
            self.error_code = getattr(self.sim, "error_code", None)
            self.metrics = getattr(self.sim, "metrics", {}) or {}
            self.sharpe = self.metrics.get("sharpe", 0.0)
            self.turnover = self.metrics.get("turnover", 0.0)
            self.fitness = self.metrics.get("fitness", 0.0)
            self.returns = self.metrics.get(
                "returns", self.metrics.get("annualized_return")
            )
            self.margin = self.metrics.get("margin")
            self.drawdown = self.metrics.get(
                "drawdown", self.metrics.get("max_drawdown")
            )
            self.long_count = self.metrics.get(
                "longCount", self.metrics.get("long_count")
            )
            self.short_count = self.metrics.get(
                "shortCount", self.metrics.get("short_count")
            )
        else:
            self.returns = None
            self.margin = None
            self.drawdown = None
            self.long_count = None
            self.short_count = None

        self.eval_passed = (
            getattr(self.eval_dec, "passed", False)
            if self.eval_dec is not None
            else (self.sim_status == "SUCCEEDED" and not self.reasons)
        )
        self.is_positive = (
            self.eval_passed
            and self.sim_status == "SUCCEEDED"
            and not self.reasons
            and self.sharpe >= self.min_sharpe
            and self.fitness >= self.min_fitness
        )

        self.fields_used = extract_expression_field_tokens(self.expr)
        self.line = _format_compact_experiment_feedback(
            expr=self.expr,
            sharpe=self.sharpe,
            turnover=self.turnover,
            fitness=self.fitness,
            reasons=self.reasons or [],
            sim_status=self.sim_status,
            error_code=self.error_code,
            max_turnover=self.max_turnover,
            min_turnover=self.min_turnover,
            min_sharpe=self.min_sharpe,
            min_fitness=self.min_fitness,
            is_positive=self.is_positive,
            returns=float(self.returns) if self.returns is not None else None,
            margin=float(self.margin) if self.margin is not None else None,
            drawdown=float(self.drawdown) if self.drawdown is not None else None,
            long_count=self.long_count,
            short_count=self.short_count,
            fields_used=self.fields_used if self.fields_used else None,
        )
        self.formatted_lines.append(self.line)
        return False


def _build_prior_feedback(
    prior_experiments: list[CandidateExperiment] | list[Any] | None = None,
    *,
    policy: Any | None = None,
    relevant_items: list[RelevantMemoryItem] | None = None,
    current_hypothesis: str | None = None,
    target_fields: list[str] | None = None,
    category: str | None = None,
    memory: Any | None = None,
    catalog_version: str | None = None,
    settings: dict[str, str] | None = None,
    regime: str | None = None,
) -> str:
    """Format contextually relevant and historical simulation results into actionable feedback.

    Deduplicates identical expressions/AST fingerprints, limits output to at most 2 items,
    and formats each item as a single concise line (<= 450 characters total budget).
    """
    return _PriorFeedbackBuild(
        prior_experiments=prior_experiments,
        policy=policy,
        relevant_items=relevant_items,
        current_hypothesis=current_hypothesis,
        target_fields=target_fields,
        category=category,
        memory=memory,
        catalog_version=catalog_version,
        settings=settings,
        regime=regime,
    ).run()


# ============================================================================
# Factor Cluster Exhaustion & Saturated Map (ADR-177)
# ============================================================================

_EXCLUDED_GROUP_TOKENS: frozenset[str] = frozenset(
    {
        "subindustry",
        "industry",
        "sector",
        "market",
        "exchange",
        "country",
        "currency",
        "group",
        "subindustry_id",
        "sector_id",
    }
)

_FASTEXPR_OPERATOR_NAMES: frozenset[str] = frozenset(
    {
        "rank",
        "group_rank",
        "group_neutralize",
        "group_zscore",
        "zscore",
        "ts_rank",
        "ts_zscore",
        "ts_delta",
        "ts_decay_linear",
        "ts_mean",
        "ts_std_dev",
        "ts_backfill",
        "ts_av_diff",
        "ts_max",
        "ts_min",
        "divide",
        "multiply",
        "add",
        "subtract",
        "max",
        "min",
        "abs",
        "if_else",
        "greater",
        "less",
        "equals",
        "trade_when",
        "densify",
        "quantile",
        "clip",
        "winsorize",
        "log",
        "exp",
        "sqrt",
    }
)


def extract_expression_field_tokens(expression: str) -> list[str]:
    """Extract distinct non-group, non-operator catalog field tokens from an expression."""
    if not expression or not isinstance(expression, str):
        return []
    raw_tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", expression)
    extracted: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        tok_low = tok.lower()
        if (
            tok_low in _EXCLUDED_GROUP_TOKENS
            or tok_low in _FASTEXPR_OPERATOR_NAMES
            or tok_low.startswith("pv13_")
            or tok_low.isdigit()
            or len(tok_low) <= 1
        ):
            continue
        if tok not in seen:
            seen.add(tok)
            extracted.append(tok)
    return sorted(extracted)


@dataclass(frozen=True)
class FieldClusterItem:
    """Statistics for a specific combination of fields tested across iterations."""

    fields: tuple[str, ...]
    attempts: int
    best_sharpe: float
    best_fitness: float
    best_return: float | None = None
    best_margin: float | None = None


@dataclass(frozen=True)
class FieldClusterAnalysis:
    """Classification of empirical factor space exploration into saturated, elite, and unexplored."""

    saturated_clusters: list[FieldClusterItem] = dc_field(default_factory=list)
    elite_anchors: list[FieldClusterItem] = dc_field(default_factory=list)
    unexplored_fields: list[str] = dc_field(default_factory=list)
    min_saturation_attempts: int = 3
    saturation_sharpe_ceiling: float = 0.40
    elite_sharpe_threshold: float = 1.00


def _experiment_headline_metrics(exp: Any, sim: Any) -> tuple[float, float, Any, Any]:
    """Sharpe, fitness, returns and margin from a simulation or a metrics dict."""
    if sim is not None:
        metrics = getattr(sim, "metrics", {}) or {}
        return (
            float(metrics.get("sharpe", 0.0) or 0.0),
            float(metrics.get("fitness", 0.0) or 0.0),
            metrics.get("returns", metrics.get("annualized_return")),
            metrics.get("margin"),
        )
    if isinstance(exp, dict) and "metrics" in exp:
        metrics = exp.get("metrics") or {}
        return (
            float(metrics.get("sharpe", 0.0) or 0.0),
            float(metrics.get("fitness", 0.0) or 0.0),
            metrics.get("returns"),
            metrics.get("margin"),
        )
    return 0.0, 0.0, None, None


def _tally_field_clusters(
    prior_experiments: Sequence[Any],
) -> tuple[dict[tuple[str, ...], dict[str, Any]], set[str]]:
    """Per field-combination attempt counts and best metrics, plus every explored field."""
    cluster_stats: dict[tuple[str, ...], dict[str, Any]] = {}
    globally_explored_fields: set[str] = set()
    for exp in prior_experiments:
        expr, sim, eval_dec, reasons = _extract_experiment_details(exp)
        if not expr:
            continue
        fields = tuple(extract_expression_field_tokens(expr))
        if not fields:
            continue
        globally_explored_fields.update(fields)
        sharpe, fitness, returns, margin = _experiment_headline_metrics(exp, sim)

        if fields not in cluster_stats:
            cluster_stats[fields] = {
                "attempts": 0,
                "best_sharpe": float("-inf"),
                "best_fitness": float("-inf"),
                "best_return": None,
                "best_margin": None,
            }
        c = cluster_stats[fields]
        c["attempts"] += 1
        if sharpe > c["best_sharpe"]:
            c["best_sharpe"] = sharpe
            c["best_fitness"] = fitness
            c["best_return"] = float(returns) if returns is not None else None
            c["best_margin"] = float(margin) if margin is not None else None
    return cluster_stats, globally_explored_fields


def _unexplored_fields(
    active_fields: Sequence[str] | None, explored: set[str]
) -> list[str]:
    """Active fields never used in a prior experiment, excluding group tokens."""
    unexplored: list[str] = []
    for f in active_fields or []:
        f_str = str(f).strip()
        if (
            f_str
            and f_str not in explored
            and f_str.lower() not in _EXCLUDED_GROUP_TOKENS
            and not f_str.lower().startswith("pv13_")
        ):
            unexplored.append(f_str)
    return unexplored


def analyze_field_cluster_exhaustion(
    prior_experiments: Sequence[Any] | None,
    active_fields: Sequence[str] | None = None,
    min_saturation_attempts: int = 3,
    saturation_sharpe_ceiling: float = 0.40,
    elite_sharpe_threshold: float = 1.00,
) -> FieldClusterAnalysis:
    """Analyze prior simulation history to identify saturated factor combinations and elite anchors."""
    if not prior_experiments:
        clean_active = [
            str(f).strip()
            for f in (active_fields or [])
            if str(f).strip() and str(f).lower() not in _EXCLUDED_GROUP_TOKENS
        ]
        return FieldClusterAnalysis(unexplored_fields=sorted(set(clean_active)))

    cluster_stats, globally_explored_fields = _tally_field_clusters(prior_experiments)

    saturated_list: list[FieldClusterItem] = []
    elite_list: list[FieldClusterItem] = []

    for fields, stat in cluster_stats.items():
        item = FieldClusterItem(
            fields=fields,
            attempts=stat["attempts"],
            best_sharpe=stat["best_sharpe"],
            best_fitness=stat["best_fitness"],
            best_return=stat["best_return"],
            best_margin=stat["best_margin"],
        )
        if (
            item.attempts >= min_saturation_attempts
            and item.best_sharpe < saturation_sharpe_ceiling
        ):
            saturated_list.append(item)
        if item.best_sharpe >= elite_sharpe_threshold:
            elite_list.append(item)

    saturated_list.sort(key=lambda x: (x.attempts, x.best_sharpe), reverse=True)
    elite_list.sort(key=lambda x: x.best_sharpe, reverse=True)

    unexplored = _unexplored_fields(active_fields, globally_explored_fields)

    return FieldClusterAnalysis(
        saturated_clusters=saturated_list,
        elite_anchors=elite_list,
        unexplored_fields=sorted(set(unexplored)),
        min_saturation_attempts=min_saturation_attempts,
        saturation_sharpe_ceiling=saturation_sharpe_ceiling,
        elite_sharpe_threshold=elite_sharpe_threshold,
    )


def build_field_exhaustion_feedback(analysis: FieldClusterAnalysis) -> str:
    """Format empirical exhaustion map into clean English prompt feedback without prompt priming (ADR-177)."""
    if (
        not analysis.saturated_clusters
        and not analysis.elite_anchors
        and not analysis.unexplored_fields
    ):
        return ""

    lines: list[str] = ["EMPIRICAL FIELD-PAIR EXPLORATION & SATURATION MAP:"]

    if analysis.saturated_clusters:
        lines.append(
            f"- Saturated Field Combinations (Tested >= {analysis.min_saturation_attempts} iterations "
            f"with persistent sub-threshold Sharpe < {analysis.saturation_sharpe_ceiling:.2f}):"
        )
        for sat in analysis.saturated_clusters[:3]:
            fields_str = ", ".join(sat.fields)
            lines.append(
                f"  * [{fields_str}]: {sat.attempts} attempts (Best Sharpe: {sat.best_sharpe:.2f}, Status: SATURATED)"
            )

    if analysis.elite_anchors:
        lines.append(
            f"- High-Performance Anchor Combinations (Observed Sharpe >= {analysis.elite_sharpe_threshold:.2f}):"
        )
        for elite in analysis.elite_anchors[:2]:
            fields_str = ", ".join(elite.fields)
            telemetry_parts = [f"Best Sharpe: {elite.best_sharpe:.2f}"]
            if elite.best_return is not None:
                telemetry_parts.append(f"Return: {elite.best_return:.2%}")
            if elite.best_margin is not None:
                mbps = (
                    elite.best_margin * 10000
                    if abs(elite.best_margin) < 0.1
                    else elite.best_margin
                )
                telemetry_parts.append(f"Margin: {mbps:.2f} bps")
            lines.append(
                f"  * [{fields_str}]: {elite.attempts} attempts ({', '.join(telemetry_parts)})"
            )

    if analysis.unexplored_fields:
        lines.append(
            f"- Under-Explored Mapped Fields: [{', '.join(analysis.unexplored_fields[:8])}]"
        )

    return "\n".join(lines)
