"""Correlation feedback parser and local correlation proxy module."""

from __future__ import annotations

import logging
import re
from typing import Any

from brain_research.application.analysis import detect_sub_universe_risk
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.ast.stabilizers import extract_denominator_components
from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models import CorrelationFeedback, CorrelationRecord
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.transformations import SubUniverseStabilizer

logger = logging.getLogger(__name__)


def _has_self_correlation_failure(response_json: dict[str, Any]) -> bool:
    """Whether the platform checks report a failed SELF_CORRELATION check."""
    is_checks = response_json.get("is", {}).get("checks", [])
    if not isinstance(is_checks, list):
        is_checks = []
    checks = response_json.get("checks", [])
    if not isinstance(checks, list):
        checks = []
    all_checks = is_checks + checks
    for c in all_checks:
        if isinstance(c, dict):
            c_name = c.get("name") or c.get("check")
            c_res = c.get("result") or c.get("status")
            if c_name == "SELF_CORRELATION" and c_res in ("FAIL", "FAILED"):
                return True
    return False


def _parse_correlation_record(
    rec: Any, candidate_id: str | None
) -> CorrelationRecord | None:
    """Parse a dict or array-shaped correlation record."""
    if isinstance(rec, dict):
        target_id = (
            rec.get("id")
            or rec.get("target_alpha_id")
            or rec.get("alpha_id")
            or rec.get("alphaId")
            or "UNKNOWN"
        )
        c_val = (
            rec.get("correlation") if "correlation" in rec else rec.get("value", 0.0)
        )
        corr_val = float(c_val) if c_val is not None else 0.0
        sharpe = (
            float(rec["sharpe"])
            if "sharpe" in rec and rec["sharpe"] is not None
            else None
        )
        fitness = (
            float(rec["fitness"])
            if "fitness" in rec and rec["fitness"] is not None
            else None
        )
        return CorrelationRecord(
            target_alpha_id=str(target_id),
            correlation=corr_val,
            sharpe=sharpe,
            fitness=fitness,
            candidate_id=candidate_id,
        )
    elif isinstance(rec, (list, tuple)) and len(rec) >= 6:
        target_id = str(rec[0])
        c_val = rec[5]
        corr_val = float(c_val) if c_val is not None else 0.0
        sharpe = float(rec[6]) if len(rec) > 6 and rec[6] is not None else None
        fitness = float(rec[7]) if len(rec) > 7 and rec[7] is not None else None
        return CorrelationRecord(
            target_alpha_id=target_id,
            correlation=corr_val,
            sharpe=sharpe,
            fitness=fitness,
            candidate_id=candidate_id,
        )
    return None


def _collect_correlation_records(
    response_json: dict[str, Any], candidate_id: str | None
) -> list[CorrelationRecord]:
    """Gather correlated-alpha records from every response shape the platform uses."""
    correlated_records: list[CorrelationRecord] = []
    self_corr_data = (
        response_json.get("selfCorrelated")
        or response_json.get("self_correlated")
        or (response_json.get("is", {}) or {}).get("selfCorrelated")
        or (response_json.get("is", {}) or {}).get("self_correlated")
        or {}
    )

    if isinstance(self_corr_data, dict):
        records = self_corr_data.get("records") or self_corr_data.get("record_list")
        if isinstance(records, list):
            for rec in records:
                parsed = _parse_correlation_record(rec, candidate_id)
                if parsed is not None:
                    correlated_records.append(parsed)
        elif isinstance(records, dict):
            for target_id, c_val in records.items():
                correlated_records.append(
                    CorrelationRecord(
                        target_alpha_id=str(target_id),
                        correlation=float(c_val) if c_val is not None else 0.0,
                    )
                )
        else:
            for target_id, c_val in self_corr_data.items():
                if target_id not in ("records", "record_list") and isinstance(
                    c_val, (int, float)
                ):
                    correlated_records.append(
                        CorrelationRecord(
                            target_alpha_id=str(target_id),
                            correlation=float(c_val),
                        )
                    )
    elif isinstance(self_corr_data, list):
        for rec in self_corr_data:
            parsed = _parse_correlation_record(rec, candidate_id)
            if parsed is not None:
                correlated_records.append(parsed)

    if (
        not correlated_records
        and "records" in response_json
        and isinstance(response_json["records"], list)
    ):
        for rec in response_json["records"]:
            parsed = _parse_correlation_record(rec, candidate_id)
            if parsed is not None:
                correlated_records.append(parsed)
    return correlated_records


