"""Research mapping, expression safety, evidence, and lineage contracts."""

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.application.cartography_context import restrict_cartography_contract
from brain_research.application.context_compiler import compress_research_evidence
from brain_research.application.generation import AlphaGenerator, GenerationRequest
from brain_research.application.generation.formatting import (
    organize_structural_field_slots,
)
from brain_research.application.hypothesis_planning import (
    compact_historical_experiments,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.ast.stabilizers import is_denominator_stabilized
from brain_research.domain.catalog_inference import (
    infer_field_frequency,
    infer_field_nature,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.base import StepResult
from brain_research.llm_contracts.cartography.prompts import CARTOGRAPHY_SYSTEM_PROMPT
from brain_research.llm_contracts.cartography.schemas import DataCartographyContract
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate
from brain_research.llm_contracts.hypothesis.prompts import HYPOTHESIS_SYSTEM_PROMPT
from brain_research.llm_contracts.strategist.prompts import STRATEGIST_SYSTEM_PROMPT
from brain_research.llm_contracts.synthesis.prompts import (
    build_finding_reflection_user_prompt,
)
from brain_research.llm_contracts.synthesis.schemas import FindingReflectionInput


@pytest.mark.parametrize(
    "expression",
    [
        "max(ts_zscore(close, 20), -3)",
        "min(ts_zscore(close, 20), 3)",
    ],
)
def test_tail_clipping_is_not_variance_collapse(expression: str) -> None:
    result = ExpressionCompiler(default_catalog()).validate(expression)
    assert result.valid, result.errors


@pytest.mark.parametrize(
    "denominator",
    [
        "rank(x)",
        "group_rank(x, sector)",
        "ts_rank(x, 20)",
        "zscore(x)",
        "ts_zscore(x, 20)",
        "group_neutralize(x, sector)",
        "add(x, 0.001)",
        "add(subtract(x, 1), 1)",
    ],
)
def test_zero_possible_denominators_are_not_certified(denominator: str) -> None:
    assert not is_denominator_stabilized(denominator)


def test_subuniverse_failure_does_not_invent_concentration_or_sparsity() -> None:
    from brain_research.llm_contracts.generation import GeneratedAlphaBatch

    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="feedback",
        source_manifest=["source"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Price reversal",
                source_ids=["source"],
                as_of=now,
                leakage_checked=True,
            )
        ],
        hypothesis="Price reversal",
        created_at=now,
    )
    candidate = AlphaCandidate(
        candidate_id="prior", expression="rank(close)", fingerprint="prior"
    )
    experiment = CandidateExperiment(
        candidate=candidate,
        simulation=SimulationResult(
            candidate_id="prior",
            operation_key="prior",
            status="SUCCEEDED",
            execution_mode="REAL",
            metrics={"sharpe": 0.09, "turnover": 0.08, "fitness": 0.02},
        ),
        evaluation=EvaluationDecision(
            candidate_id="prior",
            policy_version="audit",
            passed=False,
            rejection_reasons=["LOW_SUB_UNIVERSE_SHARPE"],
        ),
    )
    client = MagicMock()
    client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Price reversal",
        candidates=[GeneratedCandidate(expression="rank(close)")],
    )
    result = AlphaGenerator(client=client, catalog=default_catalog()).generate(
        GenerationRequest(
            packet=packet,
            prior_experiments=[experiment],
            selected_prompt_fields=["close"],
        )
    )
    assert result.candidates
    feedback = client.complete_json.call_args.kwargs["user"]
    assert "Sub-Universe" in feedback
    assert "Concentrated Weight" not in feedback
    assert "failed CONCENTRATED_WEIGHT" not in feedback
    assert "sparsity" not in feedback.lower()


@pytest.mark.parametrize(
    ("name", "nature"),
    [
        ("cogs", "FLOW_QUARTERLY"),
        ("receivable", "POINT_IN_TIME_STOCK"),
        ("fnd6_cptnewqv1300_apq", "POINT_IN_TIME_STOCK"),
    ],
)
def test_accounting_economic_nature_is_not_daily_matrix(name: str, nature: str) -> None:
    assert infer_field_nature(name) == nature
    assert infer_field_frequency(name) == "quarterly"


