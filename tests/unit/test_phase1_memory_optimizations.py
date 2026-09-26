"""Unit tests for Phase 1 Memory & Knowledge Store Optimizations:
1. AST Normalization before Embedding.
2. Bounded & Filtered Snapshot / Memory Loading.
"""

from __future__ import annotations

import numpy as np
import pytest
from sqlalchemy import create_engine

from brain_research.domain.cartography import FactorTheme
from brain_research.domain.memory import (
    SemanticMemoryIndex,
    build_memory_signature,
    normalize_expression_ast,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    SimulationResult,
)
from brain_research.persistence.models import Base
from brain_research.persistence.runtime import DomainStateRepository


def _make_experiment(
    exp_id: str,
    expression: str,
    *,
    hypothesis_id: str = "hyp-test",
    theme: str | None = None,
    sharpe: float = 1.2,
    turnover: float = 0.3,
    fitness: float = 1.0,
    passed: bool = True,
    rejection_reasons: list[str] | None = None,
) -> CandidateExperiment:
    cand = AlphaCandidate(
        candidate_id=f"cand-{exp_id}",
        expression=expression,
        fingerprint=f"fp-{exp_id}",
    )
    sim = SimulationResult(
        operation_key=f"op-{exp_id}",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": fitness},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=passed,
        rejection_reasons=rejection_reasons or [],
    )
    return CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiment_id=f"exp-{exp_id}",
        hypothesis_id=hypothesis_id,
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": fitness},
        rejection_reasons=rejection_reasons or [],
        passed=passed,
    )


# ==============================================================================
# 1. AST Normalization before Embedding Tests
# ==============================================================================


def test_normalize_expression_ast_formatting_variants() -> None:
    """Expressions with whitespace/formatting differences normalize to identical AST."""
    expr1 = "ts_decay_linear( rank( close ) , 5 )"
    expr2 = "ts_decay_linear(rank(close), 5)"
    expr3 = "ts_decay_linear(   rank(   close   ),   5   )"

    norm1 = normalize_expression_ast(expr1)
    norm2 = normalize_expression_ast(expr2)
    norm3 = normalize_expression_ast(expr3)

    assert norm1 == "ts_decay_linear(rank(close),5)"
    assert norm1 == norm2 == norm3


def test_normalize_expression_ast_invalid_or_empty() -> None:
    """Invalid expressions or empty strings return the input string safely."""
    assert normalize_expression_ast("") == ""
    assert normalize_expression_ast("invalid((( syntax") == "invalid((( syntax"


def test_ast_normalization_produces_identical_signatures_and_embeddings() -> None:
    """SemanticMemoryIndex generates identical signatures and vectors for AST-equivalent expressions."""
    expr_spaced = "ts_decay_linear( rank( close ) , 5 )"
    expr_compact = "ts_decay_linear(rank(close), 5)"

    exp1 = _make_experiment("1", expr_spaced, hypothesis_id="hyp-shared")
    exp2 = _make_experiment("2", expr_compact, hypothesis_id="hyp-shared")

    index = SemanticMemoryIndex(dim=128)
    index.add_experiment(exp1)
    index.add_experiment(exp2)

    item1 = index.items[0]
    item2 = index.items[1]

    # Signatures must match exactly
    assert item1.signature == item2.signature
    assert "ts_decay_linear(rank(close),5)" in item1.signature

    # Tokens must match
    assert item1.tokens == item2.tokens

    # Embedding vectors must be identical
    assert np.array_equal(item1.vector, item2.vector)
    # Cosine similarity must be exactly 1.0
    cosine_sim = float(np.dot(item1.vector, item2.vector))
    assert abs(cosine_sim - 1.0) < 1e-6


