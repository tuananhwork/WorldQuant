"""Evaluation application service module."""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.analysis import detect_sub_universe_risk
from brain_research.application.evaluator import CorrelationFeedbackParser, Evaluator
from brain_research.domain.correlation_proxy import LocalCorrelationProxy
from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models import CorrelationFeedback, CorrelationRecord

__all__ = [
    "CorrelationFeedback",
    "CorrelationFeedbackParser",
    "CorrelationRecord",
    "EvaluationAgent",
    "EvaluationPolicy",
    "Evaluator",
    "LocalCorrelationProxy",
    "detect_sub_universe_risk",
    "evaluate_simulation",
]
