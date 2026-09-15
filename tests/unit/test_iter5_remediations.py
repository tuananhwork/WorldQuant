"""Unit tests for Iteration 5 remediation fixes."""

import pytest
from brain_research.domain.alpha import (
    AlphaCandidate,
    CandidateStatus,
    BrainCatalog,
    default_catalog,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    RunStatus,
    FailureContext,
)
from brain_research.graph.autonomous import (
    _route_after_persist,
    _persist_memory,
    _dedupe,
)
from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
    check_normalize_arity,
)
from brain_research.application.pipeline_contracts import ExpressionFeasibilityGate


def test_route_after_persist_continues_candidate_queue() -> None:
    """Requirement 1: _route_after_persist routes to static_validate when candidate_queue has remaining items."""
    cand1 = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close)",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-2",
        expression="zscore(volume)",
        fingerprint="fp-2",
        status=CandidateStatus.STATIC_VALID,
    )
    state: GraphState = {
        "run_id": "run-iter5-test",
        "candidate": cand1.model_dump(mode="json"),
        "candidate_queue": [cand2.model_dump(mode="json")],
        "next_candidate_queued": True,
        "status": RunStatus.RUNNING.value,
    }
    route = _route_after_persist(state)
    assert route == "static_validate"


def test_immediate_candidate_persistence_at_dedupe() -> None:
    """Requirement 2: _dedupe calls persist callback immediately when candidate passes deduplication."""
    cand = AlphaCandidate(
        candidate_id="cand-dedupe-1",
        expression="rank(returns)",
        fingerprint="fp-dedupe-1",
        status=CandidateStatus.STATIC_VALID,
    )
    state: GraphState = {
        "run_id": "run-iter5-dedupe",
        "candidate": cand.model_dump(mode="json"),
        "candidate_batch": [],
        "candidate_queue": [],
        "next_candidate_queued": False,
        "status": RunStatus.RUNNING.value,
        "experiments": [],
        "audit_events": [],
    }

    persisted_states: list[GraphStateModel] = []

    def mock_persist(s: GraphStateModel) -> None:
        persisted_states.append(s)

    def mock_dup_check(*args: object, **kwargs: object) -> bool:
        return False

    dedupe_node = _dedupe(duplicate_check=mock_dup_check, persist=mock_persist)
    res = dedupe_node(state)

    assert len(persisted_states) >= 1
    persisted_cand = persisted_states[0].candidate
    assert persisted_cand is not None
    assert persisted_cand.candidate_id == "cand-dedupe-1"
    assert persisted_cand.status == CandidateStatus.STATIC_VALID


def test_pass_diagnostic_context_to_next_queued_candidate() -> None:
    """Requirement 3: _persist_memory passes failure_context, reflection_directives, and diagnostic_culprits to next popped candidate."""
    cand1 = AlphaCandidate(
        candidate_id="cand-fail-1",
        expression="normalize(add(a, b), c)",
        fingerprint="fp-fail-1",
        status=CandidateStatus.REJECTED_EARLY,
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-queued-2",
        expression="rank(sales)",
        fingerprint="fp-queued-2",
        status=CandidateStatus.STATIC_VALID,
    )
    fc = FailureContext(
        candidate_id="cand-fail-1",
        failure_code="SIMULATION_ERROR: Invalid number of inputs : 2",
    )
    state: GraphState = {
        "run_id": "run-iter5-diag",
        "candidate": cand1.model_dump(mode="json"),
        "candidate_queue": [cand2.model_dump(mode="json")],
        "next_candidate_queued": False,
        "status": RunStatus.RUNNING.value,
        "failure_context": fc.model_dump(mode="json"),
        "reflection_directives": ["Avoid normalize 2-arg signature"],
        "diagnostic_culprits": ["normalize"],
        "experiments": [],
        "audit_events": [],
    }

    persist_node = _persist_memory(persist=None)
    output = persist_node(state)

    assert output.get("next_candidate_queued") is True
    assert output.get("candidate_id") == "cand-queued-2"
    assert output.get("failure_context") is not None
    assert output.get("failure_context", {}).get("failure_code") == "SIMULATION_ERROR: Invalid number of inputs : 2"
    assert output.get("reflection_directives") == ["Avoid normalize 2-arg signature"]
    assert output.get("diagnostic_culprits") == ["normalize"]


def test_strict_ast_validator_and_contracts_reject_multi_arg_normalize() -> None:
    """Requirement 4: StrictAstPreflightValidator and PipelineContractEnforcer block normalize(x, y)."""
    catalog = default_catalog()
    validator = StrictAstPreflightValidator(catalog)

    valid_expr = "normalize(returns)"
    invalid_expr = "normalize(returns, volume)"

    is_valid, errors = validator.validate_expression(valid_expr)
    assert is_valid is True
    assert errors == []

    is_valid, errors = validator.validate_expression(invalid_expr)
    assert is_valid is False
    assert any("OPERATOR_ARITY_MISMATCH" in err or "normalize" in err for err in errors)

    gate = ExpressionFeasibilityGate(catalog=catalog, mode="enforced")
    from brain_research.domain.models import CanonicalHypothesisCard, TransferabilityStatus
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-1",
        lineage_id="lin-1",
        statement="Test hypothesis",
        transferability_status=TransferabilityStatus.DIRECT,
        required_intents=["returns", "volume"],
    )
    result = gate.check(card=card, expression=invalid_expr)
    assert result.passed is False
    assert result.blocking_gate == "OPERATOR_OR_AST_CONTRACT"
    assert any("OPERATOR_ARITY_MISMATCH" in r for r in result.reasons)
