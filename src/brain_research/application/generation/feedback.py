"""Diagnostic formatting, prior feedback synthesis, prompt compliance linting, and remediation feedback."""

from __future__ import annotations

import math
import re
from typing import Any

from brain_research.application.context_compiler import compress_correlation_feedback
from brain_research.domain.memory import RelevantMemoryItem
from brain_research.domain.models import CandidateExperiment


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
        high_fail_themes = (
            list(getattr(cartography, "saturated_themes", []))
            if hasattr(cartography, "saturated_themes")
            else []
        )
        if not high_fail_themes:
            theme_counts = getattr(cartography, "theme_experiment_counts", {})
            if isinstance(theme_counts, dict) and theme_counts:
                total_exp = sum(theme_counts.values())
                for theme, count in theme_counts.items():
                    fail_rate = (
                        cartography.get_failure_rate(theme)
                        if hasattr(cartography, "get_failure_rate")
                        else 0.0
                    )
                    ratio = (count / total_exp) if total_exp > 0 else 0.0
                    if (
                        count >= 20
                        and (ratio >= 0.30 or count >= 20)
                        and fail_rate >= 0.85
                    ):
                        high_fail_themes.append(str(theme))
        if high_fail_themes:
            lines.append(
                f"- Saturated Themes (Observed high failure rate across >= 20 iterations): "
                f"{', '.join(high_fail_themes)}. Consider testing orthogonal economic mechanisms rather than simple parameter tweaks."
            )
        explored_fields = getattr(cartography, "explored_field_tokens", [])
        if isinstance(explored_fields, list) and explored_fields:
            _skip_grp = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "exchange",
                "country",
                "currency",
            }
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
                _add(
                    "Observed turnover is high and exceeds active policy limits; high-frequency price return inputs should be smoothed with rolling time-series operators over multi-day lookback horizons to suppress daily noise and maintain holding persistence."
                )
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
    """Transform a raw failed FASTEXPR formula into an abstract qualitative structural directive."""
    s = str(culprit).strip()
    if not s:
        return ""
    if "(" not in s or ")" not in s:
        return s

    if "if_else" in s or "greater" in s or "less" in s:
        return "Discontinue hard binary regime thresholding; prefer smooth continuous rank/zscore transformations."
    if "group_neutralize" in s or "multiply" in s:
        return "Avoid deep factor interactions inside group neutralization; prefer simple normalized factor inputs."
    if "divide" in s or "ts_mean" in s:
        return "Ensure ratio denominators are bounded and time-series lookbacks match holding horizon frequency."

    return "Review the failed structural topology against catalog contracts and observed portfolio trade-offs."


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
    theme: str | None = None,
) -> str:
    """Format a single experiment into a single-line directive with masked formula syntax."""
    theme_desc = f"in theme {theme}" if theme else "in this theme"
    masked_target = f"(Prior signal {theme_desc})"

    if is_positive:
        return (
            f"- [PASSED (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: '[Masked Formula]' -> "
            "Fix: Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations."
        )

    reasons_upper = [r.upper() for r in reasons]
    reasons_combined = " ".join(reasons_upper)

    # Some adapters retain usable metrics while marking the transport/result
    # envelope as failed.  Prefer metric diagnostics whenever at least one
    # metric is present; reserve the syntax/error branch for metric-less
    # failures so policy comparisons are not discarded.
    has_metric_signal = any(value != 0.0 for value in (sharpe, turnover, fitness))
    if (sim_status == "FAILED" or error_code) and not has_metric_signal:
        reason = error_code or (
            reasons[0] if reasons else "Simulation error on backend"
        )
        reason_str = str(reason)
        reason_lower = reason_str.lower()
        if (
            'attribute "lookback"' in reason_str
            or "attribute 'lookback'" in reason_str
            or ("lookback" in reason_lower and "positive integer" in reason_lower)
        ):
            return (
                f"- [FAILED - Lookback Constraint (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
                f"Diagnostic: {LOOKBACK_POSITIVE_DIRECTIVE}"
            )
        if (
            "does not support event inputs" in reason_lower
            or "event inputs" in reason_lower
        ):
            return (
                f"- [FAILED - Event Type Mismatch (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
                f"Diagnostic: {EVENT_TYPE_BACKFILL_DIRECTIVE}"
            )
        return (
            f"- [FAILED - {reason} (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
        )

    if (
        turnover > max_turnover
        or "HIGH_TURNOVER" in reasons_combined
        or any(
            "TURNOVER" in r for r in reasons_upper if "HIGH" in r or "THRESHOLD" in r
        )
    ):
        to_bound = max_turnover if math.isinf(max_turnover) is False else 0.70
        delta = turnover - to_bound if turnover > to_bound else 0.0
        delta_str = f" by delta +{delta:.4f}" if delta > 0 else ""
        return (
            f"- [FAILED - High Turnover ({turnover:.2f}) (HIGH_TURNOVER, {turnover:.2f} > {to_bound:.2f}) (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            f"Fix: Diagnostic: Turnover exceeded policy limit ({to_bound:.2f}){delta_str}; Consider applying temporal smoothing, regime conditioning, or state persistence to reduce churn."
        )

    if (
        (0.0 < turnover <= min_turnover)
        or "LOW_TURNOVER" in reasons_combined
        or (
            "THRESHOLD_FAILED:TURNOVER" in reasons_combined and turnover <= min_turnover
        )
    ):
        return (
            f"- [FAILED - Low Turnover ({turnover:.2f})]: {masked_target} -> "
            "Fix: Observed turnover is below active lower bound; consider shorten lookback windows or increasing signal sensitivity."
        )

    if (
        "CONCENTRATED_WEIGHT" in reasons_combined
        or "SUB_UNIVERSE" in reasons_combined
        or "VARIANCE" in reasons_combined
    ):
        return (
            f"- [FAILED - Concentrated Weight (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            "Fix: Diagnostic Analysis: Signal failed CONCENTRATED_WEIGHT limits (low active stock coverage). "
            "The utilized dataset fields may have high sparsity across the target universe. "
            "Consider combining with broad-coverage fundamental or price-volume indicators."
        )

    if sharpe <= -0.50:
        return (
            f"- [FAILED - Severe Negative Return Drift (Sharpe: {sharpe:.2f})]: {masked_target} -> "
            "Fix: Diagnostic Analysis: The signal generated persistent inverse cross-sectional returns with significant negative drift. "
            "Consider re-evaluating whether the underlying economic mechanism should be framed as momentum or contrarian."
        )

    if sharpe < min_sharpe or "LOW_SHARPE" in reasons_combined:
        return (
            f"- [FAILED - Low Sharpe ({sharpe:.2f})]: {masked_target} -> "
            "Fix: Observed sub-threshold Sharpe is below the active policy requirement; reassess hypothesis validity and structural diversity."
        )

    if fitness < min_fitness or "LOW_FITNESS" in reasons_combined:
        return (
            f"- [FAILED - Low Fitness ({fitness:.2f})]: {masked_target} -> "
            "Fix: Observed fitness is below active policy threshold; assess field coverage, signal redundancy, and structural trade-offs."
        )

    if reasons:
        reason = reasons[0]
        return (
            f"- [FAILED - {reason} (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            "Fix: Review catalog-defined syntax, arity, units, and field compatibility."
        )

    return (
        f"- [FAILED - Unverified (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
        "Fix: Review catalog-defined syntax, arity, units, and field compatibility."
    )


