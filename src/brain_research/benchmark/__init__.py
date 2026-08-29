"""Research Intelligence Benchmark framework for evaluating research quality."""

from __future__ import annotations

from brain_research.benchmark.adapter import (
    BenchmarkBrowserAdapter,
    BudgetExhaustedError,
)
from brain_research.benchmark.agents import (
    AgentExecutionResult,
    AutonomousResearchAgent,
    RandomSearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import (
    LandscapeCandidateEvaluation,
    LatentFactorFamily,
    SyntheticAlphaLandscape,
)
from brain_research.benchmark.metrics import (
    AbandonmentMetrics,
    BenchmarkMetricsCalculator,
    DiversityMetrics,
    EfficiencyMetrics,
    MemoryImpactMetrics,
    ResearchIntelligenceReport,
)
from brain_research.benchmark.report import (
    BenchmarkComparisonReport,
    BenchmarkReport,
)
from brain_research.benchmark.runner import BenchmarkRunner

__all__ = [
    "AbandonmentMetrics",
    "AgentExecutionResult",
    "AutonomousResearchAgent",
    "BenchmarkBrowserAdapter",
    "BenchmarkComparisonReport",
    "BenchmarkMetricsCalculator",
    "BenchmarkReport",
    "BenchmarkRunner",
    "BudgetExhaustedError",
    "DiversityMetrics",
    "EfficiencyMetrics",
    "LandscapeCandidateEvaluation",
    "LatentFactorFamily",
    "MemoryImpactMetrics",
    "RandomSearchAgent",
    "ResearchIntelligenceReport",
    "SimpleHeuristicAgent",
    "SyntheticAlphaLandscape",
]
