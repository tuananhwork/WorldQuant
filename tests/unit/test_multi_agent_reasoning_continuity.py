"""Unit tests for multi-agent closed-loop memory and reasoning continuity."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import (
    GraphStateModel,
    initial_state,
)
from brain_research.graph.nodes.evaluation_nodes import _analyze
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent


def test_graph_state_model_serialization_deserialization_with_excluded_field_names() -> (
    None
):
    """Test GraphStateModel serialization/deserialization with excluded_field_names."""
    # 1. Direct instantiation with excluded_field_names
    state_model = GraphStateModel(
        run_id="run-continuity-test",
        excluded_field_names=["ebit", "sales", "debt"],
    )
    assert state_model.excluded_field_names == ["ebit", "sales", "debt"]

    # 2. Serialize to state dict
    state_dict = state_model.to_state()
    assert "excluded_field_names" in state_dict
    assert state_dict["excluded_field_names"] == ["ebit", "sales", "debt"]

    # 3. Deserialize back to GraphStateModel
    restored = GraphStateModel.from_state(state_dict)
    assert restored.excluded_field_names == ["ebit", "sales", "debt"]

    # 4. Legacy checkpoint without excluded_field_names defaults safely to empty list
    legacy_dict = {
        "run_id": "run-legacy-1",
        "candidate": AlphaCandidate(
            candidate_id="cand-leg",
            expression="rank(close)",
            fingerprint="fp-leg",
        ).model_dump(mode="json"),
    }
    legacy_model = GraphStateModel.from_state(legacy_dict)
    assert legacy_model.excluded_field_names == []


def test_analyze_uses_safe_directives_when_llm_actions_are_empty() -> None:
    """Test that _analyze uses objective policy feedback instead of formula advice."""
    state = initial_state(run_id="run-analyze-empty-actions")

    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-empty-act-1",
        statement="Momentum reversal using fundamental metrics",
        rationale="Outlier fundamental metrics show mean reversion",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-empty-act-1",
        expression="zscore(ebit)",
        fingerprint="fp-empty-act-1",
    )
    experiment = CandidateExperiment(
        experiment_id="exp-empty-act-1",
        candidate=candidate,
        hypothesis_id="hyp-empty-act-1",
        metrics={"sharpe": -0.65, "turnover": 0.40, "fitness": 0.10},
        rejection_reasons=["LOW_SHARPE"],
        passed=False,
    )

    state["experiments"] = [experiment.model_dump(mode="json")]
    state["current_hypothesis"] = hypothesis.model_dump(mode="json")
    state["reflection_directives"] = []
    state["diagnostic_culprits"] = []

    mock_llm = MagicMock()
    mock_llm.complete_json.return_value = MagicMock(
        conclusion="EBIT has severe concentrated weight outlier risk. Recommend normalizing ebit by assets before testing.",
        confidence=0.85,
        evidence_summary="Extreme values observed across large cap assets.",
        tags=["risk_mitigation"],
        next_actions=[],  # Empty next_actions from LLM
    )
    generator = AlphaGenerator(client=mock_llm, catalog=default_catalog())

    output = _analyze(state, generator=generator)

    assert "reflection_directives" in output
    directives = output["reflection_directives"]
    # LLM prose is not forwarded as a directive; use objective policy feedback.
    assert (
        "Compare observed metrics with active policy thresholds and document the measured trade-offs."
        in directives
    )
    assert not any("normalizing ebit" in directive.lower() for directive in directives)
    assert not any("outlier risk" in directive.lower() for directive in directives)


def test_analyze_identifies_and_adds_offending_fields_upon_concentrated_weight() -> (
    None
):
    """Test _analyze identifies and adds offending fields to excluded_field_names upon CONCENTRATED_WEIGHT."""
    state = initial_state(run_id="run-analyze-concentrated-weight")

    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-conc-1",
        statement="Operating profitability signal",
        rationale="Firms with high raw operating profit outperform",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-conc-1",
        expression="zscore(ebit)",
        fingerprint="fp-conc-1",
    )
    experiment = CandidateExperiment(
        experiment_id="exp-conc-1",
        candidate=candidate,
        hypothesis_id="hyp-conc-1",
        metrics={"sharpe": 0.20, "turnover": 0.35, "fitness": 0.15},
        rejection_reasons=["CONCENTRATED_WEIGHT"],
        passed=False,
    )

    state["candidate"] = candidate.model_dump(mode="json")
    state["experiments"] = [experiment.model_dump(mode="json")]
    state["current_hypothesis"] = hypothesis.model_dump(mode="json")
    state["excluded_field_names"] = ["prior_bad_field"]
    state["diagnostic_culprits"] = []

    mock_llm = MagicMock()
    mock_llm.complete_json.return_value = MagicMock(
        conclusion="Severe concentration caused by raw unnormalized ebit",
        confidence=0.90,
        evidence_summary="Single asset weight exceeded concentration limit",
        tags=["ebit"],
        next_actions=["Normalize raw fundamental measures by scale denominator"],
    )
    generator = AlphaGenerator(client=mock_llm, catalog=default_catalog())

    output = _analyze(state, generator=generator)

    assert "excluded_field_names" in output
    assert "diagnostic_culprits" in output
    # 'ebit' is extracted from tags and expression tokens as a soft culprit only
    # ([POLICY:SOFT_CULPRITS]): one failed experiment does not hard-exclude a field.
    assert "ebit" in output["diagnostic_culprits"]
    assert "ebit" not in output["excluded_field_names"]
    # Prior excluded field names must be preserved
    assert "prior_bad_field" in output["excluded_field_names"]


def test_analyze_identifies_offending_fields_upon_negative_drift_and_culprit() -> None:
    """A severe negative drift (Sharpe <= -0.50) is diagnosed as inverse predictability, not a bad field."""
    state = initial_state(run_id="run-analyze-negative-drift")

    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-drift-1",
        statement="Revenue growth factor",
        rationale="Sales momentum signal",
    )
    candidate = AlphaCandidate(
        candidate_id="cand-drift-1",
        expression="rank(sales)",
        fingerprint="fp-drift-1",
    )
    experiment = CandidateExperiment(
        experiment_id="exp-drift-1",
        candidate=candidate,
        hypothesis_id="hyp-drift-1",
        metrics={"sharpe": -0.80, "turnover": 0.45, "fitness": -0.30},
        rejection_reasons=["LOW_SHARPE"],
        passed=False,
    )

    state["candidate"] = candidate.model_dump(mode="json")
    state["experiments"] = [experiment.model_dump(mode="json")]
    state["current_hypothesis"] = hypothesis.model_dump(mode="json")
    state["excluded_field_names"] = []

    mock_llm = MagicMock()
    mock_llm.complete_json.return_value = MagicMock(
        conclusion="Negative drift driven by unnormalized sales",
        confidence=0.85,
        evidence_summary="Sharpe was severely negative at -0.80",
        tags=["sales"],
        next_actions=["Scale sales by total assets or market cap"],
    )
    generator = AlphaGenerator(client=mock_llm, catalog=default_catalog())

    output = _analyze(state, generator=generator)

    assert "excluded_field_names" in output
    # A strongly negative Sharpe is a polarity question (ADR-219): the diagnosis names the
    # inverse predictability and the field is neither excluded nor blamed.
    assert "STRONG_INVERSE_PREDICTABILITY" in output["diagnostic_culprits"]
    assert "sales" not in output["diagnostic_culprits"]
    assert "sales" not in output["excluded_field_names"]


def test_hypothesis_agent_defaults_to_top3000() -> None:
    """Test _hypothesis_agent defaults target_universe to TOP3000 when no universe is specified."""
    state = initial_state(run_id="run-hyp-top3000-default")

    # Clear simulation settings universe and research_goal
    state["simulation_settings"] = {}
    state["research_goal"] = None

    claim = ResearchClaim(
        claim_id="claim-top3000-1",
        text="Cash flow yield exhibits persistent predictive power in cross-sectional equity returns.",
        source_ids=["src-top3000-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-top3000-1",
        hypothesis="Cash flow yield predictive power",
        source_manifest=["src-top3000-1"],
        claims=[claim],
        created_at=utc_now(),
    )
    state["research_packet"] = packet.model_dump(mode="json")

    mock_llm_client = MagicMock()
    mock_llm_client.complete_json.return_value = {
        "statement": "Firms with higher cash flow yield outperform over multi-week horizons.",
        "mechanism": "Market underreacts to operating cash flow disclosures relative to accruals.",
        "expected_direction": "POSITIVE",
        "horizon": {"value": 20, "unit": "days"},
        "conditioning": ["liquid equities"],
        "falsification_criteria": [
            {
                "metric": "sharpe",
                "operator": "<",
                "threshold": 1.25,
                "window": "in_sample",
            }
        ],
        "target_categories": ["FUNDAMENTAL"],
        "target_field_keywords": ["cashflow_op", "assets"],
    }

    output = _hypothesis_agent(state, llm_client=mock_llm_client)

    assert "hypothesis_card" in output
    assert output["hypothesis_card"]["target_universe"] == "TOP3000"


def test_expression_agent_forwards_excluded_fields_and_negative_constraints() -> None:
    """Test that _expression_agent passes excluded_field_names and negative_constraints to generator."""
    state = initial_state(run_id="run-expr-forward-test")
    claim = ResearchClaim(
        claim_id="claim-expr-1",
        text="Volume shock precedes mean reversion in price.",
        source_ids=["src-1"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-expr-test-2",
        hypothesis="Volume mean reversion",
        source_manifest=["src-1"],
        claims=[claim],
        created_at=utc_now(),
    ).model_dump(mode="json")

    directives = ["normalize raw measures by scale denominator"]
    culprits = ["ebit"]
    excluded_fields = ["ebit", "sales"]

    state["reflection_directives"] = directives
    state["diagnostic_culprits"] = culprits
    state["excluded_field_names"] = excluded_fields

    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                expression="rank(close)",
                candidate_id="cand-1",
                fingerprint="fp-1",
            )
        ],
        prompt_hash="dummy-hash",
        prompt_model_version="dummy-v1",
        selected_prompt_fields=[],
        rejected_expressions=[],
        usage={},
    )

    node_fn = _expression_agent(generator=mock_generator)
    out = node_fn(state)

    assert mock_generator.generate.called
    call_kwargs = mock_generator.generate.call_args.kwargs
    assert call_kwargs.get("excluded_field_names") == excluded_fields
    assert call_kwargs.get("negative_constraints") == directives
    # Preserve excluded_field_names in output state
    assert out.get("excluded_field_names") == excluded_fields


def test_expression_agent_with_alpha_agent_forwards_excluded_fields() -> None:
    """Test that _expression_agent with alpha_agent passes excluded_field_names and negative_constraints."""
    state = initial_state(run_id="run-expr-alpha-agent-test")
    claim = ResearchClaim(
        claim_id="claim-expr-2",
        text="Volume shock precedes mean reversion in price.",
        source_ids=["src-2"],
        as_of=utc_now(),
        leakage_checked=True,
    )
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-expr-test-3",
        hypothesis="Volume mean reversion",
        source_manifest=["src-2"],
        claims=[claim],
        created_at=utc_now(),
    ).model_dump(mode="json")

    directives = ["normalize fundamental scale fields"]
    excluded_fields = ["ebit", "capex"]

    state["reflection_directives"] = directives
    state["excluded_field_names"] = excluded_fields

    mock_alpha_agent = MagicMock(spec=AlphaAgent)
    mock_alpha_agent.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                expression="rank(close)",
                candidate_id="cand-2",
                fingerprint="fp-2",
            )
        ],
        prompt_hash="dummy-hash",
        prompt_model_version="dummy-v1",
        selected_prompt_fields=[],
        rejected_expressions=[],
        usage={},
    )

    node_fn = _expression_agent(generator=None, alpha_agent=mock_alpha_agent)
    out = node_fn(state)

    assert mock_alpha_agent.generate.called
    call_kwargs = mock_alpha_agent.generate.call_args.kwargs
    assert call_kwargs.get("excluded_field_names") == excluded_fields
    assert call_kwargs.get("negative_constraints") == directives
    assert out.get("excluded_field_names") == excluded_fields


def test_hypothesis_formulation_coerces_string_criteria_and_assumptions() -> None:
    """Test that HypothesisFormulation coerces comma-separated and single string values to list[str]."""
    from brain_research.llm_contracts.hypothesis import HypothesisFormulation

    data = {
        "title": "Short Squeeze Liquidity Anomaly",
        "statement": "In the US TOP3000 universe, short squeeze signals predict 5-day reversion.",
        "rationale": "High borrow cost and illiquidity induce mean reversion.",
        "mechanism": "Dual economic forces of informed shorting vs liquidity constraints.",
        "expected_direction": "positive",
        "holding_horizon_days": 5,
        "falsification_criteria": "sharpe < 1.25, turnover > 0.4",
        "assumptions": "Relative bid-ask spread serves as a proxy for execution friction.",
        "target_proxies": "sentiment_score, bid_ask_spread",
        "target_categories": "News, Price Volume",
    }

    formulation = HypothesisFormulation.model_validate(data)
    assert formulation.falsification_criteria == ["sharpe < 1.25", "turnover > 0.4"]
    assert formulation.assumptions == [
        "Relative bid-ask spread serves as a proxy for execution friction."
    ]
    assert formulation.target_proxies == ["sentiment_score", "bid_ask_spread"]
    assert formulation.target_categories == ["News", "Price Volume"]


def test_planner_high_turnover_issues_smoothing_directive_without_expression() -> None:
    """HIGH_TURNOVER yields a SMOOTHING directive; the planner never synthesizes operators."""
    from brain_research.application.planner import ExperimentPlanner
    from brain_research.domain.models import (
        CandidateExperiment,
        ExperimentType,
    )

    planner = ExperimentPlanner(catalog=default_catalog())
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-smooth-1",
        goal_id="goal-1",
        title="News Sentiment",
        statement="News sentiment drives returns",
        supporting_claim_ids=["claim-smooth-1"],
    )
    cand = AlphaCandidate(
        candidate_id="cand-high-turnover",
        expression="group_neutralize(ts_decay_linear(multiply(close, volume), 5), subindustry)",
        fingerprint="fp-high-turnover",
    )
    prior_exp = CandidateExperiment(
        experiment_id="exp-high-turnover",
        hypothesis_id="hyp-smooth-1",
        candidate=cand,
        simulation=None,
        passed=False,
        metrics={"sharpe": 0.5, "turnover": 0.85, "fitness": 0.3},
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
    )

    plan = planner.plan_next_experiment(
        hypothesis=hypothesis,
        prior_experiments=[prior_exp],
        base_expression=cand.expression,
    )

    assert plan.experiment_type == ExperimentType.SMOOTHING
    assert plan.proposed_expression is None
