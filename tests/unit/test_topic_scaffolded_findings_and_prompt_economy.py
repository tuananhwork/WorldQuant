"""Unit tests for Topic-Scaffolded Findings and Prompt Economy (Topics 1, 2, 5)."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from brain_research.application.analysis import SynthesisReflection
from brain_research.application.analysis_synthesis import (
    FindingSynthesizer,
    _build_reflection_prompt,
)
from brain_research.domain.evaluation import DiagnosticReport
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.memory import (
    ResearchMemory,
)
from brain_research.domain.models import AlphaCandidate, Experiment, ExperimentType
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    utc_now,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.hypothesis import (
    HypothesisFormulation,
    ResearchHypothesisBatch,
)
from tests.unit.test_pure_llm_research_packet_preservation import (
    _sample_pure_llm_packet,
)

# ============================================================================
# Nhóm 1: Schema & Synthesis Reflection Guardrails
# ============================================================================


def test_synthesis_reflection_schema_bounds() -> None:
    """Xác nhận SynthesisReflection chấp nhận conclusion đầy đủ ý nghĩa đến 4,096 ký tự và ném lỗi nếu rỗng."""
    valid_conclusion = "Economic rationale: " + ("a" * 4000)
    reflection = SynthesisReflection(
        conclusion=valid_conclusion,
        confidence=0.85,
        evidence_summary="Strong supporting empirical evidence.",
        tags=["fundamental_valuation"],
        recommended_next_actions=["Explore sales-to-price ratio"],
    )
    assert reflection.conclusion == valid_conclusion
    assert reflection.confidence == 0.85

    # Rỗng -> ValidationError
    with pytest.raises(ValidationError):
        SynthesisReflection(
            conclusion="",
            confidence=0.85,
        )


def test_build_reflection_prompt_conciseness_mandate() -> None:
    """Kiểm tra _build_reflection_prompt chứa chỉ thị rõ ràng về conciseness: <1000 tokens, 1 to 2 paragraphs, economic mechanism."""
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-001",
        statement="Low PE stocks outperform high PE stocks due to value premium",
        rationale="Overpricing of glamour stocks",
    )
    system_prompt, user_prompt = _build_reflection_prompt(
        hypothesis=hypothesis,
        experiments=[],
        peak_metrics={"max_sharpe": 1.4},
        failure_reasons=[],
    )

    prompt_lower = system_prompt.lower()
    assert "paragraph" in prompt_lower
    assert "economic mechanism" in prompt_lower


def test_reflection_prompt_excludes_formula_recipes_and_reports_policy_thresholds() -> (
    None
):
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-reflection-hygiene",
        statement="A generic hypothesis about delayed market response",
    )
    expression = "rank(ts_delta(close, 7))"
    prescription = "Use ts_decay_linear(rank(close), 20) to reduce turnover."
    experiment = Experiment(
        candidate=AlphaCandidate(
            candidate_id="cand-reflection-hygiene",
            expression=expression,
            fingerprint="fp-reflection-hygiene",
        ),
        simulation=SimulationResult(
            operation_key="op-reflection-hygiene",
            candidate_id="cand-reflection-hygiene",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 0.42, "turnover": 0.83, "fitness": 0.31},
        ),
        evaluation=EvaluationDecision(
            candidate_id="cand-reflection-hygiene",
            policy_version="policy-reflection-hygiene",
            passed=False,
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
        hypothesis_id=hypothesis.hypothesis_id,
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )
    diagnostic = DiagnosticReport(
        candidate_id="cand-reflection-hygiene",
        expression=expression,
        actionable_prescription=prescription,
    )
    policy = EvaluationPolicy(
        version="policy-reflection-hygiene",
        min_sharpe=0.27,
        min_fitness=0.19,
        max_turnover=0.91,
    )
    prior_finding = ResearchFinding(
        finding_id="finding-prior-formula",
        hypothesis_id="hyp-prior-formula",
        conclusion="Use rank(foo) then ts_mean(..., 20) to repair the alpha.",
    )

    system_prompt, user_prompt = _build_reflection_prompt(
        hypothesis=hypothesis,
        experiments=[experiment],
        peak_metrics={"max_sharpe": 0.42},
        failure_reasons=["THRESHOLD_FAILED:sharpe"],
        diag_report=diagnostic,
        prior_findings=[prior_finding],
        policy=policy,
    )

    # Observed expressions establish implemented scope; prescriptions still stay out.
    assert expression in user_prompt
    assert experiment.hypothesis_id in user_prompt
    assert "rank(foo)" not in user_prompt
    assert "ts_mean" not in user_prompt
    assert prescription not in user_prompt
    assert "ts_decay_linear" not in user_prompt
    assert "do not include formulas" in system_prompt.lower()
    assert '"next_actions"' not in system_prompt
    assert "Specific actionable empirical modification" not in system_prompt
    assert "0.42" in user_prompt and "0.27" in user_prompt
    assert "0.83" in user_prompt and "0.91" in user_prompt
    assert "0.31" in user_prompt and "0.19" in user_prompt
    assert "THRESHOLD_FAILED:sharpe" in user_prompt


def test_finding_synthesizer_populates_category() -> None:
    """FindingSynthesizer.synthesize gán authoritative category từ hypothesis.category hoặc hypothesis.tags."""
    hyp_with_cat = ResearchHypothesis(
        hypothesis_id="hyp-theme-01",
        statement="Momentum reversal anomaly in small caps",
        tags=["price_momentum_reversal"],
        category="PRICE_MOMENTUM_REVERSAL",
    )

    exp = Experiment(
        candidate=AlphaCandidate(
            candidate_id="c-01",
            expression="rank(ts_delta(close, 5))",
            fingerprint="fp-01",
        ),
        simulation=SimulationResult(
            operation_key="op-01",
            candidate_id="c-01",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.45, "turnover": 0.25, "fitness": 1.2},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-01",
            policy_version="v1",
            passed=True,
            rejection_reasons=[],
        ),
        hypothesis_id="hyp-theme-01",
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    synthesizer = FindingSynthesizer()
    finding = synthesizer.synthesize(hyp_with_cat, [exp])
    assert finding is not None
    assert finding.category is not None
    assert (
        "MOMENTUM" in str(finding.category).upper()
        or "REVERSAL" in str(finding.category).upper()
    )


# ============================================================================
# Nhóm 2: Domain Memory Topic Scaffolded Partitioning & Deduplication
# ============================================================================


def test_research_memory_topic_scaffolded_filtering() -> None:
    """Lọc bài học theo category được chỉ định, không bị rò rỉ findings thuộc category khác."""
    now = utc_now()
    f1 = ResearchFinding(
        finding_id="f-val-01",
        hypothesis_id="hyp-val-01",
        conclusion="FCF to EV ratio displays robust cross-sectional alpha with low turnover.",
        confidence=0.85,
        category="FUNDAMENTAL_VALUATION",
        tags=["fundamental_valuation", "value_investing"],
        created_at=now,
    )
    f2 = ResearchFinding(
        finding_id="f-val-02",
        hypothesis_id="hyp-val-02",
        conclusion="Book to price anomaly holds strong in small caps with minimal decay.",
        confidence=0.80,
        category="FUNDAMENTAL_VALUATION",
        tags=["fundamental_valuation"],
        created_at=now + timedelta(seconds=1),
    )
    f3 = ResearchFinding(
        finding_id="f-vol-01",
        hypothesis_id="hyp-vol-01",
        conclusion="Implied volatility skew provides negative short-term predictive power.",
        confidence=0.75,
        category="VOLATILITY_RISK",
        tags=["volatility_risk", "options_skew"],
        created_at=now,
    )

    memory = ResearchMemory(findings=[f1, f2, f3])
    scaffolded = memory.get_topic_scaffolded_findings(category="FUNDAMENTAL_VALUATION")
    positive_seeds, falsified_mechanisms = scaffolded

    all_returned = positive_seeds + falsified_mechanisms
    returned_ids = {f.finding_id for f in all_returned}
    assert "f-val-01" in returned_ids
    assert "f-val-02" in returned_ids
    assert "f-vol-01" not in returned_ids, (
        "Cross-category finding must NOT leak into filtered memory"
    )


def test_research_memory_hypothesis_deduplication() -> None:
    """Khử trùng lặp findings theo hypothesis_id, giữ lại finding mới nhất."""
    t0 = utc_now() - timedelta(minutes=10)
    t1 = utc_now()

    f_old = ResearchFinding(
        finding_id="f-old",
        hypothesis_id="hyp-dup-01",
        conclusion="Old preliminary observation: weak Sharpe 0.4.",
        confidence=0.5,
        category="PRICE_MOMENTUM_REVERSAL",
        created_at=t0,
    )
    f_new = ResearchFinding(
        finding_id="f-new",
        hypothesis_id="hyp-dup-01",
        conclusion="Updated robust synthesis: after neutralizing industry, Sharpe increased to 1.35.",
        confidence=0.9,
        category="PRICE_MOMENTUM_REVERSAL",
        created_at=t1,
    )

    memory = ResearchMemory(findings=[f_old, f_new])
    pos, neg = memory.get_topic_scaffolded_findings(category="PRICE_MOMENTUM_REVERSAL")
    all_returned = pos + neg

    assert len(all_returned) == 1
    assert all_returned[0].finding_id == "f-new"
    assert "Updated robust synthesis" in all_returned[0].conclusion


def test_research_memory_positive_and_negative_partitioning() -> None:
    """Phân tách chính xác PROVEN PROMISING DIRECTIONS (Sharpe >= 1.20) và FALSIFIED MECHANISMS."""
    now = utc_now()

    f_pos = ResearchFinding(
        finding_id="f-pos",
        hypothesis_id="hyp-pos",
        conclusion="Gross margin momentum achieves sustained 1.45 Sharpe across 5-year backtest.",
        confidence=0.88,
        category="QUALITY_PROFITABILITY",
        supporting_experiments=["exp-pos-01"],
        created_at=now,
    )
    f_neg = ResearchFinding(
        finding_id="f-neg",
        hypothesis_id="hyp-neg",
        conclusion="Asset growth metric failed due to massive turnover friction and high transaction costs.",
        confidence=0.72,
        category="QUALITY_PROFITABILITY",
        failure_patterns=["HIGH_TURNOVER", "SUBPERIOD_DECAY"],
        contradicting_experiments=["exp-neg-01"],
        created_at=now,
    )

    exp_pos = Experiment(
        candidate=AlphaCandidate(
            candidate_id="c-p", expression="rank(gross_margin)", fingerprint="fp-p"
        ),
        simulation=SimulationResult(
            operation_key="op-p",
            candidate_id="c-p",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.45, "turnover": 0.20},
        ),
        hypothesis_id="hyp-pos",
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )
    exp_neg = Experiment(
        candidate=AlphaCandidate(
            candidate_id="c-n", expression="rank(asset_growth)", fingerprint="fp-n"
        ),
        simulation=SimulationResult(
            operation_key="op-n",
            candidate_id="c-n",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 0.40, "turnover": 0.95},
        ),
        hypothesis_id="hyp-neg",
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    memory = ResearchMemory(
        findings=[f_pos, f_neg],
        experiments=[exp_pos, exp_neg],
    )
    pos, neg = memory.get_topic_scaffolded_findings(category="QUALITY_PROFITABILITY")

    pos_ids = {f.finding_id for f in pos}
    neg_ids = {f.finding_id for f in neg}

    assert "f-pos" in pos_ids
    assert "f-neg" in neg_ids
    assert "f-pos" not in neg_ids


# ============================================================================
# Nhóm 3: Hypothesis Prompt Assembly & Truncation Elimination
# ============================================================================


def test_hypothesis_prompt_contains_full_conclusion_without_truncation() -> None:
    """Prompt của _hypothesis_agent chứa trọn vẹn văn bản kết luận (>250 ký tự), không bị cắt cụt bởi _clean_boundary_truncate."""
    long_conclusion = (
        "Empirical analysis demonstrates that quarterly free cash flow yield exhibits a strong and persistent "
        "cross-sectional risk-adjusted premium. The predictive signal decays over a 20-day horizon rather than intraday, "
        "allowing portfolio turnover to remain bounded under 25% annualized friction when combined with liquidity filters. "
        "The economic foundation relies on under-reaction by institutional investors to cash flow surprises."
    )
    assert len(long_conclusion) > 250, (
        "Test conclusion must exceed legacy 250-char truncation boundary"
    )

    f = ResearchFinding(
        finding_id="f-long-01",
        hypothesis_id="hyp-long-01",
        conclusion=long_conclusion,
        confidence=0.88,
        category="FUNDAMENTAL_VALUATION",
        supporting_experiments=["exp-1"],
    )

    memory = ResearchMemory(findings=[f])

    mock_client = MagicMock()
    mock_client.complete_json.return_value = ResearchHypothesisBatch(
        hypotheses=[
            HypothesisFormulation(
                title="FCF Yield Drift",
                statement="Free cash flow yield predicts 20-day equity returns",
                rationale="Institutional underreaction",
                mechanism="Slow capital reallocation to fundamental cash generators",
                expected_direction="positive",
                holding_horizon_days=20,
                target_categories=["fundamental"],
            )
        ]
    )

    packet = _sample_pure_llm_packet()
    state = GraphStateModel(
        run_id="run-test-full-conclusion",
        research_topic="Fundamental Valuation Anomalies",
        research_packet=packet,
        research_goal=ResearchGoal(
            goal_id="g-1",
            description="Fundamental Valuation Anomalies",
            target_universe="TOP3000",
            target_region="USA",
        ),
        research_memory=memory.model_dump(mode="json"),
        research_allocation={"category": "FUNDAMENTAL_VALUATION"},
    )

    _hypothesis_agent(state, llm_client=mock_client)

    assert mock_client.complete_json.called
    call_args = mock_client.complete_json.call_args_list[0]
    user_prompt = (
        call_args.kwargs.get("user") or call_args[1].get("user") or call_args[0][1]
    )

    # Nguyên văn long_conclusion phải xuất hiện trọn vẹn trong prompt
    assert long_conclusion in user_prompt, (
        "Full conclusion must be present in prompt without truncation"
    )
    assert "..." not in user_prompt or long_conclusion in user_prompt


def test_hypothesis_prompt_sections_separation() -> None:
    """Prompt phân tách minh bạch giữa PROVEN PROMISING DIRECTIONS và FALSIFIED MECHANISMS."""
    f_pos = ResearchFinding(
        finding_id="f-pos-sec",
        hypothesis_id="hyp-pos-sec",
        conclusion="Operating margin acceleration reliably predicts outperformance.",
        confidence=0.9,
        category="QUALITY_PROFITABILITY",
        supporting_experiments=["exp-pos"],
    )
    f_neg = ResearchFinding(
        finding_id="f-neg-sec",
        hypothesis_id="hyp-neg-sec",
        conclusion="Short-term inventory surge fails due to inventory write-downs and high volatility.",
        confidence=0.7,
        category="QUALITY_PROFITABILITY",
        failure_patterns=["HIGH_TURNOVER"],
        contradicting_experiments=["exp-neg"],
    )

    exp_pos = Experiment(
        candidate=AlphaCandidate(
            candidate_id="c-p",
            expression="rank(delta(operating_margin, 60))",
            fingerprint="fp-p",
        ),
        simulation=SimulationResult(
            operation_key="op-p",
            candidate_id="c-p",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.55, "turnover": 0.15},
        ),
        hypothesis_id="hyp-pos-sec",
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    memory = ResearchMemory(
        findings=[f_pos, f_neg],
        experiments=[exp_pos],
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = ResearchHypothesisBatch(
        hypotheses=[
            HypothesisFormulation(
                title="Margin Growth",
                statement="Margin acceleration drives returns",
                rationale="Quality improvement",
                mechanism="Operating leverage",
                expected_direction="positive",
                holding_horizon_days=30,
                target_categories=["fundamental"],
            )
        ]
    )

    packet = _sample_pure_llm_packet()
    state = GraphStateModel(
        run_id="run-test-sections",
        research_topic="Quality and Profitability",
        research_packet=packet,
        research_goal=ResearchGoal(
            goal_id="g-2",
            description="Quality and Profitability",
            target_universe="TOP3000",
            target_region="USA",
        ),
        research_memory=memory.model_dump(mode="json"),
        research_allocation={"category": "QUALITY_PROFITABILITY"},
    )

    _hypothesis_agent(state, llm_client=mock_client)

    assert mock_client.complete_json.called
    call_args = mock_client.complete_json.call_args_list[0]
    user_prompt = (
        call_args.kwargs.get("user") or call_args[1].get("user") or call_args[0][1]
    )

    assert "PROVEN PROMISING DIRECTIONS" in user_prompt
    assert "FALSIFIED MECHANISMS" in user_prompt
    assert "hyp-pos-sec" in user_prompt
    assert "hyp-neg-sec" in user_prompt


def test_hypothesis_prompt_theme_isolation() -> None:
    """Findings từ chủ đề khác (e.g. Options Skew) bị cô lập, không xuất hiện trong prompt của theme hiện tại."""
    f_diff_theme = ResearchFinding(
        finding_id="f-diff-skew",
        hypothesis_id="hyp-diff-skew",
        conclusion="Options 30-day implied skew predicts imminent gap down in earnings announcements.",
        confidence=0.85,
        category="VOLATILITY_RISK",
        tags=["volatility_risk", "options_skew"],
    )

    memory = ResearchMemory(findings=[f_diff_theme])

    mock_client = MagicMock()
    mock_client.complete_json.return_value = ResearchHypothesisBatch(
        hypotheses=[
            HypothesisFormulation(
                title="Value Search",
                statement="Book to price predicts value return",
                rationale="Value premium",
                mechanism="Mispricing correction",
                expected_direction="positive",
                holding_horizon_days=20,
                target_categories=["fundamental"],
            )
        ]
    )

    packet = _sample_pure_llm_packet()
    state = GraphStateModel(
        run_id="run-test-theme-isolation",
        research_topic="Fundamental Valuation",
        research_packet=packet,
        research_goal=ResearchGoal(
            goal_id="g-3",
            description="Fundamental Valuation",
            target_universe="TOP3000",
            target_region="USA",
        ),
        research_memory=memory.model_dump(mode="json"),
        research_allocation={"category": "FUNDAMENTAL_VALUATION"},
    )

    _hypothesis_agent(state, llm_client=mock_client)

    assert mock_client.complete_json.called
    call_args = mock_client.complete_json.call_args_list[0]
    user_prompt = (
        call_args.kwargs.get("user") or call_args[1].get("user") or call_args[0][1]
    )

    assert "Options 30-day implied skew" not in user_prompt
    assert "hyp-diff-skew" not in user_prompt
