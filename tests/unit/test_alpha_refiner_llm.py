"""Unit tests for Pure-LLM Dual-Agent Evolution Harness (Decision 70)."""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import (
    AlphaCandidate,
    AlphaRefinementResponse,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    RefinedAlphaCandidate,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
    StrategicDecisionType,
    StrategicDirective,
    SyntaxRepairResponse,
    SynthesisReflectionDecision,
)
from brain_research.graph.nodes.decision_nodes import (
    _inner_research_decision_impl,
    _research_decision_impl,
    compute_refinement_depth,
)
from brain_research.graph.state import GraphStateModel


class MockDualAgentLLMClient:
    """Mock LLM client returning configurable SynthesisReflectionDecision and AlphaRefinementResponse."""

    def __init__(
        self,
        *,
        strategist_responses: list[SynthesisReflectionDecision] | None = None,
        modeler_responses: list[AlphaRefinementResponse] | None = None,
    ) -> None:
        self.strategist_responses = strategist_responses or []
        self.modeler_responses = modeler_responses or []
        self.strategist_call_count = 0
        self.modeler_call_count = 0
        self.total_call_count = 0
        self.last_system_prompt = ""
        self.last_user_prompt = ""
        self.history: list[dict[str, Any]] = []

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type[Any],
        temperature: float = 1.0,
        max_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
        strict_schema: bool = True,
    ) -> Any:
        self.total_call_count += 1
        self.last_system_prompt = system
        self.last_user_prompt = user
        self.history.append(
            {"system": system, "user": user, "response_model": response_model}
        )

        if response_model == SynthesisReflectionDecision:
            self.strategist_call_count += 1
            if self.strategist_responses:
                idx = min(
                    self.strategist_call_count - 1, len(self.strategist_responses) - 1
                )
                return self.strategist_responses[idx]
            return SynthesisReflectionDecision(
                economic_diagnosis="Default mock reflection diagnosis.",
                chosen_decision=StrategicDecisionType.DEEP_REFINE,
                strategic_directives=[
                    StrategicDirective(
                        action="Refine expression lookback and ranking",
                        intended_improvement="Sharpe",
                    )
                ],
            )
        elif response_model in (AlphaRefinementResponse, SyntaxRepairResponse):
            self.modeler_call_count += 1
            if self.modeler_responses:
                idx = min(self.modeler_call_count - 1, len(self.modeler_responses) - 1)
                resp = self.modeler_responses[idx]
                if response_model == SyntaxRepairResponse and isinstance(
                    resp, AlphaRefinementResponse
                ):
                    expr = (
                        resp.refined_candidates[0].expression
                        if resp.refined_candidates
                        else ""
                    )
                    return SyntaxRepairResponse(
                        expression=expr, rationale="Mock repaired"
                    )
                return resp
            if response_model == SyntaxRepairResponse:
                return SyntaxRepairResponse(
                    expression="close", rationale="Default repaired"
                )
            return AlphaRefinementResponse(
                economic_analysis="Default mock modeler analysis.",
                refined_candidates=[],
            )
        return response_model()


