"""Unit tests for Pure-LLM Alpha Refiner and Rule-based Remediation Elimination (Decision 64)."""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    AlphaRefinementResponse,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    RefinedAlphaCandidate,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)


class MockLLMClient:
    """Mock LLM client returning configurable AlphaRefinementResponse."""

    def __init__(self, responses: list[AlphaRefinementResponse] | None = None) -> None:
        self.responses = responses or []
        self.call_count = 0
        self.last_system_prompt = ""
        self.last_user_prompt = ""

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
        self.call_count += 1
        self.last_system_prompt = system
        self.last_user_prompt = user
        if self.responses:
            idx = min(self.call_count - 1, len(self.responses) - 1)
            return self.responses[idx]
        return response_model()


def test_refine_candidate_prompt_formatting() -> None:
    """Verify refinement prompt contains quantitative context and zero hardcoded formula templates."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockLLMClient(
        responses=[
            AlphaRefinementResponse(
                economic_analysis="Replacing dollar volume with volume-to-ADV ratio eliminates capitalization bias.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(multiply(divide(volume, adv20), returns), subindustry), subindustry)",
                        rationale="Replaces raw adv20 with ratio.",
                        intended_improvements=["Resolves LOW_SUB_UNIVERSE_SHARPE"],
                    )
                ],
            )
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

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
            "sharpe": 2.06,
            "fitness": 0.83,
            "turnover": 0.5852,
            "pnl": 4659424.0,
            "returns": 0.0942,
            "drawdown": 0.0540,
            "margin": 0.000322,
            "longCount": 1535.0,
            "shortCount": 1536.0,
        },
        checks=[
            {
                "name": "LOW_SUB_UNIVERSE_SHARPE",
                "result": "FAIL",
                "value": -0.65,
                "limit": 0.89,
            },
            {
                "name": "LOW_FITNESS",
                "result": "FAIL",
                "value": 0.83,
                "limit": 1.00,
            },
        ],
    )
    evaluation = EvaluationDecision(
        candidate_id="cand-orig-123",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SUB_UNIVERSE_SHARPE", "LOW_FITNESS"],
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-volume-momentum",
        statement="Volume shocks lead to short-term return continuation.",
        anomaly_name="VOLUME_LIQUIDITY",
    )
    prior_variants = [
        {"expression": "ts_decay_linear(group_rank(adv20, subindustry), 5)", "outcome": "REJECTED_LOW_FITNESS"}
    ]

    refined = agent.refine_candidate_with_llm(
        candidate=parent_cand,
        simulation=simulation,
        evaluation=evaluation,
        negative_memory_prior_variants=prior_variants,
        hypothesis=hypothesis,
    )

    assert len(refined) == 1
    assert client.call_count == 1
    prompt = client.last_user_prompt
    sys_prompt = client.last_system_prompt

    # 100% English check
    assert "cand-orig-123" in prompt
    assert "LOW_SUB_UNIVERSE_SHARPE" in prompt
    assert "LOW_FITNESS" in prompt
    assert "4659424" in prompt or "4659424.0" in prompt
    assert "2.06" in prompt
    assert "-0.65" in prompt
    assert "hyp-volume-momentum" in prompt
    assert "VOLUME_LIQUIDITY" in prompt

    # No hardcoded formula templates in system prompt
    assert "rank(volume)" not in sys_prompt
    assert "ts_decay_linear(group_neutralize(" not in sys_prompt


def test_refine_candidate_llm_parsing_and_compilation() -> None:
    """Verify parsing response from LLM and compiling into valid AlphaCandidate models."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockLLMClient(
        responses=[
            AlphaRefinementResponse(
                economic_analysis="Standardizing volume by historical volatility avoids mega-cap bias.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(multiply(ts_zscore(volume, 20), returns), subindustry), subindustry)",
                        rationale="Time-series zscore of volume.",
                        intended_improvements=["Resolves LOW_SUB_UNIVERSE_SHARPE"],
                    ),
                    RefinedAlphaCandidate(
                        expression="ts_decay_linear(group_neutralize(group_rank(divide(volume, adv20), subindustry), subindustry), 8)",
                        rationale="Volume to ADV20 ratio with decay smoothing.",
                        intended_improvements=["Reduces turnover below 0.50"],
                    ),
                ],
            )
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    parent_cand = compiler.compile(
        candidate_id="cand-parent-99",
        expression="group_rank(multiply(zscore(adv20), zscore(returns)), country)",
        lineage=["seed_candidate"],
        hypothesis_id="hyp-1",
        version=1,
    )

    refined = agent.refine_candidate_with_llm(candidate=parent_cand)

    assert len(refined) == 2
    assert isinstance(refined[0], AlphaCandidate)
    assert isinstance(refined[1], AlphaCandidate)
    assert refined[0].expression == compiler.validate("group_neutralize(group_rank(multiply(ts_zscore(volume, 20), returns), subindustry), subindustry)").normalized_expression
    assert refined[0].version == 2
    assert "cand-parent-99" in refined[0].lineage
    assert "llm_refinement" in refined[0].lineage
    assert refined[0].hypothesis_id == "hyp-1"


