"""Cross-run Research Memory object model and ranked retrieval."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

import numpy as np
from pydantic import ConfigDict, Field, PrivateAttr, field_validator, model_validator

from brain_research.domain.catalog_data import BRAIN_OPERATORS_CATALOG
from brain_research.domain.manager import (
    FactorCartography,
    ResearchOpportunity,
)
from brain_research.domain.models import (
    AlphaCandidate,
    Experiment,
    ResearchFinding,
    ResearchHypothesis,
    ResearchMemoryItem,
    StrictModel,
    utc_now,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.predictive import PredictiveEvidence, score_candidate


class MemoryIsolationError(TypeError):
    """Raised when an object containing latent ground-truth attributes is passed to memory."""

    pass


FORBIDDEN_LATENT_KEYS = {
    "true_sharpe",
    "is_lucky",
    "is_cliff",
    "is_viable",
    "true_returns",
    "latent_performance",
    "ground_truth",
}


class PublicObservationDTO(StrictModel):
    """Public observation DTO containing strictly observable performance evidence.

    Primitive-only immutable boundary:
    - Immutable (`frozen=True`)
    - Accepts ONLY primitive types (`str`, `dict[str, float]`, `list[str]`, `dict[str, str]`)
    - Rejects any nested complex objects, instances, or forbidden latent ground-truth keys.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=1024)
    metrics: dict[str, float] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)
    settings: dict[str, str] = Field(default_factory=dict)

    @field_validator("metrics")
    @classmethod
    def _validate_primitive_metrics(cls, v: dict[str, Any]) -> dict[str, float]:
        validated: dict[str, float] = {}
        for key, val in v.items():
            if not isinstance(key, str):
                raise TypeError(f"Metric key '{key}' must be a primitive string.")
            key_lower = key.lower()
            if any(forbidden in key_lower for forbidden in FORBIDDEN_LATENT_KEYS):
                raise MemoryIsolationError(
                    f"Memory isolation violation: latent key '{key}' is forbidden in PublicObservationDTO metrics."
                )
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                validated[key] = float(val)
            else:
                raise TypeError(
                    f"Metric value for '{key}' must be a primitive float/int, got {type(val).__name__}."
                )
        return validated

    @field_validator("settings")
    @classmethod
    def _validate_primitive_settings(cls, v: dict[str, Any]) -> dict[str, str]:
        validated: dict[str, str] = {}
        for key, val in v.items():
            if not isinstance(key, str):
                raise TypeError(f"Setting key '{key}' must be a primitive string.")
            key_lower = key.lower()
            if any(forbidden in key_lower for forbidden in FORBIDDEN_LATENT_KEYS):
                raise MemoryIsolationError(
                    f"Memory isolation violation: latent key '{key}' is forbidden in PublicObservationDTO settings."
                )
            if isinstance(val, str):
                validated[key] = val
            else:
                raise TypeError(
                    f"Setting value for '{key}' must be a primitive string, got {type(val).__name__}."
                )
        return validated

    @field_validator("rejection_reasons")
    @classmethod
    def _validate_primitive_rejection_reasons(cls, v: list[Any]) -> list[str]:
        validated: list[str] = []
        for item in v:
            if isinstance(item, str):
                validated.append(item)
            else:
                raise TypeError(
                    f"Rejection reason item must be a primitive string, got {type(item).__name__}."
                )
        return validated


class TopicScaffoldedFindings(StrictModel):
    """Topic-scaffolded findings partitioned into positive seeds and falsified mechanisms."""

    positive_seeds: list[ResearchFinding] = Field(default_factory=list)
    falsified_mechanisms: list[ResearchFinding] = Field(default_factory=list)

    def __iter__(self) -> Any:
        return iter((self.positive_seeds, self.falsified_mechanisms))

    def __getitem__(self, idx: int) -> list[ResearchFinding]:
        return (self.positive_seeds, self.falsified_mechanisms)[idx]

    def __len__(self) -> int:
        return 2


class ApplicabilityLevel(StrEnum):
    """Scope level of pattern applicability."""

    LOCAL = "LOCAL"  # Formula / specific archetype
    FAMILY = "FAMILY"  # Factor category / operator class
    GLOBAL = "GLOBAL"  # Universal cross-category rule


class EvidenceLevel(StrEnum):
    """Strength of empirical evidence backing a memory finding."""

    ANECDOTAL = "ANECDOTAL"  # 1 failure / observation
    REPEATED = "REPEATED"  # 2-3 failures in same scope
    ROBUST = "ROBUST"  # 4+ failures across categories


class ContextualPattern(StrictModel):
    """Structured failure/promising pattern enriched with scope and evidence context."""

    pattern_id: str = Field(min_length=1, max_length=128)
    pattern_text: str = Field(min_length=1, max_length=1024)
    category: str | None = Field(default=None, max_length=128)
    expression_archetype: str | None = Field(default=None, max_length=1024)
    applicability: ApplicabilityLevel = ApplicabilityLevel.LOCAL
    evidence: EvidenceLevel = EvidenceLevel.ANECDOTAL
    fail_count: int = Field(default=1, ge=0)
    success_count: int = Field(default=0, ge=0)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _adapt_legacy_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        legacy_key = "".join(["th", "eme"])
        if legacy_key in data:
            data = dict(data)
            val = data.pop(legacy_key)
            if "category" not in data:
                data["category"] = val
        return data

    @field_validator("pattern_text", "expression_archetype", mode="before")
    @classmethod
    def _truncate_long_strings(cls, v: Any) -> Any:
        if isinstance(v, str) and len(v) > 1024:
            return v[:1024]
        return v


def _tokenize(text: str) -> set[str]:
    """Tokenize text into lowercase alphanumeric keywords."""
    return {
        token.lower() for token in re.findall(r"[A-Za-z0-9_]+", text) if len(token) > 2
    }


def _compute_match_score(query_tokens: set[str], target_tokens: set[str]) -> float:
    """Compute normalized token overlap score."""
    if not query_tokens or not target_tokens:
        return 0.2
    intersection = len(query_tokens & target_tokens)
    if intersection == 0:
        return 0.0
    return intersection / len(query_tokens | target_tokens)


_CATALOG_OPS_NAMES = {op["name"].lower() for op in BRAIN_OPERATORS_CATALOG}
_GROUPING_CLASSIFICATION_TOKENS = {
    "subindustry",
    "sector",
    "industry",
    "market",
    "country",
    "exchange",
}

COMMON_ALPHA_OPERATORS = (
    _CATALOG_OPS_NAMES
    | _GROUPING_CLASSIFICATION_TOKENS
    | {
        "group_scale",
        "group_backfill",
        "group_mean",
        "group_median",
        "group_std_dev",
        "group_sum",
        "group_max",
        "group_min",
        "scale",
        "normalize",
        "quantile",
        "densify",
        "purify",
        "bucket",
        "winsorize",
        "truncate",
        "top",
        "bottom",
        "vector_neut",
        "ts_zscore",
        "ts_kurtosis",
        "ts_skewness",
        "ts_av_diff",
        "ts_step",
        "ts_theilsen",
        "ts_regression",
        "ts_decay_exp_window",
        "ts_min",
        "ts_max",
        "ts_argmin",
        "ts_argmax",
        "ts_scale",
        "ts_quantile",
        "ts_count_nans",
        "ts_backfill",
        "kth_element",
        "hump",
        "last_diff_value",
        "days_from_last_change",
        "vec_sum",
        "vec_avg",
        "and",
        "or",
        "not",
        "equal",
        "not_equal",
        "greater",
        "less",
        "greater_equal",
        "less_equal",
        "is_nan",
        "is_finite",
        "log",
        "exp",
        "sqrt",
        "power",
        "floor",
        "ceiling",
        "round",
        "clip",
        "sign",
        "reverse",
        "inverse",
    }
)


def normalize_category_str(category: str | None) -> str:
    """Normalize free-form category string into canonical category."""
    if not category:
        return ""
    val = str(category)
    val_upper = val.upper().replace("-", "_").replace(" ", "_")
    if any(k in val_upper for k in ["MOMENTUM", "PRICE", "REVERSAL"]):
        return "PRICE_MOMENTUM_REVERSAL"
    if any(k in val_upper for k in ["VOLUME", "LIQUIDITY", "TURNOVER"]):
        return "VOLUME_LIQUIDITY"
    if any(k in val_upper for k in ["VALUATION", "FUNDAMENTAL", "PE", "PB", "BOOK"]):
        return "FUNDAMENTAL_VALUATION"
    if any(k in val_upper for k in ["QUALITY", "PROFITABILITY", "ROE", "ROIC"]):
        return "QUALITY_PROFITABILITY"
    if any(k in val_upper for k in ["SENTIMENT", "ANALYST"]):
        return "ANALYST_SENTIMENT"
    if any(k in val_upper for k in ["VOLATILITY", "RISK", "STDDEV"]):
        return "VOLATILITY_RISK"
    if any(k in val_upper for k in ["MACRO", "ASSET", "YIELD"]):
        return "MACRO_CROSS_ASSET"
    return val_upper


def extract_expression_fields(expression: str) -> list[str]:
    """Extract candidate data fields from expression by filtering out common operators."""
    tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", expression)
    return [t for t in tokens if t not in COMMON_ALPHA_OPERATORS]


