"""TDD Test Suite for ADR-212: Pure LLM Sovereignty, Diagnostic Reprompt, and Fail-Closed Pipeline."""

from __future__ import annotations

from typing import Any

from brain_research.agents.alpha.modeler import RefinementService
from brain_research.domain.ast.stabilizers import ExpressionStabilizer
from brain_research.domain.models import AlphaRefinementResponse, RefinedAlphaCandidate
from brain_research.llm_contracts.generation.prompts import GENERATION_SYSTEM_PROMPT
from brain_research.llm_contracts.generation.schemas import (
    AlphaGenerationInput,
    GeneratedAlphaBatch,
)
from brain_research.llm_contracts.generation.task import AlphaGenerationTask
from brain_research.llm_contracts.refinement.prompts import REFINEMENT_SYSTEM_PROMPT
from brain_research.llm_contracts.refinement.schemas import RefinementInput


def test_validate_and_diagnose_preserves_expression_without_mutation() -> None:
    """Verify ExpressionStabilizer.validate_and_diagnose inspects invariants without mutating AST."""
    stabilizer = ExpressionStabilizer()
    raw_expr = "divide(close, vwap)"

    res = stabilizer.validate_and_diagnose(raw_expr)

    assert res.was_modified is False
    assert res.expression == raw_expr
    assert res.is_valid is False
    assert any("UNCONSTRAINED_DIVIDE" in d for d in res.modifications)


def test_validate_and_diagnose_accepts_bounded_pure_llm_expression() -> None:
    """Verify a clean, mathematically bounded LLM expression passes validate_and_diagnose untouched."""
    stabilizer = ExpressionStabilizer()
    clean_expr = "group_neutralize(divide(ts_delta(close, 5), max(rank(vwap), 0.01)), subindustry)"

    res = stabilizer.validate_and_diagnose(clean_expr)

    assert res.was_modified is False
    assert res.expression == clean_expr
    assert res.is_valid is True
    assert len(res.modifications) == 0


def test_generation_task_reprompts_on_unconstrained_divide_for_llm_self_correction() -> (
    None
):
    """Verify AlphaGenerationTask.execute_with_reprompt catches unconstrained divide and lets LLM self-correct."""
    calls: list[str] = []

    class FakeClient:
        def complete_json(
            self, *, system: str, user: str, response_model: Any, **kwargs: Any
        ) -> Any:
            calls.append(user)
            if len(calls) == 1:
                # Attempt 1: Valid syntax, but unconstrained denominator 'vwap'
                return GeneratedAlphaBatch(
                    hypothesis="Liquidity scaled momentum",
                    expressions=["divide(ts_delta(close, 5), vwap)"],
                )
            # Attempt 2: LLM self-corrects after receiving diagnostic reprompt
            return GeneratedAlphaBatch(
                hypothesis="Liquidity scaled momentum",
                expressions=["divide(ts_delta(close, 5), rank(vwap))"],
            )

    task = AlphaGenerationTask()
    payload = AlphaGenerationInput(
        hypothesis_statement="Liquidity scaled momentum",
        candidate_fields=["close", "vwap"],
        allowed_operators=["divide", "ts_delta", "rank"],
        grouping_fields=["subindustry"],
    )

    from brain_research.domain.alpha import ExpressionCompiler, default_catalog

    compiler = ExpressionCompiler(default_catalog())
    batch = task.execute_with_reprompt(
        FakeClient(),
        payload,
        compiler=compiler,
        max_reprompt_attempts=2,
    )

    assert len(calls) == 2
    assert "UNCONSTRAINED_DIVIDE" in calls[1]
    assert batch.expressions == ["divide(ts_delta(close, 5), rank(vwap))"]


def test_refinement_service_never_mechanically_mutates_llm_expression() -> None:
    """Verify RefinementService preserves LLM formula sovereignty and does not inject mechanical wrappers."""

    class FakeRefinementClient:
        def complete_json(self, **kwargs: Any) -> AlphaRefinementResponse:
            return AlphaRefinementResponse(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="group_neutralize(divide(ts_delta(close, 10), max(rank(volume), 0.01)), subindustry)",
                        rationale="Rank denominator has an explicit positive floor",
                    )
                ],
            )

    service = RefinementService(client=FakeRefinementClient())
    payload = RefinementInput(
        directive="DEEP_REFINE",
        candidate_id="cand-01",
        expression="ts_delta(close, 10)",
        hypothesis_id="hyp-01",
    )

    candidates = service.refine(payload)

    assert len(candidates) == 1
    # Must NOT wrap outer rank(...) around divide(...) or inject add(abs(...), 0.001)
    assert (
        candidates[0].expression
        == "group_neutralize(divide(ts_delta(close,10),max(rank(volume),0.01)),subindustry)"
    )
    assert "rank(divide(" not in candidates[0].expression
    assert "0.001" not in candidates[0].expression


def test_prompts_adhere_to_pure_english_zero_sample_alpha_rules() -> None:
    """Verify generation and refinement system prompts contain no hardcoded sample formulas."""
    forbidden_samples = [
        "divide(actual_eps",
        "add(rank_A, rank_B)",
        "ts_delay(field, 252)",
        "ts_delay(metric, 252)",
        "ts_decay_linear(expr, 15 to 22)",
        "max(abs(denom)",
    ]
    for sample in forbidden_samples:
        assert sample not in GENERATION_SYSTEM_PROMPT, (
            f"Found forbidden sample '{sample}' in GENERATION_SYSTEM_PROMPT"
        )
        assert sample not in REFINEMENT_SYSTEM_PROMPT, (
            f"Found forbidden sample '{sample}' in REFINEMENT_SYSTEM_PROMPT"
        )
