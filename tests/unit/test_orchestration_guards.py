"""Focused contracts for autonomous orchestration safeguards."""

from brain_research.application.orchestration_guards import (
    ActivityPreflight,
    ExplorationClass,
    FailureController,
    classify_exploration,
    duplicate_disposition,
    validate_hypothesis_lineage,
)


def test_lineage_mismatch_blocks_candidate() -> None:
    result = validate_hypothesis_lineage(
        {
            "hypothesis_id": "h1",
            "mechanism": "risk compensation",
            "expected_direction": "positive",
            "horizon": 5,
        },
        {
            "hypothesis_id": "h1",
            "lineage": ["h1"],
            "mechanism": "analyst revision",
            "expression": "rank(close)",
        },
    )
    assert result.decision == "LINEAGE_MISMATCH"
    assert not result.admitted


def test_wrapper_mutation_is_not_new_exploration() -> None:
    result = classify_exploration(
        "rank(close)", "multiply(rank(close), 1)", mechanism="same"
    )
    assert result.classification is ExplorationClass.MUTATION
    assert not result.is_new_exploration
    assert result.parent_fingerprint


def test_semantic_duplicate_and_exact_duplicate_are_distinct() -> None:
    assert duplicate_disposition("rank(close)", "rank(close)").code == "EXACT_DUPLICATE"
    result = duplicate_disposition("rank(close)", "ts_rank(close, 5)")
    assert result.code == "SEMANTIC_DUPLICATE"
    assert result.similarity >= 0.8


def test_failure_controller_fails_fast_by_class() -> None:
    controller = FailureController(
        max_consecutive_failures=2, max_semantic_duplicates=2
    )
    assert controller.observe("METRIC_REJECT").fail_fast is False
    assert controller.observe("METRIC_REJECT").fail_fast is True
    controller.reset_on_novelty(improved=True)
    assert controller.observe("SEMANTIC_DUPLICATE").fail_fast is False
    assert controller.observe("SEMANTIC_DUPLICATE").fail_fast is True


def test_activity_preflight_fails_closed_and_reports_next_action() -> None:
    result = ActivityPreflight().check(
        {"paused": True, "authenticated": True, "quota": 1}
    )
    assert not result.allowed
    assert result.blocked_gate == "PAUSED"
    assert result.next_action == "RESUME"