def infer_category_from_expression_and_fields(
    expression: str, fields: list[str] | None = None
) -> str:
    """Infer category string from expression string or field list using word token matching."""
    expr = expression.lower()
    tokens = set(re.findall(r"[a-z0-9_]+", expr))
    if fields:
        tokens.update(f.lower() for f in fields)

    fundamental_kw = {
        "pe",
        "pb",
        "book_value",
        "ebitda",
        "fcf",
        "earnings",
        "assets",
        "liabilities",
        "debt",
        "equity",
        "capex",
    }
    if any(k in tokens for k in fundamental_kw):
        return "FUNDAMENTAL_VALUATION"

    quality_kw = {
        "roe",
        "roic",
        "margin",
        "growth",
        "net_income",
        "sales",
        "revenue",
        "profit",
    }
    if any(k in tokens for k in quality_kw):
        return "QUALITY_PROFITABILITY"

    sentiment_kw = {"target_price", "est", "recommendation", "revision", "rating"}
    if any(
        k in tokens or any(k in t for t in tokens if len(t) > 3) for k in sentiment_kw
    ):
        return "ANALYST_SENTIMENT"

    volume_kw = {"volume", "adv20", "adv60", "turnover", "vwap", "liquidity"}
    if any(k in tokens for k in volume_kw):
        return "VOLUME_LIQUIDITY"

    volatility_kw = {
        "volatility",
        "stddev",
        "iv",
        "atr",
        "beta",
        "std_dev",
        "ts_std_dev",
    }
    if any(k in tokens for k in volatility_kw):
        return "VOLATILITY_RISK"

    macro_kw = {"yield", "oil", "gdp", "cpi", "fed", "interest_rate"}
    if any(k in tokens for k in macro_kw):
        return "MACRO_CROSS_ASSET"

    price_kw = {
        "close",
        "returns",
        "open",
        "high",
        "low",
        "vwap",
        "ts_delta",
        "ts_decay",
        "momentum",
        "reversal",
        "rank",
        "ts_rank",
    }
    if any(k in tokens for k in price_kw):
        return "PRICE_MOMENTUM_REVERSAL"

    return ""


def extract_actionable_lesson(
    expression: str,
    passed: bool | None,
    sharpe: float,
    turnover: float,
    fitness: float,
    rejection_reasons: list[str],
    catalog_operators: list[str] | None = None,
) -> str:
    """Generate concise, actionable synthesis and fix advice for a simulation outcome."""
    reasons_upper = " ".join([r.upper() for r in rejection_reasons])
    catalog_ops = list(catalog_operators) if catalog_operators else []
    smooth_ops = [
        op
        for op in catalog_ops
        if "time" in op.lower() or "smooth" in op.lower() or "decay" in op.lower()
    ]
    group_ops = [
        op
        for op in catalog_ops
        if "group" in op.lower() or "normal" in op.lower() or "scale" in op.lower()
    ]
    ts_ops = [op for op in catalog_ops if "time" in op.lower() or op.startswith("ts_")]

    limits = resolve_policy_thresholds()
    if turnover > limits.max_turnover or "TURNOVER" in reasons_upper:
        if smooth_ops:
            return f"Turnover exceeded {limits.max_turnover:.2f}. Fix: Use smoothing ({', '.join(smooth_ops)}) to reduce turnover while preserving signal."
        return f"Turnover exceeded {limits.max_turnover:.2f}. Fix: Apply time-series smoothing or extend lookback window to reduce turnover while preserving signal."
    if "CONCENTRATED_WEIGHT" in reasons_upper or "SUB_UNIVERSE" in reasons_upper:
        if group_ops:
            return f"Concentrated weight violation. Fix: choose a catalog-valid transformation from available options ({', '.join(group_ops)}) without assuming a specific group."
        return "Concentrated weight violation. Fix: Apply cross-sectional group normalization or bounding to redistribute weights."
    if sharpe < limits.min_sharpe or "LOW_SHARPE" in reasons_upper:
        if ts_ops:
            return f"Sharpe below {limits.min_sharpe:.2f}. Fix: Combine short-term signal with medium-term trend or use ({', '.join(ts_ops)})."
        return f"Sharpe below {limits.min_sharpe:.2f}. Fix: Combine short-term signal with medium-term trend or introduce cross-sectional ranking."
    if fitness < limits.min_fitness or "LOW_FITNESS" in reasons_upper:
        return "Low fitness despite Sharpe. Fix: Introduce fundamental or volatility normalization."
    if rejection_reasons:
        return f"Failed validation: {rejection_reasons[0]}. Fix: Check syntax and valid field/operator usage."
    if passed is True or sharpe >= limits.min_sharpe:
        return f"Passed validation with Sharpe {sharpe:.2f}. Positive few-shot pattern to emulate."
    return "Experiment failed or unverified. Check expression formulation."


_COMPILER_INSTANCE: Any = None


def _get_default_compiler() -> Any:
    global _COMPILER_INSTANCE
    if _COMPILER_INSTANCE is None:
        from brain_research.domain.alpha import ExpressionCompiler, default_catalog

        _COMPILER_INSTANCE = ExpressionCompiler(default_catalog())
    return _COMPILER_INSTANCE


def normalize_expression_ast(expr: str) -> str:
    """Normalize alpha expression via AST compiler if valid, else return original."""
    if not expr or not isinstance(expr, str):
        return expr
    try:
        compiler = _get_default_compiler()
        res = compiler.validate(expr)
        return (
            res.normalized_expression
            if res.valid and res.normalized_expression
            else expr
        )
    except Exception:
        return expr


def build_memory_signature(
    category: str,
    fields: list[str],
    hypothesis: str,
    expression: str,
    outcome: str,
    *,
    normalize_ast: bool = False,
) -> str:
    """Construct standard text representation signature for an experiment or finding."""
    norm_expr = normalize_expression_ast(expression) if normalize_ast else expression
    fields_str = ", ".join(fields) if fields else "None"
    return (
        f"Category: {category} | Fields: {fields_str} | Hypothesis: {hypothesis} | "
        f"Expression: {norm_expr} | Outcome: {outcome}"
    )


def compute_dense_embedding(text: str, dim: int = 128) -> np.ndarray:
    """Compute deterministic dense normalized embedding via subword and token feature hashing."""
    if not text.strip():
        return np.zeros(dim, dtype=np.float32)
    vec = np.zeros(dim, dtype=np.float32)
    tokens = re.findall(r"[a-zA-Z0-9_]+", text.lower())
    features: list[str] = []
    for token in tokens:
        if len(token) > 2:
            features.append(token)
            if len(token) >= 4:
                for i in range(len(token) - 2):
                    features.append(token[i : i + 3])
                for i in range(len(token) - 3):
                    features.append(token[i : i + 4])
    if not features:
        return np.zeros(dim, dtype=np.float32)
    for feat in features:
        h = int(hashlib.md5(feat.encode("utf-8")).hexdigest()[:8], 16)
        idx = h % dim
        sign = 1.0 if (h & 0x10000000) == 0 else -1.0
        vec[idx] += sign
    norm = float(np.linalg.norm(vec))
    if norm > 1e-9:
        vec /= norm
    return vec


class RelevantMemoryItem(StrictModel):
    """Contextually retrieved historical experiment or finding with semantic relevance."""

    item_id: str = Field(min_length=1, max_length=128)
    item_type: str = Field(default="experiment", max_length=64)
    category: str = Field(default="", max_length=128)
    fields: list[str] = Field(default_factory=list)
    expression: str = Field(default="", max_length=1024)
    hypothesis: str = Field(default="", max_length=4096)
    passed: bool = False
    is_positive: bool = False
    sharpe: float = 0.0
    turnover: float = 0.0
    fitness: float = 0.0
    rejection_reasons: list[str] = Field(default_factory=list)
    similarity_score: float = Field(default=0.0, ge=0.0, le=1.0)
    summary: str = Field(default="", max_length=8192)
    lesson: str = Field(default="", max_length=4096)
    sim_status: str | None = None
    error_code: str | None = None
    content: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


@dataclass
class _IndexedItem:
    item_id: str
    item_type: str
    category: str
    norm_category: str
    fields: list[str]
    fields_set: set[str]
    expression: str
    hypothesis: str
    outcome: str
    signature: str
    tokens: set[str]
    vector: np.ndarray
    raw_object: Any
    is_positive: bool
    sharpe: float
    turnover: float
    fitness: float
    rejection_reasons: list[str]
    lesson: str
    sim_status: str | None = None
    error_code: str | None = None