def test_reflect_and_decide_strategy_prompt_and_schema() -> None:
    """AC-1: Verify LLM Strategist prompt structure and structured reflection decision output."""
    catalog = default_catalog()
    client = MockDualAgentLLMClient(
        strategist_responses=[
            SynthesisReflectionDecision(
                economic_diagnosis="High turnover churn indicates raw volume shocks are noisy; smoothing via decay is required.",
                chosen_decision=StrategicDecisionType.DEEP_REFINE,
                target_candidate_id="cand-orig-123",
                confidence_score=0.92,
                strategic_directives=[
                    StrategicDirective(
                        action="Apply time-series decay linear smoothing over volume-to-ADV ratio",
                        intended_improvement="Reduce turnover below 0.35 and elevate Sharpe",
                    )
                ],
                forbidden_motifs=["rank(rank(...))", "scale(scale(...))"],
                suggested_operator_pool=[
                    "ts_decay_linear",
                    "group_rank",
                    "group_neutralize",
                ],
            )
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    compiler = ExpressionCompiler(catalog)
    parent_cand = compiler.compile(
        candidate_id="cand-orig-123",
        expression="group_rank(multiply(zscore(adv20), zscore(returns)), country)",
        lineage=["seed"],
        hypothesis_id="hyp-volume-momentum",
        version=1,
    )
    simulation = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-orig-123",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 1.45,
            "fitness": 0.83,
            "turnover": 0.5852,
            "pnl": 4659424.0,
            "returns": 0.0942,
            "drawdown": 0.0540,
            "margin": 0.000322,
        },
        checks=[
            {
                "name": "HIGH_TURNOVER",
                "result": "FAIL",
                "value": 0.5852,
                "limit": 0.50,
            }
        ],
    )
    evaluation = EvaluationDecision(
        candidate_id="cand-orig-123",
        policy_version="v1",
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-volume-momentum",
        statement="Volume shocks lead to short-term return continuation.",
        anomaly_name="VOLUME_LIQUIDITY",
    )

    decision = agent.reflect_and_decide_strategy(
        candidate=parent_cand,
        simulation=simulation,
        evaluation=evaluation,
        hypothesis=hypothesis,
    )

    assert isinstance(decision, SynthesisReflectionDecision)
    assert decision.chosen_decision == StrategicDecisionType.DEEP_REFINE
    assert decision.target_candidate_id == "cand-orig-123"
    assert decision.confidence_score == 0.92
    assert len(decision.strategic_directives) == 1
    assert "ts_decay_linear" in decision.suggested_operator_pool
    assert client.strategist_call_count == 1

    prompt = client.last_user_prompt
    sys_prompt = client.last_system_prompt

    # Strict prompt rules verification (100% pure standard English, no formula templates)
    assert "Principal Quantitative Strategist" in sys_prompt
    assert "cand-orig-123" in prompt
    assert "HIGH_TURNOVER" in prompt
    assert "4659424" in prompt or "4659424.0" in prompt
    assert "hyp-volume-momentum" in prompt
    assert "rank(volume)" not in sys_prompt


def test_refine_with_strategic_directive() -> None:
    """AC-1: Verify LLM Modeler formulation guided by Strategist reflection decision."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockDualAgentLLMClient(
        modeler_responses=[
            AlphaRefinementResponse(
                economic_analysis="Decaying the volume-to-ADV cross-sectional rank resolves turnover bottleneck.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(ts_decay_linear(group_rank(divide(volume, max(adv20, 0.001)), subindustry), 8), subindustry)",
                        rationale="Smooths volume shocks across subindustries.",
                        intended_improvements=["Reduces turnover below 0.35"],
                    ),
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(multiply(ts_zscore(volume, 20), returns), subindustry), subindustry)",
                        rationale="Time-series zscore volume momentum.",
                        intended_improvements=["Elevates Sharpe above 2.0"],
                    ),
                ],
            )
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    parent_cand = compiler.compile(
        candidate_id="cand-target-1",
        expression="group_rank(volume, subindustry)",
        lineage=["seed"],
        hypothesis_id="hyp-1",
        version=1,
    )

    decision = SynthesisReflectionDecision(
        economic_diagnosis="Raw volume causes high turnover.",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id="cand-target-1",
        confidence_score=0.90,
        strategic_directives=[
            StrategicDirective(
                action="Apply decay smoothing and subindustry neutralization",
                intended_improvement="Turnover < 0.35",
            )
        ],
        forbidden_motifs=["rank(rank(...))"],
        suggested_operator_pool=["ts_decay_linear", "group_neutralize", "group_rank"],
    )

    refined = agent.refine_with_strategic_directive(
        decision=decision,
        target_candidate=parent_cand,
    )

    assert len(refined) == 2
    assert isinstance(refined[0], AlphaCandidate)
    assert isinstance(refined[1], AlphaCandidate)
    assert refined[0].version == 2
    assert "cand-target-1" in refined[0].lineage
    assert "llm_refinement" in refined[0].lineage
    assert client.modeler_call_count == 1

    prompt = client.last_user_prompt
    assert "Raw volume causes high turnover." in prompt
    assert "DEEP_REFINE" in prompt
    assert "Apply decay smoothing and subindustry neutralization" in prompt


def test_decision_node_pure_harness_full_dual_agent_flow() -> None:
    """AC-2: Verify decision node coordinates Strategist -> Modeler -> Compiler -> Queue without procedural if-else."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockDualAgentLLMClient(
        strategist_responses=[
            SynthesisReflectionDecision(
                economic_diagnosis="Sub-universe divergence requires industry-level neutralization.",
                chosen_decision=StrategicDecisionType.DEEP_REFINE,
                target_candidate_id="cand-failed-1",
                confidence_score=0.88,
                strategic_directives=[
                    StrategicDirective(
                        action="Neutralize standardized volume factor by subindustry",
                        intended_improvement="Resolve LOW_SUB_UNIVERSE_SHARPE",
                    )
                ],
            )
        ],
        modeler_responses=[
            AlphaRefinementResponse(
                economic_analysis="Neutralizing by subindustry.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(ts_zscore(adv20, 10), country), country)",
                        rationale="Standardized volume shock.",
                        intended_improvements=["Resolves LOW_SUB_UNIVERSE_SHARPE"],
                    )
                ],
            )
        ],
    )
    alpha_agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    parent_cand = compiler.compile(
        candidate_id="cand-failed-1",
        expression="group_rank(adv20, country)",
        lineage=["seed"],
        hypothesis_id="hyp-1",
        version=1,
    )
    simulation = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-failed-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 1.50,
            "fitness": 0.80,
            "turnover": 0.30,
            "pnl": 500000.0,
        },
        checks=[
            {
                "name": "LOW_SUB_UNIVERSE_SHARPE",
                "result": "FAIL",
                "value": -0.20,
                "limit": 0.89,
            }
        ],
    )
    evaluation = EvaluationDecision(
        candidate_id="cand-failed-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SUB_UNIVERSE_SHARPE"],
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Volume momentum creates alpha.",
    )

    state = GraphStateModel(
        run_id="run-test",
        candidate=parent_cand,
        candidate_id=parent_cand.candidate_id,
        simulation=simulation,
        evaluation=evaluation,
        current_hypothesis=hypothesis,
        hypotheses=[hypothesis],
        catalog=catalog,
    )

    output = _inner_research_decision_impl(state.to_state(), alpha_agent=alpha_agent)

    assert output["research_decision"] == "MUTATE_CANDIDATE"
    assert output["research_decision_reason"] == "LLM_REFINED_CORE_EXPRESSION"
    assert (
        output["candidate"]["expression"]
        == compiler.validate(
            "group_neutralize(group_rank(ts_zscore(adv20, 10), country), country)"
        ).normalized_expression
    )
    assert output["next_candidate_queued"] is True
    assert client.strategist_call_count == 1
    assert client.modeler_call_count == 1


