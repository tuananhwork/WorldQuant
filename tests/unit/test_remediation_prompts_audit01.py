"""Unit tests for remediation of prompt engineering and LLM nodes (Audit 01).

Covers:
1. Zero hardcoded sample alpha expressions (gross_profit / sales, net_income / equity, add(cap, 1.0)).
2. Sanitization of arXiv abstracts removing hard performance metrics (Sharpe, horizon, bps, p-value).
3. Schema Mismatch & Exception Handling in Hypothesis Formulation (LLMContractError, ValidationError, TypeError).
4. Prompt fields format optimization in generation.py (eliminating flat_fields redundancy).
5. Reflection prompt structural unmasking (real expressions, AST signatures, DiagnosticReport) and sliding window (max 8).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.analysis import _build_reflection_prompt
from brain_research.application.generation import _format_prompt_fields
from brain_research.application.llm import LLMContractError, OpenAICompatibleClient
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import DiagnosticReport, EvaluationDecision
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    ExecutionMode,
    ExpectedDirection,
    ExperimentDecision,
    ExternalOperationStatus,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    HypothesisStatus,
    ResearchClaim,
    ResearchGoal,
    ResearchHypothesis,
    ResearchHypothesisBatch,
    ResearchPacket,
    SimulationResult,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _sanitize_fallback_hypothesis_statement,
)
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.graph.state import initial_state


def _make_dummy_packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-audit01-test",
        source_manifest=["arxiv:2301.00001"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Post-earnings announcement drift persists in cross-sectional equity returns.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Post-earnings announcement drift anomaly",
        mechanism="Information underreaction by institutional investors.",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        conditioning=["large_cap"],
        created_at=datetime.now(timezone.utc),
    )


def _make_formulation() -> HypothesisFormulation:
    return HypothesisFormulation(
        title="PEAD Drift Strategy",
        statement="Equities with positive unexpected earnings outperform over a 20-day horizon.",
        rationale="Gradual information incorporation creates predictable drift.",
        mechanism="Delayed price discovery among large-cap securities.",
        expected_direction="positive",
        holding_horizon_days=20,
        target_proxies=["earnings_surprise", "analyst_revision"],
        target_intents=["earnings_surprise", "analyst_revision"],
        target_field_keywords=["eps", "surprise"],
        target_data_descriptions=["Quarterly earnings surprise relative to consensus"],
        supporting_claim_ids=["claim-1"],
        falsification_criteria=["sharpe < 0.70", "turnover > 0.35"],
        falsification_thresholds=[],
        target_categories=["ANALYST_ESTIMATES", "FUNDAMENTAL_BASIC"],
        assumptions=["Trading costs do not exceed 10 bps"],
    )


def _make_candidate(
    expression: str, hyp_id: str = "hyp-pead-1", sig: str | None = None
) -> AlphaCandidate:
    cand_id = f"cand-{hashlib.sha256(expression.encode()).hexdigest()[:8]}"
    fp = hashlib.sha256(f"fp-{expression}".encode()).hexdigest()
    return AlphaCandidate(
        candidate_id=cand_id,
        expression=expression,
        fingerprint=fp,
        hypothesis_id=hyp_id,
        status=CandidateStatus.SIMULATED,
        semantic_signature=sig,
    )


def _make_simulation(
    cand: AlphaCandidate, metrics: dict[str, float]
) -> SimulationResult:
    return SimulationResult(
        operation_key=f"sim-op-{cand.candidate_id}",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        expression=cand.expression,
        metrics=metrics,
    )


# ============================================================================
# 1. Zero Hardcoded Sample Alpha Formulations & arXiv Sanitization
# ============================================================================


def test_zero_sample_alpha_in_prompts_audit01() -> None:
    """Ensure no hardcoded sample alpha expressions exist in prompt-generating source files."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    hypo_nodes_file = (
        repo_root / "src" / "brain_research" / "graph" / "nodes" / "hypothesis_nodes.py"
    )
    gen_file = repo_root / "src" / "brain_research" / "application" / "generation.py"

    hypo_content = hypo_nodes_file.read_text(encoding="utf-8")
    gen_content = gen_file.read_text(encoding="utf-8")

    # Check hypothesis_nodes.py
    assert "gross_profit / sales" not in hypo_content, (
        "Hardcoded gross_profit / sales found in hypothesis_nodes.py"
    )
    assert "net_income / equity" not in hypo_content, (
        "Hardcoded net_income / equity found in hypothesis_nodes.py"
    )

    # Check generation.py
    assert "add(cap, 1.0)" not in gen_content, (
        "Hardcoded add(cap, 1.0) found in generation.py"
    )


