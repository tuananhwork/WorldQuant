"""Public contracts for mapping correction, evidence, and attempt boundaries."""

import json
from unittest.mock import MagicMock

import pytest

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.base import StepResult
from brain_research.llm_contracts.cartography.schemas import DataCartographyContract
from brain_research.llm_contracts.synthesis.prompts import (
    build_finding_reflection_user_prompt,
)
from brain_research.llm_contracts.synthesis.schemas import FindingReflectionInput


def test_synthesis_preserves_best_and_latest_and_full_population_statistics() -> None:
    sharpes = [-0.11, 0.31, 0.14, 0.46, -0.07, 0.1, -0.21, 0.25, -0.39]
    prompt = build_finding_reflection_user_prompt(
        FindingReflectionInput(
            hypothesis_statement="Working capital",
            experiments=[
                {
                    "experiment_id": str(i),
                    "expression": "rank(close)",
                    "metrics": {"sharpe": value, "fitness": value / 2},
                }
                for i, value in enumerate(sharpes)
            ],
        )
    )
    data = json.loads(prompt.split("for:\n", 1)[1].rsplit("\n\nProvide", 1)[0])
    ids = {record["experiment_id"] for record in data["experiments_summary"]}
    assert {"3", "7", "8"} <= ids
    assert data["total_count"] == 9
    assert data["included_count"] == len(ids)
    assert data["omitted_experiments"] == 9 - len(ids)
    assert data["observed_statistics"]["sharpe"] == {
        "min": -0.39,
        "max": 0.46,
        "count": 9,
    }


def test_cartography_performs_one_verified_correction() -> None:
    invalid = DataCartographyContract(
        mapped_concepts=[
            {"concept_name": "price", "selected_fields": ["close", "invented"]}
        ],
        final_selected_fields=["close", "invented"],
    )
    corrected = DataCartographyContract(
        mapped_concepts=[
            {"concept_name": "price", "selected_fields": ["close", "open"]}
        ],
        final_selected_fields=["close", "open"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=invalid.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    client.complete_json.return_value = corrected
    result = DataCartographerAgent(client, default_catalog()).explore_and_map(
        {"statement": "Price"}
    )
    assert result.final_selected_fields == ["close", "open"]
    assert client.complete_json.call_count == 1
    correction = json.loads(client.complete_json.call_args.kwargs["user"])
    assert correction["diagnostic"]["invalid_fields"] == ["invented"]
    assert "invented" not in correction["verified_fields"]


def test_cartography_second_invalid_mapping_exposes_structured_failure() -> None:
    invalid = DataCartographyContract(
        mapped_concepts=[
            {"concept_name": "margin", "selected_fields": ["close", "invented"]}
        ],
        final_selected_fields=["close", "invented"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=invalid.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    client.complete_json.return_value = invalid
    with pytest.raises(RuntimeError) as caught:
        DataCartographerAgent(client, default_catalog()).explore_and_map(
            {"statement": "Margin"}
        )
    assert caught.value.diagnostic.invalid_fields == ["invented"]
    assert caught.value.diagnostic.concepts == ["margin"]
    assert client.complete_json.call_count == 1


def test_low_sharpe_diagnostic_does_not_identify_a_causal_component() -> None:
    from brain_research.application.analysis_diagnostics import AlphaDiagnosticEngine
    from brain_research.domain.models import AlphaCandidate, CandidateExperiment

    experiment = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="weak",
            expression="add(rank(close),rank(volume))",
            fingerprint="weak",
        ),
        metrics={"sharpe": 0.1, "fitness": 0.02},
        rejection_reasons=["LOW_SHARPE"],
    )
    report = AlphaDiagnosticEngine().diagnose(experiment)
    assert report.fault_culprit is None
    assert not any(
        component.is_fault_culprit for component in report.component_attributions
    )


def test_remap_does_not_quarantine_valid_fields_from_model_assertion() -> None:
    from brain_research.application.decision_service import StrategicDecisionService
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_research import ResearchHypothesis
    from brain_research.graph.state import GraphStateModel
    from brain_research.llm_contracts.strategist import SynthesisReflectionDecision

    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="REMAP_FIELDS",
        economic_diagnosis="Inventory is stale",
        quarantined_concept_fields=["inventory"],
        confidence_score=0.99,
    )
    candidate = AlphaCandidate(
        candidate_id="remap",
        expression="rank(inventory)",
        hypothesis_id="hyp",
        fingerprint="remap",
    )
    state = GraphStateModel(
        run_id="remap",
        candidate=candidate,
        candidate_batch=[candidate],
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp", statement="Working capital"
        ),
        catalog=default_catalog(),
    )
    result = StrategicDecisionService(alpha_agent=agent).decide(state)
    assert "inventory" not in result.get("quarantined_fields", [])
    assert result["research_decision_reason"] == "QUARANTINE_EVIDENCE_REQUIRED"