def test_refine_candidate_syntax_repair() -> None:
    """Verify syntax auto-repair when initial expression has invalid FASTEXPR syntax."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockLLMClient(
        responses=[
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

    refined = agent.refine_candidate_with_llm(candidate=parent_cand, max_repair_attempts=2)

    assert len(refined) == 1
    assert refined[0].expression == compiler.validate("group_neutralize(group_rank(volume, subindustry), subindustry)").normalized_expression
    assert client.call_count == 2


def test_refine_candidate_deduplication_and_filtering() -> None:
    """Verify identical expressions or excluded expressions are filtered out."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    parent_expr = "group_rank(returns, subindustry)"
    client = MockLLMClient(
        responses=[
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

    refined = agent.refine_candidate_with_llm(candidate=parent_cand)

    assert len(refined) == 1
    assert refined[0].expression == compiler.validate("group_neutralize(group_rank(returns, subindustry), subindustry)").normalized_expression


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

    refined = agent.refine_candidate_with_llm(candidate=parent_cand)
    assert refined == []


def test_decision_node_routes_to_llm_refiner() -> None:
    """Verify decision node calls LLM refiner on near-pass failed evaluation without static templates."""
    from brain_research.graph.nodes.decision_nodes import _inner_research_decision_impl
    from brain_research.graph.state import GraphStateModel

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockLLMClient(
        responses=[
            AlphaRefinementResponse(
                economic_analysis="Tuning volume factor directly.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(ts_zscore(volume, 10), subindustry), subindustry)",
                        rationale="Standardized volume shock.",
                        intended_improvements=["Resolves LOW_SUB_UNIVERSE_SHARPE"],
                    )
                ],
            )
        ]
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
        iteration_id="iter-1",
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
    assert output["candidate"]["expression"] == compiler.validate("group_neutralize(group_rank(ts_zscore(volume, 10), subindustry), subindustry)").normalized_expression
    assert client.call_count == 1





def test_compute_refinement_depth() -> None:
    """Verify compute_refinement_depth correctly counts refinement steps in lineage."""
    from brain_research.graph.nodes.decision_nodes import compute_refinement_depth

    # 0 depth cases
    assert compute_refinement_depth([]) == 0
    assert compute_refinement_depth(["seed_candidate"]) == 0
    assert compute_refinement_depth(["seed", "cand-01", "cand-02"]) == 0

    # 1 depth
    assert compute_refinement_depth(["seed", "cand-01", "llm_refinement"]) == 1
    assert compute_refinement_depth(["seed", "cand-01", "refine"]) == 1

    # Multi-turn depth (2, 3, 4)
    lineage_gen2 = ["seed", "cand-01", "llm_refinement", "cand-01-refine-v1", "llm_refinement"]
    assert compute_refinement_depth(lineage_gen2) == 2

    lineage_gen3 = [*lineage_gen2, "cand-01-refine-v2", "llm_refinement"]
    assert compute_refinement_depth(lineage_gen3) == 3

    lineage_gen4 = [*lineage_gen3, "cand-01-refine-v3", "llm_refinement"]
    assert compute_refinement_depth(lineage_gen4) == 4


def test_multi_turn_elite_refinement_depth_loop() -> None:
    """AC-1: Elite Alpha (PnL >= $1M, Sharpe >= 1.25) undergoes multi-turn refinement through generations 1 -> 2 -> 3 -> 4."""
    from brain_research.graph.nodes.decision_nodes import _inner_research_decision_impl
    from brain_research.graph.state import GraphStateModel

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # Responses for 4 generations of refinement
    responses = [
        AlphaRefinementResponse(
            economic_analysis="Generation 1: Initial rank compression.",
            refined_candidates=[
                RefinedAlphaCandidate(
                    expression="group_neutralize(group_rank(multiply(subtract(rank(volume), rank(adv20)), returns), subindustry), subindustry)",
                    rationale="Gen 1 rank compression.",
                )
            ],
        ),
        AlphaRefinementResponse(
            economic_analysis="Generation 2: Adding time-series decay smoothing.",
            refined_candidates=[
                RefinedAlphaCandidate(
                    expression="group_neutralize(ts_decay_linear(group_rank(multiply(subtract(rank(volume), rank(adv20)), returns), subindustry), 5), subindustry)",
                    rationale="Gen 2 decay smoothing.",
                )
            ],
        ),
        AlphaRefinementResponse(
            economic_analysis="Generation 3: Applying truncation clipping.",
            refined_candidates=[
                RefinedAlphaCandidate(
                    expression="truncate(group_neutralize(ts_decay_linear(group_rank(multiply(subtract(rank(volume), rank(adv20)), returns), subindustry), 5), subindustry), 0.05)",
                    rationale="Gen 3 truncation.",
                )
            ],
        ),
        AlphaRefinementResponse(
            economic_analysis="Generation 4: Applying scale bounding.",
            refined_candidates=[
                RefinedAlphaCandidate(
                    expression="scale(truncate(group_neutralize(ts_decay_linear(group_rank(multiply(subtract(rank(volume), rank(adv20)), returns), subindustry), 5), subindustry), 0.05), 1)",
                    rationale="Gen 4 scaling.",
                )
            ],
        ),
    ]

    client = MockLLMClient(responses=responses)
    alpha_agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    # Seed candidate: Elite Alpha (Sharpe 2.13, PnL $3,938,334) failing CONCENTRATED_WEIGHT
    cand_g0 = compiler.compile(
        candidate_id="cand-elite-seed",
        expression="group_neutralize(ts_decay_linear(multiply(subtract(rank(volume), rank(adv20)), returns), 10), subindustry)",
        lineage=["seed"],
        hypothesis_id="hyp-elite",
        version=1,
    )
    sim_elite = SimulationResult(
        operation_key="op-elite",
        candidate_id="cand-elite-seed",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.13, "fitness": 1.19, "turnover": 0.2545, "pnl": 3938334.0},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL", "value": 0.238, "limit": 0.10}],
    )
    eval_elite = EvaluationDecision(
        candidate_id="cand-elite-seed",
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT", "SUB_UNIVERSE_SHARPE"],
    )
    hypothesis = ResearchHypothesis(hypothesis_id="hyp-elite", statement="Elite factor anomaly.")

    # --- Generation 1 (depth 0 -> 1) ---
    state_g0 = GraphStateModel(
        run_id="run-elite-loop",
        candidate=cand_g0,
        candidate_id=cand_g0.candidate_id,
        simulation=sim_elite,
        evaluation=eval_elite,
        current_hypothesis=hypothesis,
        hypotheses=[hypothesis],
        catalog=catalog,
    )
    out_g1 = _inner_research_decision_impl(state_g0.to_state(), alpha_agent=alpha_agent)
    assert out_g1["research_decision"] == "MUTATE_CANDIDATE"
    assert out_g1.get("research_decision_reason") == "LLM_REFINED_CORE_EXPRESSION"
    cand_g1_data = out_g1["candidate"]
    cand_g1 = AlphaCandidate.model_validate(cand_g1_data)
    assert cand_g1.version == 2
    assert "llm_refinement" in cand_g1.lineage
    assert client.call_count == 1

    # --- Generation 2 (depth 1 -> 2) ---
    sim_g1 = sim_elite.model_copy(update={"candidate_id": cand_g1.candidate_id})
    eval_g1 = eval_elite.model_copy(update={"candidate_id": cand_g1.candidate_id})
    state_g1 = GraphStateModel(
        run_id="run-elite-loop",
        candidate=cand_g1,
        candidate_id=cand_g1.candidate_id,
        simulation=sim_g1,
        evaluation=eval_g1,
        current_hypothesis=hypothesis,
        hypotheses=[hypothesis],
        catalog=catalog,
    )
    out_g2 = _inner_research_decision_impl(state_g1.to_state(), alpha_agent=alpha_agent)
    assert out_g2["research_decision"] == "MUTATE_CANDIDATE"
    assert out_g2.get("research_decision_reason") == "LLM_REFINED_CORE_EXPRESSION"
    cand_g2_data = out_g2["candidate"]
    cand_g2 = AlphaCandidate.model_validate(cand_g2_data)
    assert cand_g2.version == 3
    assert client.call_count == 2
    # Verify Generation 2 prompt received MULTI_TURN_ELITE_REFINEMENT directive
    assert "MULTI_TURN_ELITE_REFINEMENT" in client.last_user_prompt
    assert '"current_generation": 2' in client.last_user_prompt
    assert '"max_generations": 4' in client.last_user_prompt

    # --- Generation 3 (depth 2 -> 3) ---
    sim_g2 = sim_elite.model_copy(update={"candidate_id": cand_g2.candidate_id})
    eval_g2 = eval_elite.model_copy(update={"candidate_id": cand_g2.candidate_id})
    state_g2 = GraphStateModel(
        run_id="run-elite-loop",
        candidate=cand_g2,
        candidate_id=cand_g2.candidate_id,
        simulation=sim_g2,
        evaluation=eval_g2,
        current_hypothesis=hypothesis,
        hypotheses=[hypothesis],
        catalog=catalog,
    )
    out_g3 = _inner_research_decision_impl(state_g2.to_state(), alpha_agent=alpha_agent)
    assert out_g3["research_decision"] == "MUTATE_CANDIDATE"
    cand_g3 = AlphaCandidate.model_validate(out_g3["candidate"])
    assert cand_g3.version == 4
    assert client.call_count == 3
    assert '"current_generation": 3' in client.last_user_prompt

    # --- Generation 4 (depth 3 -> 4) ---
    sim_g3 = sim_elite.model_copy(update={"candidate_id": cand_g3.candidate_id})
    eval_g3 = eval_elite.model_copy(update={"candidate_id": cand_g3.candidate_id})
    state_g3 = GraphStateModel(
        run_id="run-elite-loop",
        candidate=cand_g3,
        candidate_id=cand_g3.candidate_id,
        simulation=sim_g3,
        evaluation=eval_g3,
        current_hypothesis=hypothesis,
        hypotheses=[hypothesis],
        catalog=catalog,
    )
    out_g4 = _inner_research_decision_impl(state_g3.to_state(), alpha_agent=alpha_agent)
    assert out_g4["research_decision"] == "MUTATE_CANDIDATE"
    cand_g4 = AlphaCandidate.model_validate(out_g4["candidate"])
    assert cand_g4.version == 5
    assert client.call_count == 4
    assert '"current_generation": 4' in client.last_user_prompt

    # --- Generation 5 (depth 4 >= max_depth 4): Refinement budget exhausted ---
    sim_g4 = sim_elite.model_copy(update={"candidate_id": cand_g4.candidate_id})
    eval_g4 = eval_elite.model_copy(update={"candidate_id": cand_g4.candidate_id})
    state_g4 = GraphStateModel(
        run_id="run-elite-loop",
        candidate=cand_g4,
        candidate_id=cand_g4.candidate_id,
        simulation=sim_g4,
        evaluation=eval_g4,
        current_hypothesis=hypothesis,
        hypotheses=[hypothesis],
        catalog=catalog,
    )
    out_g5 = _inner_research_decision_impl(state_g4.to_state(), alpha_agent=alpha_agent)
    # LLM refinement must NOT be triggered again (call_count remains 4)
    assert client.call_count == 4
    assert out_g5.get("research_decision_reason") != "LLM_REFINED_CORE_EXPRESSION"