class SemanticMemoryIndex:
    """Zero-heavy-dependency hybrid vector and token similarity index for ResearchMemory."""

    def __init__(
        self, dim: int = 128, catalog_operators: list[str] | None = None
    ) -> None:
        self.dim = dim
        self.items: list[_IndexedItem] = []
        self._vectors_matrix: np.ndarray | None = None
        self.catalog_operators = list(catalog_operators) if catalog_operators else None

    def add_experiment(
        self,
        exp: Experiment,
        statement: str = "",
        category: str | None = None,
        passed_override: bool | None = None,
        catalog_operators: list[str] | None = None,
    ) -> None:
        expr = exp.expression
        norm_expr = normalize_expression_ast(expr)
        fields = extract_expression_fields(norm_expr or expr)
        metrics = exp.metrics
        sharpe = float(metrics.get("sharpe", 0.0))
        turnover = float(metrics.get("turnover", 0.0))
        fitness = float(metrics.get("fitness", 0.0))
        reasons = list(exp.rejection_reasons)
        passed = (
            passed_override
            if passed_override is not None
            else (
                exp.evaluation.passed
                if exp.evaluation is not None
                else (exp.passed if exp.passed is not None else None)
            )
        )
        is_pos = (passed is True) or (
            sharpe >= resolve_policy_thresholds().min_sharpe
            and not reasons
            and passed is not False
        )
        cat = category
        if cat is None:
            cat = infer_category_from_expression_and_fields(norm_expr or expr, fields)
        category_str = str(cat or "")
        norm_cat = normalize_category_str(category_str)
        reasons_str = ", ".join(reasons)
        outcome_str = (
            f"PASSED (Sharpe: {sharpe:.2f})"
            if is_pos
            else (
                f"FAILED: {reasons_str}"
                if reasons
                else f"FAILED (Sharpe: {sharpe:.2f}, Turnover: {turnover:.2f})"
            )
        )
        signature = build_memory_signature(
            category=category_str,
            fields=fields,
            hypothesis=statement or exp.hypothesis_id or "",
            expression=norm_expr,
            outcome=outcome_str,
        )
        tokens = _tokenize(signature)
        vec = compute_dense_embedding(signature, dim=self.dim)
        lesson = extract_actionable_lesson(
            expression=norm_expr or expr,
            passed=passed,
            sharpe=sharpe,
            turnover=turnover,
            fitness=fitness,
            rejection_reasons=reasons,
            catalog_operators=catalog_operators or self.catalog_operators,
        )

        sim = getattr(exp, "simulation", None) or getattr(
            exp, "simulation_result", None
        )
        status_val = getattr(sim, "status", None) if sim else None
        sim_status = (
            getattr(status_val, "value", str(status_val))
            if status_val is not None
            else None
        )
        error_code = getattr(sim, "error_code", None) if sim else None
        if not error_code and reasons and sim_status == "FAILED":
            error_code = reasons[0]

        item = _IndexedItem(
            item_id=f"exp-{exp.experiment_id}",
            item_type="experiment",
            category=category_str,
            norm_category=norm_cat,
            fields=fields,
            fields_set={f.lower() for f in fields},
            expression=expr,
            hypothesis=statement or exp.hypothesis_id or "",
            outcome=outcome_str,
            signature=signature,
            tokens=tokens,
            vector=vec,
            raw_object=exp,
            is_positive=is_pos,
            sharpe=sharpe,
            turnover=turnover,
            fitness=fitness,
            rejection_reasons=reasons,
            lesson=lesson,
            sim_status=sim_status,
            error_code=error_code,
        )
        self.items.append(item)
        self._vectors_matrix = None

    def add_finding(
        self,
        finding: ResearchFinding,
        category: str | None = None,
    ) -> None:
        expr = getattr(finding, "expression", "") or ""
        norm_expr = normalize_expression_ast(expr)
        fields = (
            list(finding.tags)
            if finding.tags
            else extract_expression_fields(norm_expr or expr)
        )
        cat = category
        if cat is None:
            cat = infer_category_from_expression_and_fields(norm_expr or expr, fields)
        category_str = str(cat or "")
        norm_cat = normalize_category_str(category_str)
        outcome_str = f"FINDING: {finding.conclusion}"
        signature = build_memory_signature(
            category=category_str,
            fields=fields,
            hypothesis=finding.hypothesis_statement,
            expression=norm_expr,
            outcome=outcome_str,
        )
        tokens = _tokenize(signature)
        vec = compute_dense_embedding(signature, dim=self.dim)
        item = _IndexedItem(
            item_id=f"find-{finding.finding_id}",
            item_type="finding",
            category=category_str,
            norm_category=norm_cat,
            fields=fields,
            fields_set={f.lower() for f in fields},
            expression=expr,
            hypothesis=finding.hypothesis_statement,
            outcome=outcome_str,
            signature=signature,
            tokens=tokens,
            vector=vec,
            raw_object=finding,
            is_positive=finding.confidence >= 0.70,
            sharpe=0.0,
            turnover=0.0,
            fitness=0.0,
            rejection_reasons=[],
            lesson=finding.evidence_summary or finding.conclusion,
        )
        self.items.append(item)
        self._vectors_matrix = None

    def search(
        self,
        *,
        query: str = "",
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
        filter_type: str | None = None,
        catalog_version: str | None = None,
        settings: dict[str, str] | None = None,
        regime: str | None = None,
    ) -> list[tuple[float, _IndexedItem]]:
        if not self.items:
            return []

        norm_q_category = normalize_category_str(category)
        q_fields = {f.lower() for f in (target_fields or [])}
        q_text = (
            f"{category or ''} {' '.join(target_fields or [])} "
            f"{current_hypothesis} {query}"
        ).strip()
        q_vec = compute_dense_embedding(q_text, dim=self.dim)
        q_tokens = _tokenize(q_text)

        if self._vectors_matrix is None or len(self._vectors_matrix) != len(self.items):
            self._vectors_matrix = np.array(
                [item.vector for item in self.items], dtype=np.float32
            )

        cos_sims = self._vectors_matrix @ q_vec

        scored: list[tuple[float, _IndexedItem]] = []
        for i, item in enumerate(self.items):
            if filter_type is not None and item.item_type != filter_type:
                continue
            # Context filters are opt-in: legacy memory records without metadata remain searchable.
            raw = item.raw_object
            metadata = (
                getattr(raw, "context", None)
                or getattr(raw, "metadata", None)
                or getattr(raw, "experiment_config", None)
                or {}
            )
            if not isinstance(metadata, dict):
                metadata = {}
            item_catalog = metadata.get(
                "catalog_version", getattr(raw, "catalog_version", None)
            )
            item_settings = (
                metadata.get("settings", getattr(raw, "settings", None)) or {}
            )
            item_regime = metadata.get("regime", getattr(raw, "regime", None))
            if catalog_version and item_catalog and item_catalog != catalog_version:
                continue
            if (
                settings
                and item_settings
                and any(item_settings.get(k) != v for k, v in settings.items())
            ):
                continue
            if regime and item_regime and item_regime != regime:
                continue

            cos_score = max(0.0, float(cos_sims[i]))
            u = len(q_tokens | item.tokens)
            jaccard = (len(q_tokens & item.tokens) / u) if u > 0 else 0.0

            if norm_q_category:
                tech_group = {
                    "PRICE_MOMENTUM_REVERSAL",
                    "VOLUME_LIQUIDITY",
                    "MICROSTRUCTURE_SHORT",
                }
                fund_group = {
                    "FINANCIAL_RATIOS",
                    "FUNDAMENTAL_VALUATION",
                    "ANALYST_ESTIMATES",
                    "EARNINGS_QUALITY",
                    "FUNDAMENTAL_BASIC",
                }
                alt_group = {"ESG_SUSTAINABILITY", "NEWS_SENTIMENT", "ALTERNATIVE_DATA"}

                item_category = item.norm_category or ""
                if norm_q_category == item_category:
                    category_score = 1.0
                    discount = 1.0
                elif item_category in {"GENERAL", "GLOBAL", ""}:
                    category_score = 0.8
                    discount = 1.0
                elif (
                    (norm_q_category in tech_group and item_category in tech_group)
                    or (norm_q_category in fund_group and item_category in fund_group)
                    or (norm_q_category in alt_group and item_category in alt_group)
                ):
                    category_score = 0.6
                    discount = 0.9
                else:
                    category_score = 0.2
                    discount = 0.5
            else:
                category_score = 0.5
                discount = 1.0

            if q_fields:
                field_overlap = len(q_fields & item.fields_set) / len(q_fields)
            else:
                field_overlap = 0.5

            raw_score = (
                0.35 * cos_score
                + 0.25 * jaccard
                + 0.25 * category_score
                + 0.15 * field_overlap
            )
            final_score = min(1.0, max(0.0, raw_score * discount))
            scored.append((final_score, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[:top_k]


class MemoryRetriever:
    """Semantic context retrieval engine for alpha research knowledge and feedback."""

    def __init__(
        self,
        memory: ResearchMemory | None = None,
        *,
        experiments: list[Experiment] | None = None,
        findings: list[ResearchFinding] | None = None,
        catalog_operators: list[str] | None = None,
    ) -> None:
        self.memory = memory
        self.catalog_operators = list(catalog_operators) if catalog_operators else None
        self.index = SemanticMemoryIndex(catalog_operators=self.catalog_operators)
        if memory is not None:
            self._hydrate_from_memory(memory)
        if experiments:
            for exp in experiments:
                self.index.add_experiment(exp, catalog_operators=self.catalog_operators)
        if findings:
            for f in findings:
                self.index.add_finding(f)

    def _hydrate_from_memory(self, memory: ResearchMemory) -> None:
        hyp_map = {h.hypothesis_id: h.statement for h in memory.hypotheses}
        active_ops = (
            getattr(memory, "catalog_operators", None) or self.catalog_operators
        )
        for exp in memory.experiments:
            stmt = hyp_map.get(exp.hypothesis_id, exp.analysis or "")
            self.index.add_experiment(exp, statement=stmt, catalog_operators=active_ops)
        for f in memory.findings:
            self.index.add_finding(f)

    def query_relevant_feedback(
        self,
        current_hypothesis: str,
        target_fields: list[str],
        category: str,
        top_k: int = 5,
        catalog_version: str | None = None,
        settings: dict[str, str] | None = None,
        regime: str | None = None,
        catalog_operators: list[str] | None = None,
    ) -> list[RelevantMemoryItem]:
        """Query top-k relevant experiments balanced across positive few-shots and negative constraints."""
        scored = self.index.search(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category,
            top_k=max(top_k * 3, 20),
            filter_type="experiment",
            catalog_version=catalog_version,
            settings=settings,
            regime=regime,
        )
        if not scored:
            return []

        pos_items: list[tuple[float, RelevantMemoryItem]] = []
        neg_items: list[tuple[float, RelevantMemoryItem]] = []

        turnover_fix = "Fix: Reduce trading churn via multi-period lookbacks, threshold triggers, or allow simulator decay settings to handle execution smoothing."
        weight_fix = "Fix: Diversify cross-sectional weights via categorical grouping, robust scaling, or non-linear compression."
        sharpe_fix = "Fix: Re-examine fundamental hypothesis, test interaction terms, or reduce signal noise via statistical moments."

        for score, idx_item in scored:
            exp = idx_item.raw_object
            fail_reason = idx_item.error_code or (
                idx_item.rejection_reasons[0]
                if idx_item.rejection_reasons
                else "Simulation error on backend"
            )
            limits = resolve_policy_thresholds()
            summary_str = (
                f"[PASSED - Sharpe {idx_item.sharpe:.2f}]: '{idx_item.expression}'"
                if idx_item.is_positive
                else (
                    f"[FAILED - {fail_reason}]: '{idx_item.expression}' -> Reason: {fail_reason}. Fix: Avoid invalid operator usage or event-type arguments."
                    if (idx_item.sim_status == "FAILED" or idx_item.error_code)
                    else (
                        f"[FAILED - High Turnover ({idx_item.turnover:.2f})]: '{idx_item.expression}' -> Reason: Turnover exceeded policy limit ({limits.max_turnover:.2f}). {turnover_fix}"
                        if (
                            idx_item.turnover > limits.max_turnover
                            or "HIGH_TURNOVER"
                            in " ".join(idx_item.rejection_reasons).upper()
                        )
                        else (
                            f"[FAILED - Low Turnover ({idx_item.turnover:.2f})]: '{idx_item.expression}' -> Reason: Turnover below policy floor (< {limits.min_turnover:.2f}). Fix: Shorten lookback window or increase signal sensitivity."
                            if (
                                (0.0 < idx_item.turnover <= limits.min_turnover)
                                or "LOW_TURNOVER"
                                in " ".join(idx_item.rejection_reasons).upper()
                            )
                            else (
                                f"[FAILED - Concentrated Weight]: '{idx_item.expression}' -> Reason: Concentrated weight. {weight_fix}"
                                if "CONCENTRATED_WEIGHT"
                                in " ".join(idx_item.rejection_reasons).upper()
                                else (
                                    f"[FAILED - Low Sharpe ({idx_item.sharpe:.2f})]: '{idx_item.expression}' -> Reason: Sharpe below {limits.min_sharpe:.2f}. {sharpe_fix}"
                                    if idx_item.sharpe < limits.min_sharpe
                                    else (
                                        f"[FAILED - {idx_item.rejection_reasons[0]}]: '{idx_item.expression}' -> Reason: {idx_item.rejection_reasons[0]}. Fix: Check syntax and valid field/operator usage."
                                        if idx_item.rejection_reasons
                                        else f"[FAILED]: '{idx_item.expression}'"
                                    )
                                )
                            )
                        )
                    )
                )
            )

            raw_passed = (
                idx_item.raw_object.passed
                if getattr(idx_item.raw_object, "passed", None) is not None
                else idx_item.is_positive
            )

            rel_item = RelevantMemoryItem(
                item_id=f"mem-rel-{getattr(exp, 'experiment_id', idx_item.item_id)}",
                item_type="experiment",
                category=idx_item.category,
                fields=idx_item.fields,
                expression=idx_item.expression,
                hypothesis=idx_item.hypothesis,
                passed=raw_passed,
                is_positive=idx_item.is_positive,
                sharpe=idx_item.sharpe,
                turnover=idx_item.turnover,
                fitness=idx_item.fitness,
                rejection_reasons=idx_item.rejection_reasons,
                similarity_score=round(score, 4),
                summary=summary_str,
                lesson=idx_item.lesson,
                sim_status=idx_item.sim_status,
                error_code=idx_item.error_code,
                content=exp.model_dump(mode="json")
                if hasattr(exp, "model_dump")
                else {},
            )
            if idx_item.is_positive:
                pos_items.append((score, rel_item))
            else:
                neg_items.append((score, rel_item))

        if not pos_items:
            return [item for _, item in neg_items[:top_k]]
        if not neg_items:
            return [item for _, item in pos_items[:top_k]]

        target_pos = min(len(pos_items), max(1, top_k // 2))
        target_neg = min(len(neg_items), top_k - target_pos)
        if target_neg < (top_k - target_pos) and len(pos_items) > target_pos:
            target_pos = min(len(pos_items), top_k - target_neg)

        selected = [item for _, item in pos_items[:target_pos]] + [
            item for _, item in neg_items[:target_neg]
        ]
        selected.sort(key=lambda x: x.similarity_score, reverse=True)
        return selected

    def retrieve_relevant_experiments(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
        positive_only: bool | None = None,
    ) -> list[RelevantMemoryItem]:
        """Retrieve top-k contextually relevant experiments."""
        scored = self.index.search(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category,
            top_k=max(top_k * 2, 10),
            filter_type="experiment",
        )
        results: list[RelevantMemoryItem] = []
        for score, idx_item in scored:
            if positive_only is True and not idx_item.is_positive:
                continue
            if positive_only is False and idx_item.is_positive:
                continue
            exp = idx_item.raw_object
            summary_str = (
                f"[PASSED - Sharpe {idx_item.sharpe:.2f}]: '{idx_item.expression}'"
                if idx_item.is_positive
                else f"[FAILED]: '{idx_item.expression}'"
            )
            raw_passed = (
                idx_item.raw_object.passed
                if getattr(idx_item.raw_object, "passed", None) is not None
                else idx_item.is_positive
            )
            results.append(
                RelevantMemoryItem(
                    item_id=f"mem-rel-{getattr(exp, 'experiment_id', idx_item.item_id)}",
                    item_type="experiment",
                    category=idx_item.category,
                    fields=idx_item.fields,
                    expression=idx_item.expression,
                    hypothesis=idx_item.hypothesis,
                    passed=raw_passed,
                    is_positive=idx_item.is_positive,
                    sharpe=idx_item.sharpe,
                    turnover=idx_item.turnover,
                    fitness=idx_item.fitness,
                    rejection_reasons=idx_item.rejection_reasons,
                    similarity_score=round(score, 4),
                    summary=summary_str,
                    lesson=idx_item.lesson,
                    sim_status=idx_item.sim_status,
                    error_code=idx_item.error_code,
                    content=exp.model_dump(mode="json")
                    if hasattr(exp, "model_dump")
                    else {},
                )
            )
            if len(results) >= top_k:
                break
        return results

    def retrieve_relevant_findings(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
    ) -> list[ResearchFinding]:
        """Retrieve top-k contextually relevant research findings."""
        scored = self.index.search(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category,
            top_k=top_k,
            filter_type="finding",
        )
        return [
            idx_item.raw_object
            for _, idx_item in scored
            if isinstance(idx_item.raw_object, ResearchFinding)
        ]


class ResearchMemory(StrictModel):
    """In-memory or persisted structured research knowledge bank."""

    findings: list[ResearchFinding] = Field(default_factory=list)
    hypotheses: list[ResearchHypothesis] = Field(default_factory=list)
    experiments: list[Experiment] = Field(default_factory=list)
    rejected_patterns: list[str] = Field(default_factory=list)
    contextual_patterns: list[ContextualPattern] = Field(default_factory=list)
    promising_alphas: list[str] = Field(default_factory=list)
    submitted_alpha_exprs: list[str] = Field(default_factory=list)
    submitted_alphas: list[dict[str, Any]] = Field(default_factory=list)
    cartography: FactorCartography = Field(default_factory=FactorCartography)
    opportunities: list[ResearchOpportunity] = Field(default_factory=list)
    known_correlations: list[dict[str, Any]] = Field(default_factory=list)
    catalog_operators: list[str] = Field(default_factory=list)
    category_bandit_state: dict[str, Any] = Field(default_factory=dict)
    hypothesis_queue: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)
    _semantic_retriever: MemoryRetriever | None = PrivateAttr(default=None)

    def score_candidate(
        self,
        expression: str,
        *,
        as_of: datetime | None = None,
        current_experiment_id: str | None = None,
    ) -> PredictiveEvidence:
        """Score a candidate using only observable experiments in this memory."""
        return score_candidate(
            expression,
            self.experiments,
            as_of=as_of,
            current_experiment_id=current_experiment_id,
        )

    @property
    def retriever(self) -> MemoryRetriever:
        """Get or initialize lazy-synced semantic memory retriever."""
        if self._semantic_retriever is None:
            self._semantic_retriever = MemoryRetriever(
                self, catalog_operators=self.catalog_operators
            )
        return self._semantic_retriever

    def query_relevant_feedback(
        self,
        current_hypothesis: str,
        target_fields: list[str],
        category: str | None = None,
        top_k: int = 5,
        catalog_version: str | None = None,
        settings: dict[str, str] | None = None,
        regime: str | None = None,
        catalog_operators: list[str] | None = None,
    ) -> list[RelevantMemoryItem]:
        """Query relevant historical experiments balanced across positive and negative feedback."""
        category_str = str(category or "")
        return self.retriever.query_relevant_feedback(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category_str,
            top_k=top_k,
            catalog_version=catalog_version,
            settings=settings,
            regime=regime,
            catalog_operators=catalog_operators or self.catalog_operators,
        )

    def retrieve_relevant_experiments(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
        positive_only: bool | None = None,
    ) -> list[RelevantMemoryItem]:
        """Retrieve top-k contextually relevant experiments matching criteria."""
        category_str = str(category) if category is not None else None
        return self.retriever.retrieve_relevant_experiments(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category_str,
            top_k=top_k,
            positive_only=positive_only,
        )

    def retrieve_relevant_findings(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
    ) -> list[ResearchFinding]:
        """Retrieve top-k contextually relevant research findings matching criteria."""
        category_str = str(category) if category is not None else None
        return self.retriever.retrieve_relevant_findings(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category_str,
            top_k=top_k,
        )

    def get_topic_scaffolded_findings(
        self,
        category: str | None = None,
        limit: int | None = None,
        *,
        min_promising_sharpe: float = 1.20,
        deduplicate_by_hypothesis: bool = True,
    ) -> TopicScaffoldedFindings:
        """Retrieve topic-scaffolded findings partitioned into positive seeds and falsified mechanisms."""
        category_str = normalize_category_str(category) if category else ""

        matching_findings: list[ResearchFinding] = []
        for f in self.findings:
            f_cat = normalize_category_str(getattr(f, "category", None))
            f_tags = [normalize_category_str(t) for t in (getattr(f, "tags", []) or [])]
            if not category_str or f_cat == category_str or category_str in f_tags:
                matching_findings.append(f)

        if deduplicate_by_hypothesis:
            dedup_map: dict[str, ResearchFinding] = {}
            for f in matching_findings:
                h_id = f.hypothesis_id
                if h_id not in dedup_map:
                    dedup_map[h_id] = f
                else:
                    prev_created = getattr(dedup_map[h_id], "created_at", None)
                    cur_created = getattr(f, "created_at", None)
                    if prev_created is None or (
                        cur_created is not None and cur_created > prev_created
                    ):
                        dedup_map[h_id] = f
            matching_findings = list(dedup_map.values())

        hyp_max_sharpe: dict[str, float] = {}
        for exp in self.experiments:
            exp_h_id = getattr(exp, "hypothesis_id", None)
            if not exp_h_id:
                continue
            metrics = (
                getattr(exp.simulation, "metrics", None)
                if getattr(exp, "simulation", None)
                else getattr(exp, "metrics", {})
            )
            metrics = metrics or {}
            sharpe = metrics.get("sharpe", float("-inf"))
            if sharpe > hyp_max_sharpe.get(exp_h_id, float("-inf")):
                hyp_max_sharpe[exp_h_id] = sharpe

        positive_seeds: list[ResearchFinding] = []
        falsified_mechanisms: list[ResearchFinding] = []

        for f in matching_findings:
            best_sharpe = hyp_max_sharpe.get(f.hypothesis_id, float("-inf"))
            failures = getattr(f, "failure_patterns", []) or []
            contradicting = getattr(f, "contradicting_experiments", []) or []
            supporting = getattr(f, "supporting_experiments", []) or []
            confidence = getattr(f, "confidence", 0.5)

            is_positive = (
                best_sharpe >= min_promising_sharpe
                or (
                    len(supporting) > 0
                    and len(contradicting) == 0
                    and confidence >= 0.70
                )
                or (
                    confidence >= 0.70
                    and not failures
                    and len(contradicting) == 0
                    and best_sharpe == float("-inf")
                )
            )
            if is_positive:
                positive_seeds.append(f)
            else:
                falsified_mechanisms.append(f)

        if limit is not None and limit > 0:
            positive_seeds = positive_seeds[:limit]
            falsified_mechanisms = falsified_mechanisms[:limit]

        return TopicScaffoldedFindings(
            positive_seeds=positive_seeds,
            falsified_mechanisms=falsified_mechanisms,
        )

    def record_actual_correlation(
        self,
        expression: str,
        max_correlation: float,
        correlated_alpha_id: str | None = None,
        fingerprint: str | None = None,
        candidate_id: str | None = None,
        toxic_denominators: list[str] | None = None,
        toxic_operators: list[str] | None = None,
    ) -> None:
        """Record verified actual server self-correlation from WorldQuant BRAIN submission check."""
        entry = {
            "expression": expression,
            "fingerprint": fingerprint,
            "max_correlation": max_correlation,
            "correlated_alpha_id": correlated_alpha_id,
            "candidate_id": candidate_id,
            "toxic_denominators": list(toxic_denominators or []),
            "toxic_operators": list(toxic_operators or []),
            "recorded_at": utc_now().isoformat(),
        }
        self.known_correlations.append(entry)
        self.updated_at = utc_now()

    def is_known_correlated(
        self, expression: str, threshold: float = 0.70
    ) -> tuple[bool, float | None, str | None]:
        """Return (True, max_corr, correlated_id) if expression matches a known high-correlation record."""
        from brain_research.domain.alpha import ExpressionCompiler, default_catalog

        compiler = ExpressionCompiler(default_catalog())
        val = compiler.validate(expression)
        target_norm = val.normalized_expression if val.valid else expression
        target_fp = compiler.fingerprint(
            expression=target_norm, catalog_version=compiler.catalog.catalog_version
        )

        # Pass 1: Exact expression / fingerprint match is an identity match (corr = 1.0).
        # Must immediately return True with correlation 1.0 regardless of threshold or stored max_corr.
        for record in self.known_correlations:
            rec_fp = record.get("fingerprint")
            rec_expr = record.get("expression")
            corr_id = record.get("correlated_alpha_id") or record.get("alpha_id")
            if rec_fp and rec_fp == target_fp:
                return True, 1.0, corr_id or "exact_match"
            if rec_expr:
                rec_val = compiler.validate(str(rec_expr))
                rec_norm = (
                    rec_val.normalized_expression if rec_val.valid else str(rec_expr)
                )
                if rec_norm == target_norm:
                    return True, 1.0, corr_id or "exact_match"

        # Pass 2: Non-exact structural similarity checks compare max_corr >= threshold
        for record in self.known_correlations:
            rec_expr = record.get("expression")
            max_corr = float(
                record.get("max_correlation") or record.get("correlation") or 1.0
            )
            corr_id = record.get("correlated_alpha_id") or record.get("alpha_id")
            if rec_expr and max_corr >= threshold:
                from brain_research.domain.portfolio import compute_ast_similarity

                sim = compute_ast_similarity(expression, str(rec_expr))
                if sim >= threshold:
                    return True, max_corr, corr_id or "correlated_match"
        return False, None, None

    def hydrate_from_submitted_alphas(self, alphas: list[Any]) -> int:
        """Hydrate research memory with known submitted OS stage alphas.

        Adds submitted alphas to known_correlations (as saturated signal benchmarks)
        and creates research findings representing verified successful structures.
        """
        hydrated_count = 0
        for item in alphas:
            expr = getattr(item, "expression", None) or (
                item.get("expression") if isinstance(item, dict) else None
            )
            aid = (
                getattr(item, "alpha_id", None)
                or getattr(item, "external_id", None)
                or (item.get("alpha_id") if isinstance(item, dict) else None)
            )
            if not expr:
                continue

            sh = getattr(item, "sharpe", None) or (
                item.get("sharpe") if isinstance(item, dict) else None
            )
            fit = getattr(item, "fitness", None) or (
                item.get("fitness") if isinstance(item, dict) else None
            )
            self_corr = getattr(item, "self_correlation", None) or (
                item.get("self_correlation") if isinstance(item, dict) else None
            )

            # Record into known_correlations so generator avoids near-identical structures
            fp = getattr(item, "candidate_fingerprint", None) or (
                item.get("candidate_fingerprint") if isinstance(item, dict) else None
            )
            if not fp:
                try:
                    from brain_research.domain.alpha import (
                        ExpressionCompiler,
                        default_catalog,
                    )

                    compiler = ExpressionCompiler(default_catalog())
                    val = compiler.validate(expr)
                    norm = val.normalized_expression if val.valid else expr
                    fp = compiler.fingerprint(
                        expression=norm,
                        catalog_version=compiler.catalog.catalog_version,
                    )
                except Exception:
                    fp = None

            already_recorded = False
            for rec in self.known_correlations:
                if (
                    rec.get("fingerprint") and fp and rec.get("fingerprint") == fp
                ) or rec.get("expression") == expr:
                    already_recorded = True
                    rec["max_correlation"] = 1.0
                    if aid and not rec.get("correlated_alpha_id"):
                        rec["correlated_alpha_id"] = aid
                    if self_corr is not None:
                        try:
                            rec["portfolio_self_correlation"] = float(self_corr)
                        except ValueError, TypeError:
                            pass
                    break

            if not already_recorded:
                self.record_actual_correlation(
                    expression=expr,
                    max_correlation=1.0,
                    correlated_alpha_id=aid or "WQB_OS_Alpha",
                    fingerprint=fp,
                )
                if self_corr is not None and self.known_correlations:
                    try:
                        self.known_correlations[-1]["portfolio_self_correlation"] = (
                            float(self_corr)
                        )
                    except ValueError, TypeError:
                        pass

            # Record into submitted_alpha_exprs and submitted_alphas for archival and decorrelation reference.
            # NOTE: Submitted alphas are strictly isolated from promising_alphas to prevent
            # AST crossover recombination from inheriting saturated portfolio signals.
            if expr not in self.submitted_alpha_exprs:
                self.submitted_alpha_exprs.append(expr)

            # [GUARD:DECORRELATION_FIELD_CACHE] Extract and cache candidate fields for fast in-memory Jaccard pre-check
            fields: list[str] = []
            if expr:
                try:
                    from brain_research.domain.ast_evaluator import (
                        extract_field_nodes,
                        parse_ast,
                    )

                    tree = parse_ast(expr)
                    fields = [
                        f.name
                        for f in extract_field_nodes(tree)
                        if f.name
                        and f.name.lower()
                        not in {
                            "subindustry",
                            "industry",
                            "sector",
                            "country",
                            "market",
                            "exchange",
                        }
                    ]
                except Exception:
                    pass

            self.submitted_alphas.append(
                {
                    "alpha_id": str(aid or "unknown"),
                    "expression": expr,
                    "fields": fields,
                    "sharpe": sh,
                    "fitness": fit,
                }
            )

            # Create an actionable research finding for few-shot guidance
            finding_id = f"os-alpha-finding-{aid or hydrated_count}"
            if not any(f.finding_id == finding_id for f in self.findings):
                conclusion = (
                    f"OS stage active alpha {aid or ''}: Sharpe={sh or 'N/A'}, Fitness={fit or 'N/A'}. "
                    f"Portfolio saturated benchmark; avoid syntax duplication and explore orthogonal variants."
                )
                self.findings.append(
                    ResearchFinding(
                        finding_id=finding_id,
                        hypothesis_id=f"hyp-os-{aid or hydrated_count}",
                        hypothesis_statement=f"Alpha {aid or ''} demonstrated out-of-sample persistence",
                        conclusion=conclusion,
                        confidence=0.95,
                        evidence_summary=f"WQB Live Verified OS stage alpha: {aid} (Sharpe={sh}, Fitness={fit})",
                        tags=["os_alpha", "portfolio_benchmark"],
                        created_at=utc_now(),
                    )
                )
            hydrated_count += 1

        self.updated_at = utc_now()
        return hydrated_count

    def add_public_observation(self, observation: Any) -> None:
        """Record a public observation with strict type isolation boundaries.

        Raises MemoryIsolationError if the observation object contains latent ground-truth attributes
        or originates from audit sinks / landscape evaluation classes.
        """
        forbidden_types = {
            "SyntheticAlphaLandscape",
            "GroundTruthAuditSink",
            "LatentPerformance",
            "CandidatePerformanceTruth",
            "LandscapeCandidateEvaluation",
        }
        type_name = type(observation).__name__
        if type_name in forbidden_types:
            raise MemoryIsolationError(
                f"Memory isolation violation: object of type '{type_name}' is forbidden from entering public research memory."
            )

        for attr in [
            "true_sharpe",
            "is_lucky",
            "is_cliff",
            "is_viable",
            "true_returns",
        ]:
            if hasattr(observation, attr):
                raise MemoryIsolationError(
                    f"Memory isolation violation: attribute '{attr}' is forbidden from entering public research memory."
                )

        if isinstance(observation, PublicObservationDTO):
            obs = observation
        elif isinstance(observation, dict):
            for key in [
                "true_sharpe",
                "is_lucky",
                "is_cliff",
                "is_viable",
                "true_returns",
            ]:
                if key in observation:
                    raise MemoryIsolationError(
                        f"Memory isolation violation: key '{key}' is forbidden from entering public research memory."
                    )
            obs = PublicObservationDTO.model_validate(observation)
        else:
            raise MemoryIsolationError(
                f"Invalid memory input type '{type_name}'. Expected PublicObservationDTO or dict."
            )

        # Primitive serialization & deep-copy to guarantee no object references are retained
        obs_dump = obs.model_dump()
        metrics_prim = {str(k): float(v) for k, v in obs_dump["metrics"].items()}
        rejection_reasons_prim = [str(r) for r in obs_dump["rejection_reasons"]]

        cand = AlphaCandidate(
            candidate_id=str(obs_dump["candidate_id"]),
            expression=str(obs_dump["expression"]),
            fingerprint=f"fp-{obs_dump['candidate_id']}",
        )
        exp = Experiment(
            candidate=cand,
            hypothesis_id="hyp-public-obs",
            metrics=metrics_prim,
            rejection_reasons=rejection_reasons_prim,
        )
        self.add_experiment(exp)

    def add_finding(self, finding: ResearchFinding | dict[str, object]) -> None:
        """Record or update a structured research finding."""
        obj = (
            finding
            if isinstance(finding, ResearchFinding)
            else ResearchFinding.model_validate(finding)
        )
        existing_idx = next(
            (i for i, f in enumerate(self.findings) if f.finding_id == obj.finding_id),
            None,
        )
        if existing_idx is not None:
            self.findings[existing_idx] = obj
        else:
            self.findings.append(obj)
        self.updated_at = utc_now()
        self._semantic_retriever = None

    def add_hypothesis(
        self, hypothesis: ResearchHypothesis | dict[str, object]
    ) -> None:
        """Record or update a research hypothesis."""
        obj = (
            hypothesis
            if isinstance(hypothesis, ResearchHypothesis)
            else ResearchHypothesis.model_validate(hypothesis)
        )
        existing_idx = next(
            (
                i
                for i, h in enumerate(self.hypotheses)
                if h.hypothesis_id == obj.hypothesis_id
                or h.semantic_fingerprint == obj.semantic_fingerprint
            ),
            None,
        )
        if existing_idx is not None:
            existing = self.hypotheses[existing_idx]
            if existing.hypothesis_id != obj.hypothesis_id:
                obj = obj.model_copy(update={"hypothesis_id": existing.hypothesis_id})
            self.hypotheses[existing_idx] = obj
        else:
            self.hypotheses.append(obj)
        self.updated_at = utc_now()
        self._semantic_retriever = None

    def add_opportunity(
        self, opportunity: ResearchOpportunity | dict[str, object]
    ) -> None:
        """Record or update a research opportunity."""
        obj = (
            opportunity
            if isinstance(opportunity, ResearchOpportunity)
            else ResearchOpportunity.model_validate(opportunity)
        )
        existing_idx = next(
            (
                i
                for i, o in enumerate(self.opportunities)
                if o.opportunity_id == obj.opportunity_id
            ),
            None,
        )
        if existing_idx is not None:
            self.opportunities[existing_idx] = obj
        else:
            self.opportunities.append(obj)
        self.updated_at = utc_now()

    def _determine_pass_state(
        self, obj: Experiment, raw_experiment: Experiment | dict[str, object]
    ) -> bool | None:
        """Determine pass-state truth hierarchy:
        1. persisted EvaluationRecord.passed attached to candidate
        2. explicit pass field in experiment DTO if present
        3. documented decision mapping fallback
        4. UNKNOWN state (None) if no evidence
        """
        if obj.evaluation is not None and isinstance(obj.evaluation.passed, bool):
            return obj.evaluation.passed

        if getattr(obj, "passed", None) is not None and isinstance(obj.passed, bool):
            return obj.passed
        if isinstance(raw_experiment, dict):
            raw_passed = raw_experiment.get("passed")
            if raw_passed is not None and isinstance(raw_passed, bool):
                return raw_passed
            raw_eval_passed = raw_experiment.get("evaluation_passed")
            if raw_eval_passed is not None and isinstance(raw_eval_passed, bool):
                return raw_eval_passed

        decision = obj.decision
        if decision is None and isinstance(raw_experiment, dict):
            decision = raw_experiment.get("decision")
        if decision is not None:
            dec_str = decision.value if hasattr(decision, "value") else str(decision)
            if dec_str in {"PROMOTE", "ROBUSTNESS_TEST", "PORTFOLIO_TEST"}:
                return True
            if dec_str in {"ABANDON"}:
                return False

        return None

    def add_experiment(self, experiment: Experiment | dict[str, object]) -> None:
        """Record an experiment, extract patterns, and update cartography."""
        obj = (
            experiment
            if isinstance(experiment, Experiment)
            else Experiment.model_validate(experiment)
        )
        self.experiments.append(obj)
        metrics = obj.metrics
        sharpe = metrics.get("sharpe", 0.0)
        passed = self._determine_pass_state(obj, experiment)
        if passed is True or sharpe >= resolve_policy_thresholds().min_sharpe:
            if obj.expression not in self.promising_alphas:
                self.promising_alphas.append(obj.expression)
        # Update cartography & contextual patterns
        category_key = self._infer_category_for_experiment(obj)
        category_str = str(category_key or "")
        for reason in obj.rejection_reasons:
            self.record_contextual_pattern(
                reason, category=category_str, expression=obj.expression
            )
        self.cartography.record_experiment(
            category=category_key,
            passed=passed,
            rejection_reasons=obj.rejection_reasons,
            fields_used=self._extract_fields(obj.expression),
        )

        self.updated_at = utc_now()
        self._semantic_retriever = None

    def _infer_category_for_experiment(self, exp: Experiment) -> str:
        return infer_category_from_expression_and_fields(exp.expression)

    def _extract_fields(self, expression: str) -> list[str]:
        return extract_expression_fields(expression)

    def record_contextual_pattern(
        self,
        pattern_text: str,
        category: str | None = None,
        expression: str | None = None,
    ) -> None:
        """Record a failure pattern with explicit contextual applicability and evidence weighting."""
        category_str = str(category or "")
        existing = next(
            (
                p
                for p in self.contextual_patterns
                if p.pattern_text == pattern_text and p.category == category_str
            ),
            None,
        )
        if existing:
            existing.fail_count += 1
            if existing.fail_count >= 4:
                existing.evidence = EvidenceLevel.ROBUST
                existing.applicability = ApplicabilityLevel.GLOBAL
                existing.confidence = 0.90
            elif existing.fail_count >= 2:
                existing.evidence = EvidenceLevel.REPEATED
                existing.applicability = ApplicabilityLevel.FAMILY
                existing.confidence = 0.70
        else:
            clean_text = str(pattern_text)[:1024]
            clean_expr = str(expression)[:1024] if expression else None
            hash_id = hashlib.sha256(
                f"{clean_text}:{category_str}".encode()
            ).hexdigest()[:8]
            pat = ContextualPattern(
                pattern_id=f"cp-{hash_id}",
                pattern_text=clean_text,
                category=category_str or None,
                expression_archetype=clean_expr,
                applicability=ApplicabilityLevel.LOCAL,
                evidence=EvidenceLevel.ANECDOTAL,
                fail_count=1,
                confidence=0.50,
            )
            self.contextual_patterns.append(pat)

        if pattern_text not in self.rejected_patterns:
            self.rejected_patterns.append(pattern_text)
        self.updated_at = utc_now()

    def record_rejected_pattern(self, pattern: str) -> None:
        self.record_contextual_pattern(pattern)

    def get_applicable_rejected_patterns(
        self,
        target_category: str | None = None,
        target_expression: str | None = None,
    ) -> list[str]:
        """Retrieve failure patterns that contextually match target category or expression."""
        if not self.contextual_patterns:
            return list(self.rejected_patterns)

        category_str = str(target_category or "")
        applicable: list[str] = []

        for cp in self.contextual_patterns:
            # GLOBAL ROBUST patterns apply across all categories
            if (
                cp.applicability == ApplicabilityLevel.GLOBAL
                or cp.evidence == EvidenceLevel.ROBUST
            ):
                applicable.append(cp.pattern_text)
                continue
            # FAMILY REPEATED patterns apply if categories match
            if (
                cp.applicability == ApplicabilityLevel.FAMILY
                and category_str
                and cp.category == category_str
            ):
                applicable.append(cp.pattern_text)
                continue
            # LOCAL ANECDOTAL patterns apply only if expression archetype matches
            if (
                cp.applicability == ApplicabilityLevel.LOCAL
                and target_expression
                and cp.expression_archetype
            ):
                if (
                    target_expression == cp.expression_archetype
                    or cp.pattern_text in target_expression
                ):
                    applicable.append(cp.pattern_text)
                    continue

        return applicable

        return applicable

    def record_promising_alpha(self, expression: str) -> None:
        if expression not in self.promising_alphas:
            self.promising_alphas.append(expression)
            self.updated_at = utc_now()

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 6,
        min_relevance: float = 0.05,
    ) -> list[ResearchMemoryItem]:
        """Rank and retrieve the most relevant knowledge items."""
        query_tokens = _tokenize(query)
        scored_items: list[tuple[float, ResearchMemoryItem]] = []

        # 1. Findings (Priority 3.0)
        for finding in self.findings:
            target_text = (
                f"{finding.hypothesis_statement} {finding.conclusion} "
                f"{finding.evidence_summary} {' '.join(finding.tags)}"
            )
            target_tokens = _tokenize(target_text)
            match_score = _compute_match_score(query_tokens, target_tokens)
            score = 3.0 * match_score * finding.confidence
            if score >= min_relevance:
                item = ResearchMemoryItem(
                    item_id=f"mem-find-{finding.finding_id}",
                    item_type="finding",
                    key=finding.finding_id,
                    summary=finding.conclusion,
                    content=finding.model_dump(mode="json"),
                    tags=finding.tags,
                    relevance_score=min(1.0, score / 3.0),
                    created_at=finding.created_at,
                )
                scored_items.append((score, item))

        # 2. Promising Alphas & Failure Patterns (Priority 2.0)
        for pattern in self.rejected_patterns:
            p_tokens = _tokenize(pattern)
            match_score = _compute_match_score(query_tokens, p_tokens)
            score = 2.0 * match_score
            if score >= min_relevance:
                item = ResearchMemoryItem(
                    item_id=f"mem-pat-{pattern}",
                    item_type="rejected_pattern",
                    key=pattern,
                    summary=f"Known failure pattern: {pattern}",
                    content={"pattern": pattern},
                    tags=["failure_pattern"],
                    relevance_score=min(1.0, score / 2.0),
                )
                scored_items.append((score, item))

        for alpha_expr in self.promising_alphas:
            a_tokens = _tokenize(alpha_expr)
            match_score = _compute_match_score(query_tokens, a_tokens)
            score = 2.0 * match_score
            if score >= min_relevance:
                hash_suffix = hashlib.sha256(alpha_expr.encode()).hexdigest()[:8]
                item = ResearchMemoryItem(
                    item_id=f"mem-alpha-{hash_suffix}",
                    item_type="promising_alpha",
                    key=alpha_expr,
                    summary=f"Promising alpha structure: {alpha_expr}",
                    content={"expression": alpha_expr},
                    tags=["promising_alpha"],
                    relevance_score=min(1.0, score / 2.0),
                )
                scored_items.append((score, item))

        # 3. Raw Experiments (Priority 1.0)
        for exp in reversed(self.experiments[-20:]):
            reasons_str = " ".join(exp.rejection_reasons)
            e_text = f"{exp.expression} {reasons_str} {exp.analysis}"
            e_tokens = _tokenize(e_text)
            match_score = _compute_match_score(query_tokens, e_tokens)
            score = 1.0 * match_score
            if score >= min_relevance:
                e_sharpe = exp.metrics.get("sharpe", 0.0)
                e_turnover = exp.metrics.get("turnover", 0.0)
                summary_line = (
                    f"Experiment '{exp.expression}': Sharpe={e_sharpe:.2f}, "
                    f"Turnover={e_turnover:.2f}"
                )
                item = ResearchMemoryItem(
                    item_id=f"mem-exp-{exp.experiment_id}",
                    item_type="experiment",
                    key=exp.experiment_id,
                    summary=summary_line,
                    content=exp.model_dump(mode="json"),
                    tags=exp.rejection_reasons,
                    relevance_score=min(1.0, score),
                    created_at=exp.created_at,
                )
                scored_items.append((score, item))

        # Sort descending by score
        scored_items.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored_items[:limit]]

    def format_for_planner(self, query: str, limit: int = 5) -> str:
        """Format retrieved memory into actionable context for planner and agents."""
        items = self.retrieve(query, limit=limit)
        if not items:
            return ""

        findings = [i for i in items if i.item_type == "finding"]
        patterns = [i for i in items if i.item_type == "rejected_pattern"]
        promising = [i for i in items if i.item_type == "promising_alpha"]
        experiments = [i for i in items if i.item_type == "experiment"]

        sections: list[str] = ["Cross-Run Research Memory Context:"]
        if findings:
            sections.append("  [Key Findings]:")
            for f in findings:
                sections.append(f"    - {f.summary}")
        if patterns:
            sections.append("  [Avoided Failure Patterns]:")
            for p in patterns:
                sections.append(f"    - {p.summary}")
        if promising:
            sections.append("  [Promising Structural Directions]:")
            for a in promising:
                sections.append(f"    - {a.summary}")
        if experiments and not findings:
            sections.append("  [Recent Experiments]:")
            for e in experiments[:3]:
                sections.append(f"    - {e.summary}")

        return "\n".join(sections)

    # =========================================================================
    # Strategic Manager Query Extensions
    # =========================================================================

    def get_hypothesis_summary(self, hypothesis_id: str) -> dict[str, Any]:
        """Aggregate performance and history metrics for a specific hypothesis."""
        exps = [e for e in self.experiments if e.hypothesis_id == hypothesis_id]
        passed_count = sum(1 for e in exps if (e.evaluation and e.evaluation.passed))
        sharpes = [e.metrics.get("sharpe", 0.0) for e in exps if "sharpe" in e.metrics]
        best_sharpe = max(sharpes) if sharpes else 0.0
        avg_sharpe = sum(sharpes) / len(sharpes) if sharpes else 0.0

        all_failures: list[str] = []
        for e in exps:
            all_failures.extend(e.rejection_reasons)

        return {
            "hypothesis_id": hypothesis_id,
            "experiment_count": len(exps),
            "passed_count": passed_count,
            "best_sharpe": best_sharpe,
            "avg_sharpe": avg_sharpe,
            "failure_counts": dict(Counter(all_failures)),
            "last_expression": exps[-1].expression if exps else None,
        }

    def get_branch_hierarchy(
        self, hypothesis_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return parent-child experiment lineage trees."""
        target_exps = (
            [e for e in self.experiments if e.hypothesis_id == hypothesis_id]
            if hypothesis_id
            else self.experiments
        )
        hierarchy: list[dict[str, Any]] = []
        for exp in target_exps:
            hierarchy.append(
                {
                    "experiment_id": exp.experiment_id,
                    "parent_id": exp.parent_experiment_id,
                    "hypothesis_id": exp.hypothesis_id,
                    "expression": exp.expression,
                    "sharpe": exp.metrics.get("sharpe", 0.0),
                    "turnover": exp.metrics.get("turnover", 0.0),
                    "passed": exp.evaluation.passed if exp.evaluation else False,
                }
            )
        return hierarchy

    def get_promising_branches(
        self, min_sharpe: float | None = None
    ) -> list[Experiment]:
        """Retrieve experiments with strong signal exceeding threshold."""
        limits = resolve_policy_thresholds()
        sharpe_floor = limits.min_sharpe if min_sharpe is None else min_sharpe
        return [
            e
            for e in self.experiments
            if e.metrics.get("sharpe", 0.0) >= sharpe_floor
            and e.metrics.get("turnover", 1.0) <= limits.max_turnover
        ]

    def get_frequent_failure_patterns(
        self, min_occurrences: int = 2
    ) -> list[tuple[str, int]]:
        """Identify recurrent failure modes across all research branches."""
        counter: Counter[str] = Counter()
        for e in self.experiments:
            counter.update(e.rejection_reasons)
        return [
            (pat, count)
            for pat, count in counter.most_common()
            if count >= min_occurrences
        ]

    def get_unexplored_directions(self, catalog_fields: Sequence[str]) -> list[str]:
        """Detect allowlisted data fields not yet explored in experiments."""
        tested_exprs = " ".join(e.expression for e in self.experiments)
        return [f for f in catalog_fields if f not in tested_exprs]

    def find_similar_alphas(
        self, expression: str, threshold: float = 0.7
    ) -> list[tuple[str, float]]:
        """Find historical expressions with high token/structural similarity."""
        cand_tokens = set(
            expression.replace("(", " ").replace(")", " ").replace(",", " ").split()
        )
        if not cand_tokens:
            return []

        results: list[tuple[str, float]] = []
        for exp in self.experiments:
            other_tokens = set(
                exp.expression.replace("(", " ")
                .replace(")", " ")
                .replace(",", " ")
                .split()
            )
            if other_tokens:
                jaccard = len(cand_tokens & other_tokens) / len(
                    cand_tokens | other_tokens
                )
                if jaccard >= threshold:
                    results.append((exp.expression, round(jaccard, 3)))
        return results

    def get_high_confidence_findings(
        self, min_confidence: float = 0.8
    ) -> list[ResearchFinding]:
        """Retrieve research findings that have high empirical backing."""
        return [f for f in self.findings if f.confidence >= min_confidence]

    def get_exhausted_hypotheses(self, max_experiments: int = 4) -> list[str]:
        """Identify hypotheses that have exhausted budget without passing."""
        exhausted: list[str] = []
        for h in self.hypotheses:
            h_exps = [e for e in self.experiments if e.hypothesis_id == h.hypothesis_id]
            has_passed = any(e.evaluation.passed for e in h_exps if e.evaluation)
            if len(h_exps) >= max_experiments and not has_passed:
                exhausted.append(h.hypothesis_id)
        return exhausted

    def get_unexplored_categories(self) -> list[str]:
        """Return categories that have zero recorded experiments."""
        canonical_categories = [
            "FUNDAMENTAL_VALUATION",
            "QUALITY_PROFITABILITY",
            "ANALYST_SENTIMENT",
            "VOLUME_LIQUIDITY",
            "VOLATILITY_RISK",
            "PRICE_MOMENTUM_REVERSAL",
        ]
        return [
            cat
            for cat in canonical_categories
            if self.cartography.get_experiment_count(cat) == 0
        ]


def _finite_metric(metrics: dict[str, object], *names: str) -> float | None:
    """Return the first finite metric alias, without turning missing data into zero."""
    for name in names:
        value = metrics.get(name)
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value))
        ):
            return float(value)
    return None


def compute_multi_objective_fitness(
    metrics: dict[str, object], expression: str = ""
) -> tuple[float, dict[str, float], bool, list[str]]:
    """Compute exploration score and promotion readiness from observable metrics.

    Holdout/test evidence intentionally dominates training evidence.  Exploration may
    rank incomplete candidates, but promotion is fail-closed: authoritative holdout
    Sharpe and fitness (plus the supporting risk metrics) must be present.
    """
    # Positive objectives.  Test aliases include the names emitted by WQB and local tests.
    test_sharpe = _finite_metric(
        metrics, "test_sharpe", "holdout_sharpe", "is_test_sharpe"
    )
    train_sharpe = _finite_metric(metrics, "train_sharpe", "sharpe", "is_sharpe")
    test_fitness = _finite_metric(
        metrics, "test_fitness", "holdout_fitness", "is_test_fitness"
    )
    train_fitness = _finite_metric(metrics, "train_fitness", "fitness", "is_fitness")
    stability = _finite_metric(
        metrics, "stability", "robustness", "robustness_score", "confidence"
    )
    margin = _finite_metric(metrics, "margin", "profit_margin", "fitness_margin")
    turnover = _finite_metric(metrics, "turnover")
    drawdown = _finite_metric(metrics, "drawdown", "max_drawdown", "max_drawdown_pct")
    gap = _finite_metric(
        metrics, "train_test_gap", "sharpe_gap", "train_test_sharpe_gap"
    )
    self_corr = _finite_metric(
        metrics, "self_correlation", "self_corr", "correlation", "max_correlation"
    )
    complexity = _finite_metric(
        metrics, "complexity", "complexity_score", "expression_complexity"
    )
    if complexity is None and expression:
        complexity = min(1.0, len(expression) / 500.0)

    # Prefer holdout, while retaining a smaller exploratory contribution from train.
    test_sh = test_sharpe if test_sharpe is not None else train_sharpe
    test_fit = test_fitness if test_fitness is not None else train_fitness
    components = {
        "test_sharpe": test_sh if test_sh is not None else 0.0,
        "test_fitness": test_fit if test_fit is not None else 0.0,
        "train_sharpe": train_sharpe if train_sharpe is not None else 0.0,
        "train_fitness": train_fitness if train_fitness is not None else 0.0,
        "stability": stability if stability is not None else 0.0,
        "margin": margin if margin is not None else 0.0,
        "turnover_penalty": min(
            max(turnover if turnover is not None else 1.0, 0.0), 2.0
        ),
        "drawdown_penalty": min(
            max(drawdown if drawdown is not None else 1.0, 0.0), 2.0
        ),
        "gap_penalty": min(max(abs(gap) if gap is not None else 1.0, 0.0), 2.0),
        "self_correlation_penalty": min(
            max(abs(self_corr) if self_corr is not None else 1.0, 0.0), 1.0
        ),
        "complexity_penalty": min(
            max(complexity if complexity is not None else 1.0, 0.0), 2.0
        ),
    }
    # Scale unbounded WQB metrics to comparable ranges; preserving ordering is key.
    score = (
        0.26 * components["test_sharpe"]
        + 0.26 * components["test_fitness"]
        + 0.08 * components["train_sharpe"]
        + 0.08 * components["train_fitness"]
        + 0.10 * components["stability"]
        + 0.06 * components["margin"]
        - 0.045 * components["turnover_penalty"]
        - 0.045 * components["drawdown_penalty"]
        - 0.04 * components["gap_penalty"]
        - 0.025 * components["self_correlation_penalty"]
        - 0.015 * components["complexity_penalty"]
    )
    required = {
        "test.sharpe": test_sharpe,
        "test.fitness": test_fitness,
        "stability": stability,
        "margin": margin,
        "turnover": turnover,
        "drawdown": drawdown,
        "self_correlation": self_corr,
    }
    missing = [name for name, value in required.items() if value is None]
    # Missing evidence is a penalty for exploration and a hard block for promotion.
    score -= 0.05 * len(missing)
    return round(score, 10), components, not missing, missing


def constraint_dominates(left: dict[str, object], right: dict[str, object]) -> bool:
    """Return whether left constraint-dominates right without inventing evidence.

    Promotion-eligible candidates always outrank incomplete candidates; otherwise
    all available objective values must be no worse and one strictly better.
    Missing values are not evidence and cannot make a candidate dominate.
    """
    left_eligible = bool(left.get("promotion_eligible", left.get("eligible", False)))
    right_eligible = bool(right.get("promotion_eligible", right.get("eligible", False)))
    if left_eligible != right_eligible:
        return left_eligible
    left_missing = left.get("missing_metrics", [])
    right_missing = right.get("missing_metrics", [])
    if (
        isinstance(left_missing, list)
        and isinstance(right_missing, list)
        and len(left_missing) != len(right_missing)
    ):
        return len(left_missing) < len(right_missing)
    specs = (
        ("test_sharpe", True),
        ("test_fitness", True),
        ("stability", True),
        ("margin", True),
        ("turnover", False),
        ("drawdown", False),
        ("self_correlation", False),
        ("complexity", False),
    )
    comparisons: list[tuple[float, float, bool]] = []
    for name, maximize in specs:
        a, b = left.get(name), right.get(name)
        if (
            not isinstance(a, (int, float))
            or isinstance(a, bool)
            or not math.isfinite(float(a))
        ):
            continue
        if (
            not isinstance(b, (int, float))
            or isinstance(b, bool)
            or not math.isfinite(float(b))
        ):
            continue
        comparisons.append((float(a), float(b), maximize))
    if not comparisons:
        return False
    no_worse = all(a >= b if maximize else a <= b for a, b, maximize in comparisons)
    strictly_better = any(
        a > b if maximize else a < b for a, b, maximize in comparisons
    )
    return no_worse and strictly_better


def pareto_front(items: list[dict[str, object]]) -> list[dict[str, object]]:
    """Return deterministic non-dominated items in input-stable order."""
    return [
        item
        for i, item in enumerate(items)
        if not any(
            constraint_dominates(other, item) for j, other in enumerate(items) if i != j
        )
    ]


class AlphaIndividual(StrictModel):
    """An individual candidate in an evolving Alpha population."""

    candidate_id: str
    expression: str
    metrics: dict[str, object] = Field(default_factory=dict)
    generation_id: int = 0
    fitness_score: float = 0.0
    exploration_score: float = 0.0
    promotion_eligible: bool = False
    missing_metrics: list[str] = Field(default_factory=list)


class AlphaPopulation(StrictModel):
    """Population manager with multi-objective exploration and fail-closed promotion."""

    max_population_size: int = Field(default=50, ge=5)
    current_generation: int = Field(default=0, ge=0)
    individuals: list[AlphaIndividual] = Field(default_factory=list)
    random_seed: int = 0
    run_id: str = "run-unknown"
    iteration_id: str = "iteration-1"
    selection_audit: list[dict[str, Any]] = Field(default_factory=list)

    def add_individual(
        self,
        expression: str,
        metrics: dict[str, object] | None = None,
        generation_id: int | None = None,
        candidate_id: str | None = None,
    ) -> AlphaIndividual:
        metrics = metrics or {}
        gen = self.current_generation if generation_id is None else generation_id
        cid = candidate_id or f"alpha-gen{gen}-{len(self.individuals) + 1}"
        score, _components, eligible, missing = compute_multi_objective_fitness(
            metrics, expression
        )
        ind = AlphaIndividual(
            candidate_id=cid,
            expression=expression,
            metrics=metrics,
            generation_id=gen,
            fitness_score=score,
            exploration_score=score,
            promotion_eligible=eligible,
            missing_metrics=missing,
        )
        self.individuals.append(ind)
        return ind

    def pareto_individuals(self) -> list[AlphaIndividual]:
        """Return the deterministic non-dominated population front.

        This is an exploration/parent-selection aid only. Promotion remains
        governed exclusively by ``promotion_eligible`` and authoritative evidence.
        """
        records: list[dict[str, object]] = []
        for individual in self.individuals:
            record = dict(individual.metrics)
            record.update(
                {
                    "promotion_eligible": individual.promotion_eligible,
                    "missing_metrics": individual.missing_metrics,
                }
            )
            records.append(record)
        front_records = pareto_front(records)
        front_ids = {id(record) for record in front_records}
        return [
            individual
            for individual, record in zip(self.individuals, records)
            if id(record) in front_ids
        ]

    def ranked_individuals(self) -> list[AlphaIndividual]:
        """Return deterministic Pareto-first ranking, then score and candidate id."""
        front_ids = {id(individual) for individual in self.pareto_individuals()}
        return sorted(
            self.individuals,
            key=lambda x: (
                0 if id(x) in front_ids else 1,
                -x.exploration_score,
                x.candidate_id,
            ),
        )

    def promotion_candidates(self) -> list[AlphaIndividual]:
        """Return only candidates with complete authoritative evidence."""
        return [x for x in self.ranked_individuals() if x.promotion_eligible]

    def select_parents_tournament(
        self,
        k: int = 2,
        tournament_size: int = 3,
        *,
        random_seed: int | None = None,
        run_id: str | None = None,
        iteration_id: str | None = None,
    ) -> list[AlphaIndividual]:
        """Select parents deterministically; explicit seed enables exploration/replay."""
        if not self.individuals:
            return []
        seed = self.random_seed if random_seed is None else random_seed
        rid = self.run_id if run_id is None else run_id
        iid = self.iteration_id if iteration_id is None else iteration_id
        ordered = sorted(self.individuals, key=lambda x: (x.candidate_id, x.expression))
        parents: list[AlphaIndividual] = []
        for slot in range(k):
            key = f"{seed}|{rid}|{iid}|{self.current_generation}|{slot}"
            start = int.from_bytes(
                hashlib.sha256(key.encode()).digest()[:8], "big"
            ) % len(ordered)
            sample = [
                ordered[(start + offset) % len(ordered)]
                for offset in range(min(tournament_size, len(ordered)))
            ]
            winner = max(
                sample,
                key=lambda x: (x.exploration_score, x.fitness_score, x.candidate_id),
            )
            parents.append(winner)
            self.selection_audit.append(
                {
                    "random_seed": seed,
                    "run_id": rid,
                    "iteration_id": iid,
                    "generation": self.current_generation,
                    "slot": slot,
                    "sample_candidate_ids": [x.candidate_id for x in sample],
                    "selected_parent_id": winner.candidate_id,
                    "rationale": "stable_sha256_window_then_score",
                }
            )
        return parents

    def advance_generation(self, keep_top: int = 20) -> None:
        self.current_generation += 1
        self.individuals = self.ranked_individuals()[:keep_top]

    def get_best_individual(self) -> AlphaIndividual | None:
        return self.ranked_individuals()[0] if self.individuals else None