def test_new_hypothesis_clears_previous_packet_and_attempt_telemetry() -> None:
    from brain_research.application.decision_service import StrategicDecisionService
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_research import ResearchHypothesis
    from brain_research.graph.state import GraphStateModel
    from brain_research.llm_contracts.strategist import SynthesisReflectionDecision

    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="NEW_HYPOTHESIS",
        economic_diagnosis="Explore a fresh mechanism",
    )
    candidate = AlphaCandidate(
        candidate_id="old", expression="rank(close)", fingerprint="old"
    )
    result = StrategicDecisionService(alpha_agent=agent).decide(
        GraphStateModel(
            run_id="fresh",
            candidate=candidate,
            candidate_batch=[candidate],
            current_hypothesis=ResearchHypothesis(
                hypothesis_id="old", statement="Old mechanism"
            ),
            simulation_status="SUCCEEDED",
            evaluation_status="FAILED",
        )
    )
    assert "research_packet" in result and result["research_packet"] is None
    assert result["current_hypothesis"] is None
    assert result["simulation_status"] is None
    assert result["evaluation_status"] is None


def test_cartography_correction_cannot_drop_a_measurement_dependency() -> None:
    original = DataCartographyContract(
        mapped_concepts=[
            {"concept_name": "margin", "selected_fields": ["close", "invented"]}
        ],
        final_selected_fields=["close", "invented"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=original.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    client.complete_json.return_value = DataCartographyContract(
        mapped_concepts=[{"concept_name": "margin", "selected_fields": ["close"]}],
        final_selected_fields=["close"],
    )
    with pytest.raises(RuntimeError):
        DataCartographerAgent(client, default_catalog()).explore_and_map(
            {"statement": "Margin"}
        )


def test_motif_circuit_breaker_clears_prior_attempt_at_public_seam() -> None:
    from brain_research.application.decision_service import StrategicDecisionService
    from brain_research.application.decision_service_support import (
        compute_motif_signature,
    )
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_research import ResearchHypothesis
    from brain_research.graph.state import GraphStateModel

    candidate = AlphaCandidate(
        candidate_id="old", expression="rank(close)", fingerprint="old"
    )
    result = StrategicDecisionService().decide(
        GraphStateModel(
            run_id="motif",
            candidate=candidate,
            current_hypothesis=ResearchHypothesis(hypothesis_id="old", statement="Old"),
            motif_attempts={compute_motif_signature(candidate.expression): 2},
            simulation_status="SUCCEEDED",
            evaluation_status="FAILED",
        )
    )
    assert result["research_decision"] == "NEW_HYPOTHESIS"
    assert "research_packet" in result and result["research_packet"] is None
    assert result["current_hypothesis"] is None
    assert result["simulation_status"] is None
    assert result["evaluation_status"] is None


def test_concentration_does_not_quarantine_catalog_valid_field_without_measurements() -> (
    None
):
    from brain_research.application.decision_service import StrategicDecisionService
    from brain_research.domain.evaluation import DiagnosticReport
    from brain_research.domain.models import AlphaCandidate
    from brain_research.domain.models_execution import (
        EvaluationDecision,
        SimulationResult,
    )
    from brain_research.graph.state import GraphStateModel

    candidate = AlphaCandidate(
        candidate_id="conc", expression="rank(close)", fingerprint="conc"
    )
    result = StrategicDecisionService().decide(
        GraphStateModel(
            run_id="conc",
            candidate=candidate,
            catalog=default_catalog(),
            simulation=SimulationResult(
                operation_key="conc",
                candidate_id="conc",
                status="SUCCEEDED",
                execution_mode="REAL",
                metrics={"sharpe": 0.1},
                checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
            ),
            evaluation=EvaluationDecision(
                candidate_id="conc",
                policy_version="test",
                passed=False,
                rejection_reasons=["CONCENTRATED_WEIGHT"],
            ),
            diagnostic_report=DiagnosticReport(
                candidate_id="conc", expression="rank(close)", fault_culprit="close"
            ),
        )
    )
    assert "close" not in result.get("quarantined_fields", [])
