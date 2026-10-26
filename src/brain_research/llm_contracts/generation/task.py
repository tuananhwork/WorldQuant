"""Alpha Generation Task Implementation."""

from __future__ import annotations

from typing import Any, cast

from brain_research.llm_contracts.base import BaseLLMTask, LLMClientProtocol
from brain_research.llm_contracts.generation.prompts import (
    GENERATION_SYSTEM_PROMPT,
    build_generation_user_prompt,
)
from brain_research.llm_contracts.generation.schemas import (
    AlphaGenerationInput,
    GeneratedAlphaBatch,
)


class AlphaGenerationTask(BaseLLMTask[AlphaGenerationInput, GeneratedAlphaBatch]):
    """Task for generating FASTEXPR alpha formula candidates from compiled context."""

    task_name = "GeneratedAlphaBatch"
    input_schema = AlphaGenerationInput
    output_schema = GeneratedAlphaBatch
    default_temperature = 0.7
    default_max_tokens = 2048

    def build_system_prompt(self, payload: AlphaGenerationInput) -> str:
        if payload.system_prompt:
            return payload.system_prompt
        return GENERATION_SYSTEM_PROMPT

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
        import inspect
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
            call_kwargs: dict[str, Any] = {
                "system": system_prompt,
                "user": current_user_prompt,
                "response_model": GeneratedAlphaBatch,
                "temperature": temp,
            }
            try:
                params = inspect.signature(client.complete_json).parameters
                accepts_kwargs = any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
                )
                if accepts_kwargs or "max_tokens" in params:
                    call_kwargs["max_tokens"] = self.default_max_tokens
                if accepts_kwargs or "metadata" in params:
                    call_kwargs["metadata"] = meta
                if accepts_kwargs or "name" in params:
                    call_kwargs["name"] = "llm:GeneratedAlphaBatch"
            except Exception:
                call_kwargs.update(
                    {
                        "max_tokens": self.default_max_tokens,
                        "metadata": meta,
                        "name": "llm:GeneratedAlphaBatch",
                    }
                )

            res = client.complete_json(**call_kwargs)
            if isinstance(res, GeneratedAlphaBatch):
                batch = res
            elif isinstance(res, dict):
                batch = GeneratedAlphaBatch.model_validate(res)
            elif hasattr(res, "expressions"):
                batch = cast(GeneratedAlphaBatch, res)
            else:
                batch = GeneratedAlphaBatch.model_validate(res)
            last_response = batch

            if not compiler or not hasattr(compiler, "validate"):
                return batch

            from brain_research.domain.ast.stabilizers import ExpressionStabilizer

            catalog = getattr(compiler, "catalog", None)
            stabilizer = ExpressionStabilizer(catalog)

            from brain_research.application.ast_validator import check_add_accumulation

            valid_count = 0
            batch_diagnostics: list[str] = []
            for e in getattr(batch, "expressions", []) or []:
                expr_str = str(e)
                comp_val = compiler.validate(expr_str)
                if not comp_val.valid:
                    err_detail = "; ".join(getattr(comp_val, "errors", []) or [])
                    batch_diagnostics.append(
                        f"INVALID_SYNTAX: {err_detail}" if err_detail else "INVALID_SYNTAX"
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
                    batch_diagnostics.append("; ".join(reasons_list))

            if valid_count > 0:
                return batch

            diag_summary = "\n".join(f"- {d}" for d in batch_diagnostics[:6])
            # Prepare reprompt guidance with concrete diagnostic feedback
            current_user_prompt = (
                f"{current_user_prompt}\n\n"
                "CRITICAL REPROMPT: None of the previous alpha expressions passed WorldQuant BRAIN preflight invariant validation.\n"
                f"Observed expression diagnostics:\n{diag_summary}\n"
                "Self-correct the mathematical formulations: ensure 100% valid FASTEXPR positional syntax, "
                "use only allowed catalog fields, use prefix functional operators (subtract, divide, add) instead of raw infix operators ('-', '/', '+'), "
                "bound all division denominators away from zero, and keep group operator nesting depth <= 2."
            )

        return last_response or GeneratedAlphaBatch(
            hypothesis=payload.hypothesis_statement,
            expressions=[],
            hypothesis_id=payload.hypothesis_id,
            lineage_id=payload.lineage_id,
            context_snapshot_hash=payload.context_snapshot_hash,
        )