def test_decision_node_pure_harness_promote_routing() -> None:
    """AC-2: Verify Strategist choosing PROMOTE routes immediately to submission/promotion."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockDualAgentLLMClient(
        strategist_responses=[
            SynthesisReflectionDecision(
                economic_diagnosis="All policy criteria passed with robust Sharpe 2.45.",
                chosen_decision=StrategicDecisionType.PROMOTE,
                confidence_score=0.99,
                strategic_directives=[
                    StrategicDirective(
                        action="Promote to production submission",
                        intended_improvement="Deployment",
                    )
                ],
            )
        ]
    )
    alpha_agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    cand = compiler.compile(
        candidate_id="cand-pass-1",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        hypothesis_id="hyp-1",
    )
    sim = SimulationResult(
        operation_key="op-pass",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.45, "fitness": 1.50, "turnover": 0.20, "pnl": 5000000.0},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=True,
    )

    state = GraphStateModel(
        run_id="run-promote",
        candidate=cand,
        candidate_id=cand.candidate_id,
        simulation=sim,
        evaluation=eval_dec,
        catalog=catalog,
    )

    output = _inner_research_decision_impl(state.to_state(), alpha_agent=alpha_agent)

    assert output["research_decision"] == ExperimentDecision.PROMOTE.value
    assert output["next_candidate_queued"] is False
    assert output["workflow_mode"] == "exploitation"
    assert client.strategist_call_count == 1
    assert client.modeler_call_count == 0


def test_decision_node_pure_harness_new_hypothesis_routing() -> None:
    """AC-2: Verify Strategist choosing NEW_HYPOTHESIS transitions to new hypothesis cleanly."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockDualAgentLLMClient(
        strategist_responses=[
            SynthesisReflectionDecision(
                economic_diagnosis="Price momentum mechanism is completely exhausted in this universe; transition to Fundamental Revisions.",
                chosen_decision=StrategicDecisionType.NEW_HYPOTHESIS,
                confidence_score=0.95,
                strategic_directives=[
                    StrategicDirective(
                        action="Formulate new hypothesis around analyst estimate revisions",
                        intended_improvement="Novel Signal",
                    )
                ],
            )
        ]
    )
    alpha_agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    cand = compiler.compile(
        candidate_id="cand-fail-exhausted",
        expression="rank(close)",
        hypothesis_id="hyp-1",
    )
    sim = SimulationResult(
        operation_key="op-ex",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.05, "fitness": 0.01, "turnover": 0.80},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )
    hyp = ResearchHypothesis(hypothesis_id="hyp-1", statement="Price momentum")

    state = GraphStateModel(
        run_id="run-new-hyp",
        candidate=cand,
        candidate_id=cand.candidate_id,
        simulation=sim,
        evaluation=eval_dec,
        current_hypothesis=hyp,
        hypotheses=[hyp],
        catalog=catalog,
    )

    output = _inner_research_decision_impl(state.to_state(), alpha_agent=alpha_agent)

    assert output["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
    assert output["next_candidate_queued"] is False
    assert client.strategist_call_count == 1
    assert client.modeler_call_count == 0


def test_decision_node_pure_harness_abandon_routing() -> None:
    """AC-2: Verify Strategist choosing ABANDON terminates run with COMPLETED_WITHOUT_SUBMISSION."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockDualAgentLLMClient(
        strategist_responses=[
            SynthesisReflectionDecision(
                economic_diagnosis="Research exploration has exhausted all catalog domains without viable signal.",
                chosen_decision=StrategicDecisionType.ABANDON,
                confidence_score=0.98,
                strategic_directives=[
                    StrategicDirective(
                        action="Halt research loop cleanly",
                        intended_improvement="Budget Conservation",
                    )
                ],
            )
        ]
    )
    alpha_agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    cand = compiler.compile(
        candidate_id="cand-fail-abandon",
        expression="rank(close)",
        hypothesis_id="hyp-1",
    )
    sim = SimulationResult(
        operation_key="op-ab",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.01, "fitness": 0.00},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )

    state = GraphStateModel(
        run_id="run-abandon",
        candidate=cand,
        candidate_id=cand.candidate_id,
        simulation=sim,
        evaluation=eval_dec,
        catalog=catalog,
    )

    output = _inner_research_decision_impl(state.to_state(), alpha_agent=alpha_agent)

    assert output["research_decision"] == ExperimentDecision.ABANDON.value
    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    assert output["next_candidate_queued"] is False
    assert output.get("terminal_summary") is not None


def test_decision_node_peak_candidate_rollback() -> None:
    """AC-2: Verify Strategist specifying target_candidate_id rolls back to peak candidate in lineage."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    cand_peak = compiler.compile(
        candidate_id="cand-peak-gen1",
        expression="group_neutralize(ts_decay_linear(volume, 5), subindustry)",
        lineage=["seed"],
        version=1,
    )
    sim_peak = SimulationResult(
        operation_key="op-peak",
        candidate_id="cand-peak-gen1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.10, "fitness": 1.20, "turnover": 0.25, "pnl": 3500000.0},
    )
    eval_peak = EvaluationDecision(
        candidate_id="cand-peak-gen1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    exp_peak = CandidateExperiment(
        experiment_id="exp-peak",
        candidate=cand_peak,
        simulation=sim_peak,
        evaluation=eval_peak,
        metrics=dict(sim_peak.metrics),
    )

    cand_degraded = compiler.compile(
        candidate_id="cand-degraded-gen3",
        expression="group_neutralize(rank(close), subindustry)",
        lineage=["seed", "cand-peak-gen1", "cand-gen2"],
        version=3,
    )
    sim_degraded = SimulationResult(
        operation_key="op-deg",
        candidate_id="cand-degraded-gen3",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.20, "fitness": 0.05, "pnl": 50000.0},
    )
    eval_degraded = EvaluationDecision(
        candidate_id="cand-degraded-gen3",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )

    client = MockDualAgentLLMClient(
        strategist_responses=[
            SynthesisReflectionDecision(
                economic_diagnosis="Recent variants degraded severely. Rolling back to peak candidate cand-peak-gen1.",
                chosen_decision=StrategicDecisionType.DEEP_REFINE,
                target_candidate_id="cand-peak-gen1",
                confidence_score=0.95,
                strategic_directives=[
                    StrategicDirective(
                        action="Truncate peak signal weights",
                        intended_improvement="Resolve CONCENTRATED_WEIGHT",
                    )
                ],
            )
        ],
        modeler_responses=[
            AlphaRefinementResponse(
                economic_analysis="Truncating weights on peak expression.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(truncate(ts_decay_linear(volume, 5), 0.05), subindustry)",
                        rationale="Truncation resolves weight concentration.",
                    )
                ],
            )
        ],
    )
    alpha_agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    state = GraphStateModel(
        run_id="run-rollback",
        candidate=cand_degraded,
        candidate_id=cand_degraded.candidate_id,
        simulation=sim_degraded,
        evaluation=eval_degraded,
        experiments=[exp_peak],
        catalog=catalog,
    )

    output = _inner_research_decision_impl(state.to_state(), alpha_agent=alpha_agent)

    assert output["research_decision"] == "MUTATE_CANDIDATE"
    new_cand = output["candidate"]
    assert "cand-peak-gen1" in new_cand["lineage"]
    assert (
        new_cand["expression"]
        == compiler.validate(
            "group_neutralize(truncate(ts_decay_linear(volume, 5), 0.05), subindustry)"
        ).normalized_expression
    )


