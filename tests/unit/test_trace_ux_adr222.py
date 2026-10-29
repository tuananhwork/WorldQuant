"""ADR-222: Langfuse trace UX — run scope, stable names, outcome summaries."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_kpis import (
    experiment_kpis,
    kpi_headline,
    new_experiments,
)
from brain_research.application.tracing_names import (
    NODE_OBSERVATION_TYPES,
    SCORE_STAGE_EVALUATE,
    SCORE_STAGE_OPTIMIZER,
    stage_score_name,
)
from brain_research.application.tracing_run_scope import (
    propagated_metadata,
    split_lane_run_id,
)
from brain_research.application.tracing_scores import (
    record_candidate_scores,
    simulation_status,
    tool_result_status,
    verdict_status,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.graph.autonomous_edges import AUTONOMOUS_NODE_NAMES
from brain_research.llm_contracts.tools.base import BaseTool


def _experiment(
    cid: str, sharpe: float | None, passed: bool, reasons: list[str] | None = None
) -> CandidateExperiment:
    metrics = {"sharpe": sharpe, "fitness": 1.0, "turnover": 0.3} if sharpe else {}
    return CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id=cid, expression="rank(close)", fingerprint=cid
        ),
        metrics=metrics,
        passed=passed,
        rejection_reasons=reasons or [],
    )


@pytest.mark.parametrize(
    ("run_id", "expected"),
    [
        ("run-abc-lane0", ("run-abc", 0)),
        ("run-abc-lane12", ("run-abc", 12)),
        ("run-abc", ("run-abc", None)),
        ("run-lane-x", ("run-lane-x", None)),
    ],
)
def test_split_lane_run_id(run_id: str, expected: tuple[str, int | None]) -> None:
    assert split_lane_run_id(run_id) == expected


def test_propagated_metadata_is_short_strings_only() -> None:
    meta = propagated_metadata(
        {
            "run_id": "run-1",
            "lane": 2,
            "iteration_id": None,
            "release": "x" * 201,
            "source_uris": ["a", "b"],
        }
    )
    assert meta == {"run_id": "run-1", "lane": "2"}


def test_experiment_kpis_counts_only_new_experiments() -> None:
    prior = _experiment("old", 3.0, True)
    experiments = [
        prior,
        _experiment("a", 1.1, False, ["THRESHOLD_FAILED:sharpe"]),
        _experiment("b", 1.8, True),
        _experiment("c", 0.4, False, ["THRESHOLD_FAILED:sharpe"]),
        _experiment("d", None, False, ["SIMULATION_FAILED"]),
    ]

    kpis = experiment_kpis(new_experiments(experiments, [prior.model_dump()]))

    assert kpis["experiments"] == 4
    assert kpis["is_passes"] == 1
    assert kpis["best_sharpe"] == 1.8
    assert kpis["best_candidate_id"] == "b"
    assert kpis["top_rejection_reasons"] == {
        "THRESHOLD_FAILED:sharpe": 2,
        "SIMULATION_FAILED": 1,
    }
    assert kpi_headline("COMPLETED", kpis) == (
        "COMPLETED | 4 exp | 1 IS pass | best sharpe 1.80"
    )


def test_kpi_headline_without_experiments() -> None:
    kpis = experiment_kpis([])
    assert kpis["best_sharpe"] is None
    assert kpi_headline("BLOCKED", kpis) == "BLOCKED | 0 exp | 0 IS passes"


def test_every_graph_node_has_a_valid_observation_type() -> None:
    valid = {"span", "agent", "tool", "chain", "evaluator", "guardrail"}
    assert set(AUTONOMOUS_NODE_NAMES) <= set(NODE_OBSERVATION_TYPES)
    assert set(NODE_OBSERVATION_TYPES.values()) <= valid
    assert NODE_OBSERVATION_TYPES["browser_simulate"] == "tool"
    assert NODE_OBSERVATION_TYPES["evaluate"] == "evaluator"
    assert NODE_OBSERVATION_TYPES["dedupe"] == "guardrail"


def test_stage_score_names() -> None:
    assert stage_score_name(SCORE_STAGE_EVALUATE, "sharpe_ratio") == "sharpe_ratio"
    assert (
        stage_score_name(SCORE_STAGE_OPTIMIZER, "sharpe_ratio")
        == "optimizer.sharpe_ratio"
    )


def test_record_candidate_scores_maps_metric_aliases_once() -> None:
    with patch.object(LangfuseTracer, "record_score") as record:
        record_candidate_scores(
            stage=SCORE_STAGE_EVALUATE,
            candidate_id="cand-1",
            passed=False,
            metrics={"sharpe": 1.1, "draw_down": 0.05, "fitness": None, "flag": True},
            rejection_reasons=["THRESHOLD_FAILED:fitness"],
            composite_score=2.5,
            trace_id="trace-1",
            observation_id="obs-1",
        )
    by_name = {c.kwargs["name"]: c.kwargs for c in record.call_args_list}
    assert set(by_name) == {
        "evaluation_verdict",
        "sharpe_ratio",
        "max_drawdown",
        "composite_score",
        "primary_failure_reason",
    }
    assert by_name["evaluation_verdict"]["value"] == "REJECTED"
    assert by_name["max_drawdown"]["value"] == 0.05
    assert all(kw["observation_id"] == "obs-1" for kw in by_name.values())
    assert all(kw["comment"] == "cand-1" for kw in by_name.values())


def test_record_candidate_scores_never_guesses_a_trace() -> None:
    with patch.object(LangfuseTracer, "record_score") as record:
        record_candidate_scores(
            stage=SCORE_STAGE_OPTIMIZER,
            candidate_id="cand-1",
            passed=True,
            metrics={"sharpe": 2.0},
            trace_id=None,
            observation_id="obs-1",
        )
    record.assert_not_called()


def test_verdict_status_levels() -> None:
    rejected = verdict_status(
        "cand-1",
        False,
        {"sharpe": 1.04, "fitness": 0.84, "turnover": 0.35},
        ["THRESHOLD_FAILED:sharpe", "THRESHOLD_FAILED:fitness", "X"],
    )
    assert rejected["level"] == "WARNING"
    assert rejected["status_message"] == (
        "REJECTED cand-1: THRESHOLD_FAILED:sharpe, THRESHOLD_FAILED:fitness"
        " | sharpe=1.04 fit=0.84 to=35.0%"
    )
    passed = verdict_status("cand-2", True, {"sharpe": 1.75}, [])
    assert "level" not in passed
    assert passed["status_message"] == "PASSED cand-2 | sharpe=1.75"


def test_simulation_status_levels_and_failed_checks() -> None:
    ok = simulation_status(
        "cand-1",
        "SUCCEEDED",
        alpha_id="A1",
        checks=[
            {"name": "LOW_SHARPE", "result": "PASS"},
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
        ],
    )
    assert "level" not in ok
    assert (
        ok["status_message"] == "SUCCEEDED cand-1 alpha=A1 | FAIL: CONCENTRATED_WEIGHT"
    )

    cached = simulation_status("cand-1", "SUCCEEDED", cached=True)
    assert cached["level"] == "DEBUG"
    assert cached["status_message"].endswith("(cached)")

    failed = simulation_status("cand-1", "FAILED", error_code="INVALID_EXPRESSION")
    assert failed["level"] == "ERROR"
    assert failed["status_message"] == "FAILED cand-1: INVALID_EXPRESSION"


def test_tool_result_status_bounds_list_output() -> None:
    status = tool_result_status([{"name": f"f{i}"} for i in range(25)])
    assert status["output"]["result_count"] == 25
    assert len(status["output"]["results"]) == 10
    assert status["status_message"] == "25 results"
    error = tool_result_status({"error": "Unknown tool 'x'"})
    assert error["level"] == "WARNING"


class _EchoArgs(BaseModel):
    term: str


class _EchoTool(BaseTool[_EchoArgs, list[dict[str, str]]]):
    name = "echo"
    description = "Echo the term."
    args_schema = _EchoArgs

    def run(self, args: _EchoArgs) -> list[dict[str, str]]:
        return [{"name": args.term}]


def test_traced_tool_emits_one_tool_observation_per_call() -> None:
    from brain_research.agents.data_cartographer.traced_tool import TracedTool

    calls: list[dict[str, Any]] = []
    obs = MagicMock()

    @contextmanager
    def trace_node(**kwargs: Any) -> Any:
        calls.append(kwargs)
        yield obs

    tool = TracedTool(_EchoTool())
    with patch.object(LangfuseTracer, "trace_node", side_effect=trace_node):
        result = tool.execute_raw({"term": "earnings"})

    assert result == [{"name": "earnings"}]
    assert tool.to_openai_tool() == _EchoTool().to_openai_tool()
    assert len(calls) == 1
    assert calls[0]["name"] == "cartographer.tool.echo"
    assert calls[0]["as_type"] == "tool"
    assert calls[0]["input_data"] == {"term": "earnings"}
    assert obs.update.call_args.kwargs["output"]["result_count"] == 1


def test_cartographer_registers_only_traced_tools() -> None:
    from brain_research.agents.data_cartographer.agent import DataCartographerAgent
    from brain_research.agents.data_cartographer.traced_tool import TracedTool

    agent = DataCartographerAgent(llm_client=None)
    assert agent.tool_instances
    assert all(isinstance(t, TracedTool) for t in agent.tool_instances.values())
    assert all(name == t.name for name, t in agent.tool_instances.items())


def test_run_loop_publishes_cycle_kpis_and_a_run_summary(tmp_path: Any) -> None:
    from brain_research.application.service import AutonomousRunService
    from brain_research.config import Settings
    from brain_research.domain.models_core import RunStatus
    from brain_research.domain.run_state import GraphStateModel

    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'kpi.db'}",
            emergency_stop_path=tmp_path / "emergency_stop",
            pause_path=tmp_path / "research_pause",
            research_loop_enabled=True,
            research_max_iterations=2,
        )
    )
    cycles = iter(
        [
            [_experiment("a", 1.1, False, ["THRESHOLD_FAILED:sharpe"])],
            [_experiment("b", 1.8, True)],
        ]
    )

    def run_once_impl(**kwargs: Any) -> GraphStateModel:
        return GraphStateModel(
            run_id=kwargs["run_id"],
            iteration_id=kwargs["iteration_id"],
            status=RunStatus.RUNNING,
            current_node="persist_memory",
            experiments=next(cycles),
        )

    iteration_obs: list[MagicMock] = []

    def fake_trace_iteration(*_args: Any, **_kwargs: Any) -> Any:
        obs = MagicMock()
        obs.trace_id = f"trace-cycle-{len(iteration_obs) + 1}"
        iteration_obs.append(obs)
        cm = MagicMock()
        cm.__enter__.return_value = obs
        cm.__exit__.return_value = None
        return cm

    client = MagicMock()
    summary_obs = MagicMock()
    client.start_as_current_observation.return_value.__enter__.return_value = (
        summary_obs
    )
    with (
        patch.object(service, "_run_once_impl", side_effect=run_once_impl),
        patch.object(
            LangfuseTracer, "trace_iteration", side_effect=fake_trace_iteration
        ),
        patch.object(LangfuseTracer, "get_client", return_value=client),
        patch.object(LangfuseTracer, "record_score") as record_score,
        patch("langfuse.propagate_attributes"),
    ):
        service.run_loop(run_id="run-kpi", max_iterations=2)

    first = iteration_obs[0].update.call_args.kwargs
    assert (
        first["output"]["summary"] == "RUNNING | 1 exp | 0 IS passes | best sharpe 1.10"
    )
    assert first["status_message"] == first["output"]["summary"]
    assert first["output"]["kpis"]["top_rejection_reasons"] == {
        "THRESHOLD_FAILED:sharpe": 1
    }
    cycle_scores = {
        (c.kwargs["trace_id"], c.kwargs["name"]): c.kwargs["value"]
        for c in record_score.call_args_list
    }
    assert cycle_scores[("trace-cycle-1", "cycle.is_passes")] == 0.0
    assert cycle_scores[("trace-cycle-2", "cycle.is_passes")] == 1.0
    assert cycle_scores[("trace-cycle-2", "cycle.best_sharpe")] == 1.8

    summary = summary_obs.update.call_args.kwargs
    assert summary["output"]["kpis"]["experiments"] == 2
    assert summary["output"]["kpis"]["is_passes"] == 1
    assert summary["output"]["kpis"]["best_candidate_id"] == "b"
    assert summary["status_message"] == summary["output"]["summary"]


def test_child_spans_are_not_promoted_to_trace_root() -> None:
    """The SDK marks spans started from an explicit trace_context as trace roots;
    children with a real parent are demoted so they never overwrite the trace I/O."""
    from brain_research.application.tracing_generation import keep_under_parent

    child = MagicMock()
    keep_under_parent(child, {"trace_id": "t", "parent_span_id": "p"})
    child._otel_span.set_attribute.assert_called_once_with(
        "langfuse.internal.as_root", False
    )

    root = MagicMock()
    keep_under_parent(root, {"trace_id": "t"})
    root._otel_span.set_attribute.assert_not_called()


def test_node_spans_under_a_parent_are_demoted_and_no_sdk_context_probe() -> None:
    client = MagicMock()
    obs = MagicMock()
    client.start_as_current_observation.return_value.__enter__.return_value = obs
    with patch.object(LangfuseTracer, "get_client", return_value=client):
        with LangfuseTracer.trace_span(
            "wq.simulate", trace_context={"trace_id": "t", "parent_span_id": "p"}
        ):
            pass
        with LangfuseTracer.trace_node("orphan"):
            pass
    obs._otel_span.set_attribute.assert_called_once_with(
        "langfuse.internal.as_root", False
    )
    # get_current_trace_id() logs "No active span" outside a span; never probe it.
    client.get_current_trace_id.assert_not_called()
