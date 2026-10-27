"""Mandatory measurements survive reduced high-level intent mappings."""

from unittest.mock import MagicMock

import pytest

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.base import StepResult
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)


def test_mapping_cannot_omit_requested_atomic_measurement() -> None:
    incomplete = DataCartographyContract(
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="price", selected_fields=["close"]
            )
        ],
        final_selected_fields=["close"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=incomplete.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    client.complete_json.return_value = incomplete
    with pytest.raises(RuntimeError):
        DataCartographerAgent(client, default_catalog()).explore_and_map(
            {
                "statement": "Price conditioned on trading volume",
                "target_atomic_concepts": ["price", "trading volume"],
            }
        )


def test_mapping_accepts_complete_requested_measurement() -> None:
    complete = DataCartographyContract(
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="price", selected_fields=["close"]
            )
        ],
        final_selected_fields=["close"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=complete.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    result = DataCartographerAgent(client, default_catalog()).explore_and_map(
        {
            "statement": "Price persistence",
            "target_atomic_concepts": ["price"],
        }
    )
    assert result.final_selected_fields == ["close"]


def test_cartography_intent_map_covers_atomic_concept_measurements_for_required_intents() -> (
    None
):
    from brain_research.application.cartography_context import cartography_intent_map
    from brain_research.domain.models_core import utc_now
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        IntentMapStatus,
        ResearchClaim,
        ResearchHypothesis,
        ResearchPacket,
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-cf",
        statement="Dilution-adjusted operating cash flow accretion and analyst estimates predict returns",
        target_intents=[
            "operating_cash_flow",
            "cash_flow",
            "analyst_estimates",
            "dispersion",
        ],
        target_atomic_concepts=[
            "Cash flow from operating activities reported on the statement of cash flows",
            "Stock-based compensation expense added back to net income within operating activities",
            "Diluted weighted average common shares outstanding",
            "Cash expended on the purchase and retirement of common stock",
            "Sell-side consensus mean estimate of annual earnings per share",
            "Standard deviation of sell-side consensus earnings per share forecasts across covering analysts",
        ],
    )
    packet = ResearchPacket(
        packet_id="pkt-test",
        title="Operating Cash Flow and Analyst Dispersion",
        hypothesis=hyp.statement,
        source_manifest=["test://manifest"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Cash flow claim",
                source_ids=["test://source"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet)
    assert card.required_intents == [
        "operating_cash_flow",
        "cash_flow",
        "analyst_estimates",
        "dispersion",
    ]

    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Cash flow from operating activities reported on the statement of cash flows",
                selected_fields=["cashflow_op"],
                rationale="cashflow_op provides standard statement of cash flows operating cash flow",
                satisfies_intents=["operating_cash_flow", "cash_flow"],
            ),
            DataCartographyConceptMapping(
                concept_name="Stock-based compensation expense added back to net income within operating activities",
                selected_fields=["fn_allocated_share_based_compensation_expense_q"],
                rationale="fn_allocated_share_based_compensation_expense_q captures quarterly SBC",
            ),
            DataCartographyConceptMapping(
                concept_name="Diluted weighted average common shares outstanding",
                selected_fields=["common_shares_outstanding_total"],
                rationale="common_shares_outstanding_total tracks total common shares outstanding",
            ),
            DataCartographyConceptMapping(
                concept_name="Cash expended on the purchase and retirement of common stock",
                selected_fields=["fn_payments_for_repurchase_of_common_stock_q"],
                rationale="fn_payments_for_repurchase_of_common_stock_q tracks buybacks",
            ),
            DataCartographyConceptMapping(
                concept_name="Sell-side consensus mean estimate of annual earnings per share",
                selected_fields=["anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean"],
                rationale="anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean provides consensus mean EPS forecast",
                satisfies_intents=["analyst_estimates"],
            ),
            DataCartographyConceptMapping(
                concept_name="Standard deviation of sell-side consensus earnings per share forecasts across covering analysts",
                selected_fields=["earnings_per_share_standard_deviation"],
                rationale="earnings_per_share_standard_deviation provides the cross-analyst dispersion / standard deviation",
                satisfies_intents=["dispersion"],
            ),
        ],
        final_selected_fields=[
            "cashflow_op",
            "fn_allocated_share_based_compensation_expense_q",
            "common_shares_outstanding_total",
            "fn_payments_for_repurchase_of_common_stock_q",
            "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean",
            "earnings_per_share_standard_deviation",
            "subindustry",
        ],
    )

    result = cartography_intent_map(contract, card)
    assert result.status == IntentMapStatus.SUPPORTED
    assert result.missing_intents == []
    assert set(result.covered_intents) == {
        "operating_cash_flow",
        "cash_flow",
        "analyst_estimates",
        "dispersion",
    }
    supported_intent_bindings = {
        b.intent: b.selected_fields
        for b in result.bindings
        if b.intent in card.required_intents
    }
    assert "operating_cash_flow" in supported_intent_bindings
    assert "cashflow_op" in supported_intent_bindings["operating_cash_flow"]
    assert "analyst_estimates" in supported_intent_bindings
    assert (
        "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean"
        in supported_intent_bindings["analyst_estimates"]
    )
    assert "dispersion" in supported_intent_bindings
    assert (
        "earnings_per_share_standard_deviation"
        in supported_intent_bindings["dispersion"]
    )