def test_elite_candidate_selective_field_quarantine() -> None:
    """AC-2: Elite Alpha failing CONCENTRATED_WEIGHT and SUB_UNIVERSE_SHARPE is exempt from field quarantine."""
    from brain_research.domain.alpha import BrainCatalog, CatalogField
    from brain_research.graph.nodes.decision_nodes import _research_decision_impl
    from brain_research.graph.state import GraphStateModel

    base_cat = default_catalog()
    custom_catalog = BrainCatalog(
        catalog_version="v1",
        operators=base_cat.operators,
        fields=list(base_cat.fields) + [
            CatalogField(name="implied_volatility_call_30", data_type="float", category="options"),
            CatalogField(name="implied_volatility_put_30", data_type="float", category="options"),
            CatalogField(name="option_breakeven_30", data_type="float", category="options"),
            CatalogField(name="forward_price_30", data_type="float", category="options"),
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
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL", "value": 0.238, "limit": 0.10},
            {"name": "SUB_UNIVERSE_SHARPE", "result": "FAIL", "value": 0.21, "limit": 0.92},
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

    # Critical Assertion: Option fields MUST NOT be quarantined
    assert out.get("quarantined_fields", []) == []
    events = out.get("audit_events", [])
    quarantine_events = [
        e for e in events
        if (e.get("event_type") if isinstance(e, dict) else getattr(e, "event_type", None)) == "FIELD_QUARANTINED"
    ]
    assert len(quarantine_events) == 0


def test_candidate_tiering_refinement_budgets() -> None:
    """Verify tier-based max depth: Elite=4, Promising=3, Standard=2."""
    from brain_research.graph.nodes.decision_nodes import _inner_research_decision_impl
    from brain_research.graph.state import GraphStateModel

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    client = MockLLMClient(
        responses=[
            AlphaRefinementResponse(
                economic_analysis="Refined variant.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(group_rank(close, subindustry), subindustry)",
                        rationale="Refinement.",
                    )
                ],
            )
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    # 1. Standard candidate (PnL $300k, Sharpe 0.50) at depth 2 -> cannot refine (max depth = 2)
    cand_std = compiler.compile(
        candidate_id="cand-std",
        expression="group_rank(close, country)",
        lineage=["seed", "llm_refinement", "cand-std-1", "llm_refinement"],  # depth = 2
        hypothesis_id="hyp-1",
    )
    sim_std = SimulationResult(
        operation_key="op-std",
        candidate_id=cand_std.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.50, "fitness": 0.20, "turnover": 0.30, "pnl": 300000.0},
        checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
    )
    eval_std = EvaluationDecision(
        candidate_id=cand_std.candidate_id,
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )
    state_std = GraphStateModel(
        run_id="run-std",
        candidate=cand_std,
        candidate_id=cand_std.candidate_id,
        simulation=sim_std,
        evaluation=eval_std,
        catalog=catalog,
    )
    _ = _inner_research_decision_impl(state_std.to_state(), alpha_agent=agent)
    # Refinement must not trigger for Standard tier at depth 2 (budget exhausted)
    assert client.call_count == 0

    # 2. Promising candidate (PnL $600k, Sharpe 0.90) at depth 2 -> CAN refine (max depth = 3)
    cand_prom = compiler.compile(
        candidate_id="cand-prom",
        expression="group_rank(close, country)",
        lineage=["seed", "llm_refinement", "cand-prom-1", "llm_refinement"],  # depth = 2
        hypothesis_id="hyp-1",
    )
    sim_prom = SimulationResult(
        operation_key="op-prom",
        candidate_id="cand-prom",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.90, "fitness": 0.50, "pnl": 600000.0, "turnover": 0.30},
        checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
    )
    eval_prom = EvaluationDecision(
        candidate_id="cand-prom",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )
    state_prom = GraphStateModel(
        run_id="run-prom",
        candidate=cand_prom,
        candidate_id=cand_prom.candidate_id,
        simulation=sim_prom,
        evaluation=eval_prom,
        catalog=catalog,
    )
    out_prom = _inner_research_decision_impl(state_prom.to_state(), alpha_agent=agent)
    assert out_prom["research_decision"] == "MUTATE_CANDIDATE"
    assert client.call_count == 1


