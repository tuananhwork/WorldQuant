"""Unit tests for catalog validation, generation contracts, and evaluation."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.application.llm import OpenAICompatibleClient, _parse_json_content
from brain_research.config import Settings
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import ResearchClaim, ResearchPacket


def test_expression_compiler_caches_validation_and_tokens():
    ExpressionCompiler.clear_cache()
    compiler = ExpressionCompiler(default_catalog())
    expr = "rank(ts_mean(close - open, 10))"

    val1 = compiler.validate(expr)
    assert val1.valid
    assert val1.referenced_fields == ["close", "open"]

    # Repeated validation of identical expression hits the cache
    val2 = compiler.validate(expr)
    assert val2.valid
    assert val1 == val2

    # Clear cache and re-validate
    ExpressionCompiler.clear_cache()
    val3 = compiler.validate(expr)
    assert val3.valid


def test_expression_compiler_accepts_catalog_expression_and_rejects_unknowns():
    compiler = ExpressionCompiler(default_catalog())

    valid = compiler.validate("rank( ts_mean(close, 20) )")
    invalid = compiler.validate("rank(secret_field)")

    assert valid.valid
    assert valid.referenced_fields == ["close"]
    assert invalid.valid is False
    assert "secret_field" in invalid.errors[0]


def test_expression_compiler_detects_static_division_by_zero():
    compiler = ExpressionCompiler(default_catalog())

    div_zero1 = compiler.validate("close / 0")
    div_zero2 = compiler.validate("close / 0.0")

    assert div_zero1.valid is False
    assert "static division by zero detected" in div_zero1.errors
    assert div_zero2.valid is False
    assert "static division by zero detected" in div_zero2.errors


def test_expression_compiler_accepts_official_group_rank_shape():
    compiler = ExpressionCompiler(default_catalog())

    validation = compiler.validate("-group_rank(close-open, subindustry)")

    assert validation.valid
    assert validation.referenced_fields == ["close", "open", "subindustry"]
    assert validation.referenced_operators == ["group_rank"]


def test_expression_fingerprint_is_stable():
    compiler = ExpressionCompiler(default_catalog())
    first = compiler.compile(candidate_id="one", expression="rank(close)")
    second = compiler.compile(candidate_id="two", expression="rank( close )")

    assert first.fingerprint == second.fingerprint
    assert second.expression == "rank(close)"
    assert first.status == "STATIC_VALID"


def test_alpha_agent_mutates_once_with_rejection_lineage():
    class Generator:
        def generate(self, _packet):
            raise AssertionError("mutation must not call the LLM")

    candidate = ExpressionCompiler(default_catalog()).compile(
        candidate_id="candidate-mutation",
        expression="rank(close)",
        lineage=["packet-1"],
    )
    agent = AlphaAgent(Generator(), catalog=default_catalog())

    mutations = agent.mutate(
        candidate,
        rejection_reasons=["THRESHOLD_FAILED:test.sharpe"],
    )

    assert [item.expression for item in mutations] == [
        "rank(rank(close))",
        "zscore(rank(close))",
        "abs(rank(close))",
    ]
    assert all("mutation-v1" in item.lineage for item in mutations)
    assert agent.mutate(mutations[0], rejection_reasons=["again"]) == []


def test_evaluation_policy_reports_missing_and_failed_metrics():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 0.2, "turnover": 0.8},
        policy=EvaluationPolicy(
            version="eval-v1",
            min_sharpe=1.0,
            max_turnover=0.5,
            require_metrics=["fitness"],
        ),
    )

    assert decision.passed is False
    assert decision.rejection_reasons == [
        "MISSING_METRIC:fitness",
        "THRESHOLD_FAILED:sharpe",
        "THRESHOLD_FAILED:turnover",
    ]


def test_evaluation_rejects_inferior_worldquant_result_and_ui_metrics():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 2.0, "fitness": 2.0},
        metrics_source="worldquant_api",
        quality_grade="INFERIOR",
        checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
        policy=EvaluationPolicy(
            version="eval-v1",
            require_metrics=["sharpe", "fitness"],
        ),
    )

    assert decision.passed is False
    assert decision.rejection_reasons == [
        "REJECTED_GRADE:INFERIOR",
        "WQ_CHECK_FAILED:LOW_SHARPE",
    ]

    non_authoritative = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 2.0, "fitness": 2.0},
        metrics_source="ui",
        policy=EvaluationPolicy(version="eval-v1", require_authoritative_metrics=True),
    )
    assert non_authoritative.rejection_reasons == ["NON_AUTHORITATIVE_METRICS"]


def test_evaluation_applies_holdout_robustness_policy():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={
            "train": {"sharpe": 1.5, "fitness": 1.2},
            "test": {"sharpe": 0.2, "fitness": 0.1},
        },
        metrics_source="worldquant_api",
        policy=EvaluationPolicy(
            version="eval-robust",
            min_test_sharpe=0.5,
            min_test_fitness=0.5,
            max_train_test_sharpe_gap=0.5,
            require_metric_sets=["train", "test"],
            require_authoritative_metrics=True,
        ),
    )

    assert decision.passed is False
    assert "THRESHOLD_FAILED:test.sharpe" in decision.rejection_reasons
    assert "THRESHOLD_FAILED:test.fitness" in decision.rejection_reasons
    assert "THRESHOLD_FAILED:train_test.sharpe_gap" in decision.rejection_reasons


def test_evaluation_rejects_empty_required_metric_set():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 1.0, "fitness": 1.0},
        metric_sets={"train": {"sharpe": 1.0}, "test": {}},
        policy=EvaluationPolicy(
            version="eval-missing-split",
            require_metric_sets=["train", "test"],
        ),
    )

    assert decision.passed is False
    assert "MISSING_METRIC_SET:test" in decision.rejection_reasons


def test_structured_generation_compiles_only_valid_candidates(monkeypatch):
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)

    def fake_complete_json(**_: object) -> GeneratedAlphaBatch:
        return GeneratedAlphaBatch(
            hypothesis="Price trend",
            expressions=["rank(close)", "rank(close)", "rank(secret_field)"],
        )

    monkeypatch.setattr(client, "complete_json", fake_complete_json)
    packet = ResearchPacket(
        packet_id="packet",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Price trend claim",
                source_ids=["source"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Price trend",
        created_at=datetime.now(timezone.utc),
    )

    result = AlphaGenerator(client=client, catalog=default_catalog()).generate(packet)

    assert len(result.candidates) == 1
    assert len(result.prompt_hash) == 64
    assert result.rejected_expressions == ["rank(close)", "rank(secret_field)"]
    client.close()


def test_alpha_generator_incorporates_prior_feedback_and_subsets_fields(monkeypatch):
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)
    captured_user_prompt: list[str] = []

    def fake_complete_json(*, user: str, **_: object) -> GeneratedAlphaBatch:
        captured_user_prompt.append(user)
        return GeneratedAlphaBatch(
            hypothesis="Momentum signal with decay",
            expressions=["ts_decay_linear(rank(close), 5)"],
        )

    monkeypatch.setattr(client, "complete_json", fake_complete_json)
    packet = ResearchPacket(
        packet_id="packet-feedback",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Momentum claim referencing volume and close",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum with decay",
        created_at=datetime.now(timezone.utc),
    )

    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        EvaluationDecision,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    prior_cand = AlphaCandidate(
        candidate_id="cand-old",
        expression="subtract(close, open)",
        fingerprint="fp-old",
    )
    prior_sim = SimulationResult(
        operation_key="op-old",
        candidate_id="cand-old",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.82, "turnover": 1.26, "fitness": 0.48},
    )
    prior_eval = EvaluationDecision(
        candidate_id="cand-old",
        policy_version="eval-v2",
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
    )
    prior_exp = CandidateExperiment(
        candidate=prior_cand,
        simulation=prior_sim,
        evaluation=prior_eval,
    )

    generator = AlphaGenerator(client=client, catalog=default_catalog())
    result = generator.generate(packet, prior_experiments=[prior_exp])

    assert len(captured_user_prompt) == 1
    prompt_text = captured_user_prompt[0]
    assert "Prior Simulation Results & Metric Feedback:" in prompt_text
    assert "subtract(close, open)" in prompt_text
    assert "CRITICAL: High Turnover" in prompt_text
    assert "Sharpe: 1.82" in prompt_text
    assert len(result.candidates) == 1
    client.close()


def test_alpha_generator_summarizes_failed_prior_experiments_concisely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)
    captured_user_prompt: list[str] = []

    def fake_complete_json(*, user: str, **_: object) -> GeneratedAlphaBatch:
        captured_user_prompt.append(user)
        return GeneratedAlphaBatch(
            hypothesis="Momentum signal with decay",
            expressions=["ts_decay_linear(rank(close), 5)"],
        )

    monkeypatch.setattr(client, "complete_json", fake_complete_json)
    packet = ResearchPacket(
        packet_id="packet-failed-exp",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Momentum claim referencing volume and close",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum with decay",
        created_at=datetime.now(timezone.utc),
    )

    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    failed_cand = AlphaCandidate(
        candidate_id="cand-fail",
        expression="rank(unknown_field)",
        fingerprint="fp-fail",
    )
    failed_sim = SimulationResult(
        operation_key="op-fail",
        candidate_id="cand-fail",
        status=ExternalOperationStatus.FAILED,
        execution_mode=ExecutionMode.REAL,
        error_code="INVALID_OPERATOR_ARGUMENT",
    )
    failed_exp = CandidateExperiment(
        candidate=failed_cand,
        simulation=failed_sim,
        rejection_reasons=["INVALID_OPERATOR_ARGUMENT"],
    )

    generator = AlphaGenerator(client=client, catalog=default_catalog())
    result = generator.generate(packet, prior_experiments=[failed_exp])

    assert len(captured_user_prompt) == 1
    prompt_text = captured_user_prompt[0]
    expected_bullet = (
        "- Alpha: 'rank(unknown_field)' | Status: FAILED | "
        "Reason: INVALID_OPERATOR_ARGUMENT"
    )
    assert expected_bullet in prompt_text
    assert len(result.candidates) == 1
    client.close()


def test_alpha_agent_dynamic_mutations_for_high_turnover_and_concentrated_weight():
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(
        candidate_id="cand-base",
        expression="rank(close)",
    )
    agent = AlphaAgent(
        generator=AlphaGenerator(
            client=OpenAICompatibleClient(Settings(llm_api_key="k")),
            catalog=default_catalog(),
        ),
        catalog=default_catalog(),
    )

    # 1. Turnover error triggers smoothing mutations
    turnover_mutations = agent.mutate(
        candidate,
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
    )
    turnover_exprs = [m.expression for m in turnover_mutations]
    has_smoothing = any(
        "ts_decay_linear" in expr or "ts_mean" in expr for expr in turnover_exprs
    )
    assert has_smoothing

    # 2. Concentrated weight error triggers group ranking
    weight_mutations = agent.mutate(
        candidate,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
    )
    weight_exprs = [m.expression for m in weight_mutations]
    assert any("group_rank" in expr or "group_zscore" in expr for expr in weight_exprs)


def test_cited_formula_pattern_is_prioritized_before_llm_variants(monkeypatch):
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)

    monkeypatch.setattr(
        client,
        "complete_json",
        lambda **_: GeneratedAlphaBatch(
            hypothesis="Reversal", expressions=["rank(volume)"]
        ),
    )
    packet = ResearchPacket(
        packet_id="packet-formula",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Official formula",
                source_ids=["source"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Reversal",
        formula_patterns=["-group_rank(close-open, subindustry)"],
        created_at=datetime.now(timezone.utc),
    )

    result = AlphaGenerator(client=client, catalog=default_catalog()).generate(packet)

    assert result.candidates[0].expression == "-group_rank(close-open,subindustry)"
    client.close()


def test_llm_json_parser_accepts_fenced_json():
    assert _parse_json_content('```json\n{"ok": true}\n```') == {"ok": True}


def test_settings_require_automation_and_submission_quota():
    with pytest.raises(ValueError):
        Settings(_env_file=None, wqb_autonomous_submit_enabled=True)


def test_httpx_is_available_for_live_compatible_client():
    assert httpx.__version__


def test_llm_client_retries_transient_provider_failure(monkeypatch):
    client = OpenAICompatibleClient(Settings(llm_max_retries=1))
    client._resolved_model_name = "fixture-model"
    responses = iter(
        [
            httpx.Response(503, request=httpx.Request("POST", "http://test")),
            httpx.Response(
                200,
                request=httpx.Request("POST", "http://test"),
                json={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"hypothesis":"h","expressions":["rank(close)"]}'
                                )
                            }
                        }
                    ],
                    "usage": {"total_tokens": 1},
                },
            ),
        ]
    )
    calls: list[int] = []
    monkeypatch.setattr(
        client._client,
        "post",
        lambda *_args, **_kwargs: calls.append(1) or next(responses),
    )
    monkeypatch.setattr("brain_research.application.llm.time.sleep", lambda _x: None)

    result = client.complete_json(
        system="system",
        user="user",
        response_model=GeneratedAlphaBatch,
    )

    assert result.expressions == ["rank(close)"]
    assert len(calls) == 2
    client.close()


def test_alpha_agent_mutate_expression_targets_low_fitness_and_high_turnover():
    agent = AlphaAgent(
        generator=AlphaGenerator(
            client=OpenAICompatibleClient(Settings(llm_api_key="k")),
            catalog=default_catalog(),
        ),
        catalog=default_catalog(),
    )

    # 1. LOW_FITNESS failure triggers volume & volatility weighting
    fitness_exprs = agent.mutate_expression(
        "rank(close)",
        rejection_reasons=["LOW_FITNESS"],
    )
    assert len(fitness_exprs) > 0
    assert any(
        "volume" in expr or "ts_std_dev" in expr or "vwap" in expr
        for expr in fitness_exprs
    )

    # 2. HIGH_TURNOVER failure triggers optimal window (d=10, 20) smoothing
    turnover_exprs = agent.mutate_expression(
        "rank(close)",
        rejection_reasons=["HIGH_TURNOVER"],
    )
    assert len(turnover_exprs) > 0
    assert any(
        ("ts_decay_linear" in expr or "ts_mean" in expr)
        and ("10" in expr or "20" in expr)
        for expr in turnover_exprs
    )

    # 3. Combined HIGH_TURNOVER and LOW_FITNESS triggers weighted + smoothed variants
    combined_exprs = agent.mutate_expression(
        "rank(close)",
        rejection_reasons=["HIGH_TURNOVER", "LOW_FITNESS"],
    )
    assert len(combined_exprs) > 0
    assert any(
        "ts_decay_linear" in expr and ("volume" in expr or "ts_std_dev" in expr)
        for expr in combined_exprs
    )


def test_alpha_agent_mutate_expression_rejects_invalid_expression():
    agent = AlphaAgent(
        generator=AlphaGenerator(
            client=OpenAICompatibleClient(Settings(llm_api_key="k")),
            catalog=default_catalog(),
        ),
        catalog=default_catalog(),
    )

    # 1. Invalid field name is rejected before generating mutations
    invalid_field_exprs = agent.mutate_expression(
        "unknown_field_xyz",
        rejection_reasons=["HIGH_TURNOVER"],
    )
    assert invalid_field_exprs == []

    # 2. Syntax error expression is rejected before generating mutations
    syntax_error_exprs = agent.mutate_expression(
        "rank(close, open)",
        rejection_reasons=["LOW_FITNESS"],
    )
    assert syntax_error_exprs == []
