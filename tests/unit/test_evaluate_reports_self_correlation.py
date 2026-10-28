"""The evaluate node reports self-correlation for every alpha that clears in-sample."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.graph.nodes.evaluation_nodes import _evaluate

POLICY = {
    "version": "p1",
    "min_sharpe": 1.25,
    "min_fitness": 1.0,
    "max_self_correlation": 0.70,
}


def _state() -> dict[str, Any]:
    candidate = AlphaCandidate(
        candidate_id="cand-pass",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-pass",
    )
    simulation = SimulationResult(
        operation_key="op-pass",
        candidate_id=candidate.candidate_id,
        alpha_id="alpha-pass-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.8, "fitness": 1.1, "turnover": 0.35, "returns": 0.12},
        checks=[
            {"name": "LOW_SHARPE", "result": "PASS"},
            {"name": "LOW_FITNESS", "result": "PASS"},
            {"name": "SELF_CORRELATION", "result": "PENDING"},
        ],
    )
    return {
        "run_id": "run-self-corr",
        "iteration_id": "iteration-1",
        "candidate": candidate.model_dump(mode="json"),
        "simulation": simulation.model_dump(mode="json"),
        "candidate_batch": [candidate.model_dump(mode="json")],
        "simulation_batch": [simulation.model_dump(mode="json")],
        "evaluation_policy": POLICY,
    }


def _completed_payload(result: dict[str, Any]) -> dict[str, Any]:
    events = [
        e for e in result["audit_events"] if e["event_type"] == "EVALUATION_COMPLETED"
    ]
    return dict(events[-1]["payload"])


def test_passing_alpha_event_carries_its_platform_self_correlation() -> None:
    browser = MagicMock()
    browser.fetch_alpha_check.return_value = {
        "SELF_CORRELATION": {
            "name": "SELF_CORRELATION",
            "result": "PASS",
            "value": 0.4564,
        }
    }

    payload = _completed_payload(_evaluate(_state(), browser=browser))  # type: ignore[arg-type]

    assert payload["alpha_id"] == "alpha-pass-1"
    assert payload["self_correlation"] == 0.4564
    assert payload["self_correlation_limit"] == 0.70
    assert payload["self_correlation_status"] == "PASS"


def test_passing_alpha_whose_check_is_unavailable_is_flagged() -> None:
    browser = MagicMock()
    browser.fetch_alpha_check.return_value = {}

    payload = _completed_payload(_evaluate(_state(), browser=browser))  # type: ignore[arg-type]

    assert payload["alpha_id"] == "alpha-pass-1"
    assert payload["self_correlation_status"] == "UNAVAILABLE"


def test_alpha_rejected_for_self_correlation_alone_is_still_reported() -> None:
    browser = MagicMock()
    browser.fetch_alpha_check.return_value = {
        "SELF_CORRELATION": {
            "name": "SELF_CORRELATION",
            "result": "FAIL",
            "value": 0.923,
        }
    }

    payload = _completed_payload(_evaluate(_state(), browser=browser))  # type: ignore[arg-type]

    assert payload["self_correlation_status"] == "FAIL"
    assert payload["self_correlation"] == 0.923
