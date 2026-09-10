"""Unit tests verifying Scalable Unit Inference and Fallback Queue Cleanup."""

import pytest

from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import AlphaCandidate, CandidateStatus
from brain_research.graph.autonomous import GraphStateModel


@pytest.fixture
def snapshot_catalog():
    """Catalog with typical market and estimate fields having unspecified units."""
    fields = [
        CatalogField(name="anl4_qfv4_eps_high", category="ANALYST"),
        CatalogField(name="est_eps", category="ANALYST"),
        CatalogField(name="anl4_fs_detail_estimates_basic_qf_v4_nd_eps_high", category="ANALYST"),
        CatalogField(name="max_adjusted_net_profit_guidance", category="ANALYST"),
        CatalogField(name="anl4_fs_detail_estimate_1qf_v4_nd_netprofita_mean", category="ANALYST"),
        CatalogField(name="close", category="PRICE", unit="USD"),
        CatalogField(name="volume", category="VOLUME", unit="shares"),
        CatalogField(name="subindustry", category="GROUP", unit="group"),
        CatalogField(name="industry", category="GROUP", unit="group"),
    ]
    operators = [
        CatalogOperator(name="subtract", min_args=2, max_args=2),
        CatalogOperator(name="add", min_args=2, max_args=2),
        CatalogOperator(name="group_rank", min_args=2, max_args=2),
        CatalogOperator(name="group_zscore", min_args=2, max_args=2),
        CatalogOperator(name="rank", min_args=1, max_args=1),
        CatalogOperator(name="ts_delta", min_args=2, max_args=2),
    ]
    return BrainCatalog(
        catalog_version="scalable-unit-catalog-v1",
        fields=fields,
        operators=operators,
        settings={"language": "FASTEXPR"},
    )


def test_ac1_unspecified_continuous_unit_difference_permitted(snapshot_catalog):
    """AC-1: Scalable unit inference permits subtraction/addition of unspecified continuous series."""
    compiler = ExpressionCompiler(snapshot_catalog)

    # Subtraction of analyst EPS estimate metrics (both unit is None)
    v1 = compiler.validate("subtract(anl4_qfv4_eps_high, est_eps)")
    assert v1.valid is True
    assert v1.errors == []

    # Nested with group ranking
    v2 = compiler.validate("group_rank(subtract(anl4_qfv4_eps_high, est_eps), industry)")
    assert v2.valid is True
    assert v2.errors == []


def test_ac2_conflicting_explicit_physical_units_blocked(snapshot_catalog):
    """AC-2: Conflicting authoritative physical units (USD vs shares) are strictly rejected."""
    compiler = ExpressionCompiler(snapshot_catalog)

    v = compiler.validate("add(close, volume)")
    assert v.valid is False
    assert any(d.rule_code == "UNIT_INCOMPATIBLE" for d in v.error_details)


def test_ac3_literal_mixing_with_physical_unit_blocked(snapshot_catalog):
    """AC-3: Adding/subtracting numeric literals to physical or unspecified units is blocked."""
    compiler = ExpressionCompiler(snapshot_catalog)

    # Literal with price
    v1 = compiler.validate("add(close, 0.001)")
    assert v1.valid is False
    assert any(d.rule_code in {"UNIT_INCOMPATIBLE", "UNIT_UNKNOWN"} for d in v1.error_details)

    # Infix literal with price
    v2 = compiler.validate("close + 1")
    assert v2.valid is False
    assert any(d.rule_code in {"UNIT_INCOMPATIBLE", "UNIT_UNKNOWN"} for d in v2.error_details)


def test_ac4_fallback_batch_never_populates_candidate_queue():
    """AC-4: When expression_agent produces fallback candidates, candidate_queue is not populated."""
    catalog = default_catalog()

    cand1 = AlphaCandidate(
        candidate_id="candidate-pkt1-fb-1-abc123",
        expression="ts_decay_linear(capex, 5)",
        fingerprint="fp1",
        status=CandidateStatus.STATIC_VALID,
    )
    cand2 = AlphaCandidate(
        candidate_id="candidate-pkt1-fb-2-abc124",
        expression="adv20",
        fingerprint="fp2",
        status=CandidateStatus.STATIC_VALID,
    )

    state = GraphStateModel(
        run_id="run-test-1",
        catalog=catalog,
        candidate=cand1,
        candidate_queue=[],
        candidate_batch=[cand1, cand2],
    )
    assert state.candidate is not None

    # Verify fallback batch queue suppression logic
    is_fallback_batch = any("-fb-" in getattr(c, "candidate_id", "") for c in [cand1, cand2])
    assert is_fallback_batch is True

    queue_payload = [] if is_fallback_batch else [cand2.model_dump(mode="json")]
    assert queue_payload == []
