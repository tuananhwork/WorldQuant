"""Closed-loop experiment decisions for the contract-first pipeline."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from brain_research.domain.models import (
    CandidateExperiment,
    ExperimentBranch,
    ExperimentDecision,
    ExperimentDirective,
)
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import ResearchFinding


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


class _DirectiveDecision:
    """Method-object form of `ExperimentController.decide`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ExperimentController") -> None:
        self.owner = owner

    def run(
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
        self.root_cause_code = root_cause_code
        self.finding = finding
        self.history = history
        self.prior_experiment_ids = prior_experiment_ids
        self.current_expression = current_expression
        self.metrics = metrics
        self.metrics_complete = metrics_complete
        self.branch_directives = branch_directives
        self.code = _failure_code(self.finding, self.root_cause_code)
        self.history_count = self.owner._count(self.history, self.code)
        if self.finding is not None:
            self.raw_finding = _raw(self.finding)
            self.history_count = max(
                self.history_count, int(self.raw_finding.get("history_count") or 0)
            )
        self.actions = list(
            self.branch_directives or self.owner._finding_actions(self.finding)
        )
        early = self._decide_incomplete_metrics()
        if early is not None:
            return early
        early = self._decide_contract_blocks()
        if early is not None:
            return early

        early = self._decide_contract_fix()
        if early is not None:
            return early

        early = self._decide_denominator_branches()
        if early is not None:
            return early

        early = self._decide_duplicate_saturation()
        if early is not None:
            return early

        early = self._decide_low_performance()
        if early is not None:
            return early

        return ExperimentDirective(
            decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
            root_cause_code=self.code,
            reason="no blocking failure directive was observed",
            simulate=True,
            history_count=self.history_count,
            recommended_next_actions=self.actions,
        )

    def _decide_incomplete_metrics(self) -> ExperimentDirective | None:
        """Request review when headline metrics are incomplete."""
        if not self.metrics_complete or any(
            value in {None, "pending"} for value in (self.metrics or {}).values()
        ):
            return ExperimentDirective(
                decision="NEEDS_REVIEW",
                root_cause_code=self.code or "METRICS_INCOMPLETE",
                reason="holdout, sub-period, correlation, or evaluation metrics are incomplete",
                simulate=False,
                stop=True,
                history_count=self.history_count,
                recommended_next_actions=self.actions
                or ["Holdout, correlation, or evaluation evidence is incomplete."],
            )
        return None

    def _decide_contract_blocks(self) -> ExperimentDirective | None:
        """Modify the hypothesis or block the candidate on lineage/metadata failures."""
        if self.code in {
            "LINEAGE_MISMATCH",
            "UNSUPPORTED_INTENT",
            "REQUIRED_INTENT_COVERAGE",
        }:
            return ExperimentDirective(
                decision=ExperimentDecision.MODIFY_HYPOTHESIS.value,
                root_cause_code=self.code,
                reason="reformulate the canonical hypothesis before generating or simulating an expression",
                simulate=False,
                stop=False,
                pivot=True,
                history_count=self.history_count,
                recommended_next_actions=self.actions
                or [
                    f"Required intents are not resolved against the catalog ({self.code})."
                ],
            )

        if self.code in {"CATALOG_METADATA_UNKNOWN", "UNSUPPORTED_METADATA"}:
            return ExperimentDirective(
                decision="BLOCK_CANDIDATE",
                root_cause_code=self.code,
                reason="catalog metadata is incomplete; automatic retry would only guess field/operator semantics",
                simulate=False,
                stop=True,
                history_count=self.history_count,
                recommended_next_actions=self.actions
                or ["Catalog field or operator metadata is incomplete."],
            )
        return None

    def _decide_contract_fix(self) -> ExperimentDirective | None:
        """Retry a contract fix once, then block the candidate."""
        if self.code in {
            "EVENT_TYPE_INCOMPATIBLE",
            "OPERATOR_CONTRACT",
            "OPERATOR_SIGNATURE",
            "LOOKBACK_INVALID",
            "UNIT_MISMATCH",
        }:
            self.retry = self.history_count < 1
            return ExperimentDirective(
                decision="RETRY_CONTRACT_FIX" if self.retry else "BLOCK_CANDIDATE",
                root_cause_code=self.code,
                reason="repair the field/operator contract once before closing the failure basin",
                simulate=self.retry,
                stop=not self.retry,
                retry_count=min(self.history_count, 1),
                history_count=self.history_count,
                recommended_next_actions=self.actions
                or [f"Field/operator contract violation observed ({self.code})."],
            )
        return None

    def _decide_denominator_branches(self) -> ExperimentDirective | None:
        """Branch independently on denominator instability."""
        if self.code in {
            "DENOMINATOR_INSTABILITY",
            "UNPROTECTED_DIVISION",
            "SEMANTIC_DENOMINATOR_UNSAFE",
        }:
            self.base = self.current_expression or "signal"
            self.branches = [
                ExperimentBranch(
                    branch_id="denominator-floor",
                    strategy="floor_or_regularize_denominator",
                    rationale="Independent branch on the denominator term.",
                    proposed_expression=self.base,
                    parameters={
                        "independent_branch": True,
                        "regularization": "catalog_approved",
                    },
                ),
                ExperimentBranch(
                    branch_id="volatility-proxy",
                    strategy="replace_volatility_proxy",
                    rationale="Independent branch on the volatility/liquidity input.",
                    proposed_expression=self.base,
                    parameters={
                        "independent_branch": True,
                        "field_family_change": True,
                    },
                ),
                ExperimentBranch(
                    branch_id="no-denominator",
                    strategy="remove_or_restructure_denominator",
                    rationale="Independent branch on the overall signal topology.",
                    proposed_expression=self.base,
                    parameters={"independent_branch": True, "topology_change": True},
                ),
            ]
            return ExperimentDirective(
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                root_cause_code=self.code,
                reason="denominator instability requires three independent branches",
                branches=self.branches,
                simulate=False,
                history_count=self.history_count,
                recommended_next_actions=self.actions,
            )
        return None

    def _decide_duplicate_saturation(self) -> ExperimentDirective | None:
        """Jump away from duplicated or saturated regions."""
        if self.code in {
            "DUPLICATE",
            "EXACT_DUPLICATE",
            "SEMANTIC_DUPLICATE",
            "SEMANTIC_SATURATION",
            "FACTOR_THEME_SATURATED",
        }:
            self.saturation_count = self.history_count + 1
            self.should_stop = self.saturation_count >= 2
            return ExperimentDirective(
                decision=ExperimentDecision.EXPLORATION_JUMP.value
                if not self.should_stop
                else ExperimentDecision.ABANDON.value,
                root_cause_code=self.code,
                reason="exclude exact/semantic duplicate before simulation and move to a novel field/mechanism basin",
                simulate=False,
                stop=self.should_stop,
                pivot=not self.should_stop,
                history_count=self.history_count,
                saturation_count=self.saturation_count,
                recommended_next_actions=self.actions
                or [
                    f"Duplicate or saturated field family observed ({self.code}); "
                    f"saturation count {self.saturation_count}."
                ],
            )
        return None

    def _decide_low_performance(self) -> ExperimentDirective | None:
        """Mutate or jump on repeated low Sharpe/fitness."""
        if self.code in {
            "LOW_SHARPE",
            "LOW_FITNESS",
            "THRESHOLD_FAILED:SHARPE",
            "THRESHOLD_FAILED:FITNESS",
        }:
            if self.history_count >= self.owner.max_same_failure_mutations:
                return ExperimentDirective(
                    decision=ExperimentDecision.EXPLORATION_JUMP.value,
                    root_cause_code=self.code,
                    reason="two mutations in the same failure basin did not improve metrics; pivot topology/field family",
                    simulate=False,
                    pivot=True,
                    stop=False,
                    history_count=self.history_count,
                    recommended_next_actions=self.actions
                    or [
                        f"{self.history_count} mutation(s) in this failure basin ({self.code}) "
                        "did not improve metrics."
                    ],
                )
            return ExperimentDirective(
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                root_cause_code=self.code,
                reason="change field family or topology before another simulation",
                simulate=False,
                history_count=self.history_count,
                recommended_next_actions=self.actions
                or [
                    f"Metrics failed the policy hurdle ({self.code}); "
                    f"{self.history_count} prior attempt(s) in this basin."
                ],
            )
        return None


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
        return _DirectiveDecision(self).run(
            root_cause_code=root_cause_code,
            finding=finding,
            history=history,
            prior_experiment_ids=prior_experiment_ids,
            current_expression=current_expression,
            metrics=metrics,
            metrics_complete=metrics_complete,
            branch_directives=branch_directives,
        )

    next_directive = decide
    handle_failure = decide


__all__ = ["ControllerInput", "ExperimentController"]
