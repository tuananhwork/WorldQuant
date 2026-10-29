"""Division feedback states the denominator forms the validator actually accepts.

run35/run36: UNCONSTRAINED_DIVIDE was the leading invalid reason and syntax repair rescued
none of those proposals. The validator accepts only ``add(abs(d), c)``, ``max(d, c)`` with
``c > 0`` or a non-zero constant, but the preflight error and the repair hint recommended
cross-sectional normalization, which the validator rejects.
"""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
    SyntaxRepairResponse,
)

UNGUARDED = "group_neutralize(rank(divide(sales, rank(assets))), subindustry)"


def test_preflight_error_names_the_denominator_and_recommends_no_rejected_form() -> (
    None
):
    ok, errors = StrictAstPreflightValidator(default_catalog()).validate_expression(
        UNGUARDED
    )

    assert not ok
    message = errors[0]
    assert "rank(assets)" in message
    assert "normalization" not in message.lower()
    assert "add(abs(" in message and "max(" in message


def test_each_recommended_guard_form_passes_the_validator() -> None:
    validator = StrictAstPreflightValidator(default_catalog())

    for guarded in (
        "group_neutralize(rank(divide(sales, add(abs(rank(assets)), 0.01))), subindustry)",
        "group_neutralize(rank(divide(sales, max(rank(assets), 0.01))), subindustry)",
    ):
        assert validator.validate_expression(guarded)[0], guarded


class _Client:
    model_name = "fake"

    def __init__(self) -> None:
        self.repair_prompts: list[str] = []

    def complete_json(self, **kwargs: Any) -> Any:
        if kwargs["response_model"] is SyntaxRepairResponse:
            self.repair_prompts.append(str(kwargs["user"]))
            return SyntaxRepairResponse(expression=UNGUARDED)
        return AlphaRefinementResponse(
            refined_candidates=[RefinedAlphaCandidate(expression=UNGUARDED)]
        )


def test_syntax_repair_hint_matches_the_validator() -> None:
    client = _Client()
    agent = AlphaAgent(catalog=default_catalog(), client=client)
    parent = AlphaCandidate(
        candidate_id="p",
        expression="group_neutralize(rank(sales), subindustry)",
        fingerprint="fp-p",
    )

    agent.refine_candidate_with_llm(parent)

    assert client.repair_prompts
    prompt = client.repair_prompts[0]
    assert "percentile normalization" not in prompt
    assert "rank(assets)" in prompt


def test_quantile_alignment_error_names_the_offending_operands() -> None:
    # run38: two refinements lost all such proposals and repair rescued none; the message
    # did not say which add/subtract mixed rank space with a raw variable.
    expression = (
        "group_neutralize(subtract(multiply(sales, close), rank(assets)), subindustry)"
    )

    ok, errors = StrictAstPreflightValidator(default_catalog()).validate_expression(
        expression
    )

    assert not ok
    message = next(e for e in errors if "HETEROGENEOUS_QUANTILE_ALIGNMENT" in e)
    assert "multiply(sales,close)" in message.replace(" ", "")
    assert "rank(assets)" in message.replace(" ", "")
