"""Unit tests for Finding 5: Prevent premature run exit when candidate mutation stalls."""


from brain_research.domain.models import ExperimentDecision, RunStatus
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.state import PolicySnapshot


def test_mutation_stall_triggers_fresh_research_fallback_when_budget_remains():
    """Verify that when candidate mutation stalls and hypothesis queue is empty,
    if research budget remains, the graph decision triggers fresh research fallback (NEW_HYPOTHESIS, status=RUNNING)
    rather than prematurely terminating with COMPLETED_WITHOUT_SUBMISSION.
    """
    policy = PolicySnapshot(version="1.0.0")
    state = {
        "run_id": "test-run-123",
        "iteration_id": "iter-1",
        "status": RunStatus.RUNNING.value,
        "research_topic": "Analyst Revision Drift",
        "source_manifest": ["abc123sha256hash"],
        "research_budget": {
            "max_total_experiments": 20,
            "experiments_consumed": 2,
            "max_hypotheses": 5,
            "per_hypothesis_budget": 3,
        },
        "policy": policy.model_dump(mode="json"),
        "hypothesis_queue": [],
        "experiments": [],
        "current_hypothesis": None,
        "candidate": None,
        "simulation": None,
        "evaluation": None,
    }

    output = _research_decision(state)

    # Status must NOT be COMPLETED_WITHOUT_SUBMISSION when budget/iterations remain!
    assert output.get("status") == RunStatus.RUNNING.value
    assert output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value


def test_mutation_stall_terminates_when_budget_exhausted():
    """Verify that when candidate mutation stalls and research budget is exhausted,
    the graph cleanly terminates with COMPLETED_WITHOUT_SUBMISSION.
    """
    policy = PolicySnapshot(version="1.0.0")
    state = {
        "run_id": "test-run-123",
        "iteration_id": "iter-10",
        "status": RunStatus.RUNNING.value,
        "research_topic": "Analyst Revision Drift",
        "source_manifest": ["abc123sha256hash"],
        "research_budget": {
            "max_total_experiments": 20,
            "experiments_consumed": 20,
            "max_hypotheses": 5,
            "per_hypothesis_budget": 3,
        },
        "policy": policy.model_dump(mode="json"),
        "hypothesis_queue": [],
        "experiments": [],
        "current_hypothesis": None,
        "candidate": None,
        "simulation": None,
        "evaluation": None,
    }

    output = _research_decision(state)

    # Status MUST be COMPLETED_WITHOUT_SUBMISSION when budget is fully exhausted
    assert output.get("status") == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    assert output.get("research_decision") == ExperimentDecision.ABANDON.value
