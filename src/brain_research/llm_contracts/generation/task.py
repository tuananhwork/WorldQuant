"""Alpha Generation Task Implementation."""

from __future__ import annotations

from typing import Any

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
        system_prompt = self.build_system_prompt(payload)
        current_user_prompt = self.build_user_prompt(payload)
        last_response: GeneratedAlphaBatch | None = None

        for attempt in range(max_reprompt_attempts):
            temp = min(1.2, payload.effective_temperature + attempt * 0.15)
            meta = {
                **payload.prompt_metadata,
                "reprompt_iteration": attempt,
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

            valid_count = sum(
                1 for e in batch.expressions if compiler.validate(str(e)).valid
            )
            if valid_count > 0:
                return batch

            # Prepare reprompt guidance
            current_user_prompt = (
                f"{current_user_prompt}\n\n"
                "CRITICAL REPROMPT: None of the previous alpha expressions passed WorldQuant BRAIN AST validation. "
                "Ensure syntax is 100% valid FASTEXPR, positional arguments only, with correct lookback windows."
            )

        return last_response or GeneratedAlphaBatch(
            hypothesis=payload.hypothesis_statement,
            expressions=[],
            hypothesis_id=payload.hypothesis_id,
            lineage_id=payload.lineage_id,
            context_snapshot_hash=payload.context_snapshot_hash,
        )