_IDENTIFIER_TOKEN = re.compile(r"\b[a-z_][a-z0-9_]*\b(?!\s*\()")


def _denominator_tokens(expression: str) -> list[str]:
    """Identifier tokens that appear inside the expression's denominators, in order."""
    tokens: list[str] = []
    for denominator in extract_denominator_components(expression or ""):
        for token in _IDENTIFIER_TOKEN.findall(denominator.lower()):
            if token not in tokens:
                tokens.append(token)
    return tokens


class CorrelationFeedbackParser:
    @staticmethod
    def parse_submit_response(
        alpha_id: str,
        status_code: int,
        response_json: dict[str, Any],
        expression: str = "",
        candidate_id: str | None = None,
    ) -> CorrelationFeedback | None:
        """Parse JSON response from API /alphas/{id}/submit when encountering HTTP 403 Forbidden
        or SELF_CORRELATION check failures. Extract selfCorrelated.records and analyze
        the denominator tokens observed in the expression (evidence, not a verdict).
        Supports dict records as well as array-of-arrays response formats:
        e.g., [["P07K2WdL", null, "EQUITY", "USA", "TOP3000", 0.743, 1.92, ...]]
        """
        has_self_corr_failure = _has_self_correlation_failure(response_json)
        if (
            status_code != 403
            and not has_self_corr_failure
            and "selfCorrelated" not in response_json
        ):
            return None

        correlated_records = _collect_correlation_records(response_json, candidate_id)
        max_corr = max((rec.correlation for rec in correlated_records), default=0.0)
        if "max_correlation" in response_json and isinstance(
            response_json["max_correlation"], (int, float)
        ):
            max_corr = max(max_corr, float(response_json["max_correlation"]))

        denominator_tokens = _denominator_tokens(expression)

        corr_ids = [r.target_alpha_id for r in correlated_records if r.target_alpha_id]
        return CorrelationFeedback(
            alpha_id=alpha_id,
            failed_check="SELF_CORRELATION",
            max_correlation=max_corr,
            correlated_records=correlated_records,
            detected_toxic_denominators=denominator_tokens,
            detected_toxic_operators=[],
            correlated_alpha_ids=corr_ids,
            raw_json=response_json,
        )

    @staticmethod
    def suggest_adaptive_sweeps(
        settings: dict[str, Any] | None = None,
        sharpe: float | None = None,
        fitness: float | None = None,
    ) -> list[dict[str, Any]]:
        """Suggest adaptive sweeping configurations (decay: 5 -> 15 -> 35, neutralization toggles)
        when a candidate fails SELF_CORRELATION but passes IS standards (Sharpe >= 1.25, Fitness >= 1.0).
        """
        if sharpe is not None and sharpe < 1.25:
            return []
        if fitness is not None and fitness < 1.0:
            return []

        curr_decay = int((settings or {}).get("decay", 5))
        curr_neut = str((settings or {}).get("neutralization", "SUBINDUSTRY")).upper()

        next_decays = (
            [15, 35]
            if curr_decay <= 5
            else ([35] if curr_decay <= 15 else [curr_decay + 10])
        )
        next_neuts = (
            ["INDUSTRY", "MARKET"] if curr_neut == "SUBINDUSTRY" else ["SUBINDUSTRY"]
        )

        configs: list[dict[str, Any]] = []
        for decay in next_decays:
            configs.append({"decay": decay, "neutralization": curr_neut})
        for neut in next_neuts:
            configs.append({"decay": curr_decay, "neutralization": neut})
        return configs


def _read_simulation_fields(sim_result: Any) -> tuple[Any, ...]:
    """Metrics, provenance and holdout fields from a dict- or object-shaped simulation."""
    if isinstance(sim_result, dict):
        return (
            sim_result.get("metrics", {}) or sim_result,
            sim_result.get("metric_sets"),
            sim_result.get("metrics_source"),
            sim_result.get("quality_grade"),
            sim_result.get("checks", []),
            sim_result.get("provenance"),
            sim_result.get("fitness_mode"),
            sim_result.get("train_dataset_id"),
            sim_result.get("test_dataset_id"),
            sim_result.get("execution_mode"),
            bool(sim_result.get("holdout_is_derived", False)),
        )
    return (
        getattr(sim_result, "metrics", {}) or {},
        getattr(sim_result, "metric_sets", None),
        getattr(sim_result, "metrics_source", None),
        getattr(sim_result, "quality_grade", None),
        getattr(sim_result, "checks", []) or [],
        getattr(sim_result, "provenance", None),
        getattr(sim_result, "fitness_mode", None),
        getattr(sim_result, "train_dataset_id", None),
        getattr(sim_result, "test_dataset_id", None),
        getattr(sim_result, "execution_mode", None),
        bool(getattr(sim_result, "holdout_is_derived", False)),
    )


