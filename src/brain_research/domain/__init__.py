"""Domain entities, contracts, and core value objects for WorldQuant BRAIN alpha research."""

from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.ledger import (
    GlobalExperimentLedger,
    GlobalLedgerReport,
    LedgerDiagnostics,
    LedgerEntry,
    LedgerEventType,
    TrialAccountingMethod,
    TrialAccountingPolicy,
    TrialAccountingResult,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExperimentDecision,
    ExperimentType,
    ResearchDecision,
    ResearchHypothesis,
    SimulationResult,
    StrictModel,
)
from brain_research.domain.robustness import (
    DeflatedSharpeCalculator,
    RobustnessAnalyzer,
    RobustnessReport,
    RobustnessTestType,
)

__all__ = [
    "AlphaCandidate",
    "BrainCatalog",
    "CandidateExperiment",
    "CandidateStatus",
    "DeflatedSharpeCalculator",
    "EvaluationDecision",
    "ExperimentDecision",
    "ExperimentType",
    "ExpressionCompiler",
    "ResearchDecision",
    "GlobalExperimentLedger",
    "GlobalLedgerReport",
    "LedgerDiagnostics",
    "LedgerEntry",
    "LedgerEventType",
    "ResearchHypothesis",
    "RobustnessAnalyzer",
    "RobustnessReport",
    "RobustnessTestType",
    "SimulationResult",
    "StrictModel",
    "TrialAccountingMethod",
    "TrialAccountingPolicy",
    "TrialAccountingResult",
]
