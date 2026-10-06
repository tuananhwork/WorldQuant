"""Unit tests for AlphaAgent prompt architecture, findings bridge, and grouping fields."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import (
    AlphaAgent,
    _curate_grouping_fields,
)
from brain_research.domain.alpha import (
    default_catalog,
)
from brain_research.domain.models import (
    AlphaCandidate,
    StrategicDecisionType,
    SynthesisReflectionDecision,
)


class MockLLMClient:
    """Mock LLM client recording prompts."""

    def __init__(self, response: Any = None) -> None:
        self.response = response
        self.last_system_prompt: str = ""
        self.last_user_prompt: str = ""

    def complete_json(
        self,
        system: str,
        user: str,
        response_model: type,
        temperature: float = 0.5,
    ) -> Any:
        self.last_system_prompt = system
        self.last_user_prompt = user
        if self.response is not None:
            return self.response
        return SynthesisReflectionDecision(
            chosen_decision=StrategicDecisionType.DEEP_REFINE,
            economic_diagnosis="Signal shows momentum but needs turnover control.",
            confidence_score=0.9,
            strategic_directives=[],
            forbidden_motifs=[],
            suggested_operator_pool=["ts_decay_linear"],
        )


def test_no_hardcoded_formula_examples_in_prompts() -> None:
    """Strict LLM prompt rules: no prescriptive formula examples (e.g. add(abs(denom), 0.001))."""
    mock_client = MockLLMClient()
    agent = AlphaAgent(client=mock_client)

    candidate = AlphaCandidate(
        candidate_id="cand-test-01",
        expression="divide(close, volume)",
        fingerprint="fp-test-01",
        lineage=["seed"],
    )
    simulation = {
        "candidate_id": "cand-test-01",
        "metrics": {
            "sharpe": 1.30,
            "fitness": 0.60,
            "turnover": 0.08,
            "margin": 0.0005,
        },
        "checks": [{"name": "FITNESS", "result": "FAIL"}],
    }
    evaluation = {
        "candidate_id": "cand-test-01",
        "passed": False,
        "rejection_reasons": ["FITNESS_LOW"],
    }

    # Trigger reflect_and_decide_strategy
    agent.reflect_and_decide_strategy(
        candidate=candidate,
        simulation=simulation,
        evaluation=evaluation,
    )
    sys_prompt = mock_client.last_system_prompt

    # Verify no hardcoded formula templates
    assert "add(abs(denom), 0.001)" not in sys_prompt
    assert "max(abs(denom), 0.001)" not in sys_prompt
    assert "add(abs(denom)" not in sys_prompt
    assert "max(abs(denom)" not in sys_prompt

    # Trigger refine_candidate_with_llm (which calls _build_refinement_prompt)
    agent.refine_candidate_with_llm(
        candidate=candidate,
        simulation=simulation,
        evaluation=evaluation,
        limit=1,
    )
    rem_sys_prompt = mock_client.last_system_prompt
    assert "add(abs(denom), 0.001)" not in rem_sys_prompt
    assert "max(abs(denom), 0.001)" not in rem_sys_prompt
    assert "max(abs(x), eps)" not in rem_sys_prompt
    assert (
        "Ensure scale denominators are bounded away from zero using dynamic scale metrics"
        in rem_sys_prompt
    )


def test_fitness_mathematical_mechanics_in_prompts() -> None:
    """Verify Fitness formula and 0.125 turnover floor explanation are present in prompts."""
    mock_client = MockLLMClient()
    agent = AlphaAgent(client=mock_client)

    candidate = AlphaCandidate(
        candidate_id="cand-fit-01",
        expression="rank(close)",
        fingerprint="fp-fit-01",
        lineage=["seed"],
    )
    simulation = {
        "candidate_id": "cand-fit-01",
        "metrics": {
            "sharpe": 1.40,
            "fitness": 0.55,
            "turnover": 0.05,
            "margin": 0.0008,
        },
    }

    agent.reflect_and_decide_strategy(
        candidate=candidate,
        simulation=simulation,
    )
    sys_prompt = mock_client.last_system_prompt

    # Check Fitness formula
    assert (
        "Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125))"
        in sys_prompt
    )
    assert "12.5%" in sys_prompt or "0.125" in sys_prompt
    assert "annualized returns" in sys_prompt.lower()


def test_reflect_and_decide_strategy_bridges_findings_to_strategist() -> None:
    """Verify 2-3 most recent findings from Analyze are injected into Strategist user prompt."""
    mock_client = MockLLMClient()
    agent = AlphaAgent(client=mock_client)

    candidate = AlphaCandidate(
        candidate_id="cand-findings-01",
        expression="rank(close)",
        fingerprint="fp-findings-01",
        lineage=["seed"],
    )
    findings = [
        {"finding_id": "f-1", "insight": "Old finding 1", "finding_type": "noise"},
        {"finding_id": "f-2", "insight": "Old finding 2", "finding_type": "decay"},
        {
            "finding_id": "f-3",
            "insight": "Guidance fields exhibit discrete quarterly step functions causing noise",
            "finding_type": "data_sparsity",
        },
        {
            "finding_id": "f-4",
            "insight": "Volume shocks decay rapidly within 2 days",
            "finding_type": "alpha_decay",
        },
    ]

    agent.reflect_and_decide_strategy(
        candidate=candidate,
        findings=findings,
    )
    user_payload = json.loads(mock_client.last_user_prompt)

    assert "recent_research_findings" in user_payload
    recent_findings = user_payload["recent_research_findings"]
    # Must contain 2-3 most recent findings (f-2, f-3, f-4)
    assert len(recent_findings) <= 3
    assert any("f-4" in str(rf.get("finding_id")) for rf in recent_findings)
    assert any("f-3" in str(rf.get("finding_id")) for rf in recent_findings)
    # Finding 1 is older and excluded
    assert not any("f-1" == rf.get("finding_id") for rf in recent_findings)

    # Check warning about sparse data in system prompt
    assert "Recent Research Findings" in mock_client.last_system_prompt


def test_curate_grouping_fields_limits_to_8_and_excludes_pv13_bloat() -> None:
    """Verify _curate_grouping_fields caps at 8 and filters out 130+ pv13_ fields."""
    # Construct a mock catalog with 140 fields, mostly pv13_
    pv13_fields = [f"pv13_field_{i}" for i in range(130)]
    group_fields = [
        "subindustry",
        "industry",
        "sector",
        "market",
        "exchange",
        "country",
        "extra_group_1",
        "extra_group_2",
        "extra_group_3",
        *pv13_fields,
    ]

    mock_catalog = MagicMock()
    mock_catalog.grouping_fields = group_fields

    curated = _curate_grouping_fields(mock_catalog, max_fields=8)
    assert len(curated) <= 8
    assert "subindustry" in curated
    assert "industry" in curated
    assert "sector" in curated
    # Must NOT contain pv13 fields
    assert not any(f.startswith("pv13_") for f in curated)


def test_reflect_and_decide_strategy_injects_curated_grouping_fields() -> None:
    """Verify available_catalog_context in Strategist has curated grouping_fields (<= 8)."""
    mock_client = MockLLMClient()
    agent = AlphaAgent(client=mock_client)

    mock_catalog = default_catalog()
    candidate = AlphaCandidate(
        candidate_id="cand-grp-01",
        expression="group_rank(close, subindustry)",
        fingerprint="fp-grp-01",
        lineage=["seed"],
    )

    agent.reflect_and_decide_strategy(
        candidate=candidate,
        catalog=mock_catalog,
    )
    user_payload = json.loads(mock_client.last_user_prompt)
    grouping_fields = user_payload["available_catalog_context"]["grouping_fields"]

    assert isinstance(grouping_fields, list)
    assert len(grouping_fields) <= 8
    assert "subindustry" in grouping_fields


def test_refine_with_strategic_directive_prompts() -> None:
    """Verify Modeler prompt adheres to prompt rules and contains Fitness mechanics."""
    mock_client = MockLLMClient()
    agent = AlphaAgent(client=mock_client)

    candidate = AlphaCandidate(
        candidate_id="cand-strat-01",
        expression="divide(close, add(abs(volume), 1))",
        fingerprint="fp-strat-01",
        lineage=["seed"],
    )
    decision = SynthesisReflectionDecision(
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        economic_diagnosis="High conviction anomaly with turnover drag.",
        confidence_score=0.88,
        strategic_directives=[],
        forbidden_motifs=["rank(rank(...))"],
        suggested_operator_pool=["ts_decay_linear"],
    )

    agent.refine_with_strategic_directive(
        decision=decision,
        target_candidate=candidate,
        limit=1,
    )
    sys_prompt = mock_client.last_system_prompt
    user_payload = json.loads(mock_client.last_user_prompt)

    # Prompt rules check
    assert "add(abs(denom), 0.001)" not in sys_prompt
    assert "max(abs(denom), 0.001)" not in sys_prompt
    assert "max(abs(x), eps)" not in sys_prompt
    assert (
        "Ensure scale denominators are bounded away from zero using dynamic scale metrics"
        in sys_prompt
    )

    # Fitness mechanics
    assert (
        "Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125))"
        in sys_prompt
    )
    assert "annualized returns" in sys_prompt.lower()

    # Curated grouping fields (<= 8)
    grouping_fields = user_payload["available_catalog_context"]["grouping_fields"]
    assert len(grouping_fields) <= 8