def test_cartography_intent_map_fails_closed_when_required_intent_unmapped() -> None:
    from brain_research.application.cartography_context import cartography_intent_map
    from brain_research.domain.models_core import utc_now
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        IntentMapStatus,
        ResearchClaim,
        ResearchHypothesis,
        ResearchPacket,
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-missing",
        statement="Operating cash flow conditioned on unmapped patent momentum",
        target_intents=["operating_cash_flow", "unmapped_patent_momentum"],
        target_atomic_concepts=[
            "Cash flow from operating activities reported on the statement of cash flows",
            "Patent grant citation momentum",
        ],
    )
    packet = ResearchPacket(
        packet_id="pkt-test",
        title="Operating Cash Flow and Patents",
        hypothesis=hyp.statement,
        source_manifest=["test://manifest"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Claim",
                source_ids=["test://source"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet)
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Cash flow from operating activities reported on the statement of cash flows",
                selected_fields=["cashflow_op"],
                rationale="cashflow_op provides operating cash flow",
                satisfies_intents=["operating_cash_flow"],
            ),
        ],
        final_selected_fields=["cashflow_op"],
    )

    result = cartography_intent_map(contract, card)
    assert result.status == IntentMapStatus.PARTIAL
    assert result.missing_intents == ["unmapped_patent_momentum"]
    assert result.covered_intents == ["operating_cash_flow"]
    assert "CARTOGRAPHY_REQUIRED_CONCEPTS_MISSING" in result.reasons


def test_cartography_node_unblocks_when_all_intents_covered() -> None:
    from brain_research.domain.models_core import RunStatus, utc_now
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        ResearchClaim,
        ResearchHypothesis,
        ResearchPacket,
    )
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-node",
        statement="Operating cash flow predicts returns",
        target_intents=["operating_cash_flow"],
        target_atomic_concepts=[
            "Cash flow from operating activities reported on the statement of cash flows",
        ],
    )
    packet = ResearchPacket(
        packet_id="pkt-test",
        title="Operating Cash Flow",
        hypothesis=hyp.statement,
        source_manifest=["test://manifest"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Claim",
                source_ids=["test://source"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet)
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Cash flow from operating activities reported on the statement of cash flows",
                selected_fields=["cashflow_op"],
                rationale="cashflow_op provides operating cash flow",
                satisfies_intents=["operating_cash_flow"],
            ),
        ],
        final_selected_fields=["cashflow_op"],
    )

    agent = MagicMock()
    agent.explore_and_map.return_value = contract
    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iteration-1",
        catalog=default_catalog(),
        current_hypothesis=hyp,
        hypothesis_card=card,
        research_packet=packet,
        status=RunStatus.RUNNING,
    ).to_state()

    output = _data_cartographer_agent(agent=agent)(state)
    assert output.get("status") != RunStatus.BLOCKED.value
    assert output.get("data_cartography_contract") is not None
    assert output.get("selected_prompt_fields") == ["cashflow_op"]


def test_restrict_cartography_contract_permits_partial_status_with_valid_fields() -> (
    None
):
    from brain_research.application.cartography_context import (
        restrict_cartography_contract,
    )

    cat = default_catalog()
    contract = DataCartographyContract(
        cartography_status="PARTIAL",
        reasoning_summary="Mapped primary volatility and volume metrics; proxy used for secondary terms.",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="implied volatility call",
                selected_fields=["implied_volatility_call_30"],
            ),
            DataCartographyConceptMapping(
                concept_name="trading volume",
                selected_fields=["volume"],
            ),
        ],
        final_selected_fields=["implied_volatility_call_30", "volume"],
    )
    restricted = restrict_cartography_contract(contract, cat, excluded_fields=[])
    assert restricted.cartography_status == "PARTIAL"
    assert restricted.final_selected_fields == ["implied_volatility_call_30", "volume"]
    assert len(restricted.mapped_concepts) == 2


