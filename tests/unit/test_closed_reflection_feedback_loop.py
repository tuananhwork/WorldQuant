"""Unit tests for Gap 2: Closed Feedback Loop from SynthesisReflection to Planner & ExpressionAgent."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.application.generation import (
    AlphaGenerator,
    build_remediation_feedback,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchFinding,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.evaluation_nodes import _analyze
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate
from brain_research.llm_contracts.synthesis import SynthesisReflection


class DummyLLMClient:
    """Mock LLM client recording calls for prompt verification."""

    def __init__(self) -> None:
        self.last_system: str = ""
        self.last_user: str = ""
        self.last_usage: dict[str, int] = {}
        self.current_model_name: str = "mock-llm-v1"

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: Any,
        temperature: float = 0.6,
        metadata: dict[str, Any] | None = None,
        **_kwargs: object,
    ) -> Any:
        self.last_system = system
        self.last_user = user
        return response_model(
            hypothesis="Test hypothesis",
            candidates=[GeneratedCandidate(expression="rank(close)")],
        )


def test_graph_state_model_includes_reflection_directives_and_diagnostic_culprits() -> (
    None
):
    """Test that GraphStateModel has reflection_directives and diagnostic_culprits with safe round-trip."""
    state_model = GraphStateModel(run_id="run-gap2-test")
    assert hasattr(state_model, "reflection_directives")
    assert hasattr(state_model, "diagnostic_culprits")
    assert state_model.reflection_directives == []
    assert state_model.diagnostic_culprits == []

    directives = [
        "signed_power with unconstrained denominator causes weight concentration",
        "cap or winsorize unsystematic risk ratios",
    ]
    culprits = ["signed_power without denominator bounds"]

    populated_model = GraphStateModel(
        run_id="run-gap2-test",
        reflection_directives=directives,
        diagnostic_culprits=culprits,
    )
    assert populated_model.reflection_directives == directives
    assert populated_model.diagnostic_culprits == culprits

    # Test serialization to GraphState and deserialization back
    state_dict = populated_model.to_state()
    assert state_dict["reflection_directives"] == directives
    assert state_dict["diagnostic_culprits"] == culprits

    restored_model = GraphStateModel.from_state(state_dict)
    assert restored_model.reflection_directives == directives
    assert restored_model.diagnostic_culprits == culprits


def test_build_remediation_feedback_formatting() -> None:
    """Test formatting of structural remediation directives and diagnostic culprits."""
    directives = [
        "signed_power with unconstrained denominator causes weight concentration",
        "cap or winsorize unsystematic risk ratios",
    ]
    culprits = ["signed_power unconstrained denominator"]

    feedback = build_remediation_feedback(
        reflection_directives=directives,
        diagnostic_culprits=culprits,
    )

    expected = (
        "STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:\n"
        "- Remediation Directives:\n"
        "  * signed_power with unconstrained denominator causes weight concentration\n"
        "  * cap or winsorize unsystematic risk ratios\n"
        "- Diagnostic Culprits to Avoid or Constrain:\n"
        "  * signed_power unconstrained denominator\n"
        "Use these observations as diagnostic context; select any catalog-valid structure that preserves the research hypothesis."
    )
    assert feedback == expected

    # Test when only directives provided
    feedback_directives_only = build_remediation_feedback(
        reflection_directives=directives
    )
    assert (
        "STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:"
        in feedback_directives_only
    )
    assert "- Remediation Directives:" in feedback_directives_only
    assert (
        "- Diagnostic Culprits to Avoid or Constrain:" not in feedback_directives_only
    )
    assert "Use these observations as diagnostic context" in feedback_directives_only

    # Test when only culprits provided
    feedback_culprits_only = build_remediation_feedback(diagnostic_culprits=culprits)
    assert (
        "STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:"
        in feedback_culprits_only
    )
    assert "- Remediation Directives:" not in feedback_culprits_only
    assert "- Diagnostic Culprits to Avoid or Constrain:" in feedback_culprits_only
    assert "Use these observations as diagnostic context" in feedback_culprits_only

    # Test when neither provided
    assert build_remediation_feedback(None, None) == ""
    assert build_remediation_feedback([], []) == ""


def test_alpha_generator_injects_remediation_directives_into_prompt() -> None:
    """Test that AlphaGenerator.generate injects STRUCTURAL REMEDIATION DIRECTIVES into prompt."""
    client = DummyLLMClient()
    catalog = default_catalog()
    generator = AlphaGenerator(client=client, catalog=catalog)

    claim = ResearchClaim(
        claim_id="claim-1",
        text="Volume shock precedes mean reversion in price.",
        source_ids=["source-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-gap2-test",
        hypothesis="Momentum reversal after extreme volume shock",
        source_manifest=["source-1"],
        claims=[claim],
        created_at=utc_now(),
        evidence_quality=claim.evidence_quality,
    )

    directives = [
        "signed_power with unconstrained denominator causes weight concentration",
        "cap or winsorize unsystematic risk ratios",
    ]
    culprits = ["signed_power with unconstrained denominator"]

    generator.generate(
        packet,
        reflection_directives=directives,
        diagnostic_culprits=culprits,
    )

    user_prompt = client.last_user
    assert "STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:" in user_prompt
    assert "- Remediation Directives:" in user_prompt
    assert (
        "* signed_power with unconstrained denominator causes weight concentration"
        in user_prompt
    )
    assert "* cap or winsorize unsystematic risk ratios" in user_prompt
    assert "- Diagnostic Culprits to Avoid or Constrain:" in user_prompt
    assert "* signed_power with unconstrained denominator" in user_prompt
    assert (
        "Use these observations as diagnostic context; select any catalog-valid structure"
        in user_prompt
    )


def test_remediation_directives_100_percent_english() -> None:
    """Verify that generated remediation directives section contains 100% technical English."""
    directives = [
        "signed_power with unconstrained denominator causes weight concentration",
        "cap or winsorize unsystematic risk ratios",
    ]
    culprits = ["signed_power unconstrained denominator"]
    section = build_remediation_feedback(directives, culprits)

    # Ensure all ASCII characters
    assert all(ord(char) < 128 for char in section)
    # Ensure standard keywords
    assert "STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:" in section
    assert "Remediation Directives:" in section
    assert "Diagnostic Culprits to Avoid or Constrain:" in section
    assert "Use these observations as diagnostic context" in section


def test_expression_agent_forwards_active_evaluation_policy() -> None:
    """Generation feedback must format thresholds from the active evaluation policy."""
    state = initial_state(run_id="run-expr-policy-test")
    state["evaluation_policy"] = EvaluationPolicy(
        version="evaluation-test",
        min_sharpe=0.25,
        min_fitness=0.10,
        max_turnover=0.70,
    ).model_dump(mode="json")
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-policy-test",
        hypothesis="Momentum reversal",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Volume shock precedes mean reversion in price.",
                source_ids=["source-1"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    ).model_dump(mode="json")

    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(
        batch=MagicMock(
            candidates=[MagicMock(expression="rank(close)", candidate_id="cand-1")]
        ),
        prompt_hash="dummy-hash",
        prompt_model_version="dummy-v1",
        selected_prompt_fields=[],
    )

    _expression_agent(generator=mock_generator)(state)

    forwarded_policy = mock_generator.generate.call_args.kwargs["policy"]
    assert forwarded_policy.max_turnover == 0.70
    assert forwarded_policy.min_sharpe == 0.25


def test_analyze_uses_safe_reflection_directives_and_diagnostic_culprits() -> None:
    """Test that model-provided actions cannot override objective policy directives."""
    state = initial_state(run_id="run-analyze-gap2-test")

    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-gap2-1",
        statement="Momentum reversal strategy",
        rationale="Overextended price signals revert",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-gap2-1",
        expression="signed_power(returns, 2)",
        fingerprint="fp-gap2-1",
    )
    experiment = CandidateExperiment(
        experiment_id="exp-gap2-1",
        candidate=candidate,
        hypothesis_id="hyp-gap2-1",
        metrics={"sharpe": 0.4, "turnover": 0.85, "fitness": 0.2},
        rejection_reasons=["HIGH_TURNOVER"],
    )

    state["experiments"] = [experiment.model_dump(mode="json")]
    state["current_hypothesis"] = hypothesis.model_dump(mode="json")
    state["reflection_directives"] = []
    state["diagnostic_culprits"] = []

    mock_llm_client = MagicMock()
    mock_llm_client.complete_json.return_value = SynthesisReflection(
        conclusion="Unconstrained denominator causes extreme weight concentration",
        confidence=0.88,
        evidence_summary="Extreme values observed in volatile periods",
        tags=["risk_mitigation"],
        next_actions=[
            "signed_power with unconstrained denominator causes weight concentration",
            "cap or winsorize unsystematic risk ratios",
        ],
    )
    generator = AlphaGenerator(client=mock_llm_client, catalog=default_catalog())

    output = _analyze(state, generator=generator)

    assert "reflection_directives" in output
    assert "diagnostic_culprits" in output
    directives = output["reflection_directives"]
    assert (
        "Compare observed metrics with active policy thresholds and document the measured trade-offs."
        in directives
    )
    assert not any("signed_power" in directive for directive in directives)
    assert not any("winsorize" in directive for directive in directives)


def test_expression_agent_forwards_reflection_directives_and_culprits() -> None:
    """Test that _expression_agent passes reflection_directives and diagnostic_culprits to generator."""
    state = initial_state(run_id="run-expr-gap2-test")
    claim = ResearchClaim(
        claim_id="claim-1",
        text="Volume shock precedes mean reversion in price.",
        source_ids=["src-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-expr-test",
        hypothesis="Momentum reversal",
        source_manifest=["src-1"],
        claims=[claim],
        created_at=utc_now(),
    ).model_dump(mode="json")

    directives = ["cap or winsorize unsystematic risk ratios"]
    culprits = ["signed_power without bound"]

    state["reflection_directives"] = directives
    state["diagnostic_culprits"] = culprits

    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(
        batch=MagicMock(
            candidates=[MagicMock(expression="rank(close)", candidate_id="cand-1")]
        ),
        prompt_hash="dummy-hash",
        prompt_model_version="dummy-v1",
        selected_prompt_fields=[],
    )

    node_fn = _expression_agent(generator=mock_generator)
    node_fn(state)

    assert mock_generator.generate.called
    call_kwargs = mock_generator.generate.call_args.kwargs
    assert call_kwargs.get("reflection_directives") == directives
    assert call_kwargs.get("diagnostic_culprits") == culprits


def test_expression_agent_falls_back_to_latest_finding_when_directives_empty() -> None:
    """Test that _expression_agent extracts directives and culprits from latest finding if state lists are empty."""
    state = initial_state(run_id="run-expr-fallback-test")
    claim = ResearchClaim(
        claim_id="claim-1",
        text="Volume shock precedes mean reversion in price.",
        source_ids=["src-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-expr-test",
        hypothesis="Momentum reversal",
        source_manifest=["src-1"],
        claims=[claim],
        created_at=utc_now(),
    ).model_dump(mode="json")

    finding = ResearchFinding(
        finding_id="find-fallback-1",
        hypothesis_id="hyp-1",
        conclusion="Need bounding",
        recommended_next_actions=["cap or winsorize unsystematic risk ratios"],
        failure_patterns=["signed_power unconstrained"],
    )
    state["findings"] = [finding.model_dump(mode="json")]
    state["reflection_directives"] = []
    state["diagnostic_culprits"] = []

    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(
        batch=MagicMock(
            candidates=[MagicMock(expression="rank(close)", candidate_id="cand-1")]
        ),
        prompt_hash="dummy-hash",
        prompt_model_version="dummy-v1",
        selected_prompt_fields=[],
    )

    node_fn = _expression_agent(generator=mock_generator)
    node_fn(state)

    assert mock_generator.generate.called
    call_kwargs = mock_generator.generate.call_args.kwargs
    assert call_kwargs.get("reflection_directives") == [
        "cap or winsorize unsystematic risk ratios"
    ]
    assert call_kwargs.get("diagnostic_culprits") == ["signed_power unconstrained"]


def test_planner_adapts_to_reflection_directives_and_culprits() -> None:
    """Test that ExperimentPlanner incorporates diagnostic_culprits and reflection_directives into mutation planning."""
    from brain_research.application.planner import ExperimentPlanner
    from brain_research.domain.models import ExperimentDecision

    catalog = default_catalog()
    planner = ExperimentPlanner(catalog=catalog)

    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-plan-gap2",
        statement="Momentum reversal with price ratio",
        rationale="Overbought prices revert to mean",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-plan-1",
        expression="signed_power(close, 2)",
        fingerprint="fp-plan-1",
    )
    experiment = CandidateExperiment(
        experiment_id="exp-plan-1",
        candidate=candidate,
        hypothesis_id="hyp-plan-gap2",
        metrics={"sharpe": 0.5, "turnover": 0.4, "fitness": 0.3},
        rejection_reasons=["SUB_CRITERIA_UNMET"],
    )

    culprits = [
        "signed_power with unconstrained denominator causes weight concentration"
    ]
    directives = ["cap or winsorize unsystematic risk ratios"]

    plan = planner.plan_next_experiment(
        hypothesis=hypothesis,
        prior_experiments=[experiment],
        decision=ExperimentDecision.MODIFY_HYPOTHESIS,
        base_expression="signed_power(close, 2)",
        diagnostic_culprits=culprits,
        reflection_directives=directives,
    )

    assert plan is not None
    # Weight concentration in culprits/directives selects the concentration directive
    assert plan.proposed_expression is None
    assert plan.parameters["failure_mode"] == "CONCENTRATED_WEIGHT"
