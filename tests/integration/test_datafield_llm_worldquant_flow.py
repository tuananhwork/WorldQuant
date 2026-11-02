"""Offline integration contracts for catalog -> LLM -> WorldQuant simulation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.application.contracts import BrowserContractError
from brain_research.application.evaluation import EvaluationPolicy
from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.tracing_core import (
    _ACTIVE_TRACE_CONTEXT,
    LangfuseTracer,
)
from brain_research.config import Settings
from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationRequest,
    SimulationResult,
)
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate

RAW_PANEL_BAIT = "RAW_PANEL_BAIT_918273645"


def _catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="fake-live-v1",
        fields=[
            CatalogField(
                name="close",
                category="price",
                description="Closing price",
                data_type="matrix",
                recommended_operators=["rank"],
            ),
            CatalogField(
                name="volume",
                category="volume",
                description="Daily traded volume",
                data_type="matrix",
                recommended_operators=["ts_decay_linear"],
            ),
            CatalogField(
                name="subindustry",
                category="classification",
                description="Subindustry group",
                data_type="group",
                recommended_operators=["group_rank"],
            ),
        ],
        operators=[
            CatalogOperator(name="rank", min_args=1, max_args=1),
            CatalogOperator(name="ts_decay_linear", min_args=2, max_args=2),
            CatalogOperator(name="group_rank", min_args=2, max_args=2),
        ],
        settings={"language": "FASTEXPR"},
    )


def _packet(hypothesis: str = "Volume-confirmed momentum") -> ResearchPacket:
    return ResearchPacket(
        packet_id="packet-flow",
        source_manifest=["source://synthetic"],
        claims=[
            ResearchClaim(
                claim_id="claim-flow",
                text="Volume confirms a price momentum signal.",
                source_ids=["source://synthetic"],
                as_of=datetime(2026, 1, 1, tzinfo=timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def _generator(
    monkeypatch: pytest.MonkeyPatch, captured: list[dict[str, str]]
) -> AlphaGenerator:
    client = OpenAICompatibleClient(Settings(_env_file=None, llm_api_key="fake-key"))

    def complete_json(*, system: str, user: str, **_: object) -> GeneratedAlphaBatch:
        captured.append({"system": system, "user": user})
        return GeneratedAlphaBatch(
            hypothesis="Volume-confirmed momentum",
            candidates=[
                GeneratedCandidate(expression="ts_decay_linear(rank(close), 5)"),
                GeneratedCandidate(expression="rank(unknown_field)"),
            ],
        )

    monkeypatch.setattr(client, "complete_json", complete_json)
    # Keep the client alive for the generator's lifetime; tests never perform HTTP.
    return AlphaGenerator(client=client, catalog=_catalog(), max_candidates=4)


def test_catalog_metadata_and_feedback_reach_llm_without_raw_panel_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, str]] = []
    generator = _generator(monkeypatch, captured)
    prior = generator.compiler.compile(
        candidate_id="prior-candidate", expression="rank(close)"
    )
    prior_sim = SimulationResult(
        operation_key="prior-op",
        candidate_id=prior.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        expression=prior.expression,
        metrics={"sharpe": 1.4, "turnover": 0.8, "fitness": 1.1},
    )
    prior_exp = CandidateExperiment(
        candidate=prior,
        simulation=prior_sim,
        evaluation=EvaluationDecision(
            candidate_id=prior.candidate_id,
            policy_version="eval-fake",
            passed=False,
            rejection_reasons=["HIGH_TURNOVER"],
        ),
    )

    result = generator.generate(_packet(), prior_experiments=[prior_exp])
    body = json.dumps(captured[0], sort_keys=True)

    assert "Allowed fields by Category:" in body
    allowed_fields = body.split("Allowed fields by Category:\\n", 1)[1].split(
        "Allowed operators by Category:\\n", 1
    )[0]
    assert all(f"{name} [" in allowed_fields for name in _catalog().field_names)
    assert "Closing price" in body
    assert "Volume confirms" in body
    assert "Prior Simulation Results & Metric Feedback:" in body
    assert "HIGH_TURNOVER" in body
    assert RAW_PANEL_BAIT not in body
    assert result.candidates[0].expression == "ts_decay_linear(rank(close),5)"
    assert result.rejected_expressions == ["rank(unknown_field)"]


def test_llm_prompt_hash_is_stable_and_tracks_metadata_and_hypothesis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, str]] = []
    generator = _generator(monkeypatch, captured)
    first = generator.generate(_packet())
    second = generator.generate(_packet())
    changed = generator.generate(_packet("Volume-confirmed reversal"))
    changed_catalog = _catalog().model_copy(deep=True)
    changed_catalog.fields[0].description = "Changed closing-price semantics"
    other_client = OpenAICompatibleClient(
        Settings(_env_file=None, llm_api_key="fake-key")
    )
    monkeypatch.setattr(
        other_client,
        "complete_json",
        lambda **_: GeneratedAlphaBatch(
            hypothesis="Volume-confirmed momentum",
            candidates=[
                GeneratedCandidate(expression="ts_decay_linear(rank(close), 5)")
            ],
        ),
    )
    changed_metadata = AlphaGenerator(
        client=other_client, catalog=changed_catalog
    ).generate(_packet())

    assert first.prompt_hash == second.prompt_hash
    assert first.prompt_hash != changed.prompt_hash
    assert first.prompt_hash != changed_metadata.prompt_hash


def test_final_compiler_rejects_out_of_catalog_field_before_simulation() -> None:
    compiler = ExpressionCompiler(_catalog())
    validation = compiler.validate("rank(secret_field)")
    assert not validation.valid
    assert any("not in catalog" in error for error in validation.errors)
    with pytest.raises(ValueError, match="invalid FASTEXPR"):
        compiler.compile(candidate_id="rejected", expression="rank(secret_field)")


def test_fallback_expression_uses_same_strict_compiler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, str]] = []
    generator = _generator(monkeypatch, captured)
    result = generator.generate(_packet())
    assert result.candidates
    assert all(
        "unknown_field" not in candidate.expression for candidate in result.candidates
    )
    assert all(
        generator.compiler.validate(candidate.expression).valid
        for candidate in result.candidates
    )


def test_real_mode_catalog_failure_is_fail_closed_before_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from brain_research.application.service import AutonomousRunService

    service = AutonomousRunService(
        Settings(
            _env_file=None,
            database_url=f"sqlite:///{tmp_path / 'flow.db'}",
            wqb_adapter_mode="direct_api",
            artifact_root=tmp_path / "artifacts",
            emergency_stop_path=tmp_path / "stop",
            pause_path=tmp_path / "pause",
        )
    )

    class FailingCatalogAdapter:
        def read_catalog(self) -> BrainCatalog:
            raise RuntimeError("synthetic catalog unavailable")

    monkeypatch.setattr(
        service,
        "_create_browser_adapter",
        lambda *args, **kwargs: FailingCatalogAdapter(),
    )
    monkeypatch.setattr(service, "_build_research_packet", lambda _: _packet())
    try:
        with pytest.raises(
            BrowserContractError, match="Verified catalog snapshot unavailable"
        ):
            service.run_once(run_id="real-catalog-failure")
    finally:
        service.close()


def test_direct_api_simulation_body_contains_only_expression_and_normalized_settings(
    tmp_path: Path,
) -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            body = json.loads(request.content)
            captured.append(body)
            return httpx.Response(201, json={"id": "sim-flow"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-flow"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-flow",
                    "status": "COMPLETE",
                    "alpha": "alpha-flow",
                    "is": {"sharpe": 1.8, "fitness": 1.2, "turnover": 0.2},
                    "os": {"sharpe": 1.5, "fitness": 1.0, "turnover": 0.25},
                },
            )
        if request.method == "GET" and request.url.path.endswith("/alphas/alpha-flow"):
            return httpx.Response(200, json={})
        return httpx.Response(404)

    settings = Settings(
        _env_file=None,
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("synthetic=session"),
        wqb_simulation_poll_interval_seconds=0.001,
        wqb_simulation_poll_timeout_seconds=2,
        artifact_root=tmp_path / "artifacts",
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
    )
    adapter = BrainDirectApiAdapter(
        settings, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    result = adapter.simulate(
        SimulationRequest(
            operation_key="flow-op",
            candidate_id="flow-candidate",
            expression="ts_decay_linear(rank(close),5)",
            settings={"region": "USA", "universe": "TOP3000", "delay": "1"},
        )
    )

    assert result.alpha_id == "alpha-flow"
    assert result.metrics["sharpe"] == 1.8
    assert set(captured[0]) == {"type", "settings", "regular"}
    assert captured[0]["regular"] == "ts_decay_linear(rank(close),5)"
    settings_body = captured[0]["settings"]
    assert isinstance(settings_body, dict)
    assert settings_body["region"] == "USA"
    assert settings_body["universe"] == "TOP3000"
    assert settings_body["delay"] == 1
    assert settings_body["instrumentType"] == "EQUITY"
    assert "Allowed fields" not in json.dumps(captured[0])
    assert RAW_PANEL_BAIT not in json.dumps(captured[0])


def test_result_metrics_alpha_id_flow_into_evaluation_and_memory() -> None:
    result = SimulationResult(
        operation_key="memory-op",
        candidate_id="memory-candidate",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        external_id="sim-memory",
        alpha_id="alpha-memory",
        expression="rank(close)",
        metrics={"sharpe": 1.7, "fitness": 1.2, "turnover": 0.2},
        metric_sets={
            "train": {"sharpe": 1.7, "fitness": 1.2},
            "test": {"sharpe": 1.5, "fitness": 1.0},
        },
    )
    candidate = ExpressionCompiler(_catalog()).compile(
        candidate_id="memory-candidate", expression="rank(close)"
    )
    decision = EvaluationPolicy(version="flow-eval", min_sharpe=1.0).model_validate(
        {"version": "flow-eval", "min_sharpe": 1.0}
    )
    assert decision.min_sharpe == 1.0
    experiment = CandidateExperiment(
        candidate=candidate,
        simulation=result,
        evaluation=EvaluationDecision(
            candidate_id=candidate.candidate_id,
            policy_version="flow-eval",
            passed=True,
            scorecard={"sharpe": result.metrics["sharpe"]},
        ),
    )
    memory = ResearchMemory()
    memory.add_experiment(experiment)

    assert experiment.simulation.alpha_id == "alpha-memory"
    assert experiment.metrics["sharpe"] == 1.7
    assert experiment.evaluation is not None and experiment.evaluation.passed
    assert memory.experiments[0].metrics["sharpe"] == 1.7
    assert "rank(close)" in memory.promising_alphas


def test_enabled_tracing_boundary_receives_no_raw_panel_bait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[object] = []

    class FakeObservation:
        def update(self, **kwargs: object) -> None:
            observed.append(kwargs)

    class FakeTraceClient:
        def get_current_trace_id(self) -> str:
            return "fake-trace-id"

        def start_as_current_observation(self, **kwargs: object):
            observed.append(kwargs["input"])

            class Context:
                def __enter__(self) -> FakeObservation:
                    return FakeObservation()

                def __exit__(self, *args: object) -> None:
                    return None

            return Context()

    LangfuseTracer.reset()
    monkeypatch.setattr(LangfuseTracer, "_client", FakeTraceClient())
    monkeypatch.setattr(LangfuseTracer, "_initialized", True)
    # Generations are recorded only under an active trace (the run/iteration trace).
    token = _ACTIVE_TRACE_CONTEXT.set({"trace_id": "fake-trace-id"})
    try:
        with LangfuseTracer.trace_generation(
            name="llm:test",
            model="fake-model",
            input_messages=[{"role": "user", "content": "catalog fields only"}],
        ):
            pass
    finally:
        _ACTIVE_TRACE_CONTEXT.reset(token)

    assert observed
    assert RAW_PANEL_BAIT not in json.dumps(observed)
    LangfuseTracer.reset()
