"""Unit tests verifying bugfixes and Pattern 2 (diverse multi-factor generation)."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.evaluation import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.application.planner import (
    ExperimentPlanner,
    ResearchPlanner,
    _is_overly_nested,
)
from brain_research.config import Settings
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    CandidateExperiment,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchPacket,
    SimulationResult,
)
from brain_research.domain.research import MultiFactorCategory


class DummyLLMClient:
    """Mock LLM client returning invalid expressions to force fallback mechanism."""

    def __init__(self) -> None:
        self.current_model_name = "mock-model"
        self._last_usage = {"prompt_tokens": 10.0, "completion_tokens": 10.0}

    @property
    def last_usage(self) -> dict[str, float]:
        return dict(self._last_usage)

    def complete_json(
        self,
        system: str,
        user: str,
        response_model: type,
        temperature: float = 0.2,
        **kwargs: object,
    ) -> type:
        return response_model(
            hypothesis="Mock hypothesis for fallback test",
            expressions=["invalid_operator_test()"],
            rationale=["Mock rationale"],
        )


def test_bug1_single_period_and_alias_evaluation():
    """Verify single-period metric_sets map to 'test' and 'train'."""
    policy = EvaluationPolicy(
        version="eval-v1",
        min_sharpe=1.2,
        min_fitness=1.0,
        min_test_sharpe=1.0,
        min_test_fitness=0.8,
        max_train_test_sharpe_gap=0.5,
        require_metrics=["sharpe", "fitness"],
        require_metric_sets=["train", "test"],
    )

    # 1. Single period with 'is' set only (high Sharpe 1.94)
    decision = evaluate_simulation(
        candidate_id="cand-is-only",
        metrics={"sharpe": 1.94, "fitness": 1.5, "turnover": 0.20},
        metric_sets={"is": {"sharpe": 1.94, "fitness": 1.5, "turnover": 0.20}},
        policy=policy,
    )
    assert decision.passed is True
    assert decision.rejection_reasons == []
    assert decision.scorecard["train.sharpe"] == 1.94
    assert decision.scorecard["test.sharpe"] == 1.94

    # 2. Single period with 'regular' set only
    decision_reg = evaluate_simulation(
        candidate_id="cand-reg-only",
        metrics={"sharpe": 1.80, "fitness": 1.4, "turnover": 0.15},
        metric_sets={"regular": {"sharpe": 1.80, "fitness": 1.4, "turnover": 0.15}},
        policy=policy,
    )
    assert decision_reg.passed is True
    assert decision_reg.rejection_reasons == []

    # 3. Using EvaluationAgent boundary from application.evaluation
    agent = EvaluationAgent(policy)
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-agent",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.94, "fitness": 1.5},
        metric_sets={"is": {"sharpe": 1.94, "fitness": 1.5}},
    )
    agent_decision = agent.evaluate(candidate_id=sim.candidate_id, simulation=sim)
    assert agent_decision.passed is True


def test_bug2_diversified_decayed_fallbacks():
    """Verify fallbacks produce diverse candidates with decay (turnover < 50%)."""
    catalog = default_catalog()
    client = DummyLLMClient()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=4)

    packet = ResearchPacket(
        packet_id="pkt-fallback-1",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Decay smoothed price reversal hypothesis",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Test momentum signal with decay fallback",
        created_at=datetime.now(timezone.utc),
    )

    result = generator.generate(packet)
    assert len(result.candidates) > 1, "Should generate multiple fallback candidates"

    expressions = [c.expression for c in result.candidates]
    # Check that fallback expressions span diverse operator families
    for expr in expressions:
        assert any(
            op in expr
            for op in (
                "ts_decay_linear",
                "ts_mean",
                "ts_zscore",
                "group_zscore",
                "rank",
                "winsorize",
            )
        ), f"Expression {expr} missing valid operator family"

    # Check distinctness
    assert len(set(expressions)) == len(expressions), (
        "Fallback candidates must be distinct"
    )


def test_bug3_runaway_nested_mutation_prevention():
    """Verify planner limits nesting depth of rank/multiply operators."""
    catalog = default_catalog()
    planner = ExperimentPlanner(catalog=catalog)
    research_planner = ResearchPlanner()

    goal = research_planner.initialize_goal(topic="test-nesting")
    hyp = research_planner.formulate_hypothesis(
        goal=goal,
        statement="Overly nested expression hypothesis",
    )

    nested_expr = "multiply(rank(multiply(rank(close), volume)), rank(volume))"
    assert _is_overly_nested(nested_expr) is True

    # Simulate LOW_SHARPE failure on nested expression
    exp = CandidateExperiment(
        candidate=ExpressionCompiler(catalog).compile(
            candidate_id="cand-nested",
            expression=nested_expr,
            lineage=["p1"],
        ),
        simulation=SimulationResult(
            operation_key="op-nest",
            candidate_id="cand-nested",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics={"sharpe": 0.5, "fitness": 0.4},
        ),
        evaluation=evaluate_simulation(
            candidate_id="cand-nested",
            metrics={"sharpe": 0.5, "fitness": 0.4},
            policy=EvaluationPolicy(version="v1", min_sharpe=1.2),
        ),
        experiment_id="exp-nested",
        hypothesis_id=hyp.hypothesis_id,
    )

    plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[exp],
    )

    # Proposed expression should NOT wrap rank/multiply further
    prop = plan.proposed_expression or ""
    assert not prop.startswith("multiply(rank("), f"Runaway nesting detected: {prop}"
    assert planner.compiler.validate(prop).valid
    assert prop != nested_expr


def test_auto_signal_inversion_negative_sharpe():
    """Verify negative Sharpe candidates are properly inverted and pass evaluation."""
    policy = EvaluationPolicy(
        version="eval-inversion-v1",
        min_sharpe=1.0,
        min_fitness=0.8,
        max_turnover=0.50,
        require_metrics=["sharpe", "fitness"],
        allow_auto_inversion=True,
    )

    # 1. Candidate with strong negative Sharpe (-1.39) and PnL (-$3.31M)
    decision = evaluate_simulation(
        candidate_id="cand-neg-sharpe",
        metrics={
            "sharpe": -1.39,
            "fitness": -1.1,
            "pnl": -3310000.0,
            "turnover": 0.15,
            "margin": 0.002,
        },
        policy=policy,
        expression="rank(close)",
    )

    assert decision.passed is True, "Inverted candidate should pass evaluation policy"
    assert decision.can_invert is True
    assert decision.rejection_reasons == []
    assert decision.scorecard["sharpe"] == 1.39
    assert decision.scorecard["fitness"] == 1.1
    assert decision.scorecard["pnl"] == 3310000.0
    assert decision.inverted_expression == "multiply(rank(close), -1)"
    assert decision.inversion_hint is not None
    assert "Negative Sharpe detected" in decision.inversion_hint

    # 2. Verify EvaluationAgent boundary with SimulationResult
    agent = EvaluationAgent(policy)
    sim = SimulationResult(
        operation_key="op-neg-sharpe",
        candidate_id="cand-agent-neg",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={
            "sharpe": -1.39,
            "fitness": -1.1,
            "pnl": -3310000.0,
            "turnover": 0.15,
        },
        expression="rank(close)",
    )
    agent_decision = agent.evaluate(candidate_id=sim.candidate_id, simulation=sim)
    assert agent_decision.passed is True
    assert agent_decision.can_invert is True
    assert agent_decision.rejection_reasons == []
    assert agent_decision.scorecard["sharpe"] == 1.39
    assert agent_decision.inverted_expression == "multiply(rank(close), -1)"

    # 3. Negative Sharpe candidate where inverted metrics fail other checks
    decision_high_turnover = evaluate_simulation(
        candidate_id="cand-neg-high-turnover",
        metrics={
            "sharpe": -1.5,
            "fitness": -1.2,
            "pnl": -4000000.0,
            "turnover": 0.80,  # Exceeds max_turnover=0.50
        },
        policy=policy,
        expression="rank(volume)",
    )
    assert decision_high_turnover.passed is False
    assert decision_high_turnover.can_invert is True
    assert "THRESHOLD_FAILED:turnover" in decision_high_turnover.rejection_reasons

    # 4. Weak negative Sharpe (-0.30) that fails inverted threshold
    decision_weak_neg = evaluate_simulation(
        candidate_id="cand-weak-neg",
        metrics={
            "sharpe": -0.30,
            "fitness": -0.2,
            "turnover": 0.15,
        },
        policy=policy,
    )
    assert decision_weak_neg.passed is False


def test_pattern2_diverse_multi_factor_hypothesis_and_fallbacks():
    """Verify hypothesis space and candidate fallbacks span categories."""
    # 1. Verify MultiFactorCategory coverage in domain specs
    categories = [cat.value for cat in MultiFactorCategory]
    assert len(categories) == 5
    expected_categories = {
        "Fundamental Data & Financial Ratios",
        "Analyst Estimates & Earnings Momentum",
        "Volume & Volatility Dynamics",
        "Multi-Timeframe Trend & Momentum",
        "Liquidity Imbalance & Microstructure Reversal",
    }
    assert set(categories) == expected_categories

    # 2. Verify ResearchAgent diverse hypotheses defaults to empty and accepts caller hypotheses
    settings = Settings()
    research_agent = ResearchAgent(
        settings=settings, allowed_hosts={"worldquantbrain.com"}
    )
    assert research_agent.get_diverse_hypotheses() == {}

    caller_hyps = {
        cat_name: f"Hypothesis for {cat_name}" for cat_name in expected_categories
    }
    diverse_hyps = research_agent.get_diverse_hypotheses(caller_hyps)
    assert len(diverse_hyps) == 5
    for cat_name in expected_categories:
        assert cat_name in diverse_hyps
        assert len(diverse_hyps[cat_name]) > 10

    # 3. Verify AlphaGenerator multi-factor fallback expression pool
    catalog = default_catalog()
    client = DummyLLMClient()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=14)

    packet = ResearchPacket(
        packet_id="pkt-mf-pattern2",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-mf",
                text="Multi-factor factor research claim",
                source_ids=["src-mf"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Multi-factor quantitative alpha research",
        created_at=datetime.now(timezone.utc),
    )

    result = generator.generate(packet)
    assert len(result.candidates) >= 5, "Should produce fallback candidates"

    expressions = [c.expression for c in result.candidates]
    joined_exprs = " ".join(expressions)

    # Category 1: Fundamental Data & Financial Ratios (pb, roic, pe)
    assert any(k in joined_exprs for k in ["pb", "roic", "pe"]), (
        "Missing fundamental ratio candidates"
    )

    # Category 2: Analyst Estimates & Earnings Momentum (eps, roe, ebitda)
    assert any(k in joined_exprs for k in ["eps", "roe", "ebitda"]), (
        "Missing earnings/analyst momentum candidates"
    )

    # Category 3: Volume & Volatility Dynamics (volume, adv20, ts_std_dev)
    assert any(k in joined_exprs for k in ["ts_std_dev", "adv20"]), (
        "Missing volume/volatility candidates"
    )

    # Category 4: Multi-Timeframe Trend & Momentum (5-day, 20-day, 60-day lookbacks)
    assert "5" in joined_exprs and "20" in joined_exprs and "60" in joined_exprs, (
        "Missing multi-timeframe trend lookbacks"
    )

    # Category 5: Liquidity Imbalance & Microstructure Reversal
    assert any(k in joined_exprs for k in ["vwap", "turnover"]), (
        "Missing microstructure reversal candidates"
    )

    # Verify static validation of all generated fallback candidates
    compiler = ExpressionCompiler(catalog)
    for c in result.candidates:
        val = compiler.validate(c.expression)
        assert val.valid is True, (
            f"Expression {c.expression} failed static validation: {val.error_message}"
        )


def test_submit_verification_two_step_and_failed_status():
    """Verify submit status is FAILED when unverified or check failed."""
    from unittest.mock import MagicMock

    from brain_research.adapters.direct_api import BrainDirectApiAdapter
    from brain_research.domain.models import SubmissionRequest, SubmissionStatus

    settings = Settings(
        wqb_browser_automation_enabled=True, wqb_check_submission_before_submit=False
    )
    adapter = BrainDirectApiAdapter(settings=settings)
    adapter.submit_delay_seconds = 0
    adapter.check_submission = MagicMock(return_value={})

    # Case 1: HTTP 201 returned, but GET /alphas/{id} shows UNSUBMITTED
    mock_post_resp = MagicMock()
    mock_post_resp.status_code = 201
    mock_post_resp.text = '{"status": "UNSUBMITTED"}'

    adapter._headers = MagicMock(return_value={"Cookie": "fake"})
    adapter._api_post = MagicMock(return_value=mock_post_resp)
    adapter._fetch_alpha_details = MagicMock(
        return_value={"status": "UNSUBMITTED", "dateSubmitted": None}
    )

    req = SubmissionRequest(
        operation_key="op-sub-1",
        candidate_id="cand-sub-1",
        candidate_fingerprint="fp-sub-1",
        policy_version="v1",
        evidence_refs=["ref-1"],
        alpha_id="A1unsub",
    )
    record = adapter.submit(req)
    assert record.status == SubmissionStatus.FAILED

    # Case 2: HTTP 403 returned with self-correlation check failure
    mock_403_resp = MagicMock()
    mock_403_resp.status_code = 403
    mock_403_resp.text = (
        '{"is": {"checks": [{"name": "SELF_CORRELATION", "result": "FAIL"}]}}'
    )

    adapter._api_post = MagicMock(return_value=mock_403_resp)
    adapter._fetch_alpha_details = MagicMock(return_value=None)

    record_403 = adapter.submit(req)
    assert record_403.status == SubmissionStatus.FAILED


def test_issue_4_research_max_candidates_setting():
    """Verify research_max_candidates setting default and validation bounds."""
    s_default = Settings(_env_file=None)
    assert s_default.research_max_candidates == 4

    s_custom = Settings(research_max_candidates=6)
    assert s_custom.research_max_candidates == 6


def test_sync_alpha_foreign_key_null_candidate_id():
    """Verify synced alphas from platform use candidate_id=None avoiding FK violation."""
    from unittest.mock import MagicMock

    from sqlalchemy import create_engine

    from brain_research.adapters.direct_api import BrainDirectApiAdapter
    from brain_research.application.sync import SubmittedAlphaSyncService
    from brain_research.persistence.models import Base
    from brain_research.persistence.runtime import enable_sqlite_foreign_keys
    from brain_research.persistence.submissions import SqlAlchemySubmissionStore

    engine = create_engine("sqlite:///:memory:")
    enable_sqlite_foreign_keys(engine)
    Base.metadata.create_all(engine)
    store = SqlAlchemySubmissionStore(engine)

    mock_adapter = MagicMock(spec=BrainDirectApiAdapter)
    mock_client = MagicMock()
    mock_adapter._client.return_value = mock_client
    mock_adapter._http_client = None
    mock_adapter.fetch_submitted_alphas.return_value = [
        {"id": "FK_ALPHA_123", "stage": "OS"}
    ]
    mock_adapter._api_get.return_value = {
        "id": "FK_ALPHA_123",
        "stage": "OS",
        "regular": {"code": "group_rank(close, sector)"},
        "is": {"sharpe": 1.6, "fitness": 1.1, "turnover": 0.25, "returns": 0.06},
    }

    syncer = SubmittedAlphaSyncService(mock_adapter, store)
    synced = syncer.sync_submitted_alphas(delay_between_requests=0)

    assert len(synced) == 1
    assert synced[0].candidate_id is None
    record = store.get_by_alpha_id("FK_ALPHA_123")
    assert record is not None
    assert record.candidate_id is None
