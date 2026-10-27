"""Cartography restrictions, denominator safety, and expression feasibility.

Verifies:
1. ExpressionStabilizer.validate_and_diagnose flags unconstrained denominator inside group_rank/rank.
2. Quarantined fields are purged from DataCartographer output and prompt generation fields.
3. ResearchManager.allocate respects research_decision="NEW_HYPOTHESIS" and allocates fresh exploration.
4. ExpressionFeasibilityGate correctly matches compound keyword tokens without false INTENT_ALIGNMENT_LOW.
"""

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.manager import ResearchManager
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.ast.stabilizers import ExpressionStabilizer
from brain_research.domain.manager import ResearchAction
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
)
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
    HypothesisStatus,
    IntentMapStatus,
    ResearchClaim,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _dummy_catalog() -> BrainCatalog:
    base = default_catalog()
    extra_fields = [
        CatalogField(
            name="operating_profit_before_interest_tax",
            category="Fundamental",
            data_type="matrix",
        ),
        CatalogField(
            name="scl12_sentiment_fast_d1", category="News", data_type="matrix"
        ),
        CatalogField(
            name="implied_volatility_mean_skew_30",
            category="Option",
            data_type="matrix",
        ),
        CatalogField(name="pcr_vol_all", category="Option", data_type="matrix"),
    ]
    return base.model_copy(update={"fields": list(base.fields) + extra_fields})


def test_validate_and_diagnose_detects_unconstrained_divide_inside_group_rank() -> None:
    """[GUARD:DENOMINATOR] ExpressionStabilizer flags unconstrained denominator inside group_rank/rank."""
    catalog = _dummy_catalog()
    stabilizer = ExpressionStabilizer(catalog)

    # Bare assets in denominator inside group_rank(divide(...))
    raw_unshielded = (
        "group_neutralize(group_rank(divide(ts_backfill(operating_profit_before_interest_tax, 252), "
        "ts_backfill(assets, 252)), subindustry), subindustry)"
    )
    res_unshielded = stabilizer.validate_and_diagnose(raw_unshielded)
    assert res_unshielded.is_valid is False
    assert any("UNCONSTRAINED_DIVIDE" in d for d in res_unshielded.modifications)

    # Properly bounded denominator with add(abs(...), 1)
    bounded = (
        "group_neutralize(group_rank(divide(ts_backfill(operating_profit_before_interest_tax, 252), "
        "add(abs(ts_backfill(assets, 252)), 1)), subindustry), subindustry)"
    )
    res_bounded = stabilizer.validate_and_diagnose(bounded)
    assert res_bounded.is_valid is True
    assert not any("UNCONSTRAINED_DIVIDE" in d for d in res_bounded.modifications)


def test_quarantined_fields_purged_from_cartography_output() -> None:
    """[GUARD:QUARANTINE] DataCartographer node purges quarantined fields from final_selected_fields."""
    catalog = _dummy_catalog()
    mock_agent = MagicMock()

    # Agent returns both clean and quarantined fields
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        reasoning_summary="Mapped concepts",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="profit",
                selected_fields=["operating_profit_before_interest_tax"],
            ),
            DataCartographyConceptMapping(
                concept_name="volatility",
                selected_fields=["implied_volatility_mean_skew_30", "pcr_vol_all"],
            ),
            DataCartographyConceptMapping(
                concept_name="assets",
                selected_fields=["assets"],
            ),
        ],
        final_selected_fields=[
            "operating_profit_before_interest_tax",
            "implied_volatility_mean_skew_30",  # quarantined
            "assets",
            "pcr_vol_all",  # quarantined
        ],
        suggested_grouping_field="subindustry",
    )
    mock_agent.explore_and_map.return_value = contract

    node_fn = _data_cartographer_agent(agent=mock_agent)
    state = GraphStateModel(
        run_id="run-test-quarantine",
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-test",
            statement="Test statement",
        ),
        catalog=catalog,
        quarantined_fields=["implied_volatility_mean_skew_30", "pcr_vol_all"],
        simulation_settings={"universe": "TOP3000", "delay": "1"},
    ).to_state()

    out = node_fn(state)
    selected = out.get("selected_prompt_fields", [])
    assert "implied_volatility_mean_skew_30" not in selected
    assert "pcr_vol_all" not in selected
    assert out["status"] == "BLOCKED"
    assert selected == []  # Quarantine removed an entire required concept.


