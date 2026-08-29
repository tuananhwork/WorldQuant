"""Unit tests for Research Memory store and ranked retrieval."""

from __future__ import annotations

from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    HypothesisStatus,
    ResearchFinding,
    ResearchHypothesis,
    SimulationResult,
)


def test_research_memory_stores_and_prioritizes_findings():
    memory = ResearchMemory()

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-momentum",
        statement="20-day momentum signal provides alpha",
        status=HypothesisStatus.ACTIVE,
    )
    memory.add_hypothesis(hyp)

    finding = ResearchFinding(
        finding_id="finding-mom-1",
        hypothesis_id="hyp-momentum",
        hypothesis_statement=hyp.statement,
        conclusion=("20-day momentum has strong signal (Sharpe 1.6) but high turnover"),
        confidence=0.85,
        evidence_summary="Tested 3 experiments. Smoothing needed.",
        tags=["momentum", "high_turnover"],
    )
    memory.add_finding(finding)

    cand = AlphaCandidate(
        candidate_id="c1",
        expression="ts_decay_linear(rank(close), 5)",
        fingerprint="fp1",
    )
    sim = SimulationResult(
        operation_key="op1",
        candidate_id="c1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.45, "turnover": 0.45, "fitness": 1.20},
    )
    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=EvaluationDecision(
            candidate_id="c1", policy_version="v1", passed=True
        ),
        hypothesis_id="hyp-momentum",
    )
    memory.add_experiment(exp)

    retrieved = memory.retrieve("momentum turnover")
    assert len(retrieved) > 0
    assert retrieved[0].item_type == "finding"
    assert "20-day momentum" in retrieved[0].summary

    assert "ts_decay_linear(rank(close), 5)" in memory.promising_alphas

    context = memory.format_for_planner("momentum")
    assert "Cross-Run Research Memory Context:" in context
    assert "[Key Findings]:" in context
    assert "20-day momentum" in context


def test_compute_match_score_returns_zero_on_no_intersection():
    from brain_research.domain.memory import _compute_match_score

    score = _compute_match_score({"foo", "bar"}, {"baz", "qux"})
    assert score == 0.0


def test_promising_alpha_item_id_uses_sha256_suffix():
    import hashlib

    memory = ResearchMemory()
    alpha_expr = "ts_decay_linear(rank(close), 5)"
    memory.record_promising_alpha(alpha_expr)

    retrieved = memory.retrieve("close")
    alpha_items = [item for item in retrieved if item.item_type == "promising_alpha"]
    assert len(alpha_items) == 1
    expected_hash = hashlib.sha256(alpha_expr.encode()).hexdigest()[:8]
    assert alpha_items[0].item_id == f"mem-alpha-{expected_hash}"