def test_ast_normalization_for_findings() -> None:
    """SemanticMemoryIndex.add_finding normalizes expression AST before signature and embedding."""
    from types import SimpleNamespace

    f1 = SimpleNamespace(
        finding_id="f-1",
        hypothesis_id="hyp-1",
        hypothesis_statement="Momentum signal test",
        conclusion="Positive signal",
        confidence=0.8,
        expression="ts_decay_linear( rank( close ) , 5 )",
        tags=["close"],
        evidence_summary="Tested with positive alpha",
    )
    f2 = SimpleNamespace(
        finding_id="f-2",
        hypothesis_id="hyp-1",
        hypothesis_statement="Momentum signal test",
        conclusion="Positive signal",
        confidence=0.8,
        expression="ts_decay_linear(rank(close), 5)",
        tags=["close"],
        evidence_summary="Tested with positive alpha",
    )

    index = SemanticMemoryIndex(dim=128)
    index.add_finding(f1)
    index.add_finding(f2)

    assert index.items[0].signature == index.items[1].signature
    assert np.array_equal(index.items[0].vector, index.items[1].vector)


def test_build_memory_signature_normalize_ast_flag() -> None:
    """build_memory_signature normalizes expression when normalize_ast=True."""
    sig1 = build_memory_signature(
        theme="PRICE_MOMENTUM_REVERSAL",
        fields=["close"],
        hypothesis="Hypothesis test",
        expression="ts_decay_linear( rank( close ) , 5 )",
        outcome="PASSED",
        normalize_ast=True,
    )
    sig2 = build_memory_signature(
        theme="PRICE_MOMENTUM_REVERSAL",
        fields=["close"],
        hypothesis="Hypothesis test",
        expression="ts_decay_linear(rank(close), 5)",
        outcome="PASSED",
        normalize_ast=True,
    )
    assert sig1 == sig2
    assert "Expression: ts_decay_linear(rank(close),5)" in sig1


# ==============================================================================
# 2. Bounded & Filtered Snapshot / Memory Loading Tests
# ==============================================================================