def test_mutation_empty_resilient_fallback_on_elite() -> None:
    """AC-3: Resilient Fallback on MUTATION_EMPTY triggers LLM refiner for Elite alpha."""
    from brain_research.graph.nodes.decision_nodes import _inner_research_decision_impl
    from brain_research.graph.state import GraphStateModel

    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    client = MockLLMClient(
        responses=[
            AlphaRefinementResponse(
                economic_analysis="Resilient fallback smoothing.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(truncate(group_rank(close, subindustry), 0.05), subindustry)",
                        rationale="Smoothing via truncation.",
                    )
                ],
            )
        ]
    )

    cand = compiler.compile(
        candidate_id="cand-elite-mut-empty",
        expression="group_rank(close, subindustry)",
        lineage=["seed"],
        hypothesis_id="hyp-1",
    )
    sim = SimulationResult(
        operation_key="op-me",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.50, "fitness": 0.90, "turnover": 0.20, "pnl": 1200000.0},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )

    # State where candidate queue is empty and agent produces empty mutation
    class EmptyMutationAgent(AlphaAgent):
        def mutate(self, *args: Any, **kwargs: Any) -> list[Any]:
            return []

    empty_agent = EmptyMutationAgent(generator=None, catalog=catalog, client=client)

    state = GraphStateModel(
        run_id="run-mut-empty",
        candidate=cand,
        candidate_id=cand.candidate_id,
        simulation=sim,
        evaluation=eval_dec,
        candidate_queue=[],
        catalog=catalog,
    )

    out = _inner_research_decision_impl(state.to_state(), alpha_agent=empty_agent)

    # Should not abandon to NEW_HYPOTHESIS, but refine with LLM
    assert out["research_decision"] == "MUTATE_CANDIDATE"
    assert out.get("research_decision_reason") in ("LLM_REFINED_CORE_EXPRESSION", "LLM_REFINED_HIGH_PNL_FALLBACK")
    assert client.call_count >= 1


