"""Public-boundary regressions for research context and execution integrity."""

import hashlib
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.application.generation import AlphaGenerator
from brain_research.application.generation.models import GenerationRequest
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent
from brain_research.graph.state import GraphStateModel
from brain_research.llm_contracts.cartography.schemas import DataCartographyContract
from brain_research.llm_contracts.generation.schemas import GeneratedAlphaBatch


def packet() -> ResearchPacket:
    now = datetime.now(timezone.utc)
    return ResearchPacket(
        packet_id="audit-packet",
        hypothesis="Trading activity predicts subsequent returns",
        source_manifest=["synthetic://audit"],
        created_at=now,
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Research conjecture",
                source_ids=["synthetic://audit"],
                as_of=now,
                leakage_checked=True,
            )
        ],
    )


def contract() -> DataCartographyContract:
    return DataCartographyContract(
        mapped_concepts=[
            {"concept_name": "trading activity", "selected_fields": ["volume"]}
        ],
        final_selected_fields=["volume"],
    )


def test_generation_hash_matches_provider_messages_and_preserves_zero_settings() -> (
    None
):
    client = MagicMock()
    client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Activity", expressions=["rank(volume)"]
    )
    result = AlphaGenerator(client=client, catalog=default_catalog()).generate(
        GenerationRequest(
            packet=packet(),
            selected_prompt_fields=["volume"],
            simulation_settings={"decay": 0, "truncation": 0},
        )
    )
    call = client.complete_json.call_args.kwargs
    expected = hashlib.sha256(
        json.dumps(
            {"system": call["system"], "user": call["user"]},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    assert result.prompt_hash == expected
    assert "Truncation = 0" in call["user"]
    assert "smoothing of 0 trading days" in call["user"]


@pytest.mark.parametrize("quarantine", [[], ["volume"]])
def test_cartography_failure_and_all_quarantined_fields_block(
    quarantine: list[str],
) -> None:
    agent = MagicMock()
    if quarantine:
        agent.explore_and_map.return_value = contract()
    else:
        agent.explore_and_map.side_effect = RuntimeError("provider unavailable")
    state = GraphStateModel(
        run_id="audit",
        iteration_id="1",
        catalog=default_catalog(),
        current_hypothesis={"hypothesis_id": "h", "statement": "Trading activity"},
        quarantined_fields=quarantine,
    ).to_state()
    output = _data_cartographer_agent(agent=agent)(state)
    assert output["status"] == "BLOCKED"
    assert output["selected_prompt_fields"] == []


def test_cartography_retains_current_contract_and_scope() -> None:
    agent = MagicMock()
    agent.explore_and_map.return_value = contract()
    state = GraphStateModel(
        run_id="audit",
        iteration_id="1",
        catalog=default_catalog(),
        current_hypothesis={"hypothesis_id": "h", "statement": "Trading activity"},
        simulation_settings={"region": "EUR", "universe": "TOP2500", "delay": "0"},
    ).to_state()
    output = _data_cartographer_agent(agent=agent)(state)
    assert output["data_cartography_contract"]["final_selected_fields"] == ["volume"]
    assert (
        agent.explore_and_map.call_args.kwargs["runtime_environment"]["target_region"]
        == "EUR"
    )


def test_provider_failure_does_not_create_successful_cartography() -> None:
    client = MagicMock()
    client.chat_turn.side_effect = RuntimeError("offline")
    client.complete_json.side_effect = RuntimeError("offline")
    with pytest.raises(RuntimeError):
        DataCartographerAgent(client, default_catalog()).explore_and_map(
            {"statement": "Activity", "target_data_descriptions": ["trading activity"]}
        )


def test_simulation_identity_does_not_equate_signal_decay_with_portfolio_decay() -> (
    None
):
    from brain_research.domain.transformations import (
        canonical_simulation_request_identity,
    )

    settings = {"decay": 10, "neutralization": "SUBINDUSTRY"}
    assert canonical_simulation_request_identity(
        "rank(close)", settings
    ) != canonical_simulation_request_identity(
        "ts_decay_linear(rank(close), 10)", settings
    )


def test_generation_renders_typed_field_metadata_even_with_custom_user_prompt() -> None:
    from brain_research.llm_contracts.generation.schemas import AlphaGenerationInput
    from brain_research.llm_contracts.generation.task import AlphaGenerationTask

    payload = AlphaGenerationInput(
        hypothesis_statement="Activity",
        user_prompt="Research context",
        field_specifications={
            "volume": {"name": "volume", "cadence": "UNKNOWN", "unit": "SHARE_COUNT"}
        },
    )
    client = MagicMock()
    client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Activity", expressions=["rank(volume)"]
    )
    AlphaGenerationTask().execute_with_reprompt(client, payload)
    assert "SHARE_COUNT" in client.complete_json.call_args.kwargs["user"]


def test_agentic_turn_preserves_task_metadata() -> None:
    from brain_research.llm_contracts.base import StepResult
    from brain_research.llm_contracts.cartography.schemas import CartographyInput
    from brain_research.llm_contracts.cartography.task import DataCartographyTask

    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=contract().model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    DataCartographyTask([]).execute(
        client,
        CartographyInput(hypothesis_statement="Activity"),
        metadata={"hypothesis_id": "h"},
    )
    assert client.chat_turn.call_args.kwargs["metadata"]["hypothesis_id"] == "h"


def test_simulation_sends_validated_expression_without_hidden_rewrite() -> None:
    from brain_research.domain.alpha import ExpressionCompiler
    from brain_research.domain.models import SimulationResult
    from brain_research.graph.nodes.simulation_nodes import _browser_simulate

    catalog = default_catalog()
    candidate = ExpressionCompiler(catalog).compile(
        candidate_id="audit", expression="ts_decay_linear(rank(close), 15)"
    )
    state = GraphStateModel(
        run_id="audit",
        iteration_id="1",
        catalog=catalog,
        candidate=candidate,
        candidate_batch=[candidate],
        simulation_settings={"decay": "3"},
    ).to_state()
    browser = MagicMock()
    browser.simulate_batch.return_value = [
        SimulationResult(
            operation_key="audit",
            candidate_id="audit",
            status="SUCCEEDED",
            execution_mode="SIMULATED",
        )
    ]
    _browser_simulate(browser)(state)
    request = browser.simulate_batch.call_args.args[0][0]
    assert request.expression == candidate.expression
    assert request.settings["decay"] == "3"


def test_cartographer_does_not_invent_field_cadence_from_prefix() -> None:
    from brain_research.domain.alpha import BrainCatalog, CatalogField

    catalog = BrainCatalog(
        catalog_version="audit",
        operators=default_catalog().operators,
        fields=[
            CatalogField(
                name="anl4_eps_mean",
                category="analyst",
                update_frequency="DAILY",
                unit="RATIO",
            )
        ],
    )
    client = MagicMock()
    response = DataCartographyContract(
        mapped_concepts=[
            {"concept_name": "estimates", "selected_fields": ["anl4_eps_mean"]}
        ],
        final_selected_fields=["anl4_eps_mean"],
    )
    from brain_research.llm_contracts.base import StepResult

    client.chat_turn.return_value = StepResult(
        content=response.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    result = DataCartographerAgent(client, catalog).explore_and_map(
        {"statement": "Estimates"}
    )
    assert result.field_specifications["anl4_eps_mean"].cadence == "DAILY"
    assert result.field_specifications["anl4_eps_mean"].unit == "RATIO"


def test_planner_does_not_rewrite_unsupported_economic_thesis() -> None:
    from brain_research.domain.models import CanonicalHypothesisCard, ResearchHypothesis
    from brain_research.graph.nodes.planning_nodes import _planner_agent

    hypothesis = ResearchHypothesis(
        hypothesis_id="fx",
        statement="Sovereign credit spreads predict currency returns",
    )
    card = CanonicalHypothesisCard.from_hypothesis(hypothesis, packet=packet())
    state = GraphStateModel(
        run_id="audit",
        iteration_id="1",
        catalog=default_catalog(),
        current_hypothesis=hypothesis,
        hypothesis_card=card,
        research_packet=packet(),
    ).to_state()
    output = _planner_agent()(state)
    assert output["current_hypothesis"]["statement"] == hypothesis.statement


def test_expression_does_not_upgrade_missing_intents_based_on_field_count() -> None:
    from brain_research.domain.models import (
        CanonicalHypothesisCard,
        FieldIntentMap,
        ResearchHypothesis,
    )
    from brain_research.graph.nodes.expression_nodes import _expression_agent

    hypothesis = ResearchHypothesis(
        hypothesis_id="audit", statement="Unobserved economic concept"
    )
    original = CanonicalHypothesisCard.from_hypothesis(hypothesis, packet=packet())
    card = CanonicalHypothesisCard.model_validate(
        {
            **original.model_dump(),
            "required_intents": ["unobserved economic concept"],
            "card_hash": "",
        }
    )
    intent_map = FieldIntentMap(
        hypothesis_id="audit",
        card_hash=card.card_hash,
        status="UNSUPPORTED",
        required_intents=card.required_intents,
        missing_intents=card.required_intents,
    )
    state = GraphStateModel(
        run_id="audit",
        iteration_id="1",
        catalog=default_catalog(),
        current_hypothesis=hypothesis,
        hypothesis_card=card,
        field_intent_map=intent_map,
        selected_prompt_fields=["close", "volume"],
        research_packet=packet(),
    ).to_state()
    generator = MagicMock()
    generator.generate.side_effect = RuntimeError("stop after capture")
    output = _expression_agent(generator)(state)
    assert output.get("field_intent_map", {}).get("status") != "SUPPORTED"


def test_agentic_provider_turn_records_actual_messages_tools_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import contextmanager

    import httpx

    from brain_research.application.llm import OpenAICompatibleClient
    from brain_research.application.tracing import LangfuseTracer
    from brain_research.config import Settings

    observations = []
    observation = MagicMock()

    @contextmanager
    def trace(**kwargs):
        observations.append(kwargs)
        yield observation

    monkeypatch.setattr(LangfuseTracer, "trace_generation", trace)
    client = OpenAICompatibleClient(Settings(llm_model_name="audit-model"))
    client._client.close()
    client._client = httpx.Client(
        base_url="https://provider.test",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "choices": [{"message": {"role": "assistant", "content": "done"}}],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 3},
                },
            )
        ),
    )
    messages = [{"role": "user", "content": "Map activity"}]
    tools = [{"type": "function", "function": {"name": "inspect"}}]
    try:
        client.chat_turn(
            messages=messages, tools=tools, metadata={"hypothesis_id": "h"}
        )
    finally:
        client.close()
    assert observations[0]["input_messages"] == messages
    assert observations[0]["metadata"]["tools"] == tools
    assert observations[0]["metadata"]["hypothesis_id"] == "h"
    assert observation.update.call_args.kwargs["usage_details"]["total"] == 10


