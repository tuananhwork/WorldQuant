from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models_core import PolicySnapshot, RunStatus
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.decision_promotion import _submit_preflight_full


def test_submit_preflight_blocks_missing_readiness_certificate():
    candidate = ExpressionCompiler(default_catalog()).compile(
        candidate_id="cand-missing-readiness", expression="rank(close)"
    )
    state = initial_state(
        run_id="run-missing-readiness",
        candidate=candidate,
        policy=PolicySnapshot(
            version="p", submit_contract_verified=True, autonomous_submit_enabled=True
        ),
    )
    result = _submit_preflight_full(state)
    assert result["status"] == RunStatus.BLOCKED.value
    assert any(
        event.get("payload", {}).get("reason") == "CANDIDATE_NOT_ELIGIBLE_FOR_SUBMIT"
        for event in result["audit_events"]
    )