@pytest.fixture
def populated_repo() -> DomainStateRepository:
    """Create an in-memory SQLite database populated with cross-theme experiments, findings, and snapshots."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    # 1. Populate experiments: 10 Price-Volume, 10 Fundamental
    for i in range(10):
        c_pv = AlphaCandidate(
            candidate_id=f"c-pv-{i}",
            expression=f"ts_rank(volume, {i + 2})",
            fingerprint=f"fp-pv-{i}",
        )
        repo.save_candidate(run_id="run-opt", iteration_id="iter-1", candidate=c_pv)
        repo.save_experiment(
            run_id="run-opt",
            experiment_id=f"exp-pv-{i}",
            hypothesis_id="hyp-pv",
            candidate_id=c_pv.candidate_id,
            experiment_type="INITIAL_ALPHA",
            metrics={"sharpe": 1.5, "turnover": 0.25},
            rejection_reasons=[],
            theme="PRICE_MOMENTUM_REVERSAL",
        )

        c_fund = AlphaCandidate(
            candidate_id=f"c-fund-{i}",
            expression=f"divide(ebitda_{i}, liabilities)",
            fingerprint=f"fp-fund-{i}",
        )
        repo.save_candidate(run_id="run-opt", iteration_id="iter-1", candidate=c_fund)
        repo.save_experiment(
            run_id="run-opt",
            experiment_id=f"exp-fund-{i}",
            hypothesis_id="hyp-fund",
            candidate_id=c_fund.candidate_id,
            experiment_type="INITIAL_ALPHA",
            metrics={"sharpe": 1.2, "turnover": 0.10},
            rejection_reasons=[],
            theme="FUNDAMENTAL_VALUATION",
        )

    # 2. Populate findings: 5 Price-Volume, 5 Fundamental
    for i in range(5):
        repo.save_finding(
            run_id="run-opt",
            finding_id=f"find-pv-{i}",
            hypothesis_id="hyp-pv",
            conclusion=f"Price volume pattern {i}",
            confidence=0.8,
            theme="PRICE_MOMENTUM_REVERSAL",
            target_fields=["volume"],
        )
        repo.save_finding(
            run_id="run-opt",
            finding_id=f"find-fund-{i}",
            hypothesis_id="hyp-fund",
            conclusion=f"Fundamental pattern {i}",
            confidence=0.75,
            theme="FUNDAMENTAL_VALUATION",
            target_fields=["ebitda"],
        )

    # 3. Populate hypotheses
    repo.save_hypothesis(
        run_id="run-opt",
        hypothesis_id="hyp-pv",
        statement="Price and volume signals provide predictive power",
        status="ACTIVE",
        tags=["PRICE_MOMENTUM_REVERSAL"],
    )
    repo.save_hypothesis(
        run_id="run-opt",
        hypothesis_id="hyp-fund",
        statement="Fundamental cash flow metrics generate sustainable alpha",
        status="ACTIVE",
        tags=["FUNDAMENTAL_VALUATION"],
    )

    # 4. Populate snapshot with patterns across themes
    patterns = [
        {
            "pattern_id": f"pat-pv-{i}",
            "pattern_text": f"High turnover on raw volume {i}",
            "theme": "PRICE_MOMENTUM_REVERSAL",
            "fail_count": 2,
            "confidence": 0.85,
        }
        for i in range(6)
    ] + [
        {
            "pattern_id": f"pat-fund-{i}",
            "pattern_text": f"Book value low variance {i}",
            "theme": "FUNDAMENTAL_VALUATION",
            "fail_count": 1,
            "confidence": 0.70,
        }
        for i in range(6)
    ]
    repo.save_memory_snapshot(
        run_id="run-opt",
        snapshot_id="snap-opt-1",
        cartography_json={"PRICE_MOMENTUM_REVERSAL": {"count": 10}},
        patterns_json=patterns,
    )

    return repo


def test_bounded_loading_strictly_enforces_limit(
    populated_repo: DomainStateRepository,
) -> None:
    """DomainStateRepository.load_research_memory strictly respects limit to prevent memory bloat."""
    limit = 4
    mem = populated_repo.load_research_memory(limit=limit)

    assert len(mem["experiments"]) <= limit
    assert mem["raw_experiment_count"] <= limit
    assert len(mem["findings"]) <= limit
    assert len(mem["hypotheses"]) <= limit
    assert len(mem["contextual_patterns"]) <= limit


def test_theme_filtered_loading_isolates_records(
    populated_repo: DomainStateRepository,
) -> None:
    """DomainStateRepository.load_research_memory filters by theme and respects limit."""
    limit = 5
    mem = populated_repo.load_research_memory(
        theme="PRICE_MOMENTUM_REVERSAL",
        limit=limit,
    )

    assert len(mem["experiments"]) <= limit
    assert len(mem["experiments"]) > 0
    # All loaded experiments must belong to the requested theme
    for exp in mem["experiments"]:
        assert exp["theme"] == "PRICE_MOMENTUM_REVERSAL"

    # All loaded findings must belong to the requested theme
    assert len(mem["findings"]) <= limit
    for finding in mem["findings"]:
        assert finding["theme"] == "PRICE_MOMENTUM_REVERSAL"

    # Contextual patterns from snapshot must be filtered by theme
    assert len(mem["contextual_patterns"]) <= limit
    for pat in mem["contextual_patterns"]:
        assert pat["theme"] == "PRICE_MOMENTUM_REVERSAL"


def test_theme_filtering_with_factor_theme_enum(
    populated_repo: DomainStateRepository,
) -> None:
    """Theme filtering works seamlessly when passed FactorTheme enum instance."""
    mem = populated_repo.load_research_memory(
        theme=FactorTheme.FUNDAMENTAL_VALUATION,
        limit=3,
    )
    assert len(mem["experiments"]) <= 3
    for exp in mem["experiments"]:
        assert exp["theme"] == "FUNDAMENTAL_VALUATION"


def test_snapshot_loading_theme_filter_and_limit(
    populated_repo: DomainStateRepository,
) -> None:
    """load_latest_memory_snapshot filters patterns by theme and bounds by limit."""
    snap = populated_repo.load_latest_memory_snapshot(
        theme="PRICE_MOMENTUM_REVERSAL",
        limit=3,
    )
    assert snap is not None
    assert len(snap["patterns_json"]) == 3
    for pat in snap["patterns_json"]:
        assert pat["theme"] == "PRICE_MOMENTUM_REVERSAL"
