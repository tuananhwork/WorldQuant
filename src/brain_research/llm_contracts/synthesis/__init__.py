"""Synthesis LLM Contracts Module."""

from brain_research.llm_contracts.synthesis.schemas import (
    CompactExperimentSignal,
    FindingReflectionInput,
    LLMResearchIdea,
    PriorFindingSummary,
    ResearchIdeaInput,
    SynthesisReflection,
)
from brain_research.llm_contracts.synthesis.task import (
    FindingReflectionTask,
    ResearchIdeaSynthesisTask,
)

__all__ = [
    "CompactExperimentSignal",
    "FindingReflectionInput",
    "FindingReflectionTask",
    "LLMResearchIdea",
    "PriorFindingSummary",
    "ResearchIdeaInput",
    "ResearchIdeaSynthesisTask",
    "SynthesisReflection",
]
