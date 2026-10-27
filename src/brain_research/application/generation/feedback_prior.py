"""Feedback prior: _extract_experiment_details, _format_compact_experiment_feedback, _PriorFeedbackBuild, extract_expression_field_tokens."""

from __future__ import annotations

import logging
import re
from typing import Any

from brain_research.application.generation.feedback_compact import (
    _CompactExperimentFeedback,
)
from brain_research.domain.memory_items import RelevantMemoryItem
from brain_research.domain.models import CandidateExperiment

logger = logging.getLogger(__name__)


def _extract_experiment_details(exp: Any) -> tuple[str, Any, Any, list[str]]:
    """Extract expression, simulation, evaluation, and rejection reasons safely."""
    if isinstance(exp, dict):
        cand = exp.get("candidate", {})
        if isinstance(cand, dict):
            expr = cand.get("expression", "")
        else:
            expr = getattr(cand, "expression", str(exp.get("expression", "")))
        sim = exp.get("simulation")
        eval_dec = exp.get("evaluation")
        reasons = list(exp.get("rejection_reasons", []))
    else:
        cand = getattr(exp, "candidate", None) or getattr(exp, "alpha", None)
        if cand is not None:
            expr = getattr(cand, "expression", str(cand))
        else:
            expr = getattr(exp, "expression", str(exp))
        sim = getattr(exp, "simulation", None) or getattr(
            exp, "simulation_result", None
        )
        eval_dec = getattr(exp, "evaluation", None)
        reasons = list(getattr(exp, "rejection_reasons", []) or [])

    if not reasons and eval_dec is not None:
        reasons = list(getattr(eval_dec, "rejection_reasons", []) or [])

    return expr, sim, eval_dec, reasons


def _format_compact_experiment_feedback(
    expr: str,
    sharpe: float,
    turnover: float,
    fitness: float,
    reasons: list[str],
    sim_status: str | None,
    error_code: str | None,
    max_turnover: float,
    min_turnover: float,
    min_sharpe: float,
    min_fitness: float,
    is_positive: bool = False,
    category: str | None = None,
    *,
    returns: float | None = None,
    margin: float | None = None,
    drawdown: float | None = None,
    long_count: int | float | None = None,
    short_count: int | float | None = None,
    concentration: float | None = None,
    concentration_limit: float | None = None,
    fields_used: list[str] | None = None,
) -> str:
    """Format a single experiment into a concise directive with full-spectrum telemetry (ADR-174 & ADR-177)."""
    return _CompactExperimentFeedback(
        expr=expr,
        sharpe=sharpe,
        turnover=turnover,
        fitness=fitness,
        reasons=reasons,
        sim_status=sim_status,
        error_code=error_code,
        max_turnover=max_turnover,
        min_turnover=min_turnover,
        min_sharpe=min_sharpe,
        min_fitness=min_fitness,
        is_positive=is_positive,
        category=category,
        returns=returns,
        margin=margin,
        drawdown=drawdown,
        long_count=long_count,
        short_count=short_count,
        concentration=concentration,
        concentration_limit=concentration_limit,
        fields_used=fields_used,
    ).run()


