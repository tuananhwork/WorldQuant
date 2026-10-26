"""Diagnostic formatting, prior feedback synthesis, prompt compliance linting, and remediation feedback."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import Any

from brain_research.application.context_compiler import compress_correlation_feedback
from brain_research.application.generation.feedback_compact import (
    EVENT_TYPE_BACKFILL_DIRECTIVE,
    LOOKBACK_POSITIVE_DIRECTIVE,
)
from brain_research.application.generation.feedback_prior import (
    _EXCLUDED_GROUP_TOKENS,
    _extract_experiment_details,
    _PriorFeedbackBuild,
    extract_expression_field_tokens,
)
from brain_research.domain.field_roles import GROUP_FIELDS_WITH_CURRENCY
from brain_research.domain.memory_items import RelevantMemoryItem
from brain_research.domain.models import CandidateExperiment

logger = logging.getLogger(__name__)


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
