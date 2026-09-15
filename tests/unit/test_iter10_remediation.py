"""Unit tests for Iteration 10 Remediation fixes.

Tests:
1. Dedupe bypass for settings mutation (allows same AST expression on new simulation settings).
2. Bounded excluded expressions list (<= 50) scoped to active hypothesis/theme.
3. Dynamic re-research trigger when hypothesis queue is empty and hypotheses are exhausted.
"""

from __future__ import annotations

from brain_research.application.context_compiler import bound_excluded_expressions
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    CanonicalHypothesisCard,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    HypothesisStatus,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.nodes.expression_nodes import _dedupe
from brain_research.graph.nodes.persistence_nodes import _route_after_persist
from brain_research.graph.state import GraphStateModel


def test_dedupe_allows_settings_mutation_same_ast() -> None:
    """Dedupe node must NOT block a settings mutation candidate merely because its AST matches a prior experiment."""
    prior_exp = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-orig-1",
            expression="group_neutralize(rank(close), subindustry)",
            fingerprint="fp-orig-1",
        ),
        simulation=SimulationResult(
            operation_key="op-orig-1",
            candidate_id="cand-orig-1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            settings={"universe": "TOP2000", "decay": "10", "neutralization": "SUBINDUSTRY"},
        ),
        experiment_id="exp-orig-1",
    )

    smut_cand = AlphaCandidate(
        candidate_id="cand-smut-1",
        expression="group_neutralize(rank(close), subindustry)",
        fingerprint="fp-orig-1",
        lineage=["cand-orig-1", "settings_mutation"],
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Test hypothesis statement for settings mutation",
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp)

    state = GraphStateModel(
        run_id="run-smut-test",
        candidate=smut_cand,
        experiments=[prior_exp],
        simulation_settings={"universe": "TOP3000", "decay": "4", "neutralization": "SUBINDUSTRY"},
        hypothesis_card=card,
    )

    dedupe_node = _dedupe(duplicate_check=None)
    res = dedupe_node(state.to_state())

    cand_res = res.get("candidate", {})
    cand_status = cand_res.get("status") if isinstance(cand_res, dict) else getattr(cand_res, "status", None)
    assert cand_status in (CandidateStatus.STATIC_VALID, CandidateStatus.STATIC_VALID.value)


def test_bound_excluded_expressions_hypothesis_scope() -> None:
    """bound_excluded_expressions must bound output to <= 50 and prioritize active hypothesis scope."""
    all_excluded = [f"rank(field_{i})" for i in range(120)]
    exps = [
        CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=f"cand-{i}",
                expression=f"rank(field_{i})",
                fingerprint=f"fp-{i}",
                hypothesis_id="hyp-target" if i >= 80 else "hyp-other",
            ),
            experiment_id=f"exp-{i}",
            hypothesis_id="hyp-target" if i >= 80 else "hyp-other",
        )
        for i in range(120)
    ]

    result = bound_excluded_expressions(
        all_excluded,
        limit=50,
        hypothesis_id="hyp-target",
        experiments=exps,
    )

    assert len(result) <= 50
    assert "rank(field_119)" in result
    assert "rank(field_80)" in result


def test_route_after_persist_triggers_re_research_when_hypothesis_queue_empty() -> None:
    """_route_after_persist must route to research_agent when hypothesis_queue is empty and hypotheses are exhausted."""
    hyps = [
        ResearchHypothesis(
            hypothesis_id=f"hyp-{i}",
            statement=f"Exhausted hypothesis statement {i}",
            status=HypothesisStatus.EXHAUSTED,
        )
        for i in range(3)
    ]
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close)",
        fingerprint="fp-1",
        status=CandidateStatus.DUPLICATE,
    )
    state = GraphStateModel(
        run_id="run-reresearch-test",
        candidate=cand,
        hypotheses=hyps,
        hypothesis_queue=[],
        candidate_queue=[],
        next_candidate_queued=False,
        research_decision=ExperimentDecision.NEW_HYPOTHESIS,
        status=RunStatus.RUNNING,
        experiments=[],
    )

    route = _route_after_persist(state.to_state())
    assert route == "research_agent"