def test_sanitize_fallback_hypothesis_statement_removes_performance_metrics() -> None:
    """_sanitize_fallback_hypothesis_statement must remove dead performance metrics (Sharpe, horizon, bps, p-value)."""
    raw_abstract_with_metrics = (
        "[Academic Quantitative Research via arXiv]\n"
        "Paper 1: 'Machine Learning Momentum in Cross-Sectional Equities'\n"
        "Abstract: We propose an equity strategy based on revenue acceleration. "
        "The model achieves a Sharpe ratio of 2.33 and 40d horizon, delivering 100 bps excess return per month "
        "with an annualized return of 18.5% and t-statistic of 3.45 (p < 0.01). "
        "Cross-sectional dispersion in revenue growth creates predictable price momentum."
    )

    title, statement = _sanitize_fallback_hypothesis_statement(
        raw_abstract_with_metrics
    )

    assert (
        "Machine Learning Momentum" in title
        or "Revenue" in title
        or "Strategy" in title
    )
    assert "Sharpe" not in statement, f"Sharpe found in statement: {statement}"
    assert "2.33" not in statement, f"2.33 found in statement: {statement}"
    assert "100 bps" not in statement, f"100 bps found in statement: {statement}"
    assert "18.5%" not in statement, f"18.5% found in statement: {statement}"
    assert "t-statistic" not in statement, (
        f"t-statistic found in statement: {statement}"
    )
    assert len(statement) <= 300, (
        f"Statement length exceeds 300 chars: {len(statement)}"
    )


# ============================================================================
# 2. Schema Mismatch & Exception Handling in Hypothesis Nodes
# ============================================================================


def test_hypothesis_pivot_catches_llm_contract_error_and_falls_back() -> None:
    """When complete_json raises LLMContractError on ResearchHypothesisBatch, pivot node falls back to single formulation."""
    mock_client = MagicMock(spec=OpenAICompatibleClient)
    expected_formulation = _make_formulation()

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        response_model = kwargs.get("response_model")
        if response_model == ResearchHypothesisBatch:
            raise LLMContractError(
                "structured completion did not match ResearchHypothesisBatch"
            )
        if response_model == HypothesisFormulation:
            return expected_formulation
        raise ValueError(f"Unexpected response_model: {response_model}")

    mock_client.complete_json.side_effect = mock_complete_json

    prior_hyp = ResearchHypothesis(
        hypothesis_id="hyp-prior-1",
        statement="Prior hypothesis that failed",
        status=HypothesisStatus.REJECTED,
    )

    state = initial_state()
    state["run_id"] = "run-audit-test"
    state["research_goal"] = ResearchGoal(
        goal_id="goal-audit01", description="Test audit goal"
    ).model_dump(mode="json")
    state["research_packet"] = _make_dummy_packet().model_dump(mode="json")
    state["current_hypothesis"] = prior_hyp.model_dump(mode="json")
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
    state["catalog"] = default_catalog()

    result_state = _hypothesis_agent(state, llm_client=mock_client)
    curr_hyp = result_state.get("current_hypothesis")
    if isinstance(curr_hyp, dict):
        hyp_obj = ResearchHypothesis.model_validate(curr_hyp)
    else:
        hyp_obj = curr_hyp

    assert hyp_obj is not None, (
        "current_hypothesis should not be None after LLMContractError fallback"
    )
    assert hyp_obj.title == expected_formulation.title
    assert "PEAD" in hyp_obj.statement or "earnings" in hyp_obj.statement


def test_hypothesis_pivot_handles_batch_and_single_schemas_bidirectionally() -> None:
    """Pivot node must handle both ResearchHypothesisBatch and single HypothesisFormulation correctly."""
    formulation_1 = _make_formulation()
    formulation_2 = formulation_1.model_copy(
        update={
            "title": "Alternative Hypothesis 2",
            "statement": "Statement 2 for alternative mechanism",
        }
    )
    batch = ResearchHypothesisBatch(hypotheses=[formulation_1, formulation_2])

    mock_client = MagicMock(spec=OpenAICompatibleClient)
    mock_client.complete_json.return_value = batch

    prior_hyp = ResearchHypothesis(
        hypothesis_id="hyp-prior-1",
        statement="Prior hypothesis that failed",
        status=HypothesisStatus.REJECTED,
    )

    state = initial_state()
    state["run_id"] = "run-audit-test"
    state["research_goal"] = ResearchGoal(
        goal_id="goal-audit01", description="Test audit goal"
    ).model_dump(mode="json")
    state["research_packet"] = _make_dummy_packet().model_dump(mode="json")
    state["current_hypothesis"] = prior_hyp.model_dump(mode="json")
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
    state["catalog"] = default_catalog()

    result_state = _hypothesis_agent(state, llm_client=mock_client)
    curr_hyp = result_state.get("current_hypothesis")
    if isinstance(curr_hyp, dict):
        hyp_obj = ResearchHypothesis.model_validate(curr_hyp)
    else:
        hyp_obj = curr_hyp

    assert hyp_obj is not None
    assert hyp_obj.title == formulation_1.title


# ============================================================================
# 3. Format Prompt Fields Optimization in generation.py
# ============================================================================


