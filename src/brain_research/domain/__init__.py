"""Domain entities, contracts, and core value objects for WorldQuant BRAIN alpha research."""

from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.ast_evaluator import (
    ConstantNode,
    FieldNode,
    Node,
    OperatorNode,
    auto_shield_division_expression,
    check_field_coverage,
    evaluate_pre_simulation_coverage,
    lint_safe_division,
)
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
    ExperimentDecision,
    ExperimentType,
    ResearchDecision,
)
from brain_research.domain.models_core import CandidateStatus, StrictModel
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.robustness import RobustnessAnalyzer
from brain_research.domain.robustness_analysis import (
    DeflatedSharpeCalculator,
    RobustnessReport,
    RobustnessTestType,
)

__all__ = [
    "AlphaCandidate",
    "ConstantNode",
    "FieldNode",
    "Node",
    "OperatorNode",
    "auto_shield_division_expression",
    "check_field_coverage",
    "evaluate_pre_simulation_coverage",
    "lint_safe_division",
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
