"""Unit tests for ADR-137: LLM Prompt Context Purification and Cross-Node Datafield Coherence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock, patch

from brain_research.application.context_compiler import (
    compress_research_evidence,
    retrieve_semantic_fields,
)
from brain_research.application.generation import (
    AlphaGenerator,
    _build_cartography_feedback,
    _resolve_catalog_fields,
    lint_prompt_compliance,
)
from brain_research.application.manager import ResearchManager
from brain_research.application.research_synthesis import (
    LLMResearchIdea,
    assemble_research_packet_from_llm_idea,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.manager import FactorCartography
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_research import (
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchGoal,
    ResearchPacket,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _build_rich_test_catalog() -> BrainCatalog:
    base = default_catalog()
    extra_fields = [
        CatalogField(
            name="primary_sector_focused_company_count",
            category="Price Volume",
            data_type="matrix",
            coverage=0.95,
            description="Count of focused companies in primary sector",
        ),
        CatalogField(
            name="single_sector_pureplay_company_count",
            category="Price Volume",
            data_type="matrix",
            coverage=0.95,
            description="Count of pureplay companies in single sector",
        ),
        CatalogField(
            name="pv13_h_min10_top3000_sector",
            category="Price Volume",
            data_type="group",
            coverage=1.0,
            description="Revere custom sector hierarchy",
        ),
        CatalogField(
            name="pv13_hierarchy2_513_sector",
            category="Price Volume",
            data_type="group",
            coverage=1.0,
            description="Revere hierarchy 2",
        ),
        CatalogField(
            name="anl4_cfo_flag",
            category="Analyst",
            dataset_id="analyst4",
            data_type="matrix",
            coverage=0.8269,
            description="Cash Flow From Operations - forecast type (revision/new/...)",
        ),
        CatalogField(
            name="cash_flow_from_operations",
            category="Analyst",
            dataset_id="analyst4",
            data_type="matrix",
            coverage=0.7137,
            description="Cash Flow from Operations - Value for the annual period",
        ),
        CatalogField(
            name="invested_capital",
            category="Fundamental",
            dataset_id="fundamental6",
            data_type="matrix",
            coverage=0.50,
            description="Invested Capital - Total - Quarterly",
        ),
        CatalogField(
            name="enterprise_value",
            category="Fundamental",
            dataset_id="fundamental6",
            data_type="matrix",
            coverage=0.50,
            description="Enterprise Value",
        ),
        CatalogField(
            name="fnd6_newa1v1300_icapt",
            category="Fundamental",
            dataset_id="fundamental6",
            data_type="matrix",
            coverage=0.85,
            description="Invested capital raw compustat item",
        ),
        CatalogField(
            name="forward_price_90",
            category="Option",
            dataset_id="option9",
            data_type="matrix",
            coverage=0.98,
            description="Synthetic forward price at 90 days reflecting market-consensus forward expectation",
        ),
        CatalogField(
            name="forward_price_360",
            category="Option",
            dataset_id="option9",
            data_type="matrix",
            coverage=0.98,
            description="Synthetic forward price at 360 days reflecting market-consensus forward expectation",
        ),
    ]
    existing_names = {f.name for f in base.fields}
    merged_fields = list(base.fields) + [
        f for f in extra_fields if f.name not in existing_names
    ]
    return BrainCatalog(
        catalog_version="rich-test-adr137",
        fields=merged_fields,
        operators=base.operators,
    )


def test_grouping_fields_excludes_matrix_sector_counts_and_prompt_excludes_pv13() -> (
    None
):
    catalog = _build_rich_test_catalog()
    grp_fields = catalog.grouping_fields

    # Matrix fields with 'sector' in their name must NEVER be treated as grouping fields
    assert "primary_sector_focused_company_count" not in grp_fields
    assert "single_sector_pureplay_company_count" not in grp_fields

    # Cartography feedback must filter out pv13_* from explored fields
    cartography = FactorCartography()
    cartography.explored_field_tokens = [
        "sales",
        "pv13_h_min10_top3000_sector",
        "ebitda",
    ]
    fb = _build_cartography_feedback(cartography)
    assert "pv13_h_min10_top3000_sector" not in fb
    assert "sales" in fb


def test_resolve_catalog_fields_maps_spaced_keywords_and_excludes_flags() -> None:
    catalog = _build_rich_test_catalog()

    resolved, unresolved = _resolve_catalog_fields(
        catalog,
        [
            "cash flow from operations",
            "invested capital",
            "enterprise value",
        ],
    )

    assert "cash_flow_from_operations" in resolved
    assert "invested_capital" in resolved
    assert "enterprise_value" in resolved
    assert "anl4_cfo_flag" not in resolved
    assert "fnd6_newa1v1300_icapt" not in resolved
    assert unresolved == []


def test_retrieve_semantic_fields_excludes_cfo_flag_and_selects_real_cashflow() -> None:
    catalog = _build_rich_test_catalog()
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-cfo-test",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Firms with expanding cash flow from operations relative to invested capital outperform.",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        hypothesis="Organic cash flow from operations expansion relative to invested capital.",
        target_categories=["Fundamental", "Analyst"],
        target_field_keywords=[
            "cash flow from operations",
            "invested capital",
            "enterprise value",
        ],
        created_at=now,
    )

    selected = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        min_fields=8,
        max_fields=15,
        region="USA",
        delay=1,
        universe="TOP3000",
    )
    selected_names = [str(f) for f in selected]
    assert "anl4_cfo_flag" not in selected_names
    assert (
        "cash_flow_from_operations" in selected_names or "cashflow_op" in selected_names
    )
    assert "invested_capital" in selected_names


def test_research_synthesis_filters_cross_category_option_hits() -> None:
    catalog = _build_rich_test_catalog()
    idea = LLMResearchIdea(
        anomaly_name="Organic Operating Cash Margin Accretion",
        factor_category="QUALITY_PROFITABILITY",
        economic_rationale="Firms with strong cash flow from operations outperform.",
        market_mechanism="Sell-side consensus underreaction to cash margin expansion.",
        expected_direction="POSITIVE",
        target_categories=["FUNDAMENTAL", "ANALYST", "PRICE VOLUME"],
        target_field_keywords=["cash flow from operations", "invested capital"],
        target_concepts=[
            "Sell-side consensus forward earnings per share revision momentum"
        ],
        holding_horizon_days=30,
        falsification_criteria=["Sharpe < 1.25"],
    )

    mock_hits = [
        {"name": "forward_price_90", "category": "Option"},
        {"name": "forward_price_360", "category": "Option"},
        {"name": "anl4_cfo_flag", "category": "Analyst"},
        {"name": "cash_flow_from_operations", "category": "Analyst"},
    ]
    with patch(
        "brain_research.application.research_idea_packet.search_vector_datafields",
        return_value=mock_hits,
    ):
        packet = assemble_research_packet_from_llm_idea(idea, catalog=catalog)

    assert "forward_price_90" not in packet.target_field_keywords
    assert "forward_price_360" not in packet.target_field_keywords
    assert "anl4_cfo_flag" not in packet.target_field_keywords
    assert "cash_flow_from_operations" in packet.target_field_keywords


def test_research_manager_preserves_fresh_packet_theme_on_empty_run_experiments() -> (
    None
):
    catalog = _build_rich_test_catalog()
    memory = ResearchMemory()
    # Simulate historical failures in QUALITY_PROFITABILITY from old runs
    for _ in range(10):
        memory.cartography.record_experiment(
            category="QUALITY_PROFITABILITY",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
            fields_used=["operating_income", "assets"],
        )

    manager = ResearchManager(memory=memory)
    goal = ResearchGoal(goal_id="goal-fresh", description="Test fresh packet category")
    now = datetime.now(timezone.utc)
    fresh_packet = ResearchPacket(
        packet_id="pkt-fresh-quality",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Operating cash margin expansion.",
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        hypothesis="Operating cash margin expansion.",
        title="Organic Operating Cash Margin Accretion",
        category="QUALITY_PROFITABILITY",
        target_categories=["Fundamental", "Analyst"],
        target_field_keywords=["cash flow from operations", "invested capital"],
        created_at=now,
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[],
        preferred_category="QUALITY_PROFITABILITY",
        packet=fresh_packet,
        catalog=catalog,
    )

    assert alloc.category == "QUALITY_PROFITABILITY"
    assert "beta" not in (alloc.metadata or {}).get("target_keywords", [])


def test_prompt_deduplicates_intent_section_and_preserves_full_claim_sentence() -> None:
    catalog = _build_rich_test_catalog()
    now = datetime.now(timezone.utc)
    long_claim_sentence = (
        "Economic Rationale: Firms exhibiting robust organic expansion in operating cash margin—"
        "defined as cash flow from operations stripped of non-operational working capital "
        "fluctuations relative to enterprise value—demonstrate true pricing power and economic moats."
    )
    packet = ResearchPacket(
        packet_id="pkt-prompt-clean",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text=long_claim_sentence,
                source_ids=["src-1"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        hypothesis="Organic operating cash margin expansion predicts positive returns.",
        target_categories=["Fundamental", "Analyst"],
        target_field_keywords=[
            "cash flow from operations",
            "invested capital",
            "enterprise value",
        ],
        created_at=now,
    )

    compressed = compress_research_evidence(packet)
    assert "relative to." not in compressed
    assert "relative to enterprise value" in compressed

    captured_messages: list[dict[str, str]] = []
    mock_client = MagicMock()

    def fake_complete(*args: Any, **kwargs: Any) -> Any:
        captured_messages.append(
            {"role": "system", "content": kwargs.get("system", "")}
        )
        captured_messages.append({"role": "user", "content": kwargs.get("user", "")})
        model_cls = kwargs["response_model"]
        return model_cls(
            hypothesis="Clean prompt test",
            candidates=[
                GeneratedCandidate(
                    expression="group_neutralize(group_rank(divide(ts_backfill(operating_income, 60), add(abs(ts_backfill(invested_capital, 60)), 1)), subindustry), subindustry)"
                )
            ],
        )

    mock_client.complete_json = fake_complete
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-1",
        card_hash="a" * 64,
        required_intents=["earnings"],
        covered_intents=["earnings"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="earnings",
                selected_fields=["operating_income"],
                mapping_kind=MappingKind.DIRECT,
            )
        ],
    )

    AlphaGenerator(client=mock_client, catalog=catalog).generate(
        packet,
        field_intent_map=intent_map,
        allocation_contract={
            "selected_theme": "QUALITY_PROFITABILITY",
            "target_categories": ["Fundamental", "Analyst"],
            "target_keywords": ["cash flow from operations", "invested capital"],
            "candidate_fields": ["cash flow from operations", "invested capital"],
        },
    )

    assert len(captured_messages) == 2
    sys_p = captured_messages[0]["content"]
    usr_p = captured_messages[1]["content"]
    combined = sys_p + "\n" + usr_p

    # SEMANTIC INTENT CONTRACT must appear only ONCE across system + user prompt
    assert combined.count("SEMANTIC INTENT CONTRACT:") == 1
    # No pv13_ fields in Allowed Grouping Fields
    assert "pv13_" not in usr_p
    assert "primary_sector_focused_company_count" not in usr_p
    # No hardcoded max(abs(denom), 1000) or max(abs(x), 1e-4)
    assert "max(abs(denom), 1000)" not in sys_p
    assert "max(abs(x), 1e-4)" not in usr_p
    assert lint_prompt_compliance(sys_p) == []
    assert lint_prompt_compliance(usr_p) == []


def test_alpha_agent_curate_grouping_and_thematic_fields_excludes_pv13_fnd2_and_flags() -> (
    None
):
    from brain_research.agents.alpha_agent import (
        _curate_grouping_fields,
        _resolve_thematic_fields,
    )

    base = _build_rich_test_catalog()
    extra = [
        CatalogField(
            name="fnd2_a_ltrmdmrepoplinnext12m",
            category="Fundamental",
            dataset_id="fundamental2",
            subcategory="Footnotes",
            data_type="matrix",
            coverage=0.35,
            description="Long term debt maturing in next 12 months footnote",
        ),
        CatalogField(
            name="fn_repayments_of_lt_debt_q",
            category="Fundamental",
            dataset_id="fundamental2",
            subcategory="Footnotes",
            data_type="matrix",
            coverage=0.40,
            description="Footnote repayments of long term debt",
        ),
    ]
    cat = BrainCatalog(
        catalog_version="rich-aa-test",
        fields=list(base.fields) + extra,
        operators=base.operators,
    )

    curated_grp = _curate_grouping_fields(cat, max_fields=8)
    assert not any(g.startswith("pv13_") for g in curated_grp)

    thematic = _resolve_thematic_fields(
        catalog=cat,
        hypothesis={
            "statement": "Operating cash flow and debt refinancing risk predict returns.",
            "target_categories": ["Fundamental", "Analyst"],
            "target_field_keywords": ["cash flow from operations", "debt"],
        },
        max_fields=30,
    )
    assert "fnd2_a_ltrmdmrepoplinnext12m" not in thematic
    assert "fn_repayments_of_lt_debt_q" not in thematic
    assert "fnd6_newa1v1300_icapt" not in thematic
    assert "anl4_cfo_flag" not in thematic
    assert not any(f.startswith("pv13_") for f in thematic)