def test_format_prompt_fields_eliminates_redundant_flat_fields() -> None:
    """_format_prompt_fields must output categorized fields without flat_fields duplication."""
    catalog = default_catalog()
    fields = ["sales", "assets", "close", "volume", "capex", "debt"]
    formatted = _format_prompt_fields(catalog, fields)

    assert "Allowed fields by Category:" in formatted
    assert not formatted.startswith("Allowed fields: ")
    assert "Allowed fields: " not in formatted
    # Ensure no redundant repetition: each field definition 'field [' should appear exactly once in the prompt
    for f in fields:
        count_val = formatted.count(f"{f} [")
        assert count_val == 1, (
            f"Field definition '{f} [' appears {count_val} times in prompt"
        )


# ============================================================================
# 4. SynthesisReflection Diagnostics & Sliding Window in analysis.py
# ============================================================================


def test_reflection_prompt_exposes_expression_and_unmasks_root_cause() -> None:
    """_build_reflection_prompt must include formula expression and AST signature, removing 'details withheld'."""
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-pead-1",
        statement="PEAD drift generates alpha.",
        rationale="Delayed earnings drift.",
    )

    cand = _make_candidate(
        "ts_decay_linear(rank(close), 5)",
        hyp_id="hyp-pead-1",
        sig="ast_sig_ts_decay_close_5",
    )

    exp = CandidateExperiment(
        candidate=cand,
        experiment_id="exp-001",
        simulation=_make_simulation(
            cand, {"sharpe": 1.45, "turnover": 0.22, "fitness": 1.10}
        ),
        evaluation=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="eval-v1",
            passed=True,
            rejection_reasons=["HIGH_TURNOVER"],
        ),
        semantic_signature="ast_sig_ts_decay_close_5",
    )

    diag_report = DiagnosticReport(
        candidate_id=cand.candidate_id,
        expression=cand.expression,
        fault_reason="HIGH_TURNOVER",
        fault_culprit="rank(close)",
        root_cause_attribution="High turnover driven by unconstrained noise in short window",
        actionable_prescription="Apply moving average smoothing or increase window",
        stability_flag="STATIONARY_SIGNAL",
        stability_summary="Stationary across all subperiods",
    )

    system_prompt, user_prompt = _build_reflection_prompt(
        hypothesis=hypothesis,
        experiments=[exp],
        peak_metrics={"sharpe": 1.45},
        failure_reasons=["HIGH_TURNOVER"],
        diag_report=diag_report,
    )

    # 1. Structural details must be exposed
    assert "Expression=ts_decay_linear(rank(close), 5)" in user_prompt
    assert "AST=ast_sig_ts_decay_close_5" in user_prompt

    # 2. "Structural details withheld" must be removed
    assert "Structural details withheld" not in user_prompt

    # 3. DiagnosticReport actual fields must be emitted
    assert "Diagnostic Fault Reason: HIGH_TURNOVER" in user_prompt
    assert (
        "Root Cause Attribution: High turnover driven by unconstrained noise in short window"
        in user_prompt
    )
    assert "Diagnostic Culprit: rank(close)" in user_prompt
    assert (
        "Diagnostic Prescription: Apply moving average smoothing or increase window"
        in user_prompt
    )
    assert "Stability Flag: STATIONARY_SIGNAL" in user_prompt


def test_reflection_prompt_sliding_window_bounds_experiments() -> None:
    """_build_reflection_prompt must cap detailed experiments to a sliding window of 8."""
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-pead-1",
        statement="PEAD drift generates alpha.",
    )

    experiments = []
    for i in range(20):
        cand = _make_candidate(f"rank(field_{i})", hyp_id="hyp-pead-1")
        exp = CandidateExperiment(
            candidate=cand,
            experiment_id=f"exp-{i:03d}",
            simulation=_make_simulation(
                cand, {"sharpe": 0.5 + i * 0.05, "turnover": 0.20, "fitness": 0.6}
            ),
            evaluation=EvaluationDecision(
                candidate_id=cand.candidate_id,
                policy_version="eval-v1",
                passed=(i >= 15),
            ),
        )
        experiments.append(exp)

    system_prompt, user_prompt = _build_reflection_prompt(
        hypothesis=hypothesis,
        experiments=experiments,
        peak_metrics={"sharpe": 1.45},
        failure_reasons=[],
    )

    assert "Total Experiments: 20" in user_prompt
    # Must only have 8 experiment lines in details
    detail_lines = [
        line
        for line in user_prompt.splitlines()
        if line.startswith("- Experiment exp-")
    ]
    assert len(detail_lines) == 8, (
        f"Expected 8 experiments in window, got {len(detail_lines)}: {detail_lines}"
    )
    # The last experiment (exp-019) must be present in the details
    assert "exp-019" in user_prompt
    # The first experiment (exp-000) should NOT be in the details lines (it was pruned by window)
    assert not any("exp-000:" in line for line in detail_lines)