def _build_prior_feedback(
    prior_experiments: list[CandidateExperiment] | list[Any] | None = None,
    *,
    policy: Any | None = None,
    relevant_items: list[RelevantMemoryItem] | None = None,
    current_hypothesis: str | None = None,
    target_fields: list[str] | None = None,
    theme: str | None = None,
    memory: Any | None = None,
    catalog_version: str | None = None,
    settings: dict[str, str] | None = None,
    regime: str | None = None,
) -> str:
    """Format contextually relevant and historical simulation results into actionable feedback.

    Deduplicates identical expressions/AST fingerprints, limits output to at most 2 items,
    and formats each item as a single concise line (<= 450 characters total budget).
    """
    # Dynamic policy threshold resolution
    max_turnover = float("inf")
    min_turnover = float("-inf")
    min_sharpe = float("-inf")
    min_fitness = float("-inf")
    if policy is not None:
        # Optional policy thresholds may be explicitly unset; retain safe defaults.
        threshold_values = {
            "max_turnover": max_turnover,
            "min_turnover": min_turnover,
            "min_sharpe": min_sharpe,
            "min_fitness": min_fitness,
        }
        for attr, default in threshold_values.items():
            value = getattr(policy, attr, None)
            if value is not None:
                try:
                    threshold_values[attr] = float(value)
                except (TypeError, ValueError):
                    pass
        max_turnover = threshold_values["max_turnover"]
        min_turnover = threshold_values["min_turnover"]
        min_sharpe = threshold_values["min_sharpe"]
        min_fitness = threshold_values["min_fitness"]
    elif settings is not None and isinstance(settings, dict):
        if "evaluation_max_turnover" in settings:
            try:
                max_turnover = float(settings["evaluation_max_turnover"])
            except Exception:
                pass
        if "evaluation_min_sharpe" in settings:
            try:
                min_sharpe = float(settings["evaluation_min_sharpe"])
            except Exception:
                pass
        if "evaluation_min_fitness" in settings:
            try:
                min_fitness = float(settings["evaluation_min_fitness"])
            except Exception:
                pass

    items_to_format: list[RelevantMemoryItem] = []

    # Current-run experiments are authoritative.  Do not let a semantically
    # similar item from persisted memory hide the metrics produced by the
    # simulation that just completed.  Memory remains the fallback for a new
    # run with no local experiment history.
    if prior_experiments:
        items_to_format = []
    elif relevant_items is not None and len(relevant_items) > 0:
        items_to_format = list(relevant_items)
    elif memory is not None and hasattr(memory, "query_relevant_feedback"):
        try:
            items_to_format = memory.query_relevant_feedback(
                current_hypothesis=current_hypothesis or "",
                target_fields=target_fields or [],
                theme=theme or "",
                top_k=2,
                catalog_version=catalog_version,
                settings=settings,
                regime=regime,
            )
        except Exception:
            items_to_format = []

    formatted_lines: list[str] = []
    seen_fingerprints: set[str] = set()

    if items_to_format:
        for item in items_to_format:
            if len(formatted_lines) >= 2:
                break
            expr = getattr(item, "expression", "").strip()
            if not expr:
                continue

            # AST deduplication key: normalized whitespace + lower
            fp = re.sub(r"\s+", "", expr.lower())
            if fp in seen_fingerprints or expr in seen_fingerprints:
                continue
            seen_fingerprints.add(fp)
            seen_fingerprints.add(expr)

            line = _format_compact_experiment_feedback(
                expr=expr,
                sharpe=getattr(item, "sharpe", 0.0),
                turnover=getattr(item, "turnover", 0.0),
                fitness=getattr(item, "fitness", 0.0),
                reasons=getattr(item, "rejection_reasons", []) or [],
                sim_status=getattr(item, "sim_status", None),
                error_code=getattr(item, "error_code", None),
                max_turnover=max_turnover,
                min_turnover=min_turnover,
                min_sharpe=min_sharpe,
                min_fitness=min_fitness,
                is_positive=getattr(item, "is_positive", False),
            )
            formatted_lines.append(line)
    elif prior_experiments:
        for exp in reversed(prior_experiments):
            if len(formatted_lines) >= 2:
                break
            expr, sim, eval_dec, reasons = _extract_experiment_details(exp)
            if not expr:
                continue
            expr = expr.strip()
            fp = re.sub(r"\s+", "", expr.lower())
            if fp in seen_fingerprints or expr in seen_fingerprints:
                continue
            seen_fingerprints.add(fp)
            seen_fingerprints.add(expr)

            sim_status = None
            error_code = None
            sharpe = 0.0
            turnover = 0.0
            fitness = 0.0
            if sim is not None:
                status_val = getattr(sim, "status", None)
                sim_status = (
                    getattr(status_val, "value", str(status_val))
                    if status_val is not None
                    else None
                )
                error_code = getattr(sim, "error_code", None)
                metrics = getattr(sim, "metrics", {}) or {}
                sharpe = metrics.get("sharpe", 0.0)
                turnover = metrics.get("turnover", 0.0)
                fitness = metrics.get("fitness", 0.0)

            eval_passed = (
                getattr(eval_dec, "passed", False)
                if eval_dec is not None
                else (sim_status == "SUCCEEDED" and not reasons)
            )
            is_positive = (
                eval_passed
                and sim_status == "SUCCEEDED"
                and not reasons
                and sharpe >= min_sharpe
                and fitness >= min_fitness
            )

            line = _format_compact_experiment_feedback(
                expr=expr,
                sharpe=sharpe,
                turnover=turnover,
                fitness=fitness,
                reasons=reasons or [],
                sim_status=sim_status,
                error_code=error_code,
                max_turnover=max_turnover,
                min_turnover=min_turnover,
                min_sharpe=min_sharpe,
                min_fitness=min_fitness,
                is_positive=is_positive,
            )
            formatted_lines.append(line)

    if not formatted_lines:
        return ""

    header = "Relevant Historical Experiments for this Signal Theme:\nPrior Simulation Telemetry (Top 2 Concise Directives):"
    return "\n".join([header, *formatted_lines])


