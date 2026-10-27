"""Audit regressions: batch primary selection, queue validation, cartography skip."""

from __future__ import annotations

from typing import Any

from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import CandidateStatus, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.run_state import GraphState, initial_state
from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent
from brain_research.graph.nodes.evaluation_nodes import _evaluate
from brain_research.graph.nodes.expression_nodes import _static_validate

GOOD_EXPR = "group_neutralize(ts_decay_linear(rank(close), 10), industry)"
GOOD_METRICS = {"sharpe": 2.0, "fitness": 1.6, "turnover": 0.10, "margin": 0.004}


def _candidate(cid: str, expression: str = GOOD_EXPR) -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=cid,
        expression=expression,
        fingerprint=f"fp-{cid}",
        hypothesis_id="hyp-1",
    )


def _sim(
    cid: str,
    metrics: dict[str, float],
    checks: list[dict[str, Any]] | None = None,
) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="REAL",
        metrics=metrics,
        checks=checks or [],
    )


def _batch_state(
    cands: list[AlphaCandidate], sims: list[SimulationResult]
) -> GraphState:
    state = initial_state(
        run_id="run-audit-batch",
        iteration_id="iteration-1",
        candidate=cands[0],
        candidate_batch=cands,
    )
    state["simulation_batch"] = [s.model_dump(mode="json") for s in sims]
    state["catalog"] = default_catalog().model_dump(mode="json")
    return state


def test_batch_keeps_second_passed_candidate_in_queue_and_experiments() -> None:
    cands = [_candidate("cand-a"), _candidate("cand-b")]
    sims = [
        _sim("cand-a", GOOD_METRICS),
        _sim("cand-b", {**GOOD_METRICS, "sharpe": 1.8, "fitness": 1.4}),
    ]
    out = _evaluate(_batch_state(cands, sims))

    assert out["evaluation"]["passed"] is True
    primary = out["candidate_id"]
    other = "cand-b" if primary == "cand-a" else "cand-a"
    queue = {q["candidate_id"]: q for q in out["candidate_queue"]}
    assert other in queue
    assert primary not in queue
    assert queue[other]["status"] == CandidateStatus.EVALUATED.value
    passed_exp_ids = {
        e["candidate"]["candidate_id"]
        for e in out["experiments"]
        if e["evaluation"]["passed"] is True
    }
    assert {"cand-a", "cand-b"} <= passed_exp_ids


def test_batch_failed_members_are_not_kept_in_queue() -> None:
    cands = [_candidate("cand-ok"), _candidate("cand-bad")]
    sims = [
        _sim("cand-ok", GOOD_METRICS),
        _sim(
            "cand-bad",
            {"sharpe": 0.1, "fitness": 0.05, "turnover": 0.1},
            [{"name": "LOW_SHARPE", "result": "FAIL"}],
        ),
    ]
    out = _evaluate(_batch_state(cands, sims))

    assert out["candidate_id"] == "cand-ok"
    assert out["candidate_queue"] == []


def test_batch_primary_prefers_composite_score_over_raw_sharpe() -> None:
    cands = [_candidate("cand-high-sharpe"), _candidate("cand-balanced")]
    failing_checks = [
        {"name": "LOW_SHARPE", "result": "FAIL"},
        {"name": "LOW_FITNESS", "result": "FAIL"},
        {"name": "HIGH_TURNOVER", "result": "FAIL"},
    ]
    sims = [
        _sim(
            "cand-high-sharpe",
            {"sharpe": 0.62, "fitness": 0.2, "turnover": 0.9, "margin": 0.0},
            failing_checks,
        ),
        _sim(
            "cand-balanced",
            {"sharpe": 0.60, "fitness": 0.5, "turnover": 0.2, "margin": 0.003},
            [{"name": "LOW_SHARPE", "result": "FAIL"}],
        ),
    ]
    out = _evaluate(_batch_state(cands, sims))

    assert out["evaluation"]["passed"] is False
    assert out["candidate_id"] == "cand-balanced"


def test_static_validate_skips_invalid_queued_candidate() -> None:
    bad = _candidate("cand-bad", "invalid_syntax((")
    good = _candidate("cand-good")
    state = initial_state(
        run_id="run-audit-static",
        iteration_id="iteration-1",
        candidate=bad,
    )
    state["catalog"] = default_catalog().model_dump(mode="json")
    state["candidate_queue"] = [
        _candidate("cand-bad-2", "also_bad(").model_dump(mode="json"),
        good.model_dump(mode="json"),
    ]

    out = _static_validate(state)

    assert out["candidate"]["candidate_id"] == "cand-good"
    assert out["candidate"]["status"] == CandidateStatus.STATIC_VALID.value
    assert out["candidate_queue"] == []


def test_static_validate_all_queued_invalid_falls_back_to_failure() -> None:
    state = initial_state(
        run_id="run-audit-static-fail",
        iteration_id="iteration-1",
        candidate=_candidate("cand-bad", "invalid_syntax(("),
    )
    state["catalog"] = default_catalog().model_dump(mode="json")
    state["candidate_queue"] = [
        _candidate("cand-bad-2", "also_bad(").model_dump(mode="json")
    ]

    out = _static_validate(state)

    assert out["static_validation_failed"] is True
    assert out["candidate"]["status"] == CandidateStatus.BLOCKED.value
    assert out["candidate_queue"] == []


def test_cartographer_skips_agent_when_upstream_blocked() -> None:
    class ExplodingClient:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"LLM client must not be used: {name}")

    state = initial_state(run_id="run-audit-carto", iteration_id="iteration-1")
    state["status"] = "BLOCKED"

    out = _data_cartographer_agent(llm_client=ExplodingClient())(state)

    assert out["status"] == "BLOCKED"
    events = out["audit_events"] if "audit_events" in out else []
    assert any(
        "CARTOGRAPHY_SKIPPED" in str(ev) and "UPSTREAM_BLOCKED" in str(ev)
        for ev in events
    )


def test_static_validate_rejected_candidate_keeps_passed_backlog_in_queue() -> None:
    cands = [_candidate("cand-a"), _candidate("cand-b")]
    sims = [
        _sim("cand-a", GOOD_METRICS),
        _sim("cand-b", {**GOOD_METRICS, "sharpe": 1.8, "fitness": 1.4}),
    ]
    evaluated = _evaluate(_batch_state(cands, sims))
    backlog_id = evaluated["candidate_queue"][0]["candidate_id"]

    rejected = _candidate("cand-rejected").model_copy(
        update={"status": CandidateStatus.REJECTED_EARLY}
    )
    fresh = _candidate("cand-fresh")
    state = initial_state(
        run_id="run-audit-backlog",
        iteration_id="iteration-1",
        candidate=rejected,
    )
    state["catalog"] = default_catalog().model_dump(mode="json")
    state["experiments"] = evaluated["experiments"]
    state["candidate_queue"] = [
        evaluated["candidate_queue"][0],
        fresh.model_dump(mode="json"),
    ]

    out = _static_validate(state)

    assert out["candidate"]["candidate_id"] == "cand-fresh"
    assert [q["candidate_id"] for q in out["candidate_queue"]] == [backlog_id]