def test_research_manager_allocate_respects_new_hypothesis_decision() -> None:
    """[POLICY:HYPOTHESIS_LIFECYCLE] ResearchManager allocates EXPLORE_NEW_HYPOTHESIS when decision is NEW_HYPOTHESIS."""
    manager = ResearchManager()
    goal = ResearchGoal(
        goal_id="goal-test",
        description="Test research goal",
        max_hypotheses=5,
        max_experiments_per_hypothesis=10,
    )
    old_hyp = ResearchHypothesis(
        hypothesis_id="hyp-old-123",
        packet_id="pkt-existing-456",
        statement="Old hypothesis that still has experiment budget",
        status=HypothesisStatus.ACTIVE,
    )
    packet = ResearchPacket(
        packet_id="pkt-existing-456",  # same packet id exists in history
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Claim text",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Explore fresh hypothesis",
        created_at=datetime.now(timezone.utc),
    )
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(returns)",
        fingerprint="fp-1",
        status=CandidateStatus.EVALUATED,
    )
    experiments = [
        CandidateExperiment(
            experiment_id="exp-1",
            hypothesis_id="hyp-old-123",
            candidate=cand,
        )
    ]

    # Without research_decision="NEW_HYPOTHESIS", manager would CONTINUE old hypothesis
    alloc_continue = manager.allocate(
        goal=goal,
        hypotheses=[old_hyp],
        experiments=experiments,
        packet=packet,
        research_decision=None,
    )
    assert alloc_continue.action == ResearchAction.CONTINUE
    assert alloc_continue.selected_hypothesis_id == "hyp-old-123"

    # With research_decision="NEW_HYPOTHESIS", manager MUST allocate fresh exploration
    alloc_new = manager.allocate(
        goal=goal,
        hypotheses=[old_hyp],
        experiments=experiments,
        packet=packet,
        research_decision=ExperimentDecision.NEW_HYPOTHESIS,
    )
    assert alloc_new.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS


def test_intent_alignment_token_matching_for_compound_keywords() -> None:
    """[INVARIANT:SEMANTIC_ALIGNMENT] ExpressionFeasibilityGate matches compound tokens without false INTENT_ALIGNMENT_LOW."""
    catalog = _dummy_catalog()
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-3dbe8036",
        goal_id="goal-3dbe8036",
        lineage_id="hyp-3dbe8036",
        statement="Operating profitability and media news sentiment shock divergence",
        economic_mechanism="Mechanism",
        expected_direction="positive",
        holding_horizon_days=20,
        target_region="USA",
        target_universe="TOP500",
        required_intents=["operating_profitability", "sentiment_score"],
        target_categories=["Fundamental", "News"],
    )
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-3dbe8036",
        card_hash=card.card_hash,
        status=IntentMapStatus.PARTIAL,
        required_intents=["operating_profitability", "sentiment_score"],
    )

    gate = ExpressionFeasibilityGate(catalog, mode="enforced")

    # Expression uses operating_profit_before_interest_tax and scl12_sentiment_fast_d1
    expr = (
        "group_neutralize(multiply(group_rank(divide(operating_profit_before_interest_tax, "
        "add(abs(assets), 1)), subindustry), group_rank(scl12_sentiment_fast_d1, subindustry)), subindustry)"
    )
    res = gate.check(card, expr, field_intent_map=intent_map)

    # Must NOT contain false INTENT_ALIGNMENT_LOW
    assert (
        "INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis"
        not in res.reasons
    )


def test_generator_purges_quarantined_fields_from_custom_prompt_fields() -> None:
    """[GUARD:QUARANTINE] AlphaGenerator purges quarantined fields even when selected_prompt_fields is provided."""
    from brain_research.application.generation.generator import AlphaGenerator
    from brain_research.llm_contracts.generation.schemas import GeneratedAlphaBatch

    catalog = _dummy_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Test hypothesis",
        candidates=[
            GeneratedCandidate(
                expression="group_neutralize(rank(operating_profit_before_interest_tax), subindustry)"
            )
        ],
    )

    generator = AlphaGenerator(client=mock_client, catalog=catalog)
    packet = ResearchPacket(
        packet_id="pkt-gen-test",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Claim text",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Test hypothesis",
        created_at=datetime.now(timezone.utc),
    )

    custom_fields = [
        "operating_profit_before_interest_tax",
        "implied_volatility_mean_skew_30",  # quarantined
        "assets",
    ]

    captured_prompt_fields: list[str] = []

    def mock_execute_with_reprompt(client: Any, payload: Any, **kwargs: Any) -> Any:
        nonlocal captured_prompt_fields
        captured_prompt_fields = list(payload.candidate_fields)
        return GeneratedAlphaBatch(
            hypothesis="Test hypothesis",
            candidates=[
                GeneratedCandidate(
                    expression="group_neutralize(rank(operating_profit_before_interest_tax), subindustry)"
                )
            ],
        )

    with MagicMock() as mock_task:
        mock_task.execute_with_reprompt = mock_execute_with_reprompt
        from brain_research.llm_contracts.generation.task import AlphaGenerationTask

        mock_task.build_system_prompt = AlphaGenerationTask().build_system_prompt
        mock_task.build_user_prompt = AlphaGenerationTask().build_user_prompt
        from unittest.mock import patch

        with patch(
            "brain_research.application.generation.generator_pass.AlphaGenerationTask",
            return_value=mock_task,
        ):
            generator.generate(
                packet,
                selected_prompt_fields=custom_fields,
                quarantined_fields=["implied_volatility_mean_skew_30"],
                pipeline_v2_mode="shadow",
            )

    assert "implied_volatility_mean_skew_30" not in captured_prompt_fields
    assert "operating_profit_before_interest_tax" in captured_prompt_fields
    assert "assets" in captured_prompt_fields
