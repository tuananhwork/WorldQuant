"""Closed-loop experiment decisions for the contract-first pipeline."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from brain_research.domain.models import (
    CandidateExperiment,
    ExperimentBranch,
    ExperimentDecision,
    ExperimentDirective,
    ResearchFinding,
    StrictModel,
)


class ControllerInput(StrictModel):
    """Serializable controller input useful for replay and acceptance tests."""

    root_cause_code: str = ""
    finding_id: str | None = None
    parent_experiment_id: str | None = None
    history_count: int = 0
    prior_experiment_ids: list[str] = []
    branch_directives: list[str] = []


def _raw(value: Any) -> dict[str, Any]:
    if isinstance(value, StrictModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return dict(value)
    return {}


def _failure_code(
    finding: ResearchFinding | dict[str, Any] | None, explicit: str | None
) -> str:
    if explicit:
        return str(explicit).upper()
    if finding is None:
        return ""
    raw = _raw(finding)
    return str(raw.get("root_cause_code") or raw.get("failure_mode") or "").upper()


class ExperimentController:
    """Turn findings into bounded, non-repeating experiment directives.

    The controller is intentionally deterministic.  LLM reflection may add
    prose, but it cannot override the branch count, retry cap, or review/stop
    rules below.
    """

    def __init__(self, *, max_same_failure_mutations: int = 2) -> None:
        self.max_same_failure_mutations = max(1, max_same_failure_mutations)

    @staticmethod
    def _count(
        history: Sequence[CandidateExperiment | ResearchFinding | dict[str, Any]]
        | None,
        code: str,
    ) -> int:
        count = 0
        for item in history or []:
            raw = _raw(item)
            candidate_code = str(
                raw.get("root_cause_code")
                or raw.get("failure_mode")
                or (raw.get("failure_context") or {}).get("failure_code", "")
            ).upper()
            reasons = " ".join(
                str(value) for value in raw.get("rejection_reasons", [])
            ).upper()
            if code and (candidate_code == code or code in reasons):
                count += 1
        return count

    @staticmethod
    def _finding_actions(finding: ResearchFinding | dict[str, Any] | None) -> list[str]:
        if finding is None:
            return []
        raw = _raw(finding)
        actions = (
            raw.get("recommended_next_actions") or raw.get("branch_directives") or []
        )
        return [str(action) for action in actions if str(action).strip()][:8]

    def decide(
        self,
        *,
        root_cause_code: str | None = None,
        finding: ResearchFinding | dict[str, Any] | None = None,
        history: Sequence[CandidateExperiment | ResearchFinding | dict[str, Any]]
        | None = None,
        prior_experiment_ids: Sequence[str] | None = None,
        current_expression: str | None = None,
        metrics: dict[str, Any] | None = None,
        metrics_complete: bool = True,
        branch_directives: Sequence[str] | None = None,
    ) -> ExperimentDirective:
        code = _failure_code(finding, root_cause_code)
        history_count = self._count(history, code)
        if finding is not None:
            raw_finding = _raw(finding)
            history_count = max(
                history_count, int(raw_finding.get("history_count") or 0)
            )
        actions = list(branch_directives or self._finding_actions(finding))
        if not metrics_complete or any(
            value in {None, "pending"} for value in (metrics or {}).values()
        ):
            return ExperimentDirective(
                decision="NEEDS_REVIEW",
                root_cause_code=code or "METRICS_INCOMPLETE",
                reason="holdout, sub-period, correlation, or evaluation metrics are incomplete",
                simulate=False,
                stop=True,
                history_count=history_count,
                recommended_next_actions=actions
                or [
                    "Collect complete holdout and correlation evidence before promotion."
                ],
            )
        if code in {
            "LINEAGE_MISMATCH",
            "UNSUPPORTED_INTENT",
            "REQUIRED_INTENT_COVERAGE",
        }:
            return ExperimentDirective(
                decision=ExperimentDecision.MODIFY_HYPOTHESIS.value,
                root_cause_code=code,
                reason="reformulate the canonical hypothesis before generating or simulating an expression",
                simulate=False,
                stop=False,
                pivot=True,
                history_count=history_count,
                recommended_next_actions=actions
                or [
                    "Reformulate required intents and resolve them against the authoritative catalog."
                ],
            )

        if code in {"CATALOG_METADATA_UNKNOWN", "UNSUPPORTED_METADATA"}:
            return ExperimentDirective(
                decision="BLOCK_CANDIDATE",
                root_cause_code=code,
                reason="catalog metadata is incomplete; automatic retry would only guess field/operator semantics",
                simulate=False,
                stop=True,
                history_count=history_count,
                recommended_next_actions=actions
                or ["Enrich field and operator metadata, then replay the candidate."],
            )

        if code in {
            "EVENT_TYPE_INCOMPATIBLE",
            "OPERATOR_CONTRACT",
            "OPERATOR_SIGNATURE",
            "LOOKBACK_INVALID",
            "UNIT_MISMATCH",
        }:
            retry = history_count < 1
            return ExperimentDirective(
                decision="RETRY_CONTRACT_FIX" if retry else "BLOCK_CANDIDATE",
                root_cause_code=code,
                reason="repair the field/operator contract once before closing the failure basin",
                simulate=retry,
                stop=not retry,
                retry_count=min(history_count, 1),
                history_count=history_count,
                recommended_next_actions=actions
                or [
                    "Replace the incompatible field/operator with a catalog-valid contract."
                ],
            )

        if code in {
            "DENOMINATOR_INSTABILITY",
            "UNPROTECTED_DIVISION",
            "SEMANTIC_DENOMINATOR_UNSAFE",
        }:
            base = current_expression or "signal"
            branches = [
                ExperimentBranch(
                    branch_id="denominator-floor",
                    strategy="floor_or_regularize_denominator",
                    rationale="Bound the denominator with an authoritative, unit-compatible floor.",
                    proposed_expression=base,
                    parameters={
                        "independent_branch": True,
                        "regularization": "catalog_approved",
                    },
                ),
                ExperimentBranch(
                    branch_id="volatility-proxy",
                    strategy="replace_volatility_proxy",
                    rationale="Use a different authoritative volatility/liquidity family.",
                    proposed_expression=base,
                    parameters={
                        "independent_branch": True,
                        "field_family_change": True,
                    },
                ),
                ExperimentBranch(
                    branch_id="no-denominator",
                    strategy="remove_or_restructure_denominator",
                    rationale="Test the signal topology without the unstable denominator.",
                    proposed_expression=base,
                    parameters={"independent_branch": True, "topology_change": True},
                ),
            ]
            return ExperimentDirective(
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                root_cause_code=code,
                reason="denominator instability requires three independent branches",
                branches=branches,
                simulate=False,
                history_count=history_count,
                recommended_next_actions=actions,
            )

        if code in {
            "DUPLICATE",
            "EXACT_DUPLICATE",
            "SEMANTIC_DUPLICATE",
            "SEMANTIC_SATURATION",
            "FACTOR_THEME_SATURATED",
        }:
            saturation_count = history_count + 1
            should_stop = saturation_count >= 2
            return ExperimentDirective(
                decision=ExperimentDecision.EXPLORATION_JUMP.value
                if not should_stop
                else ExperimentDecision.ABANDON.value,
                root_cause_code=code,
                reason="exclude exact/semantic duplicate before simulation and move to a novel field/mechanism basin",
                simulate=False,
                stop=should_stop,
                pivot=not should_stop,
                history_count=history_count,
                saturation_count=saturation_count,
                recommended_next_actions=actions
                or [
                    "Change field family or economic mechanism; do not resubmit the duplicate."
                ],
            )

        if code in {
            "LOW_SHARPE",
            "LOW_FITNESS",
            "THRESHOLD_FAILED:SHARPE",
            "THRESHOLD_FAILED:FITNESS",
        }:
            if history_count >= self.max_same_failure_mutations:
                return ExperimentDirective(
                    decision=ExperimentDecision.EXPLORATION_JUMP.value,
                    root_cause_code=code,
                    reason="two mutations in the same failure basin did not improve metrics; pivot topology/field family",
                    simulate=False,
                    pivot=True,
                    stop=False,
                    history_count=history_count,
                    recommended_next_actions=actions
                    or [
                        "Switch field family and signal topology; adding only ts_zscore is prohibited."
                    ],
                )
            return ExperimentDirective(
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                root_cause_code=code,
                reason="change field family or topology before another simulation",
                simulate=False,
                history_count=history_count,
                recommended_next_actions=actions
                or [
                    "Use a different authoritative field family and topology; do not only wrap the expression in ts_zscore."
                ],
            )

        return ExperimentDirective(
            decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
            root_cause_code=code,
            reason="no blocking failure directive was observed",
            simulate=True,
            history_count=history_count,
            recommended_next_actions=actions,
        )

    next_directive = decide
    handle_failure = decide


__all__ = ["ControllerInput", "ExperimentController"]
