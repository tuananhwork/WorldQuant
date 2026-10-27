"""Alpha Generation Task Implementation."""

from __future__ import annotations

from typing import Any

from brain_research.llm_contracts.base import BaseLLMTask, LLMClientProtocol
from brain_research.llm_contracts.generation.prompts import (
    build_generation_system_prompt,
    build_generation_user_prompt,
)
from brain_research.llm_contracts.generation.schemas import (
    AlphaGenerationInput,
    GeneratedAlphaBatch,
)


def _preflight_batch(
    batch: GeneratedAlphaBatch, compiler: Any
) -> tuple[int, list[str]]:
    """Count expressions passing AST invariants and collect diagnostics for the rest."""
    from brain_research.domain.ast.ast_metric_space import check_add_accumulation
    from brain_research.domain.ast.stabilizers import ExpressionStabilizer

    stabilizer = ExpressionStabilizer(getattr(compiler, "catalog", None))
    valid_count = 0
    batch_diagnostics: list[str] = []
    for e in getattr(batch, "expressions", []) or []:
        expr_str = str(e)
        comp_val = compiler.validate(expr_str)
        if not comp_val.valid:
            err_detail = "; ".join(getattr(comp_val, "errors", []) or [])
            batch_diagnostics.append(
                f"{expr_str} -> INVALID_SYNTAX"
                + (f": {err_detail}" if err_detail else "")
            )
            continue
        # [GUARD:PURE_LLM] Inspect invariants without mutating the LLM expression
        diag_res = stabilizer.validate_and_diagnose(expr_str)
        has_add_trap, add_err = check_add_accumulation(expr_str)
        if diag_res.is_valid and not has_add_trap:
            valid_count += 1
        else:
            reasons_list = list(diag_res.modifications)
            if has_add_trap and add_err:
                reasons_list.append(add_err)
            batch_diagnostics.append(f"{expr_str} -> " + "; ".join(reasons_list))
    return valid_count, batch_diagnostics


class AlphaGenerationTask(BaseLLMTask[AlphaGenerationInput, GeneratedAlphaBatch]):
    """Task for generating FASTEXPR alpha formula candidates from compiled context."""

    task_name = "GeneratedAlphaBatch"
    input_schema = AlphaGenerationInput
    output_schema = GeneratedAlphaBatch
    default_temperature = 0.7
    default_max_tokens = 2048

    def build_system_prompt(self, payload: AlphaGenerationInput) -> str:
        return build_generation_system_prompt(payload)

    def build_user_prompt(self, payload: AlphaGenerationInput) -> str:
        return build_generation_user_prompt(payload)

    def execute_with_reprompt(
        self,
        client: LLMClientProtocol,
        payload: AlphaGenerationInput,
        *,
        compiler: Any = None,
        max_reprompt_attempts: int = 2,
    ) -> GeneratedAlphaBatch:
        """Execute with reprompting loop when raw expressions fail AST validation."""
        import hashlib
        import json

        system_prompt = self.build_system_prompt(payload)
        current_user_prompt = self.build_user_prompt(payload)
        last_response: Any = None

        for attempt in range(max_reprompt_attempts):
            temp = (
                payload.effective_temperature
                if attempt == 0
                else min(1.2, payload.effective_temperature + attempt * 0.15)
            )
            meta = {
                **payload.prompt_metadata,
                "reprompt_iteration": attempt,
                "prompt_hash": hashlib.sha256(
                    json.dumps(
                        {"system": system_prompt, "user": current_user_prompt},
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode()
                ).hexdigest(),
            }
            res = client.complete_json(
                system=system_prompt,
                user=current_user_prompt,
                response_model=GeneratedAlphaBatch,
                temperature=temp,
                max_tokens=self.default_max_tokens,
                metadata=meta,
                name="llm:GeneratedAlphaBatch",
            )
            batch = (
                res
                if isinstance(res, GeneratedAlphaBatch)
                else GeneratedAlphaBatch.model_validate(res)
            )
            last_response = batch

            if not compiler or not hasattr(compiler, "validate"):
                return batch

            valid_count, batch_diagnostics = _preflight_batch(batch, compiler)

            if valid_count > 0:
                return batch

            diag_summary = "\n".join(f"- {d}" for d in batch_diagnostics[:6])
            # Prepare reprompt guidance with concrete diagnostic feedback
            current_user_prompt = (
                f"{current_user_prompt}\n\n"
                "PREFLIGHT FEEDBACK: none of the previous expressions passed validation.\n"
                f"Rejected expressions with observed diagnostics:\n{diag_summary}\n"
                "Produce a corrected batch that resolves each diagnostic while preserving the "
                "hypothesis mechanism. The structural limits in the system prompt still apply."
            )

        return last_response or GeneratedAlphaBatch(
            hypothesis=payload.hypothesis_statement,
            expressions=[],
            hypothesis_id=payload.hypothesis_id,
            lineage_id=payload.lineage_id,
            context_snapshot_hash=payload.context_snapshot_hash,
        )
