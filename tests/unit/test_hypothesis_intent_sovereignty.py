"""Behavior tests for hypothesis intent sovereignty and preventing spurious fallback intent injection.

Verifies:
1. Alignment of a hypothesis to an allocation does not inject spurious, incompatible intents
   (e.g., sentiment_score or trading volume into fundamental/analyst debt refinancing hypotheses).
2. LLM-formulated economic intents outside static proxy dictionaries are preserved for
   DataCartographer to explore, rather than overwritten with unrelated fallback intents.
3. Fallback packet scaffolding derives intents from available keywords and categories rather
   than injecting rigid global fallback intents.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.cartography_context import cartography_intent_map
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_core import RunStatus, utc_now
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    IntentMapStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
    _allocation_contract_targets,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _catalog_backed_intents,
    _fallback_intents_for_packet,
)
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)


def test_allocation_contract_targets_does_not_inject_spurious_intents_when_unseeded() -> (
    None
):
    catalog = default_catalog()
    allocation = {
        "category": "CAPITAL_STRUCTURE_EFFICIENCY",
        "target_categories": ["FUNDAMENTAL", "ANALYST"],
        "target_keywords": ["debt", "interest_expense"],
    }
    categories, keywords, intents = _allocation_contract_targets(
        topic=None,
        catalog=catalog,
        allocation=allocation,
    )
    # Must NOT inject unrelated sentiment or volume intents into fundamental/debt research
    assert "sentiment_score" not in intents
    assert "volume" not in intents


def test_align_hypothesis_does_not_inject_spurious_intents_when_intents_empty() -> None:
    catalog = default_catalog()
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-fundamental-debt",
        statement="Analyst underreaction to discrete debt maturity cliffs predicts returns",
        target_categories=["FUNDAMENTAL", "ANALYST"],
        target_field_keywords=[
            "short_term_debt",
            "interest_expense",
            "operating_income",
        ],
        target_intents=[],
    )
    allocation = {
        "allocation_id": "alloc-test",
        "category": "CAPITAL_STRUCTURE_EFFICIENCY",
        "target_categories": ["FUNDAMENTAL", "ANALYST"],
        "target_keywords": ["short_term_debt", "interest_expense", "operating_income"],
    }
    aligned = _align_hypothesis_to_allocation(
        hypothesis,
        topic=None,
        catalog=catalog,
        allocation=allocation,
    )
    assert "sentiment_score" not in aligned.target_intents
    assert "volume" not in aligned.target_intents


def test_catalog_backed_intents_preserves_custom_requested_intents() -> None:
    catalog = default_catalog()
    # When custom economic intents are requested, do not overwrite with global fallback intents
    result = _catalog_backed_intents(catalog, ["short_term_debt", "debt_maturity"])
    assert "sentiment_score" not in result
    assert "volume" not in result
    assert "short_term_debt" in result or "debt_maturity" in result


def test_fallback_intents_for_packet_does_not_inject_spurious_intents_when_empty() -> (
    None
):
    catalog = default_catalog()
    result = _fallback_intents_for_packet(catalog, [])
    assert "sentiment_score" not in result
    assert "volume" not in result
    assert result == []


def test_debt_refinancing_hypothesis_unblocks_under_cartography() -> None:
    catalog = default_catalog()
    packet = ResearchPacket(
        packet_id="pkt-refinance",
        title="Near-Term Debt Refinancing Vulnerability",
        hypothesis="Firms facing debt maturity cliffs underperform when refinancing costs escalate.",
        source_manifest=["test://manifest"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Debt maturity walls induce liquidity friction.",
                source_ids=["test://source"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        target_categories=["FUNDAMENTAL", "ANALYST"],
        target_field_keywords=[
            "short_term_debt",
            "interest_expense",
            "operating_income",
        ],
        target_intents=[],
        created_at=utc_now(),
    )
    raw_hyp = ResearchHypothesis(
        hypothesis_id="hyp-refinance",
        statement=packet.hypothesis,
        target_categories=["FUNDAMENTAL", "ANALYST"],
        target_field_keywords=[
            "short_term_debt",
            "interest_expense",
            "operating_income",
        ],
        target_atomic_concepts=[
            "Short-term borrowings and current maturities of long-term debt due within one operating cycle",
            "Total long-term debt, total cash and cash equivalents, and total enterprise liabilities",
            "Operating income before depreciation and net interest expense from the income statement",
            "Sell-side consensus forecast revisions for net interest expense and earnings per share",
        ],
        target_intents=[],
    )
    allocation = {
        "allocation_id": "alloc-refinance",
        "category": "CAPITAL_STRUCTURE_EFFICIENCY",
        "target_categories": ["FUNDAMENTAL", "ANALYST"],
        "target_keywords": ["short_term_debt", "interest_expense", "operating_income"],
    }
    hyp = _align_hypothesis_to_allocation(
        raw_hyp,
        topic=None,
        catalog=catalog,
        allocation=allocation,
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet)
    assert "sentiment_score" not in card.required_intents
    assert "volume" not in card.required_intents

    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Short-term borrowings and current maturities of long-term debt due within one operating cycle",
                selected_fields=["debt"],
                rationale="debt directly measures balance-sheet obligations",
                satisfies_intents=list(card.required_intents),
            ),
            DataCartographyConceptMapping(
                concept_name="Total long-term debt, total cash and cash equivalents, and total enterprise liabilities",
                selected_fields=["liabilities", "cash"],
                rationale="cash and liabilities measure liquidity overhang",
                satisfies_intents=list(card.required_intents),
            ),
            DataCartographyConceptMapping(
                concept_name="Operating income before depreciation and net interest expense from the income statement",
                selected_fields=["operating_income", "interest_expense"],
                rationale="operating_income and interest_expense capture debt service capacity",
                satisfies_intents=list(card.required_intents),
            ),
            DataCartographyConceptMapping(
                concept_name="Sell-side consensus forecast revisions for net interest expense and earnings per share",
                selected_fields=["anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean"],
                rationale="captures sell-side earnings revision dynamics",
                satisfies_intents=list(card.required_intents),
            ),
        ],
        final_selected_fields=[
            "debt",
            "cash",
            "liabilities",
            "operating_income",
            "interest_expense",
            "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean",
            "subindustry",
        ],
    )

    intent_map = cartography_intent_map(contract, card, catalog)
    assert intent_map.status == IntentMapStatus.SUPPORTED
    assert intent_map.missing_intents == []

    agent = MagicMock()
    agent.explore_and_map.return_value = contract
    state = GraphStateModel(
        run_id="run-refinance",
        iteration_id="iteration-5",
        catalog=catalog,
        current_hypothesis=hyp,
        hypothesis_card=card,
        research_packet=packet,
        status=RunStatus.RUNNING,
    ).to_state()

    output = _data_cartographer_agent(agent=agent)(state)
    assert output.get("status") != RunStatus.BLOCKED.value
    assert output.get("data_cartography_contract") is not None