class Evaluator:
    """Evaluator service for Alpha candidates, integrating Sub-Universe Stabilization Engine.

    Evaluates candidates against versioned evaluation policies. Automatically triggers
    NEEDS_STABILIZATION status and generates a Stabilization Remediation Plan when sub-universe
    Sharpe degradation (LOW_SUB_UNIVERSE_SHARPE < -0.40) or weight concentration (CONCENTRATED_WEIGHT)
    is detected.
    """

    def __init__(
        self,
        policy: EvaluationPolicy | None = None,
        catalog: BrainCatalog | None = None,
    ) -> None:
        self.policy = policy or EvaluationPolicy(
            version="default_v1", min_sharpe=1.25, min_fitness=1.0
        )
        self.catalog = catalog or default_catalog()
        self.stabilizer = SubUniverseStabilizer(catalog=self.catalog)

    def evaluate_alpha(
        self,
        sim_result: Any,
        expression: str = "",
        candidate_id: str = "candidate",
    ) -> EvaluationDecision:
        """Evaluate simulation result.

        When LOW_SUB_UNIVERSE_SHARPE or CONCENTRATED_WEIGHT risk is detected, assigns
        CandidateStatus.NEEDS_STABILIZATION and attaches stabilized remediation expression
        variants.
        """
        expr = expression
        if not expr:
            if isinstance(sim_result, dict):
                expr = sim_result.get("expression", "")
            else:
                expr = getattr(sim_result, "expression", "") or ""

        risk_summary = detect_sub_universe_risk(sim_result)

        (
            metrics,
            metric_sets,
            metrics_source,
            quality_grade,
            checks,
            provenance,
            fitness_mode,
            train_dataset_id,
            test_dataset_id,
            execution_mode,
            holdout_is_derived,
        ) = _read_simulation_fields(sim_result)

        # Explicitly simulated fixtures may use the compatibility view for
        # exploration. Missing, unfamiliar, or external execution provenance
        # remains fail-closed and cannot reach an independent evidence gate.
        execution_mode_value = getattr(execution_mode, "value", execution_mode)
        if execution_mode_value == "SIMULATED":
            holdout_is_derived = False

        decision = evaluate_simulation(
            candidate_id=candidate_id,
            metrics=metrics,
            metric_sets=metric_sets,
            policy=self.policy,
            metrics_source=metrics_source,
            quality_grade=quality_grade,
            checks=checks,
            expression=expr,
            provenance=provenance,
            fitness_mode=fitness_mode,
            train_dataset_id=train_dataset_id,
            test_dataset_id=test_dataset_id,
            holdout_is_derived=holdout_is_derived,
        )

        if risk_summary.has_risk:
            new_reasons = list(decision.rejection_reasons)
            for r in risk_summary.risk_reasons:
                if r not in new_reasons:
                    new_reasons.append(r)

            stabilized_variants: list[str] = []
            if expr:
                stabilized_variants = self.stabilizer.generate_stabilized_variants(expr)

            combined_remediations = list(decision.remediation_variants)
            for var in stabilized_variants:
                if var not in combined_remediations:
                    combined_remediations.append(var)

            return EvaluationDecision(
                candidate_id=decision.candidate_id,
                policy_version=decision.policy_version,
                passed=False,
                status=CandidateStatus.NEEDS_STABILIZATION,
                scorecard=decision.scorecard,
                rejection_reasons=new_reasons,
                can_invert=decision.can_invert,
                inversion_hint=decision.inversion_hint,
                inverted_expression=decision.inverted_expression,
                inverted_scorecard=decision.inverted_scorecard,
                remediation_variants=combined_remediations,
                provenance=decision.provenance,
                fitness_mode=decision.fitness_mode,
                train_dataset_id=decision.train_dataset_id,
                test_dataset_id=decision.test_dataset_id,
                risk_summary=risk_summary,
            )

        return decision
