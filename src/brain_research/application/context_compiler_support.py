"""Shared helpers for the context_compiler split modules."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any

from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)

logger = logging.getLogger(__name__)


LONG_TENOR_SUFFIXES: tuple[str, ...] = (
    "_90",
    "_120",
    "_150",
    "_180",
    "_270",
    "_360",
    "_720",
    "_1080",
)


def is_long_tenor_field(name: str) -> bool:
    """Check if a field represents an options tenor > 60 days or multi-year lookback."""
    name_low = str(name).lower().strip()
    if any(name_low.endswith(s) for s in LONG_TENOR_SUFFIXES):
        return True
    if any(h in name_low for h in ("1080", "720", "360")):
        return True
    if any(
        f"_{s}_" in name_low
        for s in ("90", "120", "150", "180", "270", "360", "720", "1080")
    ):
        # Distinguish minute fields like nws12_afterhsz_120_min or news_pct_120min
        if not any(
            f"_{s}_min" in name_low or f"_{s}min" in name_low or f"_{s}m_" in name_low
            for s in ("90", "120")
        ):
            return True
    return False


def is_field_incompatible_with_short_horizon(
    name: str,
    meta: Any | None = None,
    *,
    is_pure_liquidity_topic: bool = False,
) -> bool:
    """ADR-201: Return True only if field has strictly incompatible long tenor (>1 year).

    Does not purge fundamental or quarterly fields so multi-domain factor models can freely explore.
    """
    if is_long_tenor_field(name):
        return True
    return False


def check_options_coverage_sparsity(
    fields: Sequence[str],
    catalog: BrainCatalog | Any,
) -> tuple[bool, list[str]]:
    """Check if any selected fields are Option fields that risk sparsity on small-cap sub-universes.

    Returns:
        (has_options_risk, options_field_names)
    """
    catalog_fields = list(getattr(catalog, "fields", ()) or ())
    field_meta = {getattr(f, "name", str(f)): f for f in catalog_fields}
    opt_fields: list[str] = []
    for f in fields:
        f_str = str(f)
        f_low = f_str.lower()
        meta = field_meta.get(f_str)
        cat = str(getattr(meta, "category", "") or "").upper() if meta else ""
        if (
            cat in ("OPTION", "OPTIONS")
            or f_low.startswith("opt_")
            or any(
                term in f_low
                for term in (
                    "implied_volatility",
                    "call_breakeven",
                    "put_breakeven",
                    "forward_price",
                    "pcr_oi",
                    "pcr_vol",
                    "option_breakeven",
                )
            )
        ):
            opt_fields.append(f_str)
    return bool(opt_fields), opt_fields


COMMON_STOPWORDS: set[str] = {
    "a",
    "about",
    "above",
    "across",
    "after",
    "all",
    "amount",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "before",
    "being",
    "between",
    "both",
    "but",
    "by",
    "can",
    "change",
    "could",
    "daily",
    "date",
    "during",
    "each",
    "either",
    "for",
    "from",
    "had",
    "has",
    "have",
    "how",
    "in",
    "into",
    "is",
    "must",
    "neither",
    "non",
    "not",
    "number",
    "of",
    "on",
    "only",
    "or",
    "other",
    "pct",
    "prior",
    "ratio",
    "same",
    "should",
    "some",
    "such",
    "symbol",
    "term",
    "than",
    "that",
    "the",
    "then",
    "these",
    "this",
    "those",
    "through",
    "to",
    "total",
    "under",
    "until",
    "value",
    "was",
    "were",
    "what",
    "when",
    "where",
    "which",
    "while",
    "who",
    "whom",
    "whose",
    "why",
    "will",
    "with",
    "would",
    "you",
    "your",
}


# ADR-135: Execution Environment Scaffolding Stopwords
# Simulation parameters and scope scaffolding that describe the execution harness
# rather than economic alpha concepts. Cleansing these prevents lexical false matches
# against vendor internal naming schemes (e.g. pv13_h_min10_top3000_sector).
DOMAIN_SCAFFOLDING_STOPWORDS: frozenset[str] = frozenset(
    {
        "top3000",
        "top2000",
        "top1000",
        "top500",
        "top200",
        "top100",
        "universe",
        "universes",
        "equities",
        "equity",
        "stock",
        "stocks",
        "security",
        "securities",
        "holding",
        "holdings",
        "horizon",
        "horizons",
        "day",
        "days",
        "cross",
        "sectional",
        "cross_sectional",
        "cross_sectional_equities",
        "us",
        "usa",
        "united",
        "states",
        "delay",
        "delays",
        "region",
        "regions",
        "market_neutral",
        "instrument",
        "instrument_type",
        "parameter",
        "parameters",
    }
)


def _metric_stem(name: str) -> str:
    """Extract canonical economic concept stem across all catalog vendor naming conventions.

    Scalable multi-tier pipeline:
    1. Multi-tier Vendor & Dataset prefix stripping (Analyst, Fundamental, News, Option, Price Volume, Model).
    2. Structural tier stripping (detail level, frequency qualifiers, format flags).
    3. Comprehensive suffix removal (lookback windows, delay, statistics, periods).
    """
    stem = name.lower().strip()
    stem = re.sub(r"[-.\s]+", "_", stem)

    # Stage 1: Scalable Vendor Prefix Stripping (anl*, fn*, nws*, pv*, opt*, fnd*, est*, sent*, mkt*, mdl*)
    vendor_pattern = re.compile(
        r"^(?:(?:anl|fn|nws|pv|opt|fnd|est|sent|mkt|mdl)[0-9]*_)+"
        r"(?:(?:fs_detail_estimates|detail_estimates|estimates|fs_detail|detail|comp|entity|oth|basic|advanced|r[0-9]+|qep)_)*"
        r"(?:(?:af|qf|[0-9]qf|afv[0-9]+|qfv[0-9]+|v[0-9]+|nd|ft|delay[0-9]*|delay_[0-9]+)_)*",
        flags=re.IGNORECASE,
    )
    stem = vendor_pattern.sub("", stem)

    # Stage 2: Secondary structural prefixes
    tier_pattern = re.compile(
        r"^(?:fs_detail_estimates|estimates_basic|estimates_advanced|comp_|entity_|oth_|afv[0-9]+_|qfv[0-9]+_)",
        flags=re.IGNORECASE,
    )
    stem = tier_pattern.sub("", stem)

    # Stage 3: Comprehensive Suffix Stripping
    window_pattern = re.compile(
        r"_(?:last_)?[0-9]+(?:_days|days|d|m|y|q|w)?$", flags=re.IGNORECASE
    )
    delay_format_pattern = re.compile(
        r"_(?:delay_?[0-9]+|v[0-9]+|nd|ft|qf|af|[0-9]qf|q[0-9]|fy[0-9]*|[0-9]+q)$",
        flags=re.IGNORECASE,
    )
    stat_suffix_pattern = re.compile(
        r"_(?:[0-9]+[a-z]?|[a-z]?[0-9]+|[a-z]|ttm|mrq|mry|ltm|ytd|fy|ann|annual|quarterly|monthly|daily|intraday|"
        r"mean|avg|median|sum|std|stddev|sd|dev|var|skew|kurt|zscore|score|rank|pct|pct_rank|percentile|"
        r"ratio|rate|spread|diff|delta|chg|change|ind|sec|subind|peer|peers|mkt|market|"
        r"revision|revisions|estimate|estimates|actual|consensus|dispersion|"
        r"close|open|high|low|volume|ret|return|returns|vol|corr|beta|pre|post|excursion|excess)$",
        flags=re.IGNORECASE,
    )
    num_suffix = re.compile(r"(?<=[a-zA-Z_])[0-9]+$")

    while True:
        s_prev = stem
        stem = window_pattern.sub("", stem)
        stem = delay_format_pattern.sub("", stem)
        stem = stat_suffix_pattern.sub("", stem)
        stem = num_suffix.sub("", stem).rstrip("_")
        if stem == s_prev or not stem:
            break

    return stem or name.lower()


class SemanticFieldSelection(list[str]):
    """Backward-compatible field list carrying retrieval diagnostics."""

    def __init__(
        self, values: Sequence[str] = (), *, telemetry: dict[str, Any] | None = None
    ) -> None:
        super().__init__(values)
        self.telemetry: dict[str, Any] = telemetry or {}
        self.compatibility_score: float = float(
            self.telemetry.get("coverage_score", 0.0)
        )
        self.is_supported: bool = bool(self.telemetry.get("is_supported", True))
        self.matched_proxies: list[str] = list(
            self.telemetry.get("matched_proxies", [])
        )
        self.unmatched_proxies: list[str] = list(
            self.telemetry.get("unmatched_proxies", [])
        )


CANONICAL_FUNDAMENTAL_FIELDS: frozenset[str] = frozenset(
    {
        "sales",
        "revenue",
        "sales_growth",
        "sales_ps",
        "equity",
        "assets",
        "assets_curr",
        "liabilities",
        "liabilities_curr",
        "capex",
        "cash",
        "cash_st",
        "cashflow",
        "cashflow_op",
        "cash_flow_from_operations",
        "cashflow_fin",
        "cashflow_invst",
        "cashflow_dividends",
        "operating_income",
        "operating_expense",
        "ebit",
        "ebitda",
        "depre_amort",
        "net_income",
        "income",
        "income_beforeextra",
        "income_tax",
        "pretax_income",
        "debt",
        "debt_st",
        "debt_lt",
        "interest_expense",
        "enterprise_value",
        "invested_capital",
        "retained_earnings",
        "receivable",
        "inventory",
        "inventory_turnover",
        "ppent",
        "goodwill",
        "cogs",
        "pb",
        "pe",
        "roic",
        "roe",
        "return_assets",
        "return_equity",
        "current_ratio",
        "bookvalue_ps",
        "eps",
        "fnd_pb",
        "fnd_pe",
        "working_capital",
        "gross_margin",
        "net_margin",
        "gross_profit",
        "asset_turnover",
        "fnd_roe",
        "fnd_roa",
    }
)


CONCEPT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "target_price": ("target price", "price target", "targetprice"),
    "analyst_revision": (
        "analyst revision",
        "estimate revision",
        "revision momentum",
        "revision velocity",
    ),
    "eps_surprise": (
        "earnings surprise",
        "eps surprise",
        "surprise eps",
        "actual estimate",
    ),
    "days_to_cover": ("days to cover", "short interest days", "short squeeze"),
    "short_volume": ("short volume", "short sale volume", "short selling"),
    "borrow_utilization": (
        "borrow utilization",
        "loan utilization",
        "utilization",
        "borrow fee",
        "borrow cost",
    ),
    "option_gamma": ("option gamma", "gamma exposure", "dealer gamma"),
    "call_flow": ("call volume", "call option flow", "call put volume", "upside call"),
    "cashflow": (
        "cash flow",
        "operating cashflow",
        "operating cash flow",
        "cashflow op",
        "cashflow_op",
        "free cash flow",
    ),
    "operating_income": (
        "operating income",
        "operating profit",
        "ebit",
        "operating margin",
    ),
    "net_margin": (
        "net margin",
        "profit margin",
        "net income",
        "sales",
        "equity",
        "operating income",
        "ebitda",
    ),
    "gross_margin": ("gross margin", "gross profit", "sales", "revenue"),
    "roe": ("return on equity", "roe", "net income", "equity"),
    "roic": (
        "return on invested capital",
        "roic",
        "operating income",
        "ebitda",
        "assets",
        "working capital",
    ),
    "asset_turnover": ("asset turnover", "sales", "total assets", "assets"),
    "operating_profitability": (
        "operating profitability",
        "operating income",
        "ebitda",
        "operating margin",
    ),
    "capital_efficiency": (
        "capital efficiency",
        "roic",
        "roa",
        "asset turnover",
        "working capital",
    ),
    "short_term_debt": (
        "short term debt",
        "debt_st",
        "current debt",
        "debt in current liabilities",
        "floating debt",
    ),
    "long_term_debt": (
        "long term debt",
        "debt_lt",
    ),
    "interest_coverage": (
        "interest coverage",
        "ebitda",
        "ebit",
        "operating_income",
        "interest_expense",
    ),
}


def _field_matches_concept(
    name: str, description: str, category: str, concept: str
) -> bool:
    """Return whether catalog metadata semantically supports a required concept."""
    tokens = _expand_concept_tokens(f"{name} {description} {category}")
    concept_tokens = _expand_concept_tokens(concept)
    if not concept_tokens:
        return False
    return concept_tokens.issubset(tokens) or bool(
        concept_tokens & tokens and len(concept_tokens) == 1
    )


def _expand_concept_tokens(value: object) -> set[str]:
    """Tokenize a concept and its controlled aliases without external embeddings."""
    raw = str(value or "").lower().replace("_", " ")
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", raw)
        if len(tok) > 1 and tok not in COMMON_STOPWORDS
    }
    compact = re.sub(r"[^a-z0-9]", "", raw)
    # Financial phrase decomposition
    if (
        "cashflow" in compact
        or "cashflow" in raw
        or ("cash" in tokens and "flow" in tokens)
    ):
        tokens.update({"cashflow", "cash", "flow"})
    if "operatingincome" in compact or ("operating" in tokens and "income" in tokens):
        tokens.update({"operating_income", "operating", "income"})
    for concept, aliases in CONCEPT_SYNONYMS.items():
        concept_compact = concept.replace("_", "")
        if concept_compact in compact or any(
            alias.replace(" ", "") in compact for alias in aliases
        ):
            for alias in (concept, *aliases):
                tokens.update(re.findall(r"[a-z0-9]+", alias.lower().replace("_", " ")))
    return {tok for tok in tokens if len(tok) > 1 and tok not in COMMON_STOPWORDS}


class _SemanticCompatibility:
    """Method-object form of `compute_semantic_compatibility`: locals become attributes, phases become methods."""

    def __init__(
        self,
        target_keywords: list[str],
        target_categories: list[str],
        selected_field_names: list[str],
        catalog: BrainCatalog | Any,
    ) -> None:
        self.target_keywords = target_keywords
        self.target_categories = target_categories
        self.selected_field_names = selected_field_names
        self.catalog = catalog

    def run(self) -> dict[str, Any]:
        if not self.selected_field_names:
            return {
                "compatibility_score": 0.0,
                "is_supported": False,
                "matched_proxies": [],
                "unmatched_proxies": list(self.target_keywords),
            }

        self._load_selected_field_info()

        self._match_keywords_and_categories()

        self._score_field_relevance()

        if self.target_keywords and self.target_categories:
            self.raw_score = (
                0.50 * self.kw_coverage
                + 0.35 * self.cat_coverage
                + 0.15 * self.field_relevance
            )
        elif self.target_keywords:
            self.raw_score = 0.75 * self.kw_coverage + 0.25 * self.field_relevance
        elif self.target_categories:
            self.raw_score = 0.75 * self.cat_coverage + 0.25 * self.field_relevance
        else:
            self.raw_score = 1.0

        self.compatibility_score = round(max(0.0, min(1.0, self.raw_score)), 4)

        # When explicit target keywords are provided, having zero matched proxies means
        # the core economic mechanism lacks backing fields, even if a generic category
        # (e.g. PRICE_VOLUME) partially matched. Enforce is_supported = False in this case.
        if self.target_keywords and len(self.matched_proxies) == 0:
            self.is_supported = False
        elif self.compatibility_score < 0.20:
            self.is_supported = False
        else:
            self.is_supported = True

        return {
            "compatibility_score": self.compatibility_score,
            "coverage_score": self.compatibility_score,
            "keyword_coverage": round(self.kw_coverage, 4),
            "category_coverage": round(self.cat_coverage, 4),
            "field_relevance": round(self.field_relevance, 4),
            "is_supported": self.is_supported,
            "matched_proxies": self.matched_proxies,
            "unmatched_proxies": self.unmatched_proxies,
            "per_field_relevance": self.per_field_relevance,
        }

    def _tokenize(self, text: str) -> set[str]:
        return _expand_concept_tokens(text)

    def _match_keyword_against_field(
        self, kw: str, f_name: str, f_desc: str, f_cat: str
    ) -> tuple[bool, float]:
        self.kw_clean = kw.lower().strip()
        self.kw_tokens = self._tokenize(self.kw_clean)
        if not self.kw_tokens:
            self.kw_tokens = {self.kw_clean} if self.kw_clean else set()
        if not self.kw_tokens:
            return False, 0.0

        self.f_tokens = (
            self._tokenize(f_name) | self._tokenize(f_desc) | self._tokenize(f_cat)
        )
        self.clean_kw = re.sub(r"[^a-z0-9]", "", self.kw_clean)
        self.clean_name = re.sub(r"[^a-z0-9]", "", f_name.lower())
        self.clean_desc = f_desc.lower()
        self.clean_cat = re.sub(r"[^a-z0-9]", "", f_cat.lower())

        # Exact or contiguous substring match
        if self.clean_kw and (
            self.clean_kw in self.clean_name
            or self.clean_kw in self.clean_desc
            or self.clean_kw in self.clean_cat
        ):
            return True, 1.0

        # Full token coverage
        if self.kw_tokens.issubset(self.f_tokens):
            return True, 1.0

        # Partial token coverage
        self.overlap = self.kw_tokens & self.f_tokens
        if self.overlap:
            self.frac = len(self.overlap) / len(self.kw_tokens)
            if len(self.kw_tokens) >= 3 and self.frac >= 0.75:
                return True, self.frac
            if len(self.kw_tokens) == 1:
                self.tok = next(iter(self.kw_tokens))
                if self.tok in self.clean_name or self.tok in self.clean_desc:
                    return True, 1.0
            # For 2-token keywords (e.g. short_interest), single token overlap (e.g. interest)
            # is a weak false proxy and does not qualify as a matched proxy.
            return False, 0.1 * self.frac

        return False, 0.0

    def _match_category(self, tc: str, fc: str) -> tuple[bool, float]:
        self.tc_clean = re.sub(r"[^a-z0-9]+", "_", tc.lower()).strip("_")
        self.fc_clean = re.sub(r"[^a-z0-9]+", "_", fc.lower()).strip("_")
        if not self.tc_clean or not self.fc_clean:
            return False, 0.0
        if self.tc_clean == self.fc_clean:
            return True, 1.0
        if self.tc_clean in self.fc_clean or self.fc_clean in self.tc_clean:
            return True, 0.85
        self.tc_toks = self._tokenize(self.tc_clean)
        self.fc_toks = self._tokenize(self.fc_clean)
        if self.tc_toks and self.fc_toks:
            self.overlap = self.tc_toks & self.fc_toks
            if self.overlap:
                self.frac = len(self.overlap) / max(
                    len(self.tc_toks), len(self.fc_toks)
                )
                return self.frac >= 0.5, self.frac
        return False, 0.0

    def _load_selected_field_info(self) -> None:
        """Resolve metadata for the selected fields."""
        self.metadata: dict[str, Any] = {}
        self.raw_fields = getattr(self.catalog, "fields", None)
        if self.raw_fields is None and isinstance(self.catalog, dict):
            self.raw_fields = self.catalog.get("fields")
        self.fields_list = (
            self.raw_fields() if callable(self.raw_fields) else self.raw_fields
        )
        if isinstance(self.fields_list, (list, tuple, set, frozenset)):
            for self.item in self.fields_list:
                if isinstance(self.item, dict):
                    f_name = str(
                        self.item.get("name") or self.item.get("field_name") or ""
                    )
                else:
                    f_name = str(
                        getattr(self.item, "name", getattr(self.item, "field_name", ""))
                    )
                if f_name:
                    self.metadata[f_name] = self.item

        self.field_info: list[tuple[str, str, str]] = []
        for f_name in self.selected_field_names:
            self.meta = self.metadata.get(f_name)
            if isinstance(self.meta, dict):
                f_desc = str(self.meta.get("description", "") or "")
                f_cat = str(self.meta.get("category", "") or "")
            elif self.meta is not None:
                f_desc = str(getattr(self.meta, "description", "") or "")
                f_cat = str(getattr(self.meta, "category", "") or "")
            else:
                f_desc = ""
                f_cat = ""
            self.field_info.append((f_name, f_desc, f_cat))

    def _match_keywords_and_categories(self) -> None:
        """Match target keywords and categories against the selected fields."""
        self.matched_proxies: list[str] = []
        self.unmatched_proxies: list[str] = []
        self.kw_match_scores: list[float] = []

        for kw in self.target_keywords:
            self.is_matched = False
            self.best_score = 0.0
            for f_name, f_desc, f_cat in self.field_info:
                self.matched, self.score = self._match_keyword_against_field(
                    kw, f_name, f_desc, f_cat
                )
                if self.score > self.best_score:
                    self.best_score = self.score
                if self.matched:
                    self.is_matched = True
            if self.is_matched:
                self.matched_proxies.append(kw)
            else:
                self.unmatched_proxies.append(kw)
            self.kw_match_scores.append(self.best_score)

        self.kw_coverage = (
            (sum(self.kw_match_scores) / len(self.kw_match_scores))
            if self.kw_match_scores
            else 1.0
        )

        self.cat_match_scores: list[float] = []
        for tc in self.target_categories:
            self.best_cat_score = 0.0
            for _, _, f_cat in self.field_info:
                _, self.score = self._match_category(tc, f_cat)
                if self.score > self.best_cat_score:
                    self.best_cat_score = self.score
            self.cat_match_scores.append(self.best_cat_score)

        self.cat_coverage = (
            (sum(self.cat_match_scores) / len(self.cat_match_scores))
            if self.cat_match_scores
            else 1.0
        )

    def _score_field_relevance(self) -> None:
        """Score per-field relevance against the targets."""
        self.relevant_fields = 0
        self.per_field_relevance: dict[str, float] = {}
        for f_name, f_desc, f_cat in self.field_info:
            self.keyword_score = max(
                (
                    self._match_keyword_against_field(kw, f_name, f_desc, f_cat)[1]
                    for kw in self.target_keywords
                ),
                default=0.0,
            )
            self.category_score = max(
                (self._match_category(tc, f_cat)[1] for tc in self.target_categories),
                default=0.0,
            )
            self.per_field_relevance[f_name] = round(
                max(self.keyword_score, self.category_score), 4
            )
            if self.per_field_relevance[f_name] >= 0.25:
                self.relevant_fields += 1
        self.field_relevance = (
            (self.relevant_fields / len(self.field_info)) if self.field_info else 0.0
        )


def compute_semantic_compatibility(
    target_keywords: list[str],
    target_categories: list[str],
    selected_field_names: list[str],
    catalog: BrainCatalog | Any,
) -> dict[str, Any]:
    """Evaluate whether selected fields match target keywords and categories.

    Computes token overlap and coverage score between target concepts and
    selected field metadata (name, description, category).

    Returns:
        {
            "compatibility_score": float,
            "is_supported": bool,
            "matched_proxies": list[str],
            "unmatched_proxies": list[str],
        }
    """
    return _SemanticCompatibility(
        target_keywords=target_keywords,
        target_categories=target_categories,
        selected_field_names=selected_field_names,
        catalog=catalog,
    ).run()


def _universe_covers(field_universe: object, target_universe: object) -> bool:
    """Return whether a catalog universe contains the requested nested universe."""

    field_value = str(field_universe or "").strip().upper()
    target_value = str(target_universe or "").strip().upper()
    if not field_value or not target_value or field_value == target_value:
        return True
    if field_value in {"ALL", "GLOBAL"}:
        return True
    field_match = re.fullmatch(r"TOP(\d+)", field_value)
    target_match = re.fullmatch(r"TOP(\d+)", target_value)
    return bool(
        field_match
        and target_match
        and int(field_match.group(1)) >= int(target_match.group(1))
    )
