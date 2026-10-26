"""Evaluation capability boundary."""

from __future__ import annotations

from collections.abc import Callable

from brain_research.application.evaluator import Evaluator
from brain_research.application.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import EvaluationDecision, SimulationResult
from brain_research.domain.transformations import SubUniverseStabilizer


class EvaluationAgent:
    """Score reconciled results using an immutable policy and no write tools."""

    def __init__(
        self, policy: EvaluationPolicy, catalog: BrainCatalog | None = None
    ) -> None:
        self.policy = policy
        self.catalog = catalog or default_catalog()

    def evaluate(
        self,
        *,
        candidate_id: str,
        simulation: SimulationResult,
        expression: str | None = None,
    ) -> EvaluationDecision:
        expr = expression
        if expr is None and hasattr(simulation, "expression"):
            expr = getattr(simulation, "expression", None)
        evaluator = Evaluator(policy=self.policy, catalog=self.catalog)
        return evaluator.evaluate_alpha(
            sim_result=simulation,
            expression=expr or "",
            candidate_id=candidate_id,
        )

    def extract_failure_reasons(
        self,
        decision: EvaluationDecision,
        simulation: SimulationResult | None = None,
    ) -> list[str]:
        """Extract standardized failure codes for metric-driven mutation engine.

        Categorizes threshold and check failures into actionable reasons:
        HIGH_TURNOVER, CONCENTRATED_WEIGHT, LOW_SHARPE, LOW_FITNESS.
        """
        reasons_set = set(decision.rejection_reasons)
        metrics = (simulation.metrics if simulation else {}) or decision.scorecard or {}

        extracted: list[str] = list(decision.rejection_reasons)

        turnover = metrics.get("turnover", 0.0)
        sharpe = metrics.get("sharpe", 0.0)
        fitness = metrics.get("fitness", 0.0)

        # Differentiate between HIGH_TURNOVER and LOW_TURNOVER against the active policy
        thresholds = resolve_policy_thresholds(self.policy)
        if (
            turnover > thresholds.max_turnover
            or "THRESHOLD_FAILED:max_turnover" in reasons_set
            or "HIGH_TURNOVER" in reasons_set
        ):
            if "HIGH_TURNOVER" not in extracted:
                extracted.append("HIGH_TURNOVER")
        elif (
            (0.0 < turnover <= thresholds.min_turnover)
            or "THRESHOLD_FAILED:min_turnover" in reasons_set
            or "LOW_TURNOVER" in reasons_set
        ):
            if "LOW_TURNOVER" not in extracted:
                extracted.append("LOW_TURNOVER")
        elif "THRESHOLD_FAILED:turnover" in reasons_set:
            if turnover > thresholds.max_turnover:
                if "HIGH_TURNOVER" not in extracted:
                    extracted.append("HIGH_TURNOVER")
            elif turnover <= thresholds.min_turnover:
                if "LOW_TURNOVER" not in extracted:
                    extracted.append("LOW_TURNOVER")

        # Stop conflating 'SUB_UNIVERSE' and 'VARIANCE' into 'CONCENTRATED_WEIGHT'.
        # Separate SUB_UNIVERSE risk from CONCENTRATED_WEIGHT.
        weight_concentration = (
            metrics.get("weight_concentration")
            or metrics.get("weight_concentration_ratio")
            or 0.0
        )
        if (
            weight_concentration > 0.20
            or "CONCENTRATED_WEIGHT" in reasons_set
            or "THRESHOLD_FAILED:weight_concentration" in reasons_set
            or any(
                "CONCENTRATED" in r.upper()
                or ("WEIGHT" in r.upper() and "CONCENTRAT" in r.upper())
                for r in reasons_set
            )
        ):
            if "CONCENTRATED_WEIGHT" not in extracted:
                extracted.append("CONCENTRATED_WEIGHT")

        if (
            (sharpe < 1.25 and sharpe != 0.0)
            or "THRESHOLD_FAILED:sharpe" in reasons_set
            or any("SHARPE" in r and "SUB_UNIVERSE" not in r for r in reasons_set)
        ):
            if "LOW_SHARPE" not in extracted:
                extracted.append("LOW_SHARPE")

        if (
            (fitness < 1.0 and fitness != 0.0)
            or "THRESHOLD_FAILED:fitness" in reasons_set
            or any("FITNESS" in r for r in reasons_set)
        ):
            if "LOW_FITNESS" not in extracted:
                extracted.append("LOW_FITNESS")

        su_sharpe = metrics.get("sub_universe_sharpe")
        if (
            any(
                "LOW_SUB_UNIVERSE_SHARPE" in r.upper()
                or ("SUB_UNIVERSE" in r.upper() and "SHARPE" in r.upper())
                or "SUB_UNIVERSE" in r.upper()
                for r in reasons_set
            )
            or (
                simulation
                and (simulation.metrics or {}).get("sub_universe_sharpe", 0.0) < -0.40
            )
            or (su_sharpe is not None and su_sharpe < -0.40)
        ):
            if "LOW_SUB_UNIVERSE_SHARPE" not in extracted:
                extracted.append("LOW_SUB_UNIVERSE_SHARPE")

        return list(dict.fromkeys(extracted))

    def remediate_stabilization_candidate(
        self,
        expression: str,
        simulation_fn: Callable[[str], SimulationResult] | None = None,
        min_sub_universe_sharpe: float = 0.50,
        explicit_candidates: list[str] | None = None,
    ) -> tuple[str | None, list[SimulationResult]]:
        """Simulate explicit candidate variants and select variant achieving sub-universe Sharpe > min_sub_universe_sharpe.

        Deterministic code must not fabricate hardcoded templates.
        """
        stabilizer = SubUniverseStabilizer(catalog=self.catalog)
        variants = stabilizer.generate_stabilized_variants(
            expression, explicit_candidates=explicit_candidates
        )
        results: list[SimulationResult] = []
        best_variant: str | None = None
        best_sharpe: float = -999.0

        if simulation_fn:
            for v in variants:
                res = simulation_fn(v)
                results.append(res)
                su_sharpe = (res.metrics or {}).get(
                    "sub_universe_sharpe", (res.metrics or {}).get("sharpe", -999.0)
                )
                if su_sharpe > min_sub_universe_sharpe and su_sharpe > best_sharpe:
                    best_sharpe = su_sharpe
                    best_variant = v
        return best_variant, results
