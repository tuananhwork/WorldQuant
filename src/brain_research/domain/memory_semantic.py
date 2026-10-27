"""Memory semantic: _tokenize, normalize_category_str, extract_expression_fields, infer_category_from_expression_and_fields and related definitions."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from typing import Any

import numpy as np

from brain_research.domain.catalog_operators import BRAIN_OPERATORS_CATALOG
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models import Experiment
from brain_research.domain.models_research import ResearchFinding
from brain_research.domain.policy_thresholds import resolve_policy_thresholds

logger = logging.getLogger(__name__)


def _tokenize(text: str) -> set[str]:
    """Tokenize text into lowercase alphanumeric keywords."""
    return {
        token.lower() for token in re.findall(r"[A-Za-z0-9_]+", text) if len(token) > 2
    }


_CATALOG_OPS_NAMES = {op["name"].lower() for op in BRAIN_OPERATORS_CATALOG}


_GROUPING_CLASSIFICATION_TOKENS = GROUP_FIELDS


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
) -> str:
    """Summarize a simulation outcome as observed metrics versus policy limits.

    [POLICY:PROMPT_RULES] Report observations only; never prescribe operators or fixes.
    """
    reasons_upper = " ".join([r.upper() for r in rejection_reasons])
    limits = resolve_policy_thresholds()
    if turnover > limits.max_turnover or "TURNOVER" in reasons_upper:
        return (
            f"Turnover {turnover:.2f} exceeded policy limit {limits.max_turnover:.2f}."
        )
    if "CONCENTRATED_WEIGHT" in reasons_upper or "SUB_UNIVERSE" in reasons_upper:
        return "Concentrated weight or sub-universe check failed."
    if sharpe < limits.min_sharpe or "LOW_SHARPE" in reasons_upper:
        return f"Sharpe {sharpe:.2f} below policy minimum {limits.min_sharpe:.2f}."
    if fitness < limits.min_fitness or "LOW_FITNESS" in reasons_upper:
        return (
            f"Fitness {fitness:.2f} below policy minimum {limits.min_fitness:.2f} "
            f"with Sharpe {sharpe:.2f}."
        )
    if rejection_reasons:
        return f"Failed validation: {rejection_reasons[0]}."
    if passed is True or sharpe >= limits.min_sharpe:
        return f"Passed validation with Sharpe {sharpe:.2f}."
    return "Experiment failed or unverified."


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


_CATEGORY_AFFINITY_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"PRICE_MOMENTUM_REVERSAL", "VOLUME_LIQUIDITY", "MICROSTRUCTURE_SHORT"}),
    frozenset(
        {
            "FINANCIAL_RATIOS",
            "FUNDAMENTAL_VALUATION",
            "ANALYST_ESTIMATES",
            "EARNINGS_QUALITY",
            "FUNDAMENTAL_BASIC",
        }
    ),
    frozenset({"ESG_SUSTAINABILITY", "NEWS_SENTIMENT", "ALTERNATIVE_DATA"}),
)


def _category_affinity(
    query_category: str | None, item_category: str
) -> tuple[float, float]:
    """(category score, score discount) between a query category and a memory item's."""
    if not query_category:
        return 0.5, 1.0
    if query_category == item_category:
        return 1.0, 1.0
    if item_category in {"GENERAL", "GLOBAL", ""}:
        return 0.8, 1.0
    if any(
        query_category in group and item_category in group
        for group in _CATEGORY_AFFINITY_GROUPS
    ):
        return 0.6, 0.9
    return 0.2, 0.5


class SemanticMemoryIndex:
    """Zero-heavy-dependency hybrid vector and token similarity index for ResearchMemory."""

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim
        self.items: list[_IndexedItem] = []
        self._vectors_matrix: np.ndarray | None = None

    def add_experiment(
        self,
        exp: Experiment,
        statement: str = "",
        category: str | None = None,
        passed_override: bool | None = None,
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

            category_score, discount = _category_affinity(
                norm_q_category, item.norm_category or ""
            )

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
