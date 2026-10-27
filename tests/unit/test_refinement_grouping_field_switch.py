"""Unit tests for Unblocked Refinement and Grouping Field Switching (Remediation 2026-09-28 Part 3)."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
)
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)


def test_refinement_allows_grouping_field_switch():
    """Verify that switching grouping field from sector to subindustry during refinement

    is NOT blocked by an aggressive parent_fields.issubset check.
    """
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = AlphaRefinementResponse(
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="group_neutralize(ts_decay_linear(divide(operating_income, max(sales, 1000)), 5), subindustry)",
                rationale="Switch grouping to subindustry and add decay",
            ),
            RefinedAlphaCandidate(
                expression="group_neutralize(ts_decay_linear(divide(cashflow_op, max(assets, 1000)), 4), subindustry)",
                rationale="Use operating cashflow with subindustry grouping",
            ),
        ]
    )

    agent = AlphaAgent(
        catalog=catalog,
        client=mock_client,
    )

    parent_cand = AlphaCandidate(
        candidate_id="cand-parent-1",
        expression="group_neutralize(divide(operating_income, max(sales, 1000)), sector)",
        fingerprint="fp-parent-1",
    )

    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Operating efficiency and cash generation",
        rationale="High operating margin relative to sector peers generates positive alpha",
    )

    decision = SynthesisReflectionDecision(
        economic_diagnosis="Sector grouping has intra-sector factor leakage",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id=parent_cand.candidate_id,
        confidence_score=0.9,
        strategic_directives=[
            StrategicDirective(
                action="Switch grouping from sector to subindustry to eliminate intra-sector factor leakage and apply 5-day linear decay.",
                intended_improvement="Sharpe and Sub-universe robustness",
            )
        ],
    )

    refined_candidates = agent.refine_with_strategic_directive(
        decision=decision,
        target_candidate=parent_cand,
        hypothesis=hypothesis,
    )

    assert len(refined_candidates) > 0, (
        "Refinement should not produce 0 candidates when changing grouping field"
    )
    refined_exprs = [c.expression for c in refined_candidates]
    assert any("subindustry" in e for e in refined_exprs)
    assert any("ts_decay_linear" in e for e in refined_exprs)


def test_refine_candidate_with_llm_allows_risk_normalization_fields():
    """Verify that adding a risk conditioning / volatility normalization field

    (e.g., implied_volatility_call_30) is accepted during LLM candidate refinement.
    """
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = AlphaRefinementResponse(
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="group_neutralize(divide(subtract(close, vwap), max(implied_volatility_call_30, 0.001)), subindustry)",
                rationale="Volatility normalized price dislocation",
            )
        ]
    )
    agent = AlphaAgent(
        catalog=catalog,
        client=mock_client,
    )

    parent_cand = AlphaCandidate(
        candidate_id="cand-parent-vwap",
        expression="group_neutralize(subtract(close, vwap), subindustry)",
        fingerprint="fp-parent-vwap",
    )

    decision = SynthesisReflectionDecision(
        economic_diagnosis="Price dislocation needs volatility scaling",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id=parent_cand.candidate_id,
        confidence_score=0.9,
        strategic_directives=[
            StrategicDirective(
                action="Normalize price dislocation by implied volatility to stabilize regime shifts.",
                intended_improvement="Fitness and Sharpe",
            )
        ],
    )

    refined = agent.refine_with_strategic_directive(
        decision=decision,
        target_candidate=parent_cand,
    )

    assert len(refined) > 0
    assert "implied_volatility_call_30" in refined[0].expression


def test_simulation_semantic_errors_admits_refined_candidates():
    """Verify that _simulation_semantic_errors does not block refined candidates

    that pivot to valid catalog fields not in the initial card's required intents.
    """
    import hashlib

    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        ExpectedDirection,
        TransferabilityStatus,
    )
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.simulation_nodes_support import (
        _simulation_semantic_errors,
    )

    catalog = default_catalog()
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-1",
        goal_id="goal-1",
        lineage_id="lineage-1",
        statement="Initial hypothesis with static accounting intent",
        economic_mechanism="Static accounting",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=15,
        required_intents=["earnings_per_share_minimum"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )

    refined_cand = AlphaCandidate(
        candidate_id="candidatepk-refine-0d4c48a0",
        expression="group_neutralize(ts_decay_linear(subtract(0, rank(multiply(divide(volume, max(abs(adv20), 1)), implied_volatility_call_30))), 10), subindustry)",
        fingerprint=hashlib.sha256(b"refine-expr").hexdigest(),
        lineage=["cand-parent", "llm_refinement"],
    )

    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iteration-2",
        candidate=refined_cand,
        candidate_batch=[refined_cand],
        hypothesis_card=card,
        catalog=catalog,
        pipeline_v2_mode="enforced",
        research_decision="MUTATE_CANDIDATE",
    )

    errors = _simulation_semantic_errors(state)
    assert errors == [], (
        f"Refined candidate should not have semantic errors, got: {errors}"
    )
