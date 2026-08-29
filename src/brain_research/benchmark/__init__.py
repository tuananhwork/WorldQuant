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
    FailureModeDiagnostics,
    MemoryImpactMetrics,
    ResearchIntelligenceReport,
    StatisticalComparison,
    StrategyAggregateMetrics,
)
from brain_research.benchmark.report import (
    BenchmarkComparisonReport,
    BenchmarkReport,
)
from brain_research.benchmark.runner import BenchmarkRunner
from brain_research.benchmark.scenarios import (
    BenchmarkScenario,
    CorrelatedAlphaClusterScenario,
    MeanReversionFriendlyScenario,
    MomentumFriendlyScenario,
    NoiseTrapScenario,
    NonlinearInteractionScenario,
    ParameterCliffScenario,
    RegimeSwitchingScenario,
    SaturatedFactorFamilyScenario,
    ScenarioEvaluation,
    get_all_scenarios,
    get_scenario,
)

__all__ = [
    "AbandonmentMetrics",
    "AgentExecutionResult",
    "AutonomousResearchAgent",
    "BenchmarkBrowserAdapter",
    "BenchmarkComparisonReport",
    "BenchmarkMetricsCalculator",
    "BenchmarkReport",
    "BenchmarkRunner",
    "BenchmarkScenario",
    "BudgetExhaustedError",
    "CorrelatedAlphaClusterScenario",
    "DiversityMetrics",
    "EfficiencyMetrics",
    "FailureModeDiagnostics",
    "LandscapeCandidateEvaluation",
    "LatentFactorFamily",
    "MeanReversionFriendlyScenario",
    "MemoryImpactMetrics",
    "MomentumFriendlyScenario",
    "NoiseTrapScenario",
    "NonlinearInteractionScenario",
    "ParameterCliffScenario",
    "RandomSearchAgent",
    "RegimeSwitchingScenario",
    "ResearchIntelligenceReport",
    "SaturatedFactorFamilyScenario",
    "ScenarioEvaluation",
    "SimpleHeuristicAgent",
    "StatisticalComparison",
    "StrategyAggregateMetrics",
    "SyntheticAlphaLandscape",
    "get_all_scenarios",
    "get_scenario",
]
