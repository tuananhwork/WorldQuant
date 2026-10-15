"""Unit tests for Phase 2: Semantic provenance alignment and AST hard constraints."""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock

from brain_research.application.decision_service import StrategicDecisionService
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    CandidateStatus,
    ExecutionMode,
    Experiment,
    ExternalOperationStatus,
    ResearchHypothesis,
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)
from brain_research.graph.state import GraphState, GraphStateModel
from brain_research.llm_contracts.generation.prompts import GENERATION_SYSTEM_PROMPT
from brain_research.llm_contracts.refinement.prompts import (
    REFINEMENT_SYSTEM_PROMPT,
    SYNTAX_REPAIR_SYSTEM_PROMPT,
)


def test_rollback_restores_target_candidate_hypothesis() -> None:
    """Verify that when rolling back to an earlier candidate from an orthogonal family,
    the active hypothesis is restored to match the target candidate's lineage.
    """
    hyp_cashflow = ResearchHypothesis(
        hypothesis_id="hyp-cashflow-1",
        title="Cash Flow Yield",
        statement="Operating cash flow yield to enterprise value drives cross-sectional returns.",
        rationale="Fundamental cash flow profitability underreaction.",
    )
    hyp_volskew = ResearchHypothesis(
        hypothesis_id="hyp-volskew-2",
        title="Option IV Skew",
        statement="30-day put-call implied volatility skew signals informed trading.",
        rationale="Option market informed flow.",
    )

    old_cand = AlphaCandidate(
        candidate_id="cand-cashflow-01",
        expression="rank(cashflow_op / cap)",
        hypothesis_id="hyp-cashflow-1",
        status=CandidateStatus.EVALUATED,
        fingerprint="fp-cf-01",
    )
    current_cand = AlphaCandidate(
        candidate_id="cand-volskew-01",
        expression="rank(opt_implied_vol_skew_30d)",
        hypothesis_id="hyp-volskew-2",
        status=CandidateStatus.EVALUATED,
        fingerprint="fp-vs-01",
    )

    mock_agent = MagicMock()
    mock_agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        economic_diagnosis="Option IV skew is too sparse in US TOP3000. Roll back to cash flow candidate.",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id="cand-cashflow-01",
        confidence_score=0.88,
        strategic_directives=[
            StrategicDirective(
                action="Refine cash flow yield with subindustry neutralization.",
                intended_improvement="Sharpe",
            )
        ],
    )
    mock_agent.refine_with_strategic_directive.return_value = [
        AlphaCandidate(
            candidate_id="cand-cashflow-refined-01",
            expression="group_neutralize(rank(cashflow_op / cap), subindustry)",
            hypothesis_id="hyp-cashflow-1",
            status=CandidateStatus.GENERATED,
            fingerprint="fp-cf-ref-01",
        )
    ]

    service = StrategicDecisionService(alpha_agent=mock_agent)

    memory = ResearchMemory(
        hypotheses=[hyp_cashflow, hyp_volskew],
    )

    state = GraphStateModel.from_state(
        cast(
            GraphState,
            {
                "run_id": "run-test-01",
                "candidate": current_cand,
                "current_hypothesis": hyp_volskew,
                "research_memory": memory,
                "experiments": [
                    Experiment(
                        experiment_id="exp-01",
                        hypothesis_id="hyp-cashflow-1",
                        candidate=old_cand,
                        metrics={"sharpe": 1.10, "fitness": 0.95},
                    ),
                    Experiment(
                        experiment_id="exp-02",
                        hypothesis_id="hyp-volskew-2",
                        candidate=current_cand,
                        metrics={"sharpe": 0.20, "fitness": 0.10},
                    ),
                ],
                "simulation": CandidateSimulation(
                    operation_key="op-2",
                    candidate_id="cand-volskew-01",
                    status=ExternalOperationStatus.SUCCEEDED,
                    execution_mode=ExecutionMode.REAL,
                    metrics={"sharpe": 0.20, "fitness": 0.10},
                ),
                "evaluation": CandidateEvaluation(
                    candidate_id="cand-volskew-01",
                    policy_version="test-v1",
                    passed=False,
                    rejection_reasons=["LOW_SHARPE"],
                ),
            },
        )
    )

    output = service.decide(state)

    # Verify that the active hypothesis passed to refine_with_strategic_directive was hyp_cashflow!
    assert mock_agent.refine_with_strategic_directive.called
    kwargs = mock_agent.refine_with_strategic_directive.call_args[1]
    passed_hypothesis = kwargs.get("hypothesis")
    assert passed_hypothesis is not None
    assert getattr(passed_hypothesis, "hypothesis_id", "") == "hyp-cashflow-1"

    # Verify output state updated current_hypothesis to hyp-cashflow-1
    assert "current_hypothesis" in output
    out_hyp = output["current_hypothesis"]
    out_hyp_id = (
        out_hyp.get("hypothesis_id")
        if isinstance(out_hyp, dict)
        else getattr(out_hyp, "hypothesis_id", "")
    )
    assert out_hyp_id == "hyp-cashflow-1"