def test_current_cartography_covers_every_required_intent_without_status_patch() -> (
    None
):
    from brain_research.application.cartography_context import cartography_intent_map
    from brain_research.domain.models import CanonicalHypothesisCard, ResearchHypothesis

    hypothesis = ResearchHypothesis(
        hypothesis_id="h", statement="Activity predicts returns"
    )
    original = CanonicalHypothesisCard.from_hypothesis(hypothesis, packet=packet())
    card = CanonicalHypothesisCard.model_validate(
        {
            **original.model_dump(),
            "required_intents": ["trading activity", "returns"],
            "card_hash": "",
        }
    )
    result = cartography_intent_map(contract(), card)
    assert result.status == "PARTIAL"
    assert result.missing_intents == ["returns"]
    assert result.covered_intents == ["trading activity"]
    assert result.bindings[0].selected_fields == ["volume"]


def test_cartography_identity_changes_with_thesis_scope_and_exclusions() -> None:
    from brain_research.application.cartography_context import (
        cartography_context_identity,
    )
    from brain_research.domain.models import ResearchHypothesis

    hypothesis = ResearchHypothesis(
        hypothesis_id="h", statement="Activity predicts returns"
    )
    catalog = default_catalog()
    baseline = cartography_context_identity(
        hypothesis, None, catalog, {"region": "USA"}, []
    )
    assert baseline != cartography_context_identity(
        hypothesis, None, catalog, {"region": "EUR"}, []
    )
    assert baseline != cartography_context_identity(
        hypothesis, None, catalog, {"region": "USA"}, ["volume"]
    )
    assert baseline != cartography_context_identity(
        hypothesis.model_copy(update={"statement": "A different thesis"}),
        None,
        catalog,
        {"region": "USA"},
        [],
    )


