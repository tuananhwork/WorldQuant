"""Semantic invariants of the LLM prompt layer (LLM_PROMPT_RULES / LLM_SCHEMA_RULES).

These tests exercise public builders and the transport; they do not match prompt prose.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from brain_research.application.generation.feedback import lint_prompt_compliance
from brain_research.config import Settings
from brain_research.domain import expression_limits as limits
from brain_research.llm_contracts.cartography.prompts import CARTOGRAPHY_SYSTEM_PROMPT
from brain_research.llm_contracts.constraints import (
    ExpressionConstraints,
    PolicyRequirements,
    render_expression_constraints,
    render_policy_requirements,
)
from brain_research.llm_contracts.generation.prompts import (
    GENERATION_SYSTEM_PROMPT,
    build_generation_system_prompt,
)
from brain_research.llm_contracts.generation.schemas import AlphaGenerationInput
from brain_research.llm_contracts.hypothesis.prompts import HYPOTHESIS_SYSTEM_PROMPT
from brain_research.llm_contracts.refinement.prompts import (
    REFINEMENT_SYSTEM_PROMPT,
    SYNTAX_REPAIR_SYSTEM_PROMPT,
    build_refinement_system_prompt,
)
from brain_research.llm_contracts.strategist.prompts import (
    STRATEGIST_SYSTEM_PROMPT,
    build_strategist_system_prompt,
)
from brain_research.llm_contracts.synthesis.prompts import (
    FINDING_REFLECTION_SYSTEM_PROMPT,
    RESEARCH_SYNTHESIS_SYSTEM_PROMPT,
    build_finding_reflection_user_prompt,
)
from brain_research.llm_contracts.synthesis.schemas import (
    FindingReflectionInput,
    PriorFindingSummary,
)

STATIC_PROMPTS = {
    "generation": GENERATION_SYSTEM_PROMPT,
    "refinement": REFINEMENT_SYSTEM_PROMPT,
    "syntax_repair": SYNTAX_REPAIR_SYSTEM_PROMPT,
    "strategist": STRATEGIST_SYSTEM_PROMPT,
    "hypothesis": HYPOTHESIS_SYSTEM_PROMPT,
    "cartography": CARTOGRAPHY_SYSTEM_PROMPT,
    "reflection": FINDING_REFLECTION_SYSTEM_PROMPT,
    "research_idea": RESEARCH_SYNTHESIS_SYSTEM_PROMPT,
}


@pytest.mark.parametrize("name", sorted(STATIC_PROMPTS))
def test_static_prompts_are_lint_clean_and_ascii(name: str) -> None:
    prompt = STATIC_PROMPTS[name]
    assert lint_prompt_compliance(prompt) == []
    assert prompt.isascii()


def test_structural_limits_in_prompts_come_from_validator_constants() -> None:
    rendered = render_expression_constraints()
    for value in (
        limits.MAX_AST_DEPTH,
        limits.MAX_GROUP_OPERATOR_NESTING,
        limits.MAX_RANK_NESTING,
        limits.MAX_PARALLEL_RANKS,
        limits.MAX_RAW_ADD_OPERATORS,
        limits.NUMERIC_LITERAL_BOUND,
    ):
        assert str(value) in rendered
    custom = ExpressionConstraints(max_ast_depth=7)
    assert "AST depth <= 7" in render_expression_constraints(custom)
    assert "AST depth <= 7" in build_refinement_system_prompt(None, custom)


def test_validators_default_to_the_prompt_limits() -> None:
    from brain_research.application.ast_validator import (
        check_group_operator_nesting,
        check_rank_hygiene,
    )
    from brain_research.domain.ast.ast_metric_space import check_add_accumulation

    deep = "group_rank(group_rank(group_rank(close, sector), sector), sector)"
    assert check_group_operator_nesting(deep)[0] is True
    nested_rank = "rank(rank(rank(close)))"
    assert limits.MAX_RANK_NESTING == 2
    assert check_rank_hygiene(nested_rank)[0] is True
    adds = "add(add(add(close, open), high), low)"
    assert limits.MAX_RAW_ADD_OPERATORS == 2
    assert check_add_accumulation(adds)[0] is True


def test_policy_thresholds_are_rendered_dynamically_and_never_invented() -> None:
    policy = PolicyRequirements(min_sharpe=1.9, max_turnover=0.45)
    prompt = build_strategist_system_prompt(_strategist_input(policy))
    assert "Sharpe >= 1.9" in prompt
    assert "Turnover <= 0.45" in prompt
    empty = render_policy_requirements(None)
    assert "do not assume fixed metric targets" in empty
    assert not re.search(r"(Sharpe|Fitness)\s*>=\s*\d", empty)
    assert f"max(Turnover, {limits.FITNESS_TURNOVER_FLOOR:g})" in empty


def _strategist_input(policy: PolicyRequirements | None) -> Any:
    from brain_research.llm_contracts.strategist.schemas import StrategistInput

    return StrategistInput(candidate_id="c", expression="close", policy=policy)


def test_generation_prompt_carries_policy_catalog_metadata_and_context() -> None:
    payload = AlphaGenerationInput(
        hypothesis_statement="h",
        policy=PolicyRequirements(min_fitness=1.2),
        operator_categories=["Arithmetic"],
        field_categories=["FUNDAMENTAL"],
        research_context="PAPER MECHANISM CONTEXT",
        max_candidates=3,
    )
    prompt = build_generation_system_prompt(payload)
    assert "Fitness >= 1.2" in prompt
    assert "Arithmetic" in prompt and "FUNDAMENTAL" in prompt
    assert "PAPER MECHANISM CONTEXT" in prompt
    assert "1 to 3" in prompt
    assert lint_prompt_compliance(prompt) == []


def test_generation_prompt_schema_contract_matches_output_model() -> None:
    from brain_research.llm_contracts.generation.schemas import GeneratedAlphaBatch

    properties = GeneratedAlphaBatch.model_json_schema()["properties"]
    for key in ("hypothesis", "candidates"):
        assert key in properties
        assert f"'{key}'" in GENERATION_SYSTEM_PROMPT


def test_reflection_context_reaches_the_prompt_without_formula_leakage() -> None:
    payload = FindingReflectionInput(
        hypothesis_id="hyp-1",
        hypothesis_statement="Delayed reaction",
        hypothesis_rationale="Slow information diffusion",
        experiments=[
            {
                "experiment_id": "e1",
                "expression": "rank(close)",
                "metrics": {"sharpe": 0.5, "turnover": 0.8},
            }
        ],
        policy=PolicyRequirements(min_sharpe=1.4),
        stability_flag="DECAYING",
        prior_findings=[
            PriorFindingSummary(
                finding_id="f1",
                conclusion="Turnover dominated. Use rank(foo) to repair it.",
                failure_mode="HIGH_TURNOVER",
            )
        ],
    )
    data = json.loads(
        build_finding_reflection_user_prompt(payload)
        .split("for:\n", 1)[1]
        .rsplit("\n\nProvide", 1)[0]
    )
    assert data["hypothesis_rationale"] == "Slow information diffusion"
    assert data["evaluation_policy"] == {"min_sharpe": 1.4}
    assert data["stability_flag"] == "DECAYING"
    assert data["experiments_summary"][0]["turnover"] == 0.8
    finding = data["prior_findings"][0]
    assert finding["failure_mode"] == "HIGH_TURNOVER"
    assert "rank(foo)" not in finding["conclusion"]
    assert "Turnover dominated" in finding["conclusion"]


class _Echo(BaseModel):
    answer: str


def _client_with_transport(
    captured: list[dict[str, Any]], *, reject_schema: bool
) -> Any:
    from brain_research.application.llm import OpenAICompatibleClient

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        if reject_schema and body["response_format"]["type"] == "json_schema":
            return httpx.Response(400, json={"error": "unsupported"})
        return httpx.Response(
            200,
            json={
                "id": "r",
                "choices": [
                    {
                        "message": {"role": "assistant", "content": '{"answer": "ok"}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    client = OpenAICompatibleClient(Settings())
    client._client = httpx.Client(
        base_url="http://llm.test", transport=httpx.MockTransport(handler)
    )
    return client


def test_json_object_mode_delivers_the_schema_in_the_system_prompt() -> None:
    captured: list[dict[str, Any]] = []
    client = _client_with_transport(captured, reject_schema=False)
    client.complete_json(
        system="SYS", user="U", response_model=_Echo, strict_schema=False
    )
    body = captured[0]
    assert body["response_format"] == {"type": "json_object"}
    system = body["messages"][0]["content"]
    assert system.startswith("SYS")
    assert '"answer"' in system


def test_schema_fallback_after_provider_rejection_also_delivers_the_schema() -> None:
    captured: list[dict[str, Any]] = []
    client = _client_with_transport(captured, reject_schema=True)
    result = client.complete_json(system="SYS", user="U", response_model=_Echo)
    assert result.answer == "ok"
    strict_body, fallback_body = captured[0], captured[1]
    assert strict_body["response_format"]["type"] == "json_schema"
    assert '"answer"' not in strict_body["messages"][0]["content"]
    assert fallback_body["response_format"] == {"type": "json_object"}
    assert '"answer"' in fallback_body["messages"][0]["content"]