def test_prompt_preserves_core_and_suggests_smoothing_on_elite_concentrated_weight() -> None:
    """AC-4: Guidance in _build_refinement_prompt provides smoothing directives on generation >= 2 for Elite alpha."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockLLMClient(
        responses=[
            AlphaRefinementResponse(
                economic_analysis="Weight smoothing.",
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="truncate(group_rank(close, subindustry), 0.05)",
                        rationale="Truncation.",
                    )
                ],
            )
        ]
    )
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    cand = compiler.compile(
        candidate_id="cand-elite-prompt",
        expression="group_rank(close, subindustry)",
        lineage=["seed", "llm_refinement"],
        hypothesis_id="hyp-1",
        version=2,
    )
    sim = SimulationResult(
        operation_key="op-prompt-test",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.13, "fitness": 1.19, "turnover": 0.25, "pnl": 3938334.0},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )

    refined = agent.refine_candidate_with_llm(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        generation_depth=2,
    )

    assert len(refined) == 1
    assert client.call_count == 1
    prompt = client.last_user_prompt
    sys_prompt = client.last_system_prompt

    # Verify quantitative prompt content & specific smoothing cues
    assert "MULTI_TURN_ELITE_REFINEMENT" in prompt
    assert '"current_generation": 2' in prompt
    assert '"max_generations": 4' in prompt
    assert "CONCENTRATED_WEIGHT" in prompt
    assert "truncate" in prompt
    assert "group_rank" in prompt
    assert "Preserve Core Economic Anomaly" in sys_prompt or "Weight Distribution Smoothing" in sys_prompt
