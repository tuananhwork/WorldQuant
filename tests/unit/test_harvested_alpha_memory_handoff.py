"""Unit tests for Phase 3: Harvested alpha memory handoff and loop coordination."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
    RunStatus,
)
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
)
from brain_research.domain.run_state import GraphState, GraphStateModel
from brain_research.graph.nodes.decision_promotion import _submit_preflight_full


def test_submit_preflight_records_harvested_alpha_in_research_memory() -> None:
    """Verify that when submit_preflight defers submission due to POLICY_DISABLED,
    the qualified candidate expression is recorded in research_memory.submitted_alpha_exprs
    and promising_alphas so subsequent iterations retain it.
    """
    cand = AlphaCandidate(
        candidate_id="cand-harvest-01",
        expression="group_neutralize(rank(cashflow_op / cap), subindustry)",
        hypothesis_id="hyp-cashflow-1",
        status=CandidateStatus.EVALUATED,
        fingerprint="fp-cf-harvest",
    )
    sim = CandidateSimulation(
        operation_key="op-harvest",
        candidate_id="cand-harvest-01",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.35, "fitness": 1.10, "pnl": 800000.0, "turnover": 0.08},
        evidence_refs=["ref-01"],
        alpha_id="alpha-12345",
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-harvest-01",
        policy_version="test-v1",
        passed=True,
    )
    readiness = CandidateReadinessDecision(
        candidate_id="cand-harvest-01",
        readiness=CandidateReadiness.ELIGIBLE_FOR_SUBMIT,
        promising_for_exploration=True,
        qualified_for_promotion=True,
        eligible_for_submit=True,
        reasons=["EVALUATION_PASSED"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-cashflow-1",
        title="Operating Cash Flow Yield",
        statement="Operating cash flow yield to cap drives alpha.",
    )
    policy = PolicySnapshot(
        version="v1",
        autonomous_submit_enabled=False,
        submit_contract_verified=True,
    )

    state = GraphStateModel.from_state(
        cast(
            GraphState,
            {
                "run_id": "run-test-harvest",
                "candidate": cand,
                "current_hypothesis": hyp,
                "candidate_readiness": readiness,
                "simulation": sim,
                "evaluation": evaluation,
                "policy": policy,
                "research_memory": {
                    "submitted_alpha_exprs": [],
                    "promising_alphas": [],
                    "findings": [],
                },
            },
        )
    )

    mock_store = MagicMock()
    output = _submit_preflight_full(
        cast(GraphState, state.model_dump(mode="json")), submission_store=mock_store
    )

    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value

    # Verify research_memory was updated with the harvested alpha
    assert "research_memory" in output
    mem = output["research_memory"]
    assert cand.expression in mem.get("submitted_alpha_exprs", [])
    assert cand.expression in mem.get("promising_alphas", [])

    # Verify a finding was added for the harvested alpha
    findings = mem.get("findings", [])
    assert any(
        "cand-harvest-01" in str(f) and "harvested" in str(f).lower() for f in findings
    )


def test_build_research_prompt_injects_harvested_alphas_notice() -> None:
    """Verify build_research_prompt adds HARVESTED ALPHAS NOTICE when memory contains harvested alphas."""
    from brain_research.application.research_synthesis import PureLLMResearchGenerator
    from brain_research.config import Settings

    generator = PureLLMResearchGenerator(client=MagicMock(), settings=Settings())
    mem_dict: dict[str, Any] = {
        "submitted_alpha_exprs": [
            "group_neutralize(rank(cashflow_op / cap), subindustry)"
        ],
        "promising_alphas": ["cand-harvest-01"],
    }

    _, user_prompt = generator.build_research_prompt(
        topic="GENERAL_EQUITY",
        memory=mem_dict,
    )

    assert "HARVESTED ALPHAS NOTICE:" in user_prompt
    assert "strictly orthogonal" in user_prompt.lower()