class _PriorFeedbackBuild:
    """Method-object form of `_build_prior_feedback`: locals become attributes, phases become methods."""

    def __init__(
        self,
        prior_experiments: list[CandidateExperiment] | list[Any] | None,
        policy: Any | None,
        relevant_items: list[RelevantMemoryItem] | None,
        current_hypothesis: str | None,
        target_fields: list[str] | None,
        category: str | None,
        memory: Any | None,
        catalog_version: str | None,
        settings: dict[str, str] | None,
        regime: str | None,
    ) -> None:
        self.prior_experiments = prior_experiments
        self.policy = policy
        self.relevant_items = relevant_items
        self.current_hypothesis = current_hypothesis
        self.target_fields = target_fields
        self.category = category
        self.memory = memory
        self.catalog_version = catalog_version
        self.settings = settings
        self.regime = regime

    def run(self) -> str:
        self._resolve_thresholds()

        self._select_memory_items()

        self.formatted_lines: list[str] = []
        self.seen_fingerprints: set[str] = set()

        if self.items_to_format:
            for self.item in self.items_to_format:
                if len(self.formatted_lines) >= 2:
                    break
                self.expr = getattr(self.item, "expression", "").strip()
                if not self.expr:
                    continue

                # AST deduplication key: normalized whitespace + lower
                self.fp = re.sub(r"\s+", "", self.expr.lower())
                if (
                    self.fp in self.seen_fingerprints
                    or self.expr in self.seen_fingerprints
                ):
                    continue
                self.seen_fingerprints.add(self.fp)
                self.seen_fingerprints.add(self.expr)

                self.line = _format_compact_experiment_feedback(
                    expr=self.expr,
                    sharpe=getattr(self.item, "sharpe", 0.0),
                    turnover=getattr(self.item, "turnover", 0.0),
                    fitness=getattr(self.item, "fitness", 0.0),
                    reasons=getattr(self.item, "rejection_reasons", []) or [],
                    sim_status=getattr(self.item, "sim_status", None),
                    error_code=getattr(self.item, "error_code", None),
                    max_turnover=self.max_turnover,
                    min_turnover=self.min_turnover,
                    min_sharpe=self.min_sharpe,
                    min_fitness=self.min_fitness,
                    is_positive=getattr(self.item, "is_positive", False),
                )
                self.formatted_lines.append(self.line)
        elif self.prior_experiments:
            for self.exp in reversed(self.prior_experiments):
                if self._format_prior_experiment():
                    break

        if not self.formatted_lines:
            return ""

        self.header = "Prior Simulation Telemetry - Relevant Historical Experiments for this Signal Category:"
        return "\n".join([self.header, *self.formatted_lines])

    def _resolve_thresholds(self) -> None:
        """Resolve policy thresholds from the policy or the settings mapping."""
        self.max_turnover = float("inf")
        self.min_turnover = float("-inf")
        self.min_sharpe = float("-inf")
        self.min_fitness = float("-inf")
        if self.policy is not None:
            # Optional policy thresholds may be explicitly unset; retain safe defaults.
            self.threshold_values = {
                "max_turnover": self.max_turnover,
                "min_turnover": self.min_turnover,
                "min_sharpe": self.min_sharpe,
                "min_fitness": self.min_fitness,
            }
            for self.attr, self.default in self.threshold_values.items():
                self.value = getattr(self.policy, self.attr, None)
                if self.value is not None:
                    try:
                        self.threshold_values[self.attr] = float(self.value)
                    except TypeError, ValueError:
                        pass
            self.max_turnover = self.threshold_values["max_turnover"]
            self.min_turnover = self.threshold_values["min_turnover"]
            self.min_sharpe = self.threshold_values["min_sharpe"]
            self.min_fitness = self.threshold_values["min_fitness"]
        elif self.settings is not None and isinstance(self.settings, dict):
            if "evaluation_max_turnover" in self.settings:
                try:
                    self.max_turnover = float(self.settings["evaluation_max_turnover"])
                except Exception:
                    logger.debug(
                        "Suppressed exception in _build_prior_feedback()", exc_info=True
                    )
                    pass
            if "evaluation_min_sharpe" in self.settings:
                try:
                    self.min_sharpe = float(self.settings["evaluation_min_sharpe"])
                except Exception:
                    logger.debug(
                        "Suppressed exception in _build_prior_feedback()", exc_info=True
                    )
                    pass
            if "evaluation_min_fitness" in self.settings:
                try:
                    self.min_fitness = float(self.settings["evaluation_min_fitness"])
                except Exception:
                    logger.debug(
                        "Suppressed exception in _build_prior_feedback()", exc_info=True
                    )
                    pass

    def _select_memory_items(self) -> None:
        """Select relevant memory items, preferring explicit prior experiments."""
        self.items_to_format: list[RelevantMemoryItem] = []

        # Current-run experiments are authoritative.  Do not let a semantically
        # similar item from persisted memory hide the metrics produced by the
        # simulation that just completed.  Memory remains the fallback for a new
        # run with no local experiment history.
        if self.prior_experiments:
            self.items_to_format = []
        elif self.relevant_items is not None and len(self.relevant_items) > 0:
            self.items_to_format = list(self.relevant_items)
        elif self.memory is not None and hasattr(
            self.memory, "query_relevant_feedback"
        ):
            try:
                self.items_to_format = self.memory.query_relevant_feedback(
                    current_hypothesis=self.current_hypothesis or "",
                    target_fields=self.target_fields or [],
                    category=self.category or "",
                    top_k=2,
                    catalog_version=self.catalog_version,
                    settings=self.settings,
                    regime=self.regime,
                )
            except Exception:
                self.items_to_format = []

    def _format_prior_experiment(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        if len(self.formatted_lines) >= 2:
            return True
        self.expr, self.sim, self.eval_dec, self.reasons = _extract_experiment_details(
            self.exp
        )
        if not self.expr:
            return False
        self.expr = self.expr.strip()
        self.fp = re.sub(r"\s+", "", self.expr.lower())
        if self.fp in self.seen_fingerprints or self.expr in self.seen_fingerprints:
            return False
        self.seen_fingerprints.add(self.fp)
        self.seen_fingerprints.add(self.expr)

        self.sim_status = None
        self.error_code = None
        self.sharpe = 0.0
        self.turnover = 0.0
        self.fitness = 0.0
        if self.sim is not None:
            self.status_val = getattr(self.sim, "status", None)
            self.sim_status = (
                getattr(self.status_val, "value", str(self.status_val))
                if self.status_val is not None
                else None
            )
            self.error_code = getattr(self.sim, "error_code", None)
            self.metrics = getattr(self.sim, "metrics", {}) or {}
            self.sharpe = self.metrics.get("sharpe", 0.0)
            self.turnover = self.metrics.get("turnover", 0.0)
            self.fitness = self.metrics.get("fitness", 0.0)
            self.returns = self.metrics.get(
                "returns", self.metrics.get("annualized_return")
            )
            self.margin = self.metrics.get("margin")
            self.drawdown = self.metrics.get(
                "drawdown", self.metrics.get("max_drawdown")
            )
            self.long_count = self.metrics.get(
                "longCount", self.metrics.get("long_count")
            )
            self.short_count = self.metrics.get(
                "shortCount", self.metrics.get("short_count")
            )
        else:
            self.returns = None
            self.margin = None
            self.drawdown = None
            self.long_count = None
            self.short_count = None

        self.eval_passed = (
            getattr(self.eval_dec, "passed", False)
            if self.eval_dec is not None
            else (self.sim_status == "SUCCEEDED" and not self.reasons)
        )
        self.is_positive = (
            self.eval_passed
            and self.sim_status == "SUCCEEDED"
            and not self.reasons
            and self.sharpe >= self.min_sharpe
            and self.fitness >= self.min_fitness
        )

        self.fields_used = extract_expression_field_tokens(self.expr)
        self.line = _format_compact_experiment_feedback(
            expr=self.expr,
            sharpe=self.sharpe,
            turnover=self.turnover,
            fitness=self.fitness,
            reasons=self.reasons or [],
            sim_status=self.sim_status,
            error_code=self.error_code,
            max_turnover=self.max_turnover,
            min_turnover=self.min_turnover,
            min_sharpe=self.min_sharpe,
            min_fitness=self.min_fitness,
            is_positive=self.is_positive,
            returns=float(self.returns) if self.returns is not None else None,
            margin=float(self.margin) if self.margin is not None else None,
            drawdown=float(self.drawdown) if self.drawdown is not None else None,
            long_count=self.long_count,
            short_count=self.short_count,
            fields_used=self.fields_used if self.fields_used else None,
        )
        self.formatted_lines.append(self.line)
        return False


_EXCLUDED_GROUP_TOKENS: frozenset[str] = frozenset(
    {
        "subindustry",
        "industry",
        "sector",
        "market",
        "exchange",
        "country",
        "currency",
        "group",
        "subindustry_id",
        "sector_id",
    }
)


_FASTEXPR_OPERATOR_NAMES: frozenset[str] = frozenset(
    {
        "rank",
        "group_rank",
        "group_neutralize",
        "group_zscore",
        "zscore",
        "ts_rank",
        "ts_zscore",
        "ts_delta",
        "ts_decay_linear",
        "ts_mean",
        "ts_std_dev",
        "ts_backfill",
        "ts_av_diff",
        "ts_max",
        "ts_min",
        "divide",
        "multiply",
        "add",
        "subtract",
        "max",
        "min",
        "abs",
        "if_else",
        "greater",
        "less",
        "equals",
        "trade_when",
        "densify",
        "quantile",
        "clip",
        "winsorize",
        "log",
        "exp",
        "sqrt",
    }
)


def extract_expression_field_tokens(expression: str) -> list[str]:
    """Extract distinct non-group, non-operator catalog field tokens from an expression."""
    if not expression or not isinstance(expression, str):
        return []
    raw_tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", expression)
    extracted: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        tok_low = tok.lower()
        if (
            tok_low in _EXCLUDED_GROUP_TOKENS
            or tok_low in _FASTEXPR_OPERATOR_NAMES
            or tok_low.startswith("pv13_")
            or tok_low.isdigit()
            or len(tok_low) <= 1
        ):
            continue
        if tok not in seen:
            seen.add(tok)
            extracted.append(tok)
    return sorted(extracted)
