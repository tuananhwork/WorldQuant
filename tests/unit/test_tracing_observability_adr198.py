"""TDD Unit Tests for ADR-198:
Comprehensive Tracing & Observability Architecture Overhaul.
"""

from brain_research.application.tracing import (
    sanitize_root_trace_metadata,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.graph.nodes.evaluation_nodes import _evaluate
from brain_research.graph.nodes.evaluation_nodes_support import (
    compute_candidate_composite_score,
)


def test_sanitize_root_trace_metadata_filters_leaf_attributes() -> None:
    """Verify that sanitize_root_trace_metadata prevents child observation attributes
    such as variant_id, optimizer_step, test_index, worker_idx, operation_key from
    leaking into the root trace metadata.
    """
    raw_meta = {
        "run_id": "run-test-123",
        "version": "runtime-2026-10-08",
        "release": "50bc190",
        "environment": "local",
        "requested_iterations": 5,
        "iteration_limit": 5,
        "category": "PRICE_MOMENTUM_REVERSAL",
        # Leaked leaf attributes that must be stripped from root
        "candidate_id": "candidatepk-refine-0aa0181b-opt-s1v0",
        "variant_id": "candidatepk-refine-0aa0181b-opt-s1v0-decay-5",
        "optimizer_step": 2,
        "variant_index": 4,
        "test_index": 2,
        "worker_idx": 1,
        "node": "optimize_agent",
        "operation_key": "sim-opt-run-123",
    }

    clean_meta = sanitize_root_trace_metadata(raw_meta)

    # Allowed root run-level keys must be preserved
    assert clean_meta.get("run_id") == "run-test-123"
    assert clean_meta.get("version") == "runtime-2026-10-08"
    assert clean_meta.get("category") == "PRICE_MOMENTUM_REVERSAL"
    assert clean_meta.get("iteration_limit") == 5

    # Leaked leaf keys must be filtered out
    assert "variant_id" not in clean_meta
    assert "optimizer_step" not in clean_meta
    assert "test_index" not in clean_meta
    assert "worker_idx" not in clean_meta
    assert "operation_key" not in clean_meta
    assert "node" not in clean_meta


def test_compute_candidate_composite_score_includes_all_components() -> None:
    """Verify multi-objective composite score incorporates Sharpe, Fitness, Margin,
    Turnover penalty, checks penalty, and pass bonus.
    """
    metrics = {
        "sharpe": 1.75,
        "fitness": 1.11,
        "margin": 0.00081,
        "turnover": 0.35,
        "pnl": 7023850.0,
    }
    checks = [
        {"name": "LOW_SHARPE", "result": "PASS"},
        {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
    ]
    score_unpassed = compute_candidate_composite_score(metrics, checks, passed=False)
    score_passed = compute_candidate_composite_score(metrics, checks, passed=True)

    assert score_unpassed > 0.0
    # Pass bonus of +10.0 must be reflected
    assert round(score_passed - score_unpassed, 1) == 10.0


def test_evaluate_agent_output_includes_batch_overview_and_rejection_reasons() -> None:
    """Verify that _evaluate node outputs batch_overview, rejection_reasons at top level,
    and best_composite_score to prevent batch-overwrite blindspots.
    """
    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-1",
    )
    sim1 = SimulationResult(
        operation_key="op-1",
        candidate_id=cand1.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 1.75,
            "fitness": 1.11,
            "turnover": 0.35,
            "pnl": 7000000.0,
            "returns": 0.142,
        },
        checks=[
            {"name": "LOW_SHARPE", "result": "PASS"},
            {"name": "LOW_FITNESS", "result": "PASS"},
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
        ],
    )

    cand2 = AlphaCandidate(
        candidate_id="cand-2",
        expression="group_neutralize(ts_decay_linear(rank(volume), 5), subindustry)",
        fingerprint="fp-2",
    )
    sim2 = SimulationResult(
        operation_key="op-2",
        candidate_id=cand2.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 0.80,
            "fitness": 0.30,
            "turnover": 0.50,
            "pnl": 100000.0,
            "returns": 0.04,
        },
        checks=[
            {"name": "LOW_SHARPE", "result": "FAIL"},
            {"name": "LOW_FITNESS", "result": "FAIL"},
        ],
    )

    state = {
        "run_id": "run-eval-test",
        "iteration_id": "iteration-1",
        "candidate": cand1.model_dump(mode="json"),
        "simulation": sim1.model_dump(mode="json"),
        "candidate_batch": [
            cand1.model_dump(mode="json"),
            cand2.model_dump(mode="json"),
        ],
        "simulation_batch": [
            sim1.model_dump(mode="json"),
            sim2.model_dump(mode="json"),
        ],
        "evaluation_policy": {"version": "p1", "min_sharpe": 1.25, "min_fitness": 1.0},
    }

    result = _evaluate(state)

    # 1. rejection_reasons must be present in top-level output
    assert "rejection_reasons" in result, (
        "Expected rejection_reasons in top-level output"
    )
    assert "CONCENTRATED_WEIGHT" in str(
        result["rejection_reasons"]
    ) or "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT" in str(result["rejection_reasons"])

    # 2. batch_overview must summarize all evaluated candidates in the batch
    assert "batch_overview" in result or "batch_summary" in result
    overview = result.get("batch_overview") or result.get("batch_summary")
    assert len(overview) == 2, f"Expected 2 candidates in overview, got {len(overview)}"
    assert any(c.get("candidate_id") == "cand-1" for c in overview)
    assert any(c.get("candidate_id") == "cand-2" for c in overview)

    # 3. best_composite_score must be present
    assert "best_composite_score" in result or "composite_score" in result