def test_refine_candidate_syntax_repair() -> None:
    """Verify syntax auto-repair when Modeler expression has invalid FASTEXPR syntax."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockDualAgentLLMClient(
        modeler_responses=[
            # First attempt: invalid syntax (missing 2nd arg for group_neutralize)
            AlphaRefinementResponse(
                economic_analysis="Attempt with minor syntax bug.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(volume, subindustry))",
                        rationale="Initial proposal.",
                    )
                ],
            ),
            # Second attempt: corrected syntax
            AlphaRefinementResponse(
                economic_analysis="Fixed syntax.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(volume, subindustry), subindustry)",
                        rationale="Corrected arity.",
                    )
                ],
            ),
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    parent_cand = compiler.compile(
        candidate_id="cand-1",
        expression="group_rank(volume, subindustry)",
        lineage=[],
        hypothesis_id="hyp-1",
        version=1,
    )

    decision = SynthesisReflectionDecision(
        economic_diagnosis="Neutralize volume.",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id="cand-1",
        strategic_directives=[
            StrategicDirective(action="Neutralize", intended_improvement="Sharpe")
        ],
    )

    refined = agent.refine_with_strategic_directive(
        decision=decision,
        target_candidate=parent_cand,
        max_repair_attempts=2,
    )

    assert len(refined) == 1
    assert (
        refined[0].expression
        == compiler.validate(
            "group_neutralize(group_rank(volume, subindustry), subindustry)"
        ).normalized_expression
    )
    assert client.total_call_count == 2


def test_syntax_repair_rejects_candidate_missing_required_intent() -> None:
    """A syntactically valid repair cannot drop the parent candidate's intent."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockDualAgentLLMClient(
        modeler_responses=[
            AlphaRefinementResponse(
                economic_analysis="Repair proposal",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(volume, subindustry))",
                        rationale="Broken arity",
                    )
                ],
            ),
            AlphaRefinementResponse(
                economic_analysis="Syntax fixed but semantic intent dropped",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(returns, subindustry), subindustry)",
                        rationale="Valid syntax",
                    )
                ],
            ),
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)
    parent = compiler.compile(
        candidate_id="intent-parent",
        expression="group_rank(sales, subindustry)",
        hypothesis_id="hyp-intent",
    ).model_copy(update={"field_intents": ["sales"]})
    result = agent.refine_with_strategic_directive(
        decision=SynthesisReflectionDecision(
            economic_diagnosis="Preserve sales intent",
            chosen_decision=StrategicDecisionType.DEEP_REFINE,
            strategic_directives=[
                StrategicDirective(
                    action="Repair syntax", intended_improvement="Preserve sales"
                )
            ],
        ),
        target_candidate=parent,
        max_repair_attempts=1,
    )
    assert result == []


