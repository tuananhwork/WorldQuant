from __future__ import annotations

import json
from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.manager import ResearchOpportunityEngine
from brain_research.domain.alpha import (
    ExpressionCompiler,
    _extract_failed_checks_and_cues,
    default_catalog,
)
from brain_research.domain.models import (
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)


class MockTestLLMClient:
    def __init__(self) -> None:
        self.last_system_prompt = ""
        self.last_user_prompt = ""

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type[Any],
        temperature: float = 1.0,
        max_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
        strict_schema: bool = True,
    ) -> Any:
        self.last_system_prompt = system
        self.last_user_prompt = user
        if response_model == SynthesisReflectionDecision:
            return SynthesisReflectionDecision(
                economic_diagnosis="Mock diagnosis",
                chosen_decision=StrategicDecisionType.CONTINUE_HYPOTHESIS,
            )
        return response_model()


def test_brain_catalog_grouping_fields_property():
    # AC-1: BrainCatalog must expose grouping_fields property containing categorical group fields
    cat = default_catalog()
    assert hasattr(cat, "grouping_fields")
    group_fields = cat.grouping_fields
    assert isinstance(group_fields, list)
    assert "subindustry" in group_fields
    assert "sector" in group_fields
    assert "industry" in group_fields


def test_alpha_agent_injects_grouping_fields_into_available_catalog_context():
    # AC-2: available_catalog_context must provide grouping_fields to Modeler and Strategist
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockTestLLMClient()
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    cand = compiler.compile(
        candidate_id="c-test-1",
        expression="rank(close)",
        lineage=["seed"],
        hypothesis_id="hyp-1",
        version=1,
    )

    # 1. Check _build_refinement_prompt
    sys_prompt, user_prompt = agent._build_refinement_prompt(
        candidate=cand,
    )
    user_data = json.loads(user_prompt)
    assert "grouping_fields" in user_data["available_catalog_context"]
    assert "subindustry" in user_data["available_catalog_context"]["grouping_fields"]

    # 2. Check reflect_and_decide_strategy (Strategist)
    agent.reflect_and_decide_strategy(
        candidate=cand,
        experiments=[],
    )
    refl_user_data = json.loads(client.last_user_prompt)
    assert "grouping_fields" in refl_user_data["available_catalog_context"]
    assert "sector" in refl_user_data["available_catalog_context"]["grouping_fields"]

    # 3. Check refine_with_strategic_directive (Modeler)
    decision = SynthesisReflectionDecision(
        economic_diagnosis="Need subindustry grouping",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id="c-test-1",
        strategic_directives=[
            StrategicDirective(
                action="Neutralize on subindustry", intended_improvement="Concentration"
            )
        ],
    )
    agent.refine_with_strategic_directive(decision=decision, target_candidate=cand)
    refine_user_data = json.loads(client.last_user_prompt)
    assert "grouping_fields" in refine_user_data["available_catalog_context"]
    assert (
        "subindustry"
        in refine_user_data["available_catalog_context"]["grouping_fields"]
    )


def test_system_prompts_contain_fastexpr_grammar_standards():
    # AC-3: Modeler system prompt must contain explicit functional grammar and safe denominator standards
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=None, catalog=catalog)

    cand = compiler.compile(
        candidate_id="c-test-2",
        expression="rank(close)",
        lineage=["seed"],
        hypothesis_id="hyp-1",
        version=1,
    )

    sys_prompt, _ = agent._build_refinement_prompt(
        candidate=cand,
    )
    assert (
        "Functional Formulation" in sys_prompt
        or "functional operator" in sys_prompt.lower()
    )
    assert "Safe Denominator" in sys_prompt or "denominator" in sys_prompt.lower()
    assert "Grouping Field" in sys_prompt or "grouping_fields" in sys_prompt.lower()


def test_extract_failed_checks_and_cues_concentrated_weight_objective_diagnostic():
    # AC-4: Concentrated weight failure diagnostic must explain heavy tail distribution trade-offs
    scorecard = {"max_weight": 0.1656}
    rejection_reasons = ["CONCENTRATED_WEIGHT"]

    cues = _extract_failed_checks_and_cues(
        scorecard=scorecard, rejection_reasons=rejection_reasons
    )
    assert len(cues) == 1
    cue = cues[0]
    assert cue["check_name"] == "CONCENTRATED_WEIGHT"
    diag = cue["economic_diagnostic"]
    assert "tail" in diag.lower() or "distribution" in diag.lower()
    assert "uniform" in diag.lower() or "uniformization" in diag.lower()


def test_opportunity_engine_no_exchange_keywords_in_opportunities():
    # AC-5 (updated for Phase 1 refactor): discover_and_rank must not produce 'exchange'
    # as a target keyword. The old DYNAMIC_THEME_TEMPLATES has been replaced with
    # dataset-driven opportunity generation.
    engine = ResearchOpportunityEngine()
    assert not hasattr(engine, "DYNAMIC_THEME_TEMPLATES"), (
        "DYNAMIC_THEME_TEMPLATES must be removed (Phase 1 refactor)."
    )
    from brain_research.domain.cartography import FactorCartography
    from brain_research.domain.memory import ResearchMemory
    cartography = FactorCartography()
    memory = ResearchMemory()
    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    for opp in opps:
        keywords = [k.lower() for k in (opp.target_keywords or [])]
        assert "exchange" not in keywords, (
            f"Found 'exchange' in target_keywords for theme {opp.theme}: {keywords}"
        )


def test_multi_horizon_dynamics_guidance_present():
    # AC-6: Strategist prompt must include Multi-Horizon Signal Dynamics guidance
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    client = MockTestLLMClient()
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    cand = compiler.compile(
        candidate_id="c-test-3",
        expression="rank(close)",
        lineage=["seed"],
        hypothesis_id="hyp-1",
        version=1,
    )

    agent.reflect_and_decide_strategy(
        candidate=cand,
        experiments=[],
    )
    sys_refl = client.last_system_prompt
    assert "Multi-Horizon" in sys_refl or "multi-horizon" in sys_refl.lower()