def test_prompts_contain_hard_ast_constraints_and_multiplier_prohibitions() -> None:
    """Verify that REFINEMENT, GENERATION, and SYNTAX_REPAIR prompts enforce AST constraints."""
    # 1. Refinement system prompt
    assert "AST depth" in REFINEMENT_SYSTEM_PROMPT or "depth" in REFINEMENT_SYSTEM_PROMPT
    assert "9" in REFINEMENT_SYSTEM_PROMPT or "<= 9" in REFINEMENT_SYSTEM_PROMPT or "10" in REFINEMENT_SYSTEM_PROMPT
    assert "rank" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert "multiplier" in REFINEMENT_SYSTEM_PROMPT.lower() or "decimal" in REFINEMENT_SYSTEM_PROMPT.lower() or "constant" in REFINEMENT_SYSTEM_PROMPT.lower()

    # 2. Syntax repair system prompt
    assert "depth" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert "rank" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()
    assert "multiplier" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower() or "constant" in SYNTAX_REPAIR_SYSTEM_PROMPT.lower()

    # 3. Generation system prompt
    assert "depth" in GENERATION_SYSTEM_PROMPT.lower()
    assert "multiplier" in GENERATION_SYSTEM_PROMPT.lower() or "decimal" in GENERATION_SYSTEM_PROMPT.lower() or "constant" in GENERATION_SYSTEM_PROMPT.lower()


def test_optimizer_filters_out_variants_exceeding_depth_nine() -> None:
    """Verify that AlphaOptimizerEngine filters out any refined variants with operator_depth > 9."""
    from brain_research.application.optimizer import AlphaOptimizerEngine
    from brain_research.domain.alpha import ExpressionCompiler, default_catalog

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # An overly nested expression with depth >= 10
    overly_deep_expr = (
        "ts_decay_linear(group_neutralize(group_rank(ts_decay_linear(group_rank(ts_rank(ts_decay_linear(ts_rank(ts_decay_linear(rank(close), 5), 5), 5), subindustry), 5), subindustry), subindustry), 5)"
    )
    val = compiler.validate(overly_deep_expr, max_depth=15)
    assert val.operator_depth >= 10

    valid_shallow_expr = "group_neutralize(ts_decay_linear(rank(close), 10), subindustry)"
    val_shallow = compiler.validate(valid_shallow_expr)
    assert val_shallow.valid
    assert val_shallow.operator_depth <= 9

    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-deep",
            expression=overly_deep_expr,
            hypothesis_id="hyp-1",
            status=CandidateStatus.GENERATED,
            fingerprint="fp-deep",
        ),
        AlphaCandidate(
            candidate_id="cand-shallow",
            expression=valid_shallow_expr,
            hypothesis_id="hyp-1",
            status=CandidateStatus.GENERATED,
            fingerprint="fp-shallow",
        ),
    ]

    optimizer = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)
    base_expr = "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    variants = optimizer.generate_optimization_variants(base_expr)

    assert overly_deep_expr not in variants
    assert val_shallow.normalized_expression in variants
    for v in variants:
        v_val = compiler.validate(v)
        assert v_val.operator_depth <= 9
