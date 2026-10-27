"""Schemas for Research Synthesis and Finding Reflection LLM Tasks (ADR-197)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import Field, field_validator, model_validator

from brain_research.llm_contracts.base import StrictContractModel
from brain_research.llm_contracts.constraints import PolicyRequirements


class LLMResearchIdea(StrictContractModel):
    """Structured quantitative market anomaly thesis generated autonomously by LLM."""

    anomaly_name: str = Field(
        min_length=3,
        max_length=512,
        description="Concise academic title of the market anomaly or quantitative factor thesis",
    )
    factor_category: str = Field(
        default="GENERAL_EQUITY_FACTOR",
        max_length=256,
        description="Factor category (e.g. FUNDAMENTAL_EFFICIENCY, ANALYST_SENTIMENT, ORDER_FLOW, VOLATILITY_SKEW)",
    )
    economic_rationale: str = Field(
        min_length=10,
        max_length=2048,
        description="Economic intuition explaining why this mispricing or structural factor return persists",
    )
    market_mechanism: str = Field(
        min_length=5,
        max_length=512,
        description="Specific economic friction or structural constraint driving return predictability",
    )
    expected_direction: str = Field(
        default="POSITIVE",
        description="Expected directional return relationship with the formulated signal",
    )
    target_categories: list[str] = Field(
        default_factory=list,
        description="Target WorldQuant catalog categories (e.g. ['FUNDAMENTAL', 'ANALYST'])",
    )
    target_field_keywords: list[str] = Field(
        default_factory=list,
        description="Keywords representing underlying financial measurements for catalog mapping",
    )
    target_concepts: list[str] = Field(
        default_factory=list,
        description="Natural language descriptions of the measurements the signal requires, used for catalog lookup",
    )
    holding_horizon_days: int = Field(
        default=20,
        ge=1,
        le=252,
        description="Expected holding horizon in trading days",
    )
    falsification_criteria: list[str] = Field(
        default_factory=list,
        description="2 to 4 quantifiable conditions that reject this hypothesis under simulation",
    )


class SynthesisReflection(StrictContractModel):
    """Structured output from LLM dynamic finding reflection."""

    @model_validator(mode="before")
    @classmethod
    def _strip_legacy_action_recipes(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {
                k: v
                for k, v in data.items()
                if k
                not in ("next_actions", "recommended_next_actions", "action_recipes")
            }
        return data

    conclusion: str = Field(
        min_length=1,
        max_length=4_096,
        description="Concise synthesis under 1000 tokens (1-2 tightly written paragraphs) focusing exclusively on the underlying economic mechanism and key empirical facts.",
    )
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    evidence_summary: str = Field(default="", max_length=16_384)
    tags: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("tags", mode="before")
    @classmethod
    def _sanitize_tags(cls, v: Any) -> list[str]:
        if not v:
            return []
        if isinstance(v, str):
            raw_items = [item.strip() for item in v.split(",")] if "," in v else [v]
        elif isinstance(v, (list, tuple, set)):
            raw_items = list(v)
        else:
            raw_items = [str(v)]

        cleaned_tags: list[str] = []
        for item in raw_items:
            tag_str = str(item).strip().lower()
            cleaned = re.sub(r"[^a-z0-9_]+", "_", tag_str)
            cleaned = re.sub(r"_+", "_", cleaned).strip("_")
            if len(cleaned) > 64:
                cleaned = cleaned[:64].rstrip("_")
            if cleaned and cleaned not in cleaned_tags:
                cleaned_tags.append(cleaned)
        return cleaned_tags[:6]

    @property
    def next_actions(self) -> list[str]:
        """Expose only a safe, deterministic directive for legacy graph consumers."""
        return [
            "Compare observed metrics with active policy thresholds and document the measured trade-offs."
        ]


class ResearchIdeaInput(StrictContractModel):
    """Strict input contract for Pure-LLM Research Idea Synthesis."""

    topic: str = ""
    universe: str = "TOP3000"
    memory_summary: dict[str, Any] = Field(default_factory=dict)
    prior_experiments: list[dict[str, Any]] = Field(default_factory=list)
    feedback_attempt: int = 1
    feedback_reason: str | None = None


class CompactExperimentSignal(StrictContractModel):
    """Compact lightweight representation of an evaluated experiment signal (ADR-205)."""

    experiment_id: str
    expression: str = Field(default="", max_length=16384)
    hypothesis_id: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    sharpe: float = 0.0
    fitness: float = 0.0
    turnover: float = 0.0
    failed_checks: list[str] = Field(default_factory=list, max_length=10)
    passed: bool = False

    @classmethod
    def from_experiment(cls, exp: Any) -> CompactExperimentSignal:
        """Project a domain experiment object or its dict form onto the typed signal."""
        if isinstance(exp, cls):
            return exp
        if isinstance(exp, dict):

            def get(name: str, default: Any = None) -> Any:
                return exp.get(name, default)

            simulation: Any = exp.get("simulation")
            passed_raw: Any = exp.get("passed", False)
        else:

            def get(name: str, default: Any = None) -> Any:
                return getattr(exp, name, default)

            simulation = getattr(exp, "simulation", None)
            passed_raw = getattr(getattr(exp, "evaluation", None), "passed", False)
        metrics = get("metrics", {}) or {}
        sim_settings = (
            simulation.get("settings")
            if isinstance(simulation, dict)
            else getattr(simulation, "settings", None)
        )
        reasons = get("rejection_reasons", None) or get("failed_checks", None) or []

        def number(name: str) -> float:
            return float(metrics.get(name, get(name, 0.0)) or 0.0)

        return cls(
            experiment_id=str(get("experiment_id", "")),
            expression=str(get("expression", "")),
            hypothesis_id=get("hypothesis_id"),
            settings=dict(sim_settings or get("settings", {}) or {}),
            sharpe=number("sharpe"),
            fitness=number("fitness"),
            turnover=number("turnover"),
            failed_checks=[str(r)[:50] for r in list(reasons)[:3]],
            passed=bool(passed_raw),
        )


_FORMULA_CALL = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\s*\(")


class PriorFindingSummary(StrictContractModel):
    """Prior synthesized finding carried into a new reflection."""

    finding_id: str
    conclusion: str
    failure_mode: str | None = None
    tags: list[str] = Field(default_factory=list)

    @field_validator("conclusion", mode="after")
    @classmethod
    def _drop_formula_sentences(cls, value: str) -> str:
        """Prior conclusions may embed formula recipes; carry only the non-formula sentences."""
        sentences = re.split(r"(?<=[.!?])\s+", value.strip())
        return " ".join(s for s in sentences if not _FORMULA_CALL.search(s))


class FindingReflectionInput(StrictContractModel):
    """Strict input contract for Finding Reflection Synthesis."""

    hypothesis_id: str | None = None
    hypothesis_statement: str
    hypothesis_rationale: str = ""
    experiments: list[CompactExperimentSignal] = Field(default_factory=list)
    peak_metrics: dict[str, Any] = Field(default_factory=dict)
    failure_reasons: list[str] = Field(default_factory=list)
    candidate_expression: str = Field(default="", max_length=1024)
    policy: PolicyRequirements | None = None
    stability_flag: str | None = None
    prior_findings: list[PriorFindingSummary] = Field(default_factory=list)

    @field_validator("experiments", mode="before")
    @classmethod
    def _coerce_experiments(cls, value: Any) -> list[CompactExperimentSignal]:
        return [CompactExperimentSignal.from_experiment(e) for e in value or []]
