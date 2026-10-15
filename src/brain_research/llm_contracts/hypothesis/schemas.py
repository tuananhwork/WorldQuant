"""Schemas for the Hypothesis Formulation and Pivot LLM Tasks (ADR-197)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import Field, model_validator

from brain_research.llm_contracts.base import StrictContractModel


class FalsificationMetricThreshold(StrictContractModel):
    """Metric boundary used by research planning to reject a hypothesis."""

    metric: str
    operator: str
    threshold: float
    rationale: str = ""
    window: str | None = None


class HypothesisFormulation(StrictContractModel):
    """Bounded structured hypothesis formulation with immutable lineage identity."""

    @model_validator(mode="before")
    @classmethod
    def normalize_provider_shapes(cls, value: Any) -> Any:
        """Accept common JSON-mode provider shapes before strict validation."""
        if not isinstance(value, dict):
            return value
        data = dict(value)
        rationale = data.get("rationale")
        if isinstance(rationale, dict):
            sourced = rationale.get("sourced_evidence", [])
            if isinstance(sourced, list):
                evidence = [str(item).strip() for item in sourced if str(item).strip()]
                data["rationale"] = (
                    "Sourced evidence: " + "; ".join(evidence) if evidence else ""
                )
            else:
                data["rationale"] = str(sourced or "")
            assumptions = rationale.get("assumptions")
            if isinstance(assumptions, list) and not data.get("assumptions"):
                data["assumptions"] = assumptions
        if isinstance(data.get("falsification_thresholds"), dict):
            data["falsification_thresholds"] = []
        elif isinstance(data.get("falsification_thresholds"), list) and any(
            not isinstance(item, dict) for item in data["falsification_thresholds"]
        ):
            data["falsification_thresholds"] = []
        horizon = data.get("holding_horizon_days")
        if isinstance(horizon, dict):
            for key in ("max", "value", "min"):
                candidate = horizon.get(key)
                if isinstance(candidate, int) and not isinstance(candidate, bool):
                    data["holding_horizon_days"] = candidate
                    break
        elif isinstance(horizon, list):
            numeric_horizons = [
                item
                for item in horizon
                if isinstance(item, int) and not isinstance(item, bool)
            ]
            if numeric_horizons:
                data["holding_horizon_days"] = max(numeric_horizons)
        if data.get("expected_direction") is None:
            data["expected_direction"] = "null"
        elif isinstance(data.get("expected_direction"), str):
            exp_dir = str(data["expected_direction"]).strip()
            if len(exp_dir) > 256:
                data["expected_direction"] = exp_dir[:256]

        for list_field in (
            "falsification_criteria",
            "assumptions",
            "target_proxies",
            "target_categories",
            "target_field_keywords",
            "target_concepts",
            "target_data_descriptions",
            "target_field_descriptions",
            "supporting_claim_ids",
            "target_intents",
        ):
            if list_field in data:
                raw_val = data[list_field]
                if raw_val is None:
                    data[list_field] = []
                elif isinstance(raw_val, str):
                    val_str = raw_val.strip()
                    if not val_str:
                        data[list_field] = []
                    elif any(sep in val_str for sep in (",", ";", "\n")):
                        data[list_field] = [
                            item.strip()
                            for item in re.split(r"[,;\n]+", val_str)
                            if item.strip()
                        ]
                    else:
                        data[list_field] = [val_str]
                elif isinstance(raw_val, list):
                    data[list_field] = [
                        str(item).strip() for item in raw_val if str(item).strip()
                    ]
        # Consolidate target_concepts with legacy concept lists
        raw_concepts = data.get("target_concepts")
        if isinstance(raw_concepts, list) and raw_concepts:
            clean_concepts = [str(x).strip() for x in raw_concepts if str(x).strip()]
            data["target_concepts"] = clean_concepts
            if not data.get("target_data_descriptions"):
                data["target_data_descriptions"] = list(clean_concepts)
            if not data.get("target_atomic_concepts"):
                data["target_atomic_concepts"] = list(clean_concepts)
            if not data.get("target_field_descriptions"):
                data["target_field_descriptions"] = list(clean_concepts)
        else:
            legacy_concepts = (
                data.get("target_data_descriptions")
                or data.get("target_atomic_concepts")
                or data.get("target_field_descriptions")
                or []
            )
            if isinstance(legacy_concepts, list) and legacy_concepts:
                clean_legacy = [str(x).strip() for x in legacy_concepts if str(x).strip()]
                data["target_concepts"] = list(clean_legacy)
                if not data.get("target_data_descriptions"):
                    data["target_data_descriptions"] = list(clean_legacy)
                if not data.get("target_atomic_concepts"):
                    data["target_atomic_concepts"] = list(clean_legacy)
                if not data.get("target_field_descriptions"):
                    data["target_field_descriptions"] = list(clean_legacy)

        descs = data.get("target_field_descriptions")
        if descs and not data.get("target_data_descriptions"):
            data["target_data_descriptions"] = list(descs)
        if "target_atomic_concepts" in data:
            raw_c = data["target_atomic_concepts"]
            if isinstance(raw_c, list):
                data["target_atomic_concepts"] = [str(x).strip() for x in raw_c if str(x).strip()]
        elif data.get("target_data_descriptions"):
            data["target_atomic_concepts"] = list(data["target_data_descriptions"])
        if "target_intents" in data and isinstance(data["target_intents"], list):
            data["target_intents"] = data["target_intents"][:8]
        return data

    title: str = Field(min_length=1, max_length=256)
    statement: str = Field(min_length=1, max_length=2048)
    rationale: str = Field(default="", max_length=2048)
    mechanism: str | None = Field(default=None, max_length=2048)
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, max_length=64
    )
    target_proxies: list[str] = Field(default_factory=list, max_length=32)
    expected_direction: str = Field(default="positive", max_length=256)
    holding_horizon_days: int = Field(default=20, ge=1, le=10_000)
    falsification_criteria: list[str] = Field(default_factory=list, max_length=32)
    falsification_thresholds: list[FalsificationMetricThreshold] = Field(
        default_factory=list, max_length=32
    )
    target_categories: list[str] = Field(default_factory=list, max_length=16)
    target_field_keywords: list[str] = Field(default_factory=list, max_length=32)
    target_concepts: list[str] = Field(default_factory=list, max_length=16)
    target_data_descriptions: list[str] = Field(default_factory=list, max_length=16)
    target_field_descriptions: list[str] = Field(default_factory=list, max_length=16)
    target_atomic_concepts: list[str] = Field(default_factory=list, max_length=16)
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=8)
    target_intents: list[str] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=8)


class ResearchHypothesisBatch(StrictContractModel):
    """Batch container for multi-hypothesis formulation."""

    hypotheses: list[HypothesisFormulation] = Field(default_factory=list)


class HypothesisInput(StrictContractModel):
    """Strict input contract for Hypothesis Formulation and Pivot Tasks."""

    target_universe: str
    target_region: str
    active_theme: str = ""
    theme_guidance: str = ""
    category: str = ""
    category_guidance: str = ""
    claims_context: str = ""
    allocation_context: str = ""
    policy_context: str = ""
    historical_memory_context: str = ""
    available_catalog_categories: list[str] = Field(default_factory=list)
    catalog_anchors_context: str = ""
    target_holding_horizon_days: int = 20
    is_pivot: bool = False
    falsified_hypothesis_details: dict[str, Any] | None = None
    diagnostic_feedback: str | None = None
    custom_system_prompt: str | None = None
    custom_user_prompt: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _sync_category_and_theme(cls, data: Any) -> Any:
        if isinstance(data, dict):
            cat = data.get("category") or data.get("target_category")
            theme = data.get("active_theme") or data.get("selected_theme") or data.get("theme")
            if cat and not theme:
                data["active_theme"] = str(cat)
                data["category"] = str(cat)
            elif theme and not cat:
                data["category"] = str(theme)
                data["active_theme"] = str(theme)
            elif cat and theme:
                data["category"] = str(cat)
                data["active_theme"] = str(theme)

            cat_guide = data.get("category_guidance")
            theme_guide = data.get("theme_guidance")
            if cat_guide and not theme_guide:
                data["theme_guidance"] = str(cat_guide)
                data["category_guidance"] = str(cat_guide)
            elif theme_guide and not cat_guide:
                data["category_guidance"] = str(theme_guide)
                data["theme_guidance"] = str(theme_guide)
        return data
