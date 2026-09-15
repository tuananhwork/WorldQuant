"""Unit tests verifying Iteration 1 audit remediation root cause fixes.

Root causes remediated:
1. Cross-hypothesis Lineage Corruption (parent_experiment_id scoped to hypothesis_id)
2. Hypothesis-Scoped excluded_field_names (reset to [] on hypothesis transition)
3. Fallback Expression Field Repetition Trap (deduplication of required_matrix_fields)
4. AST Canonization & Unconstrained Denominator Local Gate Rejection
"""

from __future__ import annotations

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.generation import _catalog_fallback_expressions
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    semantic_signature,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CanonicalHypothesisCard,
    ExecutionMode,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.domain.transformations import has_unconstrained_divide
from brain_research.graph.autonomous import _evaluate_impl, _hypothesis_agent
from brain_research.graph.state import initial_state


def test_root_cause_1_parent_experiment_id_scoped_to_hypothesis():
    """Verify parent_experiment_id selects the last experiment belonging to the SAME hypothesis_id."""
    state = initial_state(run_id="run-rc1-lineage")
    catalog = default_catalog()

    exp_h1_1 = CandidateExperiment(
        experiment_id="exp-h1-1",
        hypothesis_id="hyp-1",
        candidate=AlphaCandidate(
            candidate_id="cand-1",
            expression="rank(close)",
            fingerprint="fp-1",
            hypothesis_id="hyp-1",
        ),
    )
    exp_h2_1 = CandidateExperiment(
        experiment_id="exp-h2-1",
        hypothesis_id="hyp-2",
        candidate=AlphaCandidate(
            candidate_id="cand-2",
            expression="rank(open)",
            fingerprint="fp-2",
            hypothesis_id="hyp-2",
        ),
    )

    state["experiments"] = [exp_h1_1.model_dump(mode="json"), exp_h2_1.model_dump(mode="json")]
    state["current_hypothesis"] = ResearchHypothesis(
        hypothesis_id="hyp-1",
        goal_id="goal-1",
        statement="Hypothesis 1 continuation",
    ).model_dump(mode="json")

    cand3 = AlphaCandidate(
        candidate_id="cand-3",
        expression="rank(high)",
        fingerprint="fp-3",
        hypothesis_id="hyp-1",
    )
    state["candidate"] = cand3.model_dump(mode="json")
    sim3 = SimulationResult(
        candidate_id="cand-3",
        operation_key="op-cand-3",
        execution_mode=ExecutionMode.REAL,
        status="SUCCEEDED",
        metrics={"sharpe": 0.85, "turnover": 0.10, "fitness": 0.40},
    )
    state["simulation"] = sim3.model_dump(mode="json")
    state["catalog"] = catalog.model_dump(mode="json") if hasattr(catalog, "model_dump") else {}

    output = _evaluate_impl(state)
    exps = output.get("experiments", [])
    assert len(exps) == 3
    new_exp = exps[-1]
    # New experiment for hyp-1 must have parent_experiment_id = exp-h1-1 (NOT exp-h2-1)
    assert new_exp["parent_experiment_id"] == "exp-h1-1"


def test_root_cause_2_excluded_field_names_reset_on_new_hypothesis():
    """Verify excluded_field_names is reset to [] when popping a new hypothesis from queue."""
    state = initial_state(run_id="run-rc2-excluded")
    state["excluded_field_names"] = ["bad_field_1", "bad_field_2"]
    state["research_packet"] = {
        "packet_id": "pkt-1",
        "hypothesis": "Test packet",
        "source_manifest": ["src-1"],
        "claims": [{"claim_id": "c1", "source_ids": ["src-1"], "text": "Claim 1", "as_of": "2026-01-01T00:00:00Z", "leakage_checked": True}],
        "created_at": "2026-01-01T00:00:00Z",
    }
    queued_hyp = ResearchHypothesis(
        hypothesis_id="hyp-queued-2",
        goal_id="goal-1",
        statement="Queued hypothesis statement",
    )
    state["hypothesis_queue"] = [queued_hyp.model_dump(mode="json")]

    output = _hypothesis_agent(state)
    assert output["excluded_field_names"] == []
    assert output["current_hypothesis"] is not None


def test_root_cause_3_catalog_fallback_expressions_deduplicates_matrix_fields():
    """Verify _catalog_fallback_expressions deduplicates repeated required fields."""
    catalog = default_catalog()
    # Pass duplicate matrix fields
    req_fields = ["close", "close", "close"]
    exprs = _catalog_fallback_expressions(catalog, limit=5, required_fields=req_fields)

    # None of the generated expressions should have repetitive self-folding add(add(add(rank(close), rank(close))))
    for expr in exprs:
        assert "add(add(zscore(close),zscore(close))" not in expr
        assert "add(add(rank(close),rank(close))" not in expr


def test_root_cause_4_unconstrained_divide_local_gate_rejection():
    """Verify local validators reject unconstrained division expressions."""
    validator = StrictAstPreflightValidator()
    raw_divide = "divide(sales, assets)"

    is_valid, errors = validator.validate_expression(raw_divide)
    assert is_valid is False
    assert any("UNCONSTRAINED_DIVIDE" in err for err in errors)

    gate = ExpressionFeasibilityGate()
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-test",
        lineage_id="hyp-test",
        statement="Test statement",
    )
    res = gate.check(card, raw_divide)
    assert res.passed is False
    assert any("UNCONSTRAINED_DIVIDE" in r for r in res.reasons)

    # Stabilized division must pass local divide check
    stabilized_divide = "divide(sales, add(abs(assets), 0.0001))"
    assert has_unconstrained_divide(stabilized_divide) is False


def test_root_cause_4_ast_canonization_redundant_wrappers():
    """Verify zscore(group_zscore(...)) produces identical semantic signature to group_zscore(...)."""
    expr_base = "group_zscore(sales, subindustry)"
    expr_wrapped = "zscore(group_zscore(sales, subindustry))"
    expr_abs_wrapped = "abs(group_zscore(sales, subindustry))"

    sig_base = semantic_signature(expr_base)
    sig_wrapped = semantic_signature(expr_wrapped)
    sig_abs_wrapped = semantic_signature(expr_abs_wrapped)

    assert sig_base == sig_wrapped
    assert sig_base == sig_abs_wrapped
