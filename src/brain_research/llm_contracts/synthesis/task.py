"""Synthesis Tasks Implementation."""

from __future__ import annotations

from brain_research.llm_contracts.base import BaseLLMTask
from brain_research.llm_contracts.synthesis.prompts import (
    FINDING_REFLECTION_SYSTEM_PROMPT,
    RESEARCH_SYNTHESIS_SYSTEM_PROMPT,
    build_finding_reflection_user_prompt,
    build_research_idea_user_prompt,
)
from brain_research.llm_contracts.synthesis.schemas import (
    FindingReflectionInput,
    LLMResearchIdea,
    ResearchIdeaInput,
    SynthesisReflection,
)


class ResearchIdeaSynthesisTask(BaseLLMTask[ResearchIdeaInput, LLMResearchIdea]):
    """Task for synthesizing novel economic research theses."""

    task_name = "LLMResearchIdea"
    input_schema = ResearchIdeaInput
    output_schema = LLMResearchIdea
    default_temperature = 0.7
    default_max_tokens = 4096

    def build_system_prompt(self, payload: ResearchIdeaInput) -> str:
        return RESEARCH_SYNTHESIS_SYSTEM_PROMPT

    def build_user_prompt(self, payload: ResearchIdeaInput) -> str:
        return build_research_idea_user_prompt(payload)


class FindingReflectionTask(BaseLLMTask[FindingReflectionInput, SynthesisReflection]):
    """Task for synthesizing durable reflection findings from experiments."""

    task_name = "finding_synthesis_reflection"
    input_schema = FindingReflectionInput
    output_schema = SynthesisReflection
    default_temperature = 0.3
    default_max_tokens = 4096

    def build_system_prompt(self, payload: FindingReflectionInput) -> str:
        return FINDING_REFLECTION_SYSTEM_PROMPT

    def build_user_prompt(self, payload: FindingReflectionInput) -> str:
        return build_finding_reflection_user_prompt(payload)
