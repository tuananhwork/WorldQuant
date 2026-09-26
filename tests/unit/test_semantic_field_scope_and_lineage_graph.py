"""Focused regression tests for graph-side field scope and provenance forwarding."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from brain_research.application.generation import GenerationScopeUnsupportedError
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    ExperimentPlan,
    PipelineV2Mode,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.autonomous import (
    _allocation_contract_mismatches,
    _bind_candidate_to_current_contract,
    _expression_agent,
    _graph_lineage_payload,
    _with_event,
)
from brain_research.graph.state import GraphStateModel, initial_state


def _lineage_state() -> GraphStateModel:
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="packet-graph-scope",
        source_manifest=["source:graph-scope"],
        claims=[
            ResearchClaim(
                claim_id="claim-graph-scope",
                source_ids=["source:graph-scope"],
                as_of=now,
                leakage_checked=True,
                text="A testable cross-sectional mechanism.",
            )
        ],
        hypothesis="A testable cross-sectional mechanism.",
        created_at=now,
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-graph-scope",
        statement="A testable cross-sectional mechanism.",
        lineage_id="hyp-graph-scope",
    )
    card = CanonicalHypothesisCard.from_hypothesis(hypothesis, packet=packet)
    hypothesis = hypothesis.model_copy(update={"card_hash": card.card_hash})
    state = GraphStateModel.from_state(
        initial_state(run_id="run-graph-scope", pipeline_v2_mode="shadow")
    )
    return state.model_copy(
        update={
            "pipeline_v2_mode": PipelineV2Mode.SHADOW,
            "allocation_contract": {
                "allocation_id": "allocation-graph-scope",
                "opportunity_id": "opportunity-graph-scope",
                "candidate_fields": ["cash_flow"],
                "allocation_candidate_fields": ["cash_flow"],
            },
            "research_packet": packet,
            "current_hypothesis": hypothesis,
            "hypothesis_card": card,
            "experiment_plan": ExperimentPlan(
                plan_id="plan-graph-scope",
                hypothesis_id=hypothesis.hypothesis_id,
                objective="Test graph forwarding",
            ),
        }
    )


def _live_allocation_contract_state(
    allocation_candidate_fields: list[str],
) -> GraphStateModel:
    """Build the allocation payload shape observed in run-3f035f3-live."""

    now = datetime.now(timezone.utc)
    resolved_fields = ["sales", "working_capital", "ebitda"]
    unresolved_fields = [
        "roic",
        "fnd_roa",
        "fnd_roe",
        "gross_margin",
        "net_income",
        "net_margin",
        "operating_margin",
        "roe",
        "asset_turnover",
    ]
    candidate_fields = [*resolved_fields, *unresolved_fields]
    catalog = BrainCatalog(
        catalog_version="live-rich-2026-09-10-test",
        fields=[
            CatalogField(name=name, category="FUNDAMENTAL") for name in resolved_fields
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    claim = ResearchClaim(
        claim_id="claim-live-allocation",
        source_ids=["source-live-allocation"],
        as_of=now,
        leakage_checked=True,
        text="A testable fundamental quality mechanism.",
    )
    packet = ResearchPacket(
        packet_id="packet-live-allocation",
        source_manifest=["source-live-allocation"],
        claims=[claim],
        hypothesis="A testable fundamental quality mechanism.",
        created_at=now,
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=candidate_fields,
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-live-allocation",
        statement="A testable fundamental quality mechanism.",
        lineage_id="hyp-live-allocation",
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=candidate_fields,
    )
    card = CanonicalHypothesisCard.from_hypothesis(hypothesis, packet=packet)
    contract = {
        "allocation_id": "alloc-live-allocation",
        "opportunity_id": "opp-quality_-244847",
        "selected_theme": "FUNDAMENTAL_QUALITY",
        "target_categories": ["FUNDAMENTAL"],
        "target_keywords": candidate_fields,
        "candidate_fields": candidate_fields,
        "allocation_candidate_fields": allocation_candidate_fields,
        "unresolved_allocation_fields": unresolved_fields,
    }
    plan = ExperimentPlan(
        plan_id="plan-live-allocation",
        hypothesis_id=hypothesis.hypothesis_id,
        objective="Test the live allocation contract.",
        parameters={"allocation_contract": contract},
    )
    state = GraphStateModel.from_state(
        initial_state(
            run_id="run-live-allocation-contract",
            pipeline_v2_mode=PipelineV2Mode.ENFORCED,
        )
    )
    return state.model_copy(
        update={
            "catalog": catalog,
            "allocation_contract": contract,
            "research_packet": packet,
            "current_hypothesis": hypothesis,
            "hypothesis_card": card,
            "experiment_plan": plan,
        }
    )


def test_autonomous_event_carries_complete_graph_lineage() -> None:
    state = _lineage_state()

    lineage = _graph_lineage_payload(state)
    assert lineage["opportunity_id"] == "opportunity-graph-scope"
    assert lineage["allocation_id"] == "allocation-graph-scope"
    assert lineage["packet_id"] == "packet-graph-scope"
    assert lineage["hypothesis_id"] == "hyp-graph-scope"
    assert lineage["card_hash"] == state.hypothesis_card.card_hash
    assert lineage["plan_id"] == "plan-graph-scope"

    result = _with_event(state, "planner_agent", "LINEAGE_CHECK")
    payload = result["audit_events"][-1]["payload"]

    assert payload["opportunity_id"] == "opportunity-graph-scope"
    assert payload["allocation_id"] == "allocation-graph-scope"
    assert payload["packet_id"] == "packet-graph-scope"
    assert payload["hypothesis_id"] == "hyp-graph-scope"
    assert payload["card_hash"] == state.hypothesis_card.card_hash
    assert payload["plan_id"] == "plan-graph-scope"
    assert payload["candidate_id"] == state.candidate.candidate_id


def test_candidate_binding_preserves_graph_provenance_and_contract_ids() -> None:
    state = _lineage_state()
    candidate = AlphaCandidate(
        candidate_id="candidate-graph-scope",
        expression="rank(close)",
        fingerprint="fingerprint-graph-scope",
    )

    bound = _bind_candidate_to_current_contract(state, candidate)

    assert bound is not None
    assert bound.hypothesis_id == "hyp-graph-scope"
    assert bound.card_hash == state.hypothesis_card.card_hash
    assert bound.plan_id == "plan-graph-scope"
    assert {
        "packet-graph-scope",
        "allocation-graph-scope",
        "opportunity-graph-scope",
    }.issubset(bound.lineage)


def test_expression_node_keeps_prompt_fields_separate_from_allocation_fields() -> None:
    state = _lineage_state()
    state = state.model_copy(update={"research_packet": state.research_packet})
    generated = SimpleNamespace(
        prompt_version="scope-test",
        prompt_hash="a" * 64,
        model_name="test-model",
        generated_at=datetime.now(timezone.utc),
        candidates=[
            AlphaCandidate(
                candidate_id="candidate-scope",
                expression="rank(close)",
                fingerprint="fingerprint-scope",
            )
        ],
        selected_prompt_fields=["close"],
        required_intent_fields=["cash_flow"],
        allocation_candidate_fields=["cash_flow"],
        unresolved_allocation_fields=["conceptual_cash_flow"],
        authoritative_scope_fields=["close"],
        rejected_expressions=[],
        fallback_telemetry={
            "pool_size": 128,
            "selected_count": 3,
            "seed_fingerprint": "seed-fp",
            "required_field_preservation": True,
        },
        usage={},
    )
    generator = MagicMock()
    generator.generate.return_value = generated

    output = _expression_agent(generator)(state.to_state())

    assert output["selected_prompt_fields"] == ["close"]
    assert output["allocation_contract"]["allocation_candidate_fields"] == ["cash_flow"]
    assert (
        output["selected_prompt_fields"]
        != output["allocation_contract"]["allocation_candidate_fields"]
    )
    event_payload = output["audit_events"][-1]["payload"]
    assert event_payload["selected_prompt_fields"] == ["close"]
    assert event_payload["allocation_candidate_fields"] == ["cash_flow"]
    assert event_payload["fallback_telemetry"] == generated.fallback_telemetry
    assert event_payload["unresolved_allocation_fields"] == ["conceptual_cash_flow"]


def test_generation_block_event_forwards_bounded_diagnostics() -> None:
    state = _lineage_state()
    generated = SimpleNamespace(
        prompt_version="diagnostic-test",
        prompt_hash="b" * 64,
        model_name="test-model",
        generated_at=datetime.now(timezone.utc),
        candidates=[],
        rejected_expressions=[f"expr-{index}" for index in range(20)],
        rejection_reasons={
            "semantic_fallback_rejection": 20,
            "fallback_unavailable": 1,
        },
        rejection_diagnostics=[
            {"reason": "semantic_fallback_rejection", "expression": f"expr-{index}"}
            for index in range(20)
        ],
        historical_exclusion_count=11,
        selected_prompt_fields=["volume"],
        required_intent_fields=["returns"],
        allocation_candidate_fields=["volume"],
        unresolved_allocation_fields=["conceptual_signal"],
        authoritative_scope_fields=["returns", "volume"],
        regular_inputs_only=True,
        excluded_field_names=["excluded_signal"],
        incompatible_required_intent_fields=["event_signal"],
        allocation_diagnostics=[
            {"field": "event_signal", "reason": "event_field_excluded"}
        ],
        fallback_telemetry={
            "pool_size": 128,
            "selected_count": 0,
            "seed_fingerprint": "blocked-seed-fp",
            "required_field_preservation": False,
        },
        usage={},
    )
    generator = MagicMock()
    generator.generate.return_value = generated

    output = _expression_agent(generator)(state.to_state())
    event_payload = output["audit_events"][-1]["payload"]

    assert output["audit_events"][-1]["event_type"] == "GENERATION_BLOCKED"
    assert event_payload["reason"] == "NO_VALID_GENERATION_CANDIDATE"
    assert event_payload["rejection_reasons"] == generated.rejection_reasons
    assert len(event_payload["rejection_diagnostics"]) == 8
    assert len(event_payload["rejected_expression_sample"]) == 8
    assert event_payload["historical_exclusion_count"] == 11
    assert event_payload["selected_prompt_fields"] == ["volume"]
    assert event_payload["required_intent_fields"] == ["returns"]
    assert event_payload["allocation_candidate_fields"] == ["volume"]
    assert event_payload["unresolved_allocation_fields"] == ["conceptual_signal"]
    assert event_payload["regular_inputs_only"] is True
    assert event_payload["excluded_field_names"] == ["excluded_signal"]
    assert event_payload["incompatible_required_intent_fields"] == ["event_signal"]
    assert event_payload["allocation_diagnostics"] == generated.allocation_diagnostics
    assert event_payload["fallback_telemetry"] == generated.fallback_telemetry


def test_generation_scope_block_event_preserves_incompatible_and_allocation_telemetry() -> (
    None
):
    state = _lineage_state().model_copy(
        update={"excluded_field_names": ["excluded_signal"]}
    )
    generator = MagicMock()
    generator.generate.side_effect = GenerationScopeUnsupportedError(
        "REGULAR_INPUT_SCOPE_UNSUPPORTED: event-only required intent cannot be generated",
        incompatible_required_intent_fields=["event_signal"],
        unresolved_allocation_fields=["event_allocation"],
        allocation_diagnostics=[
            {"field": "event_allocation", "reason": "event_field_excluded"}
        ],
    )

    output = _expression_agent(generator)(state.to_state())
    event_payload = output["audit_events"][-1]["payload"]

    assert output["status"] == "COMPLETED_WITHOUT_SUBMISSION"
    assert event_payload["reason"] == "REGULAR_INPUT_SCOPE_UNSUPPORTED"
    assert event_payload["regular_inputs_only"] is True
    assert event_payload["excluded_field_names"] == ["excluded_signal"]
    assert event_payload["incompatible_required_intent_fields"] == ["event_signal"]
    assert event_payload["unresolved_allocation_fields"] == ["event_allocation"]
    assert event_payload["allocation_diagnostics"] == [
        {"field": "event_allocation", "reason": "event_field_excluded"}
    ]


def test_allocation_reconciliation_ignores_unresolved_live_payload_hints() -> None:
    state = _live_allocation_contract_state(["sales", "working_capital", "ebitda"])

    mismatches = _allocation_contract_mismatches(state)

    assert mismatches == []


def test_allocation_reconciliation_remains_fail_closed_for_resolved_field_loss() -> (
    None
):
    state = _live_allocation_contract_state(["sales", "working_capital"])

    mismatches = _allocation_contract_mismatches(state)

    assert "ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING:ebitda" in mismatches
    assert not any("roic" in mismatch for mismatch in mismatches)