def test_refine_candidate_deduplication_and_filtering() -> None:
    """Verify identical expressions or excluded expressions are filtered out."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    parent_expr = "group_rank(returns, subindustry)"
    client = MockDualAgentLLMClient(
        modeler_responses=[
            AlphaRefinementResponse(
                economic_analysis="Proposing candidate identical to parent and one novel.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression=parent_expr,  # duplicate of parent
                        rationale="Noop duplicate.",
                    ),
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(returns, subindustry), subindustry)",  # novel
                        rationale="Neutralized returns.",
                    ),
                ],
            )
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    parent_cand = compiler.compile(
        candidate_id="cand-dup",
        expression=parent_expr,
        lineage=[],
        hypothesis_id="hyp-1",
        version=1,
    )

    decision = SynthesisReflectionDecision(
        economic_diagnosis="Deduplicate test.",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id="cand-dup",
        strategic_directives=[
            StrategicDirective(action="Neutralize", intended_improvement="Sharpe")
        ],
    )

    refined = agent.refine_with_strategic_directive(
        decision=decision,
        target_candidate=parent_cand,
    )

    assert len(refined) == 1
    assert (
        refined[0].expression
        == compiler.validate(
            "group_neutralize(group_rank(returns, subindustry), subindustry)"
        ).normalized_expression
    )


def test_refine_candidate_graceful_handling_without_client() -> None:
    """Verify agent handles missing client or LLM error gracefully."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=None, catalog=catalog, client=None)

    parent_cand = compiler.compile(
        candidate_id="cand-1",
        expression="group_rank(returns, subindustry)",
        lineage=[],
        hypothesis_id="hyp-1",
        version=1,
    )

    decision = agent.reflect_and_decide_strategy(candidate=parent_cand)
    assert isinstance(decision, SynthesisReflectionDecision)
    assert decision.chosen_decision == StrategicDecisionType.DEEP_REFINE

    refined = agent.refine_with_strategic_directive(
        decision=decision, target_candidate=parent_cand
    )
    assert refined == []


