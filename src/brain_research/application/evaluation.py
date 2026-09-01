"""Evaluation application service module."""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.evaluator import (
    CorrelationFeedbackParser,
    LocalCorrelationProxy,
)
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import CorrelationFeedback, CorrelationRecord

__all__ = [
    "CorrelationFeedback",
    "CorrelationFeedbackParser",
    "CorrelationRecord",
    "EvaluationAgent",
    "EvaluationPolicy",
    "LocalCorrelationProxy",
    "evaluate_simulation",
]
