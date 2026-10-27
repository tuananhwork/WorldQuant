"""Research context filtering, catalog boundaries, and schema compatibility."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import cast
from unittest.mock import MagicMock

from brain_research.domain.models_research import (
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphState, GraphStateModel
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate
from brain_research.llm_contracts.hypothesis.schemas import (
    HypothesisFormulation,
    ResearchHypothesisBatch,
)


def _build_test_packet() -> ResearchPacket:
    now = datetime.now(timezone.utc)
    return ResearchPacket(
        packet_id="pkt-1",
        title="Debt Service Buffer",
        abstract="Firms with high debt service coverage outperform during tight credit regimes",
        hypothesis="Firms with high debt service coverage outperform during tight credit regimes",
        mechanism="Institutional credit risk re-pricing",
        source_manifest=["synthetic://llm-research/pkt-1"],
        created_at=now,
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Firms facing near-term maturity walls suffer liquidity distress",
                source_ids=["synthetic://llm-research/pkt-1"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=42, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.0, window="in-sample"
            )
        ],
        target_categories=["Fundamental"],
        target_field_keywords=["operating_income", "interest_expense"],
    )


def test_hypothesis_prompt_filters_boilerplate_lineage_hypotheses() -> None:
    """Requirement 1: Hypothesis agent prompt MUST filter out 'Historical experiment hypothesis lineage ...' boilerplate."""
    mock_client = MagicMock()
    mock_client.complete_json.return_value = ResearchHypothesisBatch(
        hypotheses=[
            HypothesisFormulation(
                title="Fresh Solvency Thesis",
                statement="Solvency ratios predict equity returns over 40 days",
                rationale="Refinancing friction",
                mechanism="Credit spread divergence",
                expected_direction="positive",
                holding_horizon_days=42,
                target_categories=["fundamental"],
            )
        ]
    )

    state = GraphStateModel(
        run_id="run-test-lineage-filter",
        research_topic="Capital Structure Solvency",
        research_packet=_build_test_packet(),
        research_goal=ResearchGoal(
            goal_id="g-1",
            description="Solvency",
            target_universe="TOP3000",
            target_region="USA",
        ),
        hypotheses=[
            ResearchHypothesis(
                hypothesis_id="hyp-dummy-1",
                title="Accrual-Conditioned Option Skew",
                statement="Historical experiment hypothesis lineage hyp-176791fd9455c0d5c6900d91.",
            ),
            ResearchHypothesis(
                hypothesis_id="hyp-real-1",
                title="Genuine Operating Buffer",
                statement="High operating cash flow to debt ratio predicts risk-adjusted alpha.",
            ),
        ],
        research_memory={
            "hypotheses": [
                {
                    "hypothesis_id": "hyp-dummy-2",
                    "title": "Option Tail Skew Divergence",
                    "statement": "Historical experiment hypothesis lineage hyp-b6e6779c1845ea573f5e1b45.",
                },
                {
                    "hypothesis_id": "hyp-real-2",
                    "title": "Real Refinancing Wall",
                    "statement": "Near-term debt maturity concentration predicts downside volatility.",
                },
            ],
            "findings": [],
        },
    )

    _hypothesis_agent(
        cast(GraphState, state.model_dump(mode="json")), llm_client=mock_client
    )

    assert mock_client.complete_json.called, "complete_json should have been called"
    call_kwargs = mock_client.complete_json.call_args.kwargs
    system_prompt = call_kwargs.get("system") or call_kwargs.get("system_prompt", "")
    user_prompt = call_kwargs.get("user") or call_kwargs.get("user_prompt", "")
    combined_prompt = f"{system_prompt}\n{user_prompt}"

    # Genuine hypotheses must be present
    assert "Genuine Operating Buffer" in combined_prompt
    assert "Real Refinancing Wall" in combined_prompt

    # Boilerplate lineage hypotheses MUST NOT be present
    assert "Historical experiment hypothesis lineage" not in combined_prompt
    assert "hyp-176791fd9455c0d5c6900d91" not in combined_prompt
    assert "hyp-b6e6779c1845ea573f5e1b45" not in combined_prompt


def test_base_agentic_task_filters_invalid_and_empty_metadata_candidate_fields() -> (
    None
):
    """Requirement 2a: BaseAgenticTask must not format invalid/empty metadata tool observations into candidate fields."""
    from brain_research.llm_contracts.cartography.schemas import (
        CartographyInput,
        DataCartographyConceptMapping,
        DataCartographyContract,
    )
    from brain_research.llm_contracts.cartography.task import DataCartographyTask

    # Mock tool returning tool results with valid, invalid, and empty metadata fields
    mock_tool = MagicMock()
    mock_tool.name = "inspect_field_specs"
    mock_tool.to_openai_tool.return_value = {
        "type": "function",
        "function": {"name": "inspect_field_specs", "parameters": {}},
    }
    mock_tool.execute_raw.return_value = [
        {
            "name": "operating_income",
            "category": "Fundamental",
            "dataset_id": "fs_annual",
            "description": "Operating income from statement",
        },
        {
            "name": "short_term_debt",
            "is_valid_catalog_field": False,
            "error": "Field does not exist in the active catalog",
        },
        {
            "name": "total_debt",
            "category": "",
            "dataset_id": "",
            "description": "",
        },
    ]

    task = DataCartographyTask(tools=[mock_tool])
    mock_client = MagicMock()

    # Turn 0: LLM requests tool call
    turn_0 = MagicMock()
    turn_0.tool_calls = [
        {"id": "call_1", "name": "inspect_field_specs", "arguments": {}}
    ]
    turn_0.assistant_message = {"role": "assistant", "content": None}
    turn_0.structured_output = None

    # Turn 1: LLM responds without structured output -> triggers finalize step
    turn_1 = MagicMock()
    turn_1.tool_calls = []
    turn_1.structured_output = None
    turn_1.content = "Done."

    mock_client.chat_turn.side_effect = [turn_0, turn_1]

    mock_client.complete_json.return_value = DataCartographyContract(
        cartography_status="COMPLETE",
        reasoning_summary="Mapped valid concepts",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="operating_income",
                selected_fields=["operating_income"],
                rationale="Valid field",
            )
        ],
        final_selected_fields=["operating_income"],
        suggested_grouping_field="subindustry",
    )

    payload = CartographyInput(
        hypothesis_statement="Debt service coverage resilience",
        anomaly_name="Solvency",
        target_concepts=["operating_income", "debt"],
        target_categories=["Fundamental"],
    )

    task.execute(mock_client, payload, max_turns=2)

    assert mock_client.complete_json.called, "complete_json should have been called"
    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user") or call_args.kwargs.get(
        "user_prompt", ""
    )

    # Valid field MUST be present
    assert "operating_income" in user_prompt
    # Invalid and empty metadata fields MUST NOT be present
    assert "short_term_debt [category=, dataset=, description=]" not in user_prompt
    assert "short_term_debt" not in user_prompt
    assert "total_debt [category=, dataset=, description=]" not in user_prompt
    assert "total_debt" not in user_prompt


def test_sync_allocation_contract_filters_non_catalog_candidate_fields() -> None:
    """Requirement 2b: _sync_allocation_contract_with_hypothesis only populates candidate_fields with catalog-verified fields."""
    from brain_research.graph.nodes.hypothesis_contract import (
        _sync_allocation_contract_with_hypothesis,
    )

    catalog = MagicMock()
    catalog.field_names = ["operating_income", "debt"]

    raw_allocation = {
        "allocation_id": "alloc-1",
        "candidate_fields": [],
    }

    raw_hypothesis = {
        "title": "Debt Coverage",
        "target_categories": ["Fundamental"],
        "target_field_keywords": [
            "operating_income",
            "short_term_debt",
            "total_debt",
            "debt",
        ],
    }

    synced = _sync_allocation_contract_with_hypothesis(
        raw_allocation,
        hypothesis=raw_hypothesis,
        catalog=catalog,
    )

    # target_keywords can retain full keywords for semantic search
    assert "short_term_debt" in synced["target_keywords"]
    assert "total_debt" in synced["target_keywords"]

    # BUT candidate_fields must ONLY contain fields existing in catalog
    assert "operating_income" in synced["candidate_fields"]
    assert "debt" in synced["candidate_fields"]
    assert "short_term_debt" not in synced["candidate_fields"]
    assert "total_debt" not in synced["candidate_fields"]


def test_expression_intent_guidance_strictly_subsets_allowed_fields() -> None:
    """Requirement 3: RECOMMENDED INTENT GUIDANCE must strictly subset the fields in Allowed fields by Category (prompt_fields)."""
    import hashlib

    from brain_research.application.generation import (
        AlphaGenerator,
        GeneratedAlphaBatch,
    )
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.models_research import (
        FieldIntentBinding,
        FieldIntentMap,
        IntentMapStatus,
        MappingKind,
    )

    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Solvency ratio alpha",
        candidates=[
            GeneratedCandidate(
                expression="group_rank(divide(operating_income, add(abs(debt), 1)), subindustry)"
            )
        ],
    )

    generator = AlphaGenerator(catalog=catalog, client=mock_client)
    packet = _build_test_packet()

    # Create intent map where one intent uses an allowed custom prompt field (operating_income)
    # and another intent uses a regular catalog field NOT in custom_prompt_fields (e.g. current_ratio)
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-solvency-1",
        card_hash=hashlib.sha256(b"card-solvency-1").hexdigest(),
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="operating_profitability",
                selected_fields=["operating_income"],
                mapping_kind=MappingKind.DIRECT,
            ),
            FieldIntentBinding(
                intent="liquidity_buffer",
                selected_fields=["current_ratio"],
                mapping_kind=MappingKind.DIRECT,
            ),
        ],
    )

    # Restrict custom_prompt_fields (from DataCartographer) to only operating_income and debt
    custom_fields = ["operating_income", "debt", "subindustry"]

    generator.generate(
        packet=packet,
        field_intent_map=intent_map,
        custom_prompt_fields=custom_fields,
    )

    assert mock_client.complete_json.called
    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user") or call_args.kwargs.get(
        "user_prompt", ""
    )

    # Allowed fields section should contain operating_income and debt, not current_ratio
    assert "current_ratio" not in custom_fields

    # RECOMMENDED INTENT GUIDANCE must NOT recommend current_ratio because it is NOT in custom_fields!
    assert "current_ratio" not in user_prompt
    # But operating_income IS in custom_fields, so it SHOULD be in the intent guidance
    assert "operating_profitability: operating_income" in user_prompt


def test_allocation_and_contract_category_support_and_theme_purge() -> None:
    """Requirement 4: ResearchAllocation and allocation contract expose and track category per ADR-218."""
    from brain_research.application.tracing import _extract_node_output_summary
    from brain_research.domain.manager import ResearchAction, ResearchAllocation
    from brain_research.graph.nodes.hypothesis_contract import (
        _materialize_allocation_contract,
    )

    # 1. ResearchAllocation accepts category directly
    alloc = ResearchAllocation(
        action=ResearchAction.EXPLORE_NEW_HYPOTHESIS,
        category="CAPITAL_STRUCTURE_SOLVENCY",
    )
    assert alloc.category == "CAPITAL_STRUCTURE_SOLVENCY"

    # 2. Materialized contract populates category
    contract = _materialize_allocation_contract(alloc)
    assert contract.get("category") == "CAPITAL_STRUCTURE_SOLVENCY"

    # 3. Telemetry summary extracts category
    summary = _extract_node_output_summary(
        "research_manager",
        {
            "status": "RUNNING",
            "research_allocation": alloc.model_dump(mode="json"),
            "research_budget": {
                "max_total_experiments": 100,
                "experiments_consumed": 1,
            },
        },
    )
    assert summary.get("category") == "CAPITAL_STRUCTURE_SOLVENCY"
