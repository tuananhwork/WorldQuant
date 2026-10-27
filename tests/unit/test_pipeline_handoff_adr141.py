"""Unit tests for ADR-141: Pipeline Handoff, Prompt De-biasing, and Semantic Intent Alignment.

Verifies:
1. System prompt in hypothesis_nodes.py is free of Frankenstein directives (no forced coupling with analyst revisions).
2. Extra hypotheses in batch are normalized and reconciled before enqueuing.
3. FieldIntentMapper prioritizes Semantic Score over raw coverage in proxy sorting.
4. FieldIntentMapper avoids duplicate field bindings across distinct required intents.
5. Generation prompt denominator directives forbid rank-based denominators and mandate positive offset constants.
6. Planning nodes sovereign pivot does not leak 'statement' into ResearchPacket and preserves card parity.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.application.generation import AlphaGenerator
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.llm_contracts.hypothesis import HypothesisFormulation


@pytest.fixture
def mock_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="test-cat-1",
        fields=[
            CatalogField(
                name="cashflow_op",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.50,
                description="Cash flow from operations (fundamental statement)",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="free_cash_flow",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.50,
                description="Free cash flow metric",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="anl4_fs_detail_estimates_advanced_af_nd_cfo_median",
                category="ANALYST_ESTIMATES",
                data_type="matrix",
                coverage=0.85,
                description="Consensus median estimate of cash flow from operations",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="ebitda",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.60,
                description="Operating profitability EBITDA",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="subindustry",
                category="GROUP",
                data_type="group",
                description="GICS subindustry classification",
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(
                name="add", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="subtract", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="multiply", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="divide", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="group_zscore",
                min_args=2,
                max_args=2,
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="max", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="abs", min_args=1, max_args=1, metadata_status="authoritative"
            ),
        ],
    )


def test_field_intent_mapper_candidate_sorting_prioritizes_score_over_coverage(
    mock_catalog: BrainCatalog,
) -> None:
    """Candidates in FieldIntentMapper must prioritize semantic match score over raw coverage."""
    mapper = FieldIntentMapper(mock_catalog, mode="enforced")
    cands = mapper._candidates("free_cash_flow", regular_only=True)

    assert len(cands) >= 1
    # Direct semantic match free_cash_flow (score=1.0) must win over high-coverage analyst estimate (score=0.85)
    best_candidate = cands[0]
    assert best_candidate[0].name == "free_cash_flow"


def test_field_intent_mapper_avoids_duplicate_field_binding_across_intents(
    mock_catalog: BrainCatalog,
) -> None:
    """FieldIntentMapper must map distinct required intents to distinct fields where feasible."""
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-fcf-cfo",
        card_version="1",
        goal_id="goal-1",
        lineage_id="hyp-fcf-cfo",
        statement="Free cash flow divergence from operating cash flow",
        economic_mechanism="Cash flow timing mismatch",
        expected_direction="positive",
        holding_horizon_days=20,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
        required_intents=["free_cash_flow", "operating_profitability"],
        allowed_proxy_intents=[],
        target_categories=["FUNDAMENTAL_BASIC"],
        supporting_claim_ids=[],
        provenance_refs=[],
    )

    mapper = FieldIntentMapper(mock_catalog, mode="enforced")
    intent_map = mapper.map(card)

    assigned_fields = []
    for b in intent_map.bindings:
        assigned_fields.extend(b.selected_fields or [])

    # Intents must not collide on the exact same field if alternatives exist
    assert len(assigned_fields) == len(set(assigned_fields)), (
        f"Duplicate field assigned across distinct intents: {assigned_fields}"
    )


def test_generation_prompt_forbids_rank_denominator_protection(
    mock_catalog: BrainCatalog,
) -> None:
    """Prompt in AlphaGenerator must not suggest rank normalization as denominator protection."""
    from unittest.mock import MagicMock

    generator = AlphaGenerator(client=MagicMock(), catalog=mock_catalog)
    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Test Packet",
        hypothesis="Test hypothesis statement",
        source_manifest=["arxiv:2301.0001"],
        evidence_quality=EvidenceQuality.UNKNOWN,
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Test claim text",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    sys_prompt = generator.build_system_prompt(packet=packet)

    assert "cross-sectional rank normalization" not in sys_prompt.lower(), (
        "Illegal recommendation of rank normalization for denominator protection found in prompt"
    )
    assert (
        "non-zero lower bounds" in sys_prompt.lower()
        or "away from zero" in sys_prompt.lower()
    )


def test_hypothesis_prompt_anti_frankenstein_directive() -> None:
    """Hypothesis node system prompt must not force combining fundamental with analyst revisions."""
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent

    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Fundamental Cashflow Quality",
        hypothesis="Quality firms with high cashflow outperform",
        source_manifest=["arxiv:2301.0001"],
        evidence_quality=EvidenceQuality.UNKNOWN,
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Operating cash flow predicts persistent earnings power.",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    state = GraphStateModel(
        run_id="run-test",
        research_packet=packet,
    )

    captured_prompts: dict[str, str] = {}
    mock_client = MagicMock()

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["system"] = kwargs.get("system", "")
        captured_prompts["user"] = kwargs.get("user", "")
        return None

    mock_client.complete_json = mock_complete_json

    _hypothesis_agent(state.model_dump(mode="json"), llm_client=mock_client)
    sys_prompt = captured_prompts.get("system", "")

    assert "explicitly combine" not in sys_prompt.lower(), (
        "Found forbidden forced steering 'explicitly combine' in hypothesis prompt"
    )
    assert "analyst revision velocity" not in sys_prompt.lower(), (
        "Found hardcoded analyst revision velocity constraint in hypothesis prompt"
    )


def test_hypothesis_extra_hypotheses_are_normalized_and_reconciled(
    mock_catalog: BrainCatalog,
) -> None:
    """Extra hypotheses in ResearchHypothesisBatch must be normalized and reconciled before enqueuing."""
    from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
    from brain_research.llm_contracts.hypothesis import ResearchHypothesisBatch

    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Operating Profitability Multi-Factor",
        hypothesis="Operating income predicts returns",
        mechanism="Cash earnings persist over time.",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        source_manifest=["arxiv:2301.0001"],
        evidence_quality=EvidenceQuality.UNKNOWN,
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Operating profitability delivers persistent cross-sectional spread.",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="is"
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    state = GraphStateModel(
        run_id="run-test",
        catalog=mock_catalog,
        research_packet=packet,
    )

    f1 = HypothesisFormulation(
        title="Primary Hypothesis",
        statement="EBITDA quality predicts equity performance across sectors",
        rationale="Firms with high EBITDA generate higher cash earnings.",
        mechanism="Cash earnings persist while accruals mean-revert.",
        expected_direction="positive",
        holding_horizon_days=20,
        target_intents=["ebitda"],
        target_categories=["FUNDAMENTAL_BASIC"],
        supporting_claim_ids=["claim-1"],
    )
    f2 = HypothesisFormulation(
        title="Secondary Hypothesis",
        statement="Cash flow from operations divergence from accruals delivers alpha",
        rationale="Cash earnings predictability is superior.",
        mechanism="Underreaction to cash flow.",
        expected_direction="positive",
        holding_horizon_days=20,
        target_intents=["cashflow_op"],
        target_categories=["FUNDAMENTAL_BASIC"],
        supporting_claim_ids=["claim-1"],
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = ResearchHypothesisBatch(
        hypotheses=[f1, f2]
    )

    res = _hypothesis_agent(state.model_dump(mode="json"), llm_client=mock_client)
    queue = res.get("hypothesis_queue") or []

    assert len(queue) == 1
    extra_h = queue[0]
    # Check that extra_h is normalized, has statement, and has target_intents reconciled
    assert extra_h.get("statement") == f2.statement
    assert "cashflow_op" in (extra_h.get("target_intents") or [])


def test_planning_nodes_pivot_has_no_statement_extra_field(
    mock_catalog: BrainCatalog,
) -> None:
    """Planning nodes sovereign pivot must not introduce illegal 'statement' attribute into ResearchPacket."""
    from brain_research.graph.nodes.planning_nodes import _planner_agent

    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Sovereign Macro",
        hypothesis="Sovereign yield curve shift drives stock rotation",
        source_manifest=["arxiv:2301.0001"],
        evidence_quality=EvidenceQuality.UNKNOWN,
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Macro yield transmission.",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-sovereign",
        statement="Sovereign bond transmission across cross-sectional equity",
        target_intents=["ebitda"],
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )

    state = GraphStateModel(
        run_id="run-test",
        catalog=mock_catalog,
        research_packet=packet,
        current_hypothesis=hyp,
        hypothesis_card=card,
    )

    planner_fn = _planner_agent()
    res = planner_fn(state.model_dump(mode="json"))

    pkt_dict = res.get("research_packet") or {}
    assert "statement" not in pkt_dict, (
        "Illegal extra field 'statement' found in ResearchPacket output dictionary"
    )
    # ResearchPacket validation must succeed cleanly without ValidationError
    ResearchPacket.model_validate(pkt_dict)
