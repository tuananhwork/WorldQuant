"""Shared helpers for the simulation_nodes split modules."""

from __future__ import annotations

from typing import Any

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
)
from brain_research.domain.alpha import (
    default_catalog,
    resolve_active_catalog,
)
from brain_research.domain.models import (
    AlphaCandidate,
)
from brain_research.graph.nodes.common import (
    _field_intent_map_for_state,
)
from brain_research.graph.nodes.persistence_nodes import (
    _route_after_simulation as _route_after_simulation,  # canonical router; re-exported
)
from brain_research.graph.state import (
    GraphStateModel,
    pipeline_mode_for_run,
)


def _relaxed_gate_admission(
    current: GraphStateModel, cat: Any, candidate: AlphaCandidate, gate: Any
) -> bool:
    """ADR-162: admit partially covered or mutated candidates whose fields are valid."""
    gate_admitted = False
    is_mutation_variant = bool(
        any(
            isinstance(tok, str)
            and (
                tok.startswith("opt-s")
                or tok.startswith("refine")
                or tok in ("mutate", "llm_refinement")
                or "refinement" in tok
            )
            for tok in (candidate.lineage or [])
        )
        or "refine" in candidate.candidate_id
        or "mut" in candidate.candidate_id
        or (
            current.parent_candidate is not None
            or str(current.research_decision)
            in ("MUTATE_CANDIDATE", "REFINE", "DEEP_REFINE")
        )
    )
    if not gate_admitted:
        used_f = gate.coverage.used_fields if gate.coverage else []
        has_invalid_fields = any(
            f not in getattr(cat, "field_map", {})
            for f in used_f
            if f
            and f.lower()
            not in {
                "open",
                "close",
                "high",
                "low",
                "volume",
                "vwap",
                "returns",
                "cap",
                "market_cap",
                "adv20",
                "subindustry",
                "industry",
                "sector",
            }
        )
        has_excluded_fields = any(f in current.excluded_field_names for f in used_f)
        if (
            not has_invalid_fields
            and not has_excluded_fields
            and gate.blocking_gate
            in {
                "REQUIRED_INTENT_COVERAGE",
                "FIELD_COVERAGE",
                None,
            }
        ):
            # ADR-162: Admit candidate if it is a mutation/refinement OR if it has valid AST
            # and covered at least one intent (or did not miss all intents)
            if (
                is_mutation_variant
                or any(
                    str(r).startswith("PARTIAL_INTENT_COVERED:") for r in gate.reasons
                )
                or any(
                    str(r).startswith("REQUIRED_INTENT_COVERAGE_RELAXED")
                    for r in gate.reasons
                )
                or "EXPRESSION_MISSING_ALL_INTENTS" not in gate.reasons
            ):
                gate_admitted = True
    return gate_admitted


def _simulation_semantic_errors(current: GraphStateModel) -> list[str]:
    """Re-check the semantic contract immediately before any simulation call using StrictAstPreflightValidator."""
    validator = StrictAstPreflightValidator(current.catalog or default_catalog())
    candidates: list[AlphaCandidate] = (
        list(current.candidate_batch)
        if current.candidate_batch
        else ([current.candidate] if current.candidate is not None else [])
    )
    if not candidates:
        return ["no candidate available for simulation"]
    errors: list[str] = []
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    intent_map = _field_intent_map_for_state(current)
    for candidate in candidates:
        is_valid, errs = validator.validate_expression(candidate.expression)
        if not is_valid:
            errors.extend(errs)
        if current.hypothesis_card is not None:
            cat = resolve_active_catalog(current.catalog)
            gate = ExpressionFeasibilityGate(cat, mode=effective_mode.value).check(
                current.hypothesis_card,
                candidate.expression,
                field_intent_map=intent_map,
                structured_hypothesis=current.current_hypothesis,
                packet=current.research_packet,
                prior_experiments=current.experiments,
                prior_fingerprints=[
                    experiment.candidate.fingerprint
                    for experiment in current.experiments
                ],
                settings=current.simulation_settings,
            )
            gate_admitted = gate.simulation_allowed or gate.passed
            if not gate_admitted:
                gate_admitted = _relaxed_gate_admission(current, cat, candidate, gate)

            if not gate_admitted:
                errors.extend(
                    [
                        f"EXPRESSION_GATE:{gate.blocking_gate or 'BLOCKED'}",
                        *gate.reasons,
                    ]
                )
    return errors