def test_stale_mapping_blocks_generation_before_provider_call() -> None:
    from brain_research.domain.models import ResearchHypothesis
    from brain_research.graph.nodes.expression_nodes import _expression_agent

    generator = MagicMock()
    state = GraphStateModel(
        run_id="audit",
        iteration_id="1",
        catalog=default_catalog(),
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="new", statement="New thesis"
        ),
        research_packet=packet(),
        data_cartography_contract=contract(),
        cartography_context_hash="old",
    ).to_state()
    output = _expression_agent(generator)(state)
    assert output["status"] == "BLOCKED"
    generator.generate.assert_not_called()


def test_current_cartography_reaches_generation_with_catalog_metadata() -> None:
    from brain_research.llm_contracts.cartography.schemas import FieldSpecification

    client = MagicMock()
    client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Activity", expressions=["rank(volume)"]
    )
    mapping = contract().model_copy(
        update={
            "field_specifications": {
                "volume": FieldSpecification(name="volume", unit="SHARE_COUNT")
            }
        }
    )
    AlphaGenerator(client=client, catalog=default_catalog()).generate(
        GenerationRequest(
            packet=packet(), selected_prompt_fields=["volume"], cartography=mapping
        )
    )
    assert "SHARE_COUNT" in client.complete_json.call_args.kwargs["user"]


def test_generation_preserves_zero_execution_delay() -> None:
    client = MagicMock()
    client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Activity", expressions=["rank(volume)"]
    )
    AlphaGenerator(client=client, catalog=default_catalog()).generate(
        GenerationRequest(packet=packet(), selected_prompt_fields=["volume"], delay=0)
    )
    assert "Delay = 0 trading day(s)" in client.complete_json.call_args.kwargs["user"]


def test_compile_plan_preserves_signal_decay_and_execution_settings() -> None:
    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.domain.models import ExperimentPlan

    plan = ExperimentPlan(
        plan_id="audit",
        hypothesis_id="h",
        objective="Signal decay",
        proposed_expression="ts_decay_linear(rank(close), 15)",
        settings={"decay": "3"},
    )
    candidate = AlphaAgent(generator=None, catalog=default_catalog()).compile_plan(plan)
    assert candidate is not None
    from brain_research.domain.transformations import (
        canonical_simulation_request_identity,
    )

    assert canonical_simulation_request_identity(
        candidate.expression, plan.settings
    ) == canonical_simulation_request_identity(plan.proposed_expression, {"decay": "3"})