def test_sales_dispersion_is_a_signal_not_a_scale_denominator() -> None:
    slots = organize_structural_field_slots(
        [
            "sales_estimate_stddev_quarterly",
            "sales_estimate_average_quarterly",
            "sales",
        ]
    )
    assert "sales_estimate_stddev_quarterly" in slots.signal_fields
    assert "sales_estimate_average_quarterly" in slots.signal_fields
    assert "sales" in slots.scale_normalizers


def test_reflection_keeps_complete_json_expression_and_provenance() -> None:
    expression = "rank(" * 50 + "close" + ")" * 50
    experiments = [
        {
            "experiment_id": f"exp-{i}",
            "expression": expression,
            "hypothesis_id": "hyp-actual",
            "settings": {"decay": 10, "truncation": 0.08},
            "metrics": {"sharpe": 1.41},
            "failed_checks": ["UNITS_WARNING"],
        }
        for i in range(5)
    ]
    prompt = build_finding_reflection_user_prompt(
        FindingReflectionInput(
            hypothesis_statement="Inventory turnover without supplier stretching",
            candidate_expression=expression,
            experiments=experiments,
        )
    )
    rendered = prompt.split("for:\n", 1)[1].rsplit("\n\nProvide", 1)[0]
    data = json.loads(rendered)
    assert data["candidate_expression"] == expression
    assert data["experiments_summary"][0]["expression"] == expression
    assert data["experiments_summary"][0]["hypothesis_id"] == "hyp-actual"
    assert data["experiments_summary"][0]["settings"]["decay"] == 10


def test_synthetic_rationale_is_not_presented_as_empirical_evidence() -> None:
    now = datetime.now(timezone.utc)
    source = "synthetic://llm-research/pkt-test"
    packet = ResearchPacket(
        packet_id="pkt-test",
        source_manifest=[source],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Inventory efficiency may predict returns.",
                source_ids=[source],
                as_of=now,
                leakage_checked=True,
            )
        ],
        hypothesis="Inventory efficiency predicts returns",
        created_at=now,
    )
    prompt = compress_research_evidence(packet)
    assert "unverified" in prompt.lower()
    assert "Empirical Claim: Inventory efficiency" not in prompt


def test_quarantine_cannot_silently_remove_a_concept_component() -> None:
    catalog = BrainCatalog(
        catalog_version="audit",
        fields=[
            CatalogField(name=name, category="ANALYST") for name in ["mean", "stddev"]
        ],
        operators=default_catalog().operators,
    )
    contract = DataCartographyContract(
        mapped_concepts=[
            {"concept_name": "dispersion", "selected_fields": ["mean", "stddev"]}
        ],
        final_selected_fields=["mean", "stddev"],
    )
    with pytest.raises(ValueError, match="INCOMPLETE"):
        restrict_cartography_contract(contract, catalog, ["stddev"])


def test_historical_fields_exclude_function_calls_without_static_operator_list() -> (
    None
):
    result = compact_historical_experiments(
        [
            {
                "experiment_id": "history",
                "expression": "reverse(if_else(close, group_zscore(volume, sector), open))",
            }
        ]
    )
    assert result
    assert set(result[0]["fields"]) == {"close", "volume", "open"}


def test_decision_prompts_do_not_force_a_source_independent_horizon() -> None:
    assert "15 to 30 trading days" not in HYPOTHESIS_SYSTEM_PROMPT
    assert "suffer severe data sparsity" not in STRATEGIST_SYSTEM_PROMPT


def test_experiment_inherits_candidate_lineage_instead_of_default_hypothesis() -> None:
    candidate = AlphaCandidate(
        candidate_id="optimized",
        expression="rank(close)",
        fingerprint="audit",
        hypothesis_id="hyp-original",
    )
    experiment = CandidateExperiment(candidate=candidate)
    assert experiment.hypothesis_id == "hyp-original"


