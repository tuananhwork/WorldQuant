"""Unit tests for WorldQuant Brain observability and tracing upgrades."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, call, patch

from brain_research.application.tracing import (
    _extract_node_input_summary,
    _extract_node_output_summary,
    traced_graph_node,
)
from brain_research.application.tracing_core import (
    _ACTIVE_TRACE_CONTEXT,
    LangfuseTracer,
)
from brain_research.domain.run_state import GraphState
from tests.unit.otel_doubles import active_otel_span


def test_record_score_multi_tier_fallback() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()

    # Tier 1: Explicit trace_id takes highest precedence even when SDK context is None
    mock_client.get_current_trace_id.return_value = None
    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        LangfuseTracer.record_score(
            name="sharpe_ratio",
            value=1.85,
            data_type="NUMERIC",
            trace_id="explicit-trace-tier-1",
            observation_id="obs-1",
        )
        mock_client.create_score.assert_called_once_with(
            trace_id="explicit-trace-tier-1",
            observation_id="obs-1",
            name="sharpe_ratio",
            value=1.85,
            data_type="NUMERIC",
            metadata=None,
        )

    # Tier 2: SDK context when trace_id is not passed
    mock_client.reset_mock()
    mock_client.get_current_trace_id.return_value = "client-trace-tier-2"
    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        LangfuseTracer.record_score(
            name="evaluation_verdict",
            value="PASSED",
            data_type="CATEGORICAL",
        )
        mock_client.create_score.assert_called_once_with(
            trace_id="client-trace-tier-2",
            name="evaluation_verdict",
            value="PASSED",
            data_type="CATEGORICAL",
            metadata=None,
        )

    # Tier 3: ContextVar _ACTIVE_TRACE_CONTEXT fallback when SDK returns None
    mock_client.reset_mock()
    mock_client.get_current_trace_id.return_value = None
    token = _ACTIVE_TRACE_CONTEXT.set({"trace_id": "contextvar-trace-tier-3"})
    try:
        with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
            LangfuseTracer.record_score(
                name="evaluation_verdict",
                value="PASSED",
                data_type="CATEGORICAL",
                comment="cand-tier-3",
            )
            mock_client.create_score.assert_called_once_with(
                trace_id="contextvar-trace-tier-3",
                name="evaluation_verdict",
                value="PASSED",
                data_type="CATEGORICAL",
                metadata=None,
                comment="cand-tier-3",
            )
    finally:
        _ACTIVE_TRACE_CONTEXT.reset(token)

    # When no trace_id can be resolved at all, no call is made
    mock_client.reset_mock()
    mock_client.get_current_trace_id.return_value = None
    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        LangfuseTracer.record_score("turnover", 0.3)
        mock_client.create_score.assert_not_called()


def test_evaluate_node_extracts_scorecard_and_records_scores() -> None:
    LangfuseTracer.reset()
    mock_obs = MagicMock()
    mock_obs.trace_id = "trace-eval-test"
    mock_obs.id = "obs-eval-test"

    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = "trace-eval-test"
    obs_cm = MagicMock()
    obs_cm.__enter__.return_value = mock_obs
    mock_client.start_as_current_observation.return_value = obs_cm

    @traced_graph_node("evaluate", as_type="agent")
    def evaluate_node(state: GraphState) -> GraphState:
        return {
            **state,
            "status": "RUNNING",
            "evaluation": {
                "candidate_id": "cand-001",
                "policy_version": "v1.0.0",
                "passed": True,
                "scorecard": {
                    "sharpe": 1.75,
                    "fitness": 1.25,
                    "turnover": 0.28,
                },
                "rejection_reasons": [],
            },
        }

    input_state: GraphState = {
        "status": "RUNNING",
        "iteration_id": "iter-001",
        "trace_context": {"trace_id": "trace-eval-test", "parent_span_id": "root-span"},
        "candidate": {"candidate_id": "cand-001", "expression": "ts_rank(close, 10)"},
        "simulation": {
            "status": "SUCCESS",
            "metrics": {"sharpe": 1.75, "fitness": 1.25},
        },
    }

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        result = evaluate_node(input_state)

    assert result["status"] == "RUNNING"

    # Verify input_summary on start_as_current_observation
    start_call = mock_client.start_as_current_observation.call_args
    assert start_call is not None
    input_data = start_call.kwargs["input"]
    assert input_data["candidate_id"] == "cand-001"
    assert input_data["expression"] == "ts_rank(close, 10)"
    assert input_data["simulation_status"] == "SUCCESS"
    assert input_data["sim_metrics"] == {"sharpe": 1.75, "fitness": 1.25}

    # Verify output_summary updated on observation
    mock_obs.update.assert_called_once()
    update_call = mock_obs.update.call_args
    output = update_call.kwargs["output"]
    assert output["status"] == "RUNNING"
    assert output["passed"] is True
    assert output["verdict"] == "PASSED"
    assert output["sharpe"] == 1.75
    assert output["fitness"] == 1.25
    assert output["turnover"] == 0.28
    assert output["rejection_reasons"] == []

    # Verdict and metrics are recorded once each, on the evaluate observation
    meta = {"candidate_id": "cand-001", "stage": "evaluate"}
    expected_calls = [
        call(
            trace_id="trace-eval-test",
            observation_id="obs-eval-test",
            name=name,
            value=value,
            data_type=data_type,
            metadata=meta,
            comment="cand-001",
        )
        for name, value, data_type in (
            ("evaluation_verdict", "PASSED", "CATEGORICAL"),
            ("sharpe_ratio", 1.75, "NUMERIC"),
            ("fitness", 1.25, "NUMERIC"),
            ("turnover", 0.28, "NUMERIC"),
        )
    ]
    score_names = [c.kwargs["name"] for c in mock_client.create_score.call_args_list]
    assert len(score_names) == len(set(score_names))
    assert "evaluation_passed" not in score_names
    assert "level" not in update_call.kwargs
    assert update_call.kwargs["status_message"].startswith("PASSED cand-001")
    mock_client.create_score.assert_has_calls(expected_calls, any_order=True)


def test_evaluate_node_rejected_verdict() -> None:
    LangfuseTracer.reset()
    mock_obs = MagicMock()
    mock_obs.trace_id = "trace-eval-rej"
    mock_obs.id = "obs-eval-rej"

    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = "trace-eval-rej"
    obs_cm = MagicMock()
    obs_cm.__enter__.return_value = mock_obs
    mock_client.start_as_current_observation.return_value = obs_cm

    @traced_graph_node("evaluate", as_type="agent")
    def evaluate_rejected(state: GraphState) -> GraphState:
        return {
            **state,
            "status": "BLOCKED",
            "evaluation": {
                "candidate_id": "cand-002",
                "policy_version": "v1.0.0",
                "passed": False,
                "scorecard": {
                    "sharpe": 0.85,
                    "fitness": 0.45,
                    "turnover": 0.72,
                },
                "rejection_reasons": ["LOW_SHARPE", "LOW_FITNESS"],
            },
        }

    input_state: GraphState = {
        "status": "RUNNING",
        "iteration_id": "iter-002",
        "candidate": {"candidate_id": "cand-002", "expression": "ts_mean(returns, 5)"},
        "simulation": {"status": "SUCCESS", "metrics": {"sharpe": 0.85}},
    }

    with (
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
        active_otel_span(),
    ):
        evaluate_rejected(input_state)

    output = mock_obs.update.call_args.kwargs["output"]
    assert output["status"] == "BLOCKED"
    assert output["passed"] is False
    assert output["verdict"] == "REJECTED"
    assert output["sharpe"] == 0.85
    assert output["fitness"] == 0.45
    assert output["turnover"] == 0.72
    assert output["rejection_reasons"] == ["LOW_SHARPE", "LOW_FITNESS"]

    meta = {"candidate_id": "cand-002", "stage": "evaluate"}
    mock_client.create_score.assert_any_call(
        trace_id="trace-eval-rej",
        observation_id="obs-eval-rej",
        name="evaluation_verdict",
        value="REJECTED",
        data_type="CATEGORICAL",
        metadata=meta,
        comment="cand-002",
    )
    mock_client.create_score.assert_any_call(
        trace_id="trace-eval-rej",
        observation_id="obs-eval-rej",
        name="primary_failure_reason",
        value="LOW_SHARPE",
        data_type="CATEGORICAL",
        metadata=meta,
        comment="cand-002",
    )
    update_kwargs = mock_obs.update.call_args.kwargs
    assert update_kwargs["level"] == "WARNING"
    assert update_kwargs["status_message"].startswith(
        "REJECTED cand-002: LOW_SHARPE, LOW_FITNESS"
    )


def test_telemetry_matrix_nodes() -> None:
    # 1. load_catalog
    inp = _extract_node_input_summary(
        "load_catalog",
        {"status": "RUNNING", "simulation_settings": {"universe": "TOP3000"}},  # type: ignore[arg-type]
    )
    assert inp == {"status": "RUNNING", "universe": "TOP3000"}
    out = _extract_node_output_summary(
        "load_catalog",
        {
            "status": "RUNNING",
            "catalog": {
                "catalog_version": "2026.1",
                "fields": [{"id": "f1"}, {"id": "f2"}],
                "operators": [{"id": "op1"}],
            },
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "catalog_version": "2026.1",
        "field_count": 2,
        "operator_count": 1,
    }

    # 2. research_agent
    inp = _extract_node_input_summary(
        "research_agent",
        {"research_topic": "momentum reversals", "iteration_id": "iter-10"},  # type: ignore[arg-type]
    )
    assert inp == {"topic": "momentum reversals", "iteration_id": "iter-10"}
    out = _extract_node_output_summary(
        "research_agent",
        {
            "status": "RUNNING",
            "research_packet": {
                "packet_id": "pkt-1",
                "topic": "momentum reversals",
                "source_manifest": ["src1", "src2"],
                "has_falsifiable_contract": True,
            },
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "packet_id": "pkt-1",
        "topic": "momentum reversals",
        "source_count": 2,
        "has_falsifiable_contract": True,
        "evidence_quality": None,
        "fallback_reason": None,
        "source_uris": ["src1", "src2"],
        "target_categories": [],
        "target_field_keywords": [],
        "target_concepts": [],
        "claims_count": 0,
        "requested_source_count": None,
        "sufficient_for_promotion": False,
    }

    # 3. hypothesis_agent
    inp = _extract_node_input_summary(
        "hypothesis_agent",
        {
            "research_topic": "momentum",
            "research_packet": {
                "packet_id": "pkt-1",
                "hypothesis": "Mean reversion after 5d",
            },
        },  # type: ignore[arg-type]
    )
    assert inp == {
        "packet_id": "pkt-1",
        "packet_hypothesis": "Mean reversion after 5d",
        "research_topic": "momentum",
        "prior_hypotheses_count": 0,
        "card_hash": None,
    }
    out = _extract_node_output_summary(
        "hypothesis_agent",
        {
            "status": "RUNNING",
            "current_hypothesis": {
                "hypothesis_id": "hyp-10",
                "statement": "Mean reversion after 5d",
                "status": "ACCEPTED",
                "has_falsifiable_contract": True,
            },
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "hypothesis_id": "hyp-10",
        "statement": "Mean reversion after 5d",
        "hypothesis_status": "ACCEPTED",
        "contract_complete": True,
        "goal_id": None,
        "lineage_id": None,
        "card_hash": None,
        "transferability_status": None,
        "target_categories": [],
        "target_field_keywords": [],
        "target_concepts": [],
    }

    # 4. planner_agent
    inp = _extract_node_input_summary(
        "planner_agent",
        {
            "current_hypothesis": {"hypothesis_id": "hyp-10", "statement": "Test hyp"},
            "experiments": [{"id": "exp-1"}],
            "research_decision": "CONTINUE_HYPOTHESIS",
        },  # type: ignore[arg-type]
    )
    assert inp == {
        "hypothesis_id": "hyp-10",
        "hypothesis_statement": "Test hyp",
        "prior_experiments_count": 1,
        "research_decision": "CONTINUE_HYPOTHESIS",
        "target_universe": None,
        "target_region": None,
    }
    out = _extract_node_output_summary(
        "planner_agent",
        {
            "status": "RUNNING",
            "experiment_plan": {
                "plan_id": "plan-1",
                "experiment_type": "INITIAL_ALPHA",
                "objective": "Test objective",
            },
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "plan_id": "plan-1",
        "experiment_type": "INITIAL_ALPHA",
        "objective": "Test objective",
        "simulation_settings": {
            "universe": None,
            "delay": None,
            "neutralization": None,
            "decay": None,
            "truncation": None,
        },
        "target_universe": None,
        "target_region": None,
        "hypothesis_id": None,
        "parent_experiment_id": None,
        "expected_information_gain": None,
        "expected_cost": None,
        "priority": None,
        "required_intents": [],
    }

    # 5. expression_agent
    inp = _extract_node_input_summary(
        "expression_agent",
        {
            "experiment_plan": {
                "plan_id": "plan-1",
                "experiment_type": "INITIAL_ALPHA",
            },
            "current_hypothesis": {"hypothesis_id": "hyp-10"},
        },  # type: ignore[arg-type]
    )
    assert inp == {
        "plan_id": "plan-1",
        "experiment_type": "INITIAL_ALPHA",
        "hypothesis_id": "hyp-10",
    }
    out = _extract_node_output_summary(
        "expression_agent",
        {
            "status": "RUNNING",
            "candidate": {
                "candidate_id": "cand-01",
                "expression": "ts_rank(close, 5)",
                "fingerprint": "fp-123",
            },
            "candidate_batch": [{"id": "c1"}, {"id": "c2"}],
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "candidate_id": "cand-01",
        "expression": "ts_rank(close, 5)",
        "fingerprint": "fp-123",
        "batch_count": 2,
        "selected_prompt_fields": [],
        "prompt_fields_count": 0,
        "generated_candidate_count": None,
        "rejected_count": None,
        "prompt_model_version": None,
        "prompt_hash": None,
        "card_hash": None,
        "hypothesis_id": None,
        "plan_id": None,
        "budget_usage": {},
        "field_gate_status": None,
        "expression_coverage": None,
        "block_reason": None,
        "error_code": None,
        "error_message": None,
        "error_type": None,
    }

    # 6. static_validate
    inp = _extract_node_input_summary(
        "static_validate",
        {
            "candidate": {"candidate_id": "cand-01", "expression": "ts_rank(close, 5)"},
            "candidate_batch": [{"id": "c1"}],
        },  # type: ignore[arg-type]
    )
    assert inp == {
        "candidate_id": "cand-01",
        "expression": "ts_rank(close, 5)",
        "batch_count": 1,
    }
    out = _extract_node_output_summary(
        "static_validate",
        {
            "status": "RUNNING",
            "static_validation_failed": False,
            "candidate_batch": [{"id": "c1"}],
            "errors": [],
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "is_valid": True,
        "valid_count": 1,
        "errors": [],
        "candidate_id": None,
        "normalized_expression": None,
        "validation_event": None,
    }

    # 7. dedupe
    inp = _extract_node_input_summary(
        "dedupe",
        {
            "candidate": {
                "candidate_id": "cand-01",
                "expression": "ts_rank(close, 5)",
                "fingerprint": "fp-123",
            }
        },  # type: ignore[arg-type]
    )
    assert inp == {
        "candidate_id": "cand-01",
        "expression": "ts_rank(close, 5)",
        "fingerprint": "fp-123",
    }
    out = _extract_node_output_summary(
        "dedupe",
        {
            "status": "RUNNING",
            "candidate": {
                "candidate_id": "cand-01",
                "status": "DEDUPLICATED",
                "fingerprint": "fp-123",
            },
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "is_duplicate": False,
        "fingerprint": "fp-123",
        "candidate_status": "DEDUPLICATED",
        "consecutive_duplicates": None,
        "dedup_consecutive_failures": None,
        "candidate_queue_length": 0,
    }

    # 8. browser_simulate
    inp = _extract_node_input_summary(
        "browser_simulate",
        {
            "candidate": {"candidate_id": "cand-01", "expression": "ts_rank(close, 5)"},
            "simulation_settings": {"universe": "TOP3000", "delay": "1"},
        },  # type: ignore[arg-type]
    )
    assert inp == {
        "candidate_id": "cand-01",
        "expression": "ts_rank(close, 5)",
        "simulation_settings": {"universe": "TOP3000", "delay": "1"},
    }
    out = _extract_node_output_summary(
        "browser_simulate",
        {
            "status": "RUNNING",
            "simulation": {
                "status": "SUCCESS",
                "external_id": "sim-999",
                "metrics": {
                    "sharpe": 1.6,
                    "fitness": 1.1,
                    "turnover": 0.2,
                    "returns": 0.15,
                    "margin": 0.002,
                    "draw_down": 0.08,
                },
            },
        },  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "simulation_status": "SUCCESS",
        "extraction_status": "COMPLETED",
        "external_id": "sim-999",
        "alpha_id": None,
        "operation_key": None,
        "metrics_source": None,
        "provenance": None,
        "fitness_mode": None,
        "metrics": {
            "sharpe": 1.6,
            "fitness": 1.1,
            "turnover": 0.2,
            "returns": 0.15,
            "margin": 0.002,
            "draw_down": 0.08,
        },
        "metric_sets": {
            "names": [],
            "has_train": False,
            "has_test": False,
            "holdout_is_derived": False,
        },
        "train_dataset_id": None,
        "test_dataset_id": None,
        "activity_status": None,
        "activity_reason": None,
        "quality_grade": None,
        "checks_count": 0,
        "error_code": None,
        "metrics_summary": {
            "sharpe": 1.6,
            "fitness": 1.1,
            "turnover": 0.2,
            "returns": 0.15,
            "margin": 0.002,
            "draw_down": 0.08,
        },
    }

    # 9. analyze
    inp = _extract_node_input_summary(
        "analyze",
        {
            "candidate": {"candidate_id": "cand-01"},
            "evaluation": {
                "passed": False,
                "rejection_reasons": ["LOW_SHARPE"],
                "scorecard": {"sharpe": 0.9},
            },
        },  # type: ignore[arg-type]
    )
    assert inp == {
        "candidate_id": "cand-01",
        "passed": False,
        "rejection_reasons": ["LOW_SHARPE"],
        "scorecard": {"sharpe": 0.9},
    }
    out = _extract_node_output_summary(
        "analyze",
        {
            "status": "RUNNING",
            "evaluation": {"remediation_variants": ["variant_1"]},
            "findings": [{"id": "f1"}],
        },  # type: ignore[arg-type]
    )
    assert out["status"] == "RUNNING"
    assert out["remediation_variants"] == ["variant_1"]
    assert out["findings_count"] == 1

    # 10. research_decision
    inp = _extract_node_input_summary(
        "research_decision",
        {"findings": [{"id": "f1"}], "experiments": [{"id": "e1"}, {"id": "e2"}]},  # type: ignore[arg-type]
    )
    assert inp == {"findings_count": 1, "experiments_count": 2}
    out = _extract_node_output_summary(
        "research_decision",
        {"status": "RUNNING", "research_decision": "CONTINUE_HYPOTHESIS"},  # type: ignore[arg-type]
    )
    assert out == {
        "status": "RUNNING",
        "research_decision": "CONTINUE_HYPOTHESIS",
        "decision": "CONTINUE_HYPOTHESIS",
        "reason": None,
        "plan_id": None,
        "candidate_queue_length": None,
        "consecutive_jump_failures": None,
        "allocation_action": None,
        "experiment_type": None,
        "terminal_summary": None,
    }

    # 11. persist_memory
    inp = _extract_node_input_summary(
        "persist_memory",
        {"run_id": "run-001", "iteration_id": "iter-001"},  # type: ignore[arg-type]
    )
    assert inp == {
        "run_id": "run-001",
        "iteration_id": "iter-001",
        "experiments_count": 0,
        "findings_count": 0,
    }
    out = _extract_node_output_summary(
        "persist_memory",
        {"status": "COMPLETED"},  # type: ignore[arg-type]
    )
    assert out == {
        "status": "COMPLETED",
        "persisted": True,
        "persisted_experiment_count": 0,
        "persisted_finding_count": 0,
    }


def test_safe_fallbacks_on_empty_or_malformed_state() -> None:
    # None / empty state should not raise
    inp = _extract_node_input_summary("evaluate", {})
    assert inp["candidate_id"] is None
    assert inp["expression"] is None

    out = _extract_node_output_summary("evaluate", {})
    assert out["status"] is None
    assert out["passed"] is None
    assert out["verdict"] is None
    assert out["sharpe"] is None

    # Completely unknown node
    unknown_inp = _extract_node_input_summary(
        "unknown_custom_node", {"status": "CUSTOM", "iteration_id": "iter-x"}
    )
    assert unknown_inp == {"status": "CUSTOM", "iteration_id": "iter-x"}
    unknown_out = _extract_node_output_summary(
        "unknown_custom_node", {"status": "CUSTOM_OUT"}
    )
    assert unknown_out == {"status": "CUSTOM_OUT"}


def test_research_summary_uses_canonical_source_urls() -> None:
    out = _extract_node_output_summary(
        "research_agent",
        {
            "status": "RUNNING",
            "research_packet": {
                "packet_id": "packet-1",
                "source_manifest": ["arxiv-1"],
                "source_urls": {"arxiv-1": "https://arxiv.org/abs/1234.5678"},
            },
        },  # type: ignore[arg-type]
    )

    assert out["source_count"] == 1
    assert out["source_uris"] == ["https://arxiv.org/abs/1234.5678"]


def test_browser_submit_summary_keeps_submission_decision_evidence() -> None:
    summary = _extract_node_output_summary(
        "browser_submit",
        {
            "status": "RUNNING",
            "submission": {
                "status": "FAILED",
                "alpha_id": "alpha-1",
                "operation_key": "op-1",
                "checks": [
                    {"name": "SELF_CORRELATION", "result": "FAIL"},
                    {"name": "LOW_SHARPE", "result": "PENDING"},
                ],
                "sharpe": 0.4,
                "fitness": 0.2,
                "turnover": 0.5,
                "returns": -0.1,
                "evidence_refs": ["artifact://submission-1"],
            },
        },  # type: ignore[arg-type]
    )

    assert summary["submission_status"] == "FAILED"
    assert summary["failed_checks"] == ["SELF_CORRELATION"]
    assert summary["pending_checks"] == ["LOW_SHARPE"]
    assert summary["sharpe"] == 0.4
    assert summary["evidence_ref_count"] == 1


def test_opentelemetry_cross_context_safety_suppression() -> None:
    """Verify that OpenTelemetry cross-context detachment is safely handled without noisy tracebacks."""
    import logging
    import threading

    import opentelemetry.context

    from brain_research.application.tracing import (
        _configure_opentelemetry_context_safety,
    )

    _configure_opentelemetry_context_safety()

    captured_records: list[logging.LogRecord] = []

    class RecordCatcher(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured_records.append(record)

    catcher = RecordCatcher()
    otel_logger = logging.getLogger("opentelemetry.context")
    otel_logger.addHandler(catcher)

    try:
        token_holder: list[Any] = []

        def attach_in_thread():
            # Attach a context token in worker thread
            token = opentelemetry.context.attach(
                opentelemetry.context.Context({"test": 123})
            )
            token_holder.append(token)

        t = threading.Thread(target=attach_in_thread)
        t.start()
        t.join()

        assert len(token_holder) == 1
        worker_token = token_holder[0]

        # Detach in main thread (cross-context)
        opentelemetry.context.detach(worker_token)

        # Ensure no "Failed to detach context" exception was logged to records
        for rec in captured_records:
            assert "Failed to detach context" not in rec.getMessage()
            if rec.exc_info and len(rec.exc_info) > 1:
                assert not isinstance(rec.exc_info[1], ValueError)
    finally:
        otel_logger.removeHandler(catcher)