def test_cartography_node_permits_partial_intent_coverage_without_blocking() -> None:
    from brain_research.domain.models_core import RunStatus, utc_now
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        ResearchClaim,
        ResearchHypothesis,
        ResearchPacket,
    )
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent

    # Hypothesis has 3 intents; cartography covers 2 and misses 1
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-partial-intent",
        statement="Options implied volatility smirk and liquidity drift predict returns",
        target_intents=["volatility", "liquidity", "systematic_risk"],
        target_atomic_concepts=[
            "30-day out-of-the-money put option implied volatility",
            "Average daily equity trading volume",
        ],
    )
    packet = ResearchPacket(
        packet_id="pkt-partial",
        title="Options Volatility and Liquidity",
        hypothesis=hyp.statement,
        source_manifest=["test://manifest"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Options claim",
                source_ids=["test://source"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet)
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="30-day out-of-the-money put option implied volatility",
                selected_fields=["implied_volatility_put_30"],
                rationale="Captures 30-day put IV for volatility measurement",
                satisfies_intents=["volatility"],
            ),
            DataCartographyConceptMapping(
                concept_name="Average daily equity trading volume",
                selected_fields=["volume"],
                rationale="Measures baseline trading liquidity",
                satisfies_intents=["liquidity"],
            ),
        ],
        final_selected_fields=["implied_volatility_put_30", "volume"],
    )

    agent = MagicMock()
    agent.explore_and_map.return_value = contract
    state = GraphStateModel(
        run_id="run-partial-test",
        iteration_id="iteration-1",
        catalog=default_catalog(),
        current_hypothesis=hyp,
        hypothesis_card=card,
        research_packet=packet,
        status=RunStatus.RUNNING,
    ).to_state()

    output = _data_cartographer_agent(agent=agent)(state)
    # Per ADR-162 and ADR-183, partial intent coverage must NOT block the run
    assert output.get("status") != RunStatus.BLOCKED.value
    assert output.get("selected_prompt_fields") == [
        "implied_volatility_put_30",
        "volume",
    ]
    field_intent_map = output.get("field_intent_map")
    assert field_intent_map is not None
    assert "volatility" in field_intent_map.get("covered_intents", [])
    assert "systematic_risk" in field_intent_map.get("missing_intents", [])


def test_cartography_node_blocks_when_zero_intents_covered() -> None:
    from brain_research.domain.models_core import RunStatus, utc_now
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        ResearchClaim,
        ResearchHypothesis,
        ResearchPacket,
    )
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-zero-cov",
        statement="Completely unmapped concept predicts returns",
        target_intents=["completely_unmapped_concept_xyz"],
        target_atomic_concepts=["Completely unmapped concept"],
    )
    packet = ResearchPacket(
        packet_id="pkt-zero",
        title="Unmapped",
        hypothesis=hyp.statement,
        source_manifest=["test://manifest"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Unmapped claim",
                source_ids=["test://source"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet)
    # The contract mapped an unrelated field that does not match the required intent
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Unrelated volume metric",
                selected_fields=["volume"],
                rationale="Unrelated volume",
            ),
        ],
        final_selected_fields=["volume"],
    )

    agent = MagicMock()
    agent.explore_and_map.return_value = contract
    state = GraphStateModel(
        run_id="run-zero-test",
        iteration_id="iteration-1",
        catalog=default_catalog(),
        current_hypothesis=hyp,
        hypothesis_card=card,
        research_packet=packet,
        status=RunStatus.RUNNING,
    ).to_state()

    output = _data_cartographer_agent(agent=agent)(state)
    # When zero required intents are covered, cartography MUST fail closed
    assert output.get("status") == RunStatus.BLOCKED.value


def test_intent_is_covered_only_when_the_llm_declares_it() -> None:
    from brain_research.application.cartography_context import cartography_intent_map
    from brain_research.domain.models_research import CanonicalHypothesisCard

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-declared",
        lineage_id="hyp-declared",
        statement="Declared intent coverage",
        economic_mechanism="Coverage is declared by the cartographer",
        required_intents=["operating_profitability", "liquidity"],
    )
    contract = DataCartographyContract(
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Operating income relative to sales",
                selected_fields=["operating_income"],
                satisfies_intents=["operating_profitability"],
            ),
            DataCartographyConceptMapping(
                concept_name="Average daily equity trading volume",
                selected_fields=["volume"],
            ),
        ],
        final_selected_fields=["operating_income", "volume"],
    )

    result = cartography_intent_map(contract, card)

    assert result.covered_intents == ["operating_profitability"]
    assert result.missing_intents == ["liquidity"]