def test_reflection_uses_recorded_simulation_settings_for_model_experiments() -> None:
    from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
    from brain_research.domain.models_execution import SimulationResult

    candidate = AlphaCandidate(
        candidate_id="optimized",
        expression="rank(close)",
        fingerprint="audit",
        hypothesis_id="hyp-original",
    )
    simulation = SimulationResult(
        candidate_id="optimized",
        operation_key="sim-audit",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.49, "fitness": 1.09},
        settings={"decay": 0, "truncation": 0.05},
    )
    prompt = build_finding_reflection_user_prompt(
        FindingReflectionInput(
            hypothesis_statement="Inventory efficiency",
            experiments=[
                CandidateExperiment(
                    candidate=candidate,
                    simulation=simulation,
                )
            ],
        )
    )
    rendered = prompt.split("for:\n", 1)[1].rsplit("\n\nProvide", 1)[0]
    assert (
        json.loads(rendered)["experiments_summary"][0]["settings"]
        == simulation.settings
    )
    assert json.loads(rendered)["experiments_summary"][0]["sharpe"] == 1.49


def test_cartographer_rejects_partial_hallucinated_concept() -> None:
    contract = DataCartographyContract(
        mapped_concepts=[
            {
                "concept_name": "supplier financing",
                "selected_fields": ["close", "invented_payable"],
            }
        ],
        final_selected_fields=["close", "invented_payable"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=contract.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    agent = DataCartographerAgent(llm_client=client, catalog=default_catalog())
    with pytest.raises(RuntimeError, match="without a verified mapping"):
        agent.explore_and_map(hypothesis={"statement": "Supplier financing"})


def test_large_reflection_drops_whole_records_not_json_fragments() -> None:
    expression = "rank(" * 140 + "close" + ")" * 140
    prompt = build_finding_reflection_user_prompt(
        FindingReflectionInput(
            hypothesis_statement="Inventory efficiency",
            candidate_expression=expression,
            experiments=[
                {"experiment_id": str(i), "expression": expression} for i in range(5)
            ],
        )
    )
    rendered = prompt.split("for:\n", 1)[1].rsplit("\n\nProvide", 1)[0]
    data = json.loads(rendered)
    assert data["omitted_experiments"] > 0
    assert data["candidate_expression"] == expression
    assert all(exp["expression"] == expression for exp in data["experiments_summary"])


def test_application_reflection_exposes_implemented_scope_and_lineage() -> None:
    from brain_research.domain.models_research import ResearchHypothesis
    from brain_research.llm_contracts.synthesis.schemas import SynthesisReflection

    candidate = AlphaCandidate(
        candidate_id="optimized",
        expression="rank(close)",
        fingerprint="audit",
        hypothesis_id="hyp-implemented",
    )
    generator = MagicMock()
    generator.complete_json.return_value = SynthesisReflection(
        conclusion="Only the implemented price mechanism was tested.",
        confidence=0.4,
    )
    finding = FindingSynthesizer(generator=generator).synthesize(
        ResearchHypothesis(
            hypothesis_id="hyp-implemented", statement="Original full mechanism"
        ),
        [CandidateExperiment(candidate=candidate)],
    )
    assert finding is not None
    prompt = generator.complete_json.call_args.kwargs["user"]
    assert "rank(close)" in prompt
    assert "hyp-implemented" in prompt


def test_strategic_feedback_does_not_assert_unmeasured_sparsity() -> None:
    from brain_research.agents.alpha.strategist import AlphaStrategist
    from brain_research.llm_contracts.strategist import SynthesisReflectionDecision

    client = MagicMock()
    client.complete_json.return_value = SynthesisReflectionDecision(
        economic_diagnosis="Sub-universe robustness failed; cause remains unverified.",
        chosen_decision="DEEP_REFINE",
        target_candidate_id="audit",
        confidence_score=0.5,
        strategic_directives=[],
    )
    decision = AlphaStrategist(client=client).reflect_and_decide_strategy(
        candidate={"candidate_id": "audit", "expression": "rank(close)"},
        failed_checks=[
            {
                "name": "SUB_UNIVERSE_SHARPE",
                "result": "FAIL",
                "value": 0.1,
                "limit": 0.8,
            }
        ],
    )
    assert decision.target_candidate_id == "audit"
    prompt = client.complete_json.call_args.kwargs["user"]
    assert "suffer severe data sparsity" not in prompt
    assert "outside large-caps" not in prompt


def test_cartography_requires_measurement_dependencies_and_proxy_disclosures() -> None:
    assert "DSO requires receivables / COGS" not in CARTOGRAPHY_SYSTEM_PROMPT
    assert "high rank guarantees positive cash flow" not in CARTOGRAPHY_SYSTEM_PROMPT