def test_data_cartographer_output_summary_includes_contract_fields() -> None:
    """Verify that _extract_node_output_summary for data_cartographer_agent extracts
    theme, opportunity_id, target_categories, and selected_prompt_fields rather than empty status.
    """
    from brain_research.application.tracing import _extract_node_output_summary

    state_result = {
        "status": "RUNNING",
        "selected_prompt_fields": ["close", "volume", "adv20"],
        "allocation_contract": {
            "category": "PRICE_MOMENTUM_REVERSAL",
            "opportunity_id": "opp-price_mo-123",
            "target_categories": ["Price Volume", "Volatility"],
        },
    }

    summary = _extract_node_output_summary("data_cartographer_agent", state_result)

    assert summary.get("category") == "PRICE_MOMENTUM_REVERSAL"
    assert summary.get("opportunity_id") == "opp-price_mo-123"
    assert summary.get("selected_prompt_fields") == ["close", "volume", "adv20"]
    assert summary.get("prompt_fields_count") == 3


def test_analyze_output_summary_prunes_bloat_and_fixes_failure_category() -> None:
    """Verify that _extract_node_output_summary for analyze prunes diagnostic_report
    and ensures failure_category is a clean failure code, not a raw expression.
    """
    from brain_research.application.tracing import _extract_node_output_summary

    raw_expr = "group_neutralize(ts_decay_linear(multiply(-1, group_zscore(close, subindustry)), 5), subindustry)"
    state_result = {
        "status": "RUNNING",
        "candidate": {"candidate_id": "cand-test", "expression": raw_expr},
        "evaluation": {
            "passed": False,
            "rejection_reasons": ["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
            "failure_category": raw_expr,  # Bug in prior code: raw expression dumped into failure_category
        },
        "diagnostic_report": {
            "stability_flag": "STATIONARY_SIGNAL",
            "root_cause_attribution": "CONCENTRATED_WEIGHT",
            "fault_culprit": raw_expr,
            "huge_nested_field_1": {"a": [1, 2, 3] * 100},
            "huge_nested_field_2": {"b": [4, 5, 6] * 100},
        },
    }

    summary = _extract_node_output_summary("analyze", state_result)

    # 1. failure_category must be a clean failure code without '('
    assert "(" not in summary.get("failure_category", "")
    assert summary.get("failure_category") in (
        "CONCENTRATED_WEIGHT",
        "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT",
    )

    # 2. diagnostic_report must be pruned (no huge_nested_field)
    diag_rep = summary.get("diagnostic_report", {})
    assert "huge_nested_field_1" not in diag_rep
    assert "huge_nested_field_2" not in diag_rep