def test_elite_candidate_selective_field_quarantine() -> None:
    """AC-2: Elite Alpha failing CONCENTRATED_WEIGHT and SUB_UNIVERSE_SHARPE is exempt from field quarantine."""
    base_cat = default_catalog()
    custom_catalog = BrainCatalog(
        catalog_version="v1",
        operators=base_cat.operators,
        fields=list(base_cat.fields)
        + [
            CatalogField(
                name="implied_volatility_call_30", data_type="float", category="options"
            ),
            CatalogField(
                name="implied_volatility_put_30", data_type="float", category="options"
            ),
            CatalogField(
                name="option_breakeven_30", data_type="float", category="options"
            ),
            CatalogField(
                name="forward_price_30", data_type="float", category="options"
            ),
        ],
    )
    compiler = ExpressionCompiler(custom_catalog)

    cand = compiler.compile(
        candidate_id="cand-option-elite",
        expression="group_neutralize(ts_decay_linear(multiply(subtract(rank(implied_volatility_call_30), rank(implied_volatility_put_30)), rank(divide(option_breakeven_30, max(abs(forward_price_30), 0.0001)))), 10), industry)",
        hypothesis_id="hyp-vol",
    )
    sim = SimulationResult(
        operation_key="op-opt",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.13, "fitness": 1.19, "turnover": 0.2545, "pnl": 3938334.0},
        checks=[
            {
                "name": "CONCENTRATED_WEIGHT",
                "result": "FAIL",
                "value": 0.238,
                "limit": 0.10,
            },
            {
                "name": "SUB_UNIVERSE_SHARPE",
                "result": "FAIL",
                "value": 0.21,
                "limit": 0.92,
            },
        ],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT", "LOW_SUB_UNIVERSE_SHARPE"],
    )

    state = GraphStateModel(
        run_id="run-quarantine-selective",
        candidate=cand,
        candidate_id=cand.candidate_id,
        simulation=sim,
        evaluation=eval_dec,
        quarantined_fields=[],
        catalog=custom_catalog,
        status=RunStatus.RUNNING,
    )

    out = _research_decision_impl(state.to_state())

    # Option fields MUST NOT be quarantined
    assert out.get("quarantined_fields", []) == []
    events = out.get("audit_events", [])
    quarantine_events = [
        e
        for e in events
        if (
            e.get("event_type")
            if isinstance(e, dict)
            else getattr(e, "event_type", None)
        )
        == "FIELD_QUARANTINED"
    ]
    assert len(quarantine_events) == 0


def test_compute_refinement_depth() -> None:
    """Verify compute_refinement_depth correctly counts refinement steps in lineage."""
    assert compute_refinement_depth([]) == 0
    assert compute_refinement_depth(["seed_candidate"]) == 0
    assert compute_refinement_depth(["seed", "cand-01", "cand-02"]) == 0

    assert compute_refinement_depth(["seed", "cand-01", "llm_refinement"]) == 1
    assert compute_refinement_depth(["seed", "cand-01", "refine"]) == 1

    lineage_gen2 = [
        "seed",
        "cand-01",
        "llm_refinement",
        "cand-01-refine-v1",
        "llm_refinement",
    ]
    assert compute_refinement_depth(lineage_gen2) == 2
