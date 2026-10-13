"""Centralized LLM Contracts Layer (ADR-197).

Provides dual typed contracts (InputT, OutputT), Pydantic-driven tools,
and encapsulated executable tasks across all autonomous alpha factory nodes.
"""

from brain_research.llm_contracts.base import (
    BaseLLMTask,
    LLMClientProtocol,
    StepResult,
    StrictContractModel,
)
from brain_research.llm_contracts.base_agentic import BaseAgenticTask
from brain_research.llm_contracts.cartography import (
    CartographyInput,
    ConceptSearchTool,
    DataCartographyConceptMapping,
    DataCartographyContract,
    DataCartographyTask,
    DatasetBrowseTool,
    ExactSearchTool,
    FieldSpecification,
    InspectSpecsTool,
)
from brain_research.llm_contracts.generation import (
    AlphaGenerationInput,
    AlphaGenerationTask,
    GeneratedAlphaBatch,
    GeneratedCandidate,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisBatchTask,
    HypothesisFormulation,
    HypothesisInput,
    ResearchHypothesisBatch,
)
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    AlphaRefinementTask,
    RefinedAlphaCandidate,
    RefinementInput,
    SyntaxRepairInput,
    SyntaxRepairResponse,
    SyntaxRepairTask,
)
from brain_research.llm_contracts.registry import get_task, list_tasks, register_task
from brain_research.llm_contracts.strategist import (
    CandidateBatchDisposition,
    CandidateDispositionType,
    StrategicDecisionType,
    StrategicDirective,
    StrategistDecisionTask,
    StrategistInput,
    SynthesisReflectionDecision,
)
from brain_research.llm_contracts.synthesis import (
    CompactExperimentSignal,
    FindingReflectionInput,
    FindingReflectionTask,
    LLMResearchIdea,
    ResearchIdeaInput,
    ResearchIdeaSynthesisTask,
    SynthesisReflection,
)
from brain_research.llm_contracts.tools.base import BaseTool

__all__ = [
    "AlphaGenerationInput",
    "AlphaGenerationTask",
    "AlphaRefinementResponse",
    "AlphaRefinementTask",
    "BaseAgenticTask",
    "BaseLLMTask",
    "BaseTool",
    "CandidateBatchDisposition",
    "CandidateDispositionType",
    "CartographyInput",
    "CompactExperimentSignal",
    "ConceptSearchTool",
    "DataCartographyConceptMapping",
    "DataCartographyContract",
    "DataCartographyTask",
    "DatasetBrowseTool",
    "ExactSearchTool",
    "FieldSpecification",
    "FindingReflectionInput",
    "FindingReflectionTask",
    "GeneratedAlphaBatch",
    "GeneratedCandidate",
    "HypothesisBatchTask",
    "HypothesisFormulation",
    "HypothesisInput",
    "InspectSpecsTool",
    "LLMClientProtocol",
    "LLMResearchIdea",
    "RefinedAlphaCandidate",
    "RefinementInput",
    "ResearchHypothesisBatch",
    "ResearchIdeaInput",
    "ResearchIdeaSynthesisTask",
    "StepResult",
    "StrategicDecisionType",
    "StrategicDirective",
    "StrategistDecisionTask",
    "StrategistInput",
    "StrictContractModel",
    "SyntaxRepairInput",
    "SyntaxRepairResponse",
    "SyntaxRepairTask",
    "SynthesisReflection",
    "SynthesisReflectionDecision",
    "get_task",
    "list_tasks",
    "register_task",
]
