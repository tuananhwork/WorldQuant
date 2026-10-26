"""Context Compiler for Alpha Generation.

Compiles research evidence, semantic fields, operator contracts, and decorrelation
directives into compact, structured prompts for the Alpha Generation LLM without
context pollution or dangling sections.
"""

from __future__ import annotations

import html
import logging
import math
import re
from collections.abc import Sequence
from typing import Any

from brain_research.domain.alpha import BrainCatalog, CatalogOperator
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.transformations import (
    extract_expression_skeleton,
)
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)
from brain_research.llm_contracts.cartography.schemas import (
    ThematicDatafieldSelection,
    ThematicFieldRole,
)
from brain_research.llm_contracts.constraints import OBJECTIVE_HIERARCHY

logger = logging.getLogger(__name__)


def clean_evidence_text(text: str) -> str:
    """Clean raw crawl/webpage noise, HTML tags, and boilerplate from research text."""
    if not text:
        return ""
    # Strip HTML tags
    plain = re.sub(r"<[^>]+>", " ", text)
    plain = html.unescape(plain)
    plain = re.sub(r"\s+", " ", plain).strip()

    # Remove common webpage / crawler noise lines
    noise_patterns = [
        r"Source available:\s*https?://\S+",
        r"Source available:[^\n<]*?(?:\.\s|\Z)",
        r"Skip to (?:main )?content[^\n<]*?(?:\.\s|\Z)",
        r"Cookie(?:s)? policy[^\n<]*?(?:\.\s|\Z)",
        r"All rights reserved[^\n<]*?(?:\.\s|\Z)",
        r"Terms of (?:use|service)[^\n<]*?(?:\.\s|\Z)",
        r"Sign (?:in|up)[^\n<]*?(?:\.\s|\Z)",
        r"Privacy policy[^\n<]*?(?:\.\s|\Z)",
        r"Subscribe to[^\n<]*?(?:\.\s|\Z)",
        r"Share this article[^\n<]*?(?:\.\s|\Z)",
        r"Download PDF[^\n<]*?(?:\.\s|\Z)",
    ]
    cleaned = plain
    for pat in noise_patterns:
        cleaned = re.sub(pat, " ", cleaned, flags=re.IGNORECASE)

    return re.sub(r"\s+", " ", cleaned).strip()


def truncate_at_sentence_boundary(
    text: str,
    max_chars: int,
    fallback_min_chars: int = 60,
) -> str:
    """Truncate text cleanly at sentence boundary without mid-word cuts or dangling commas.

    If text length is within max_chars, returns stripped text as-is.
    Searches for the last complete sentence ending ('. ', '! ', '? ', '.\n', etc.)
    that ends at or before max_chars.
    If no sentence boundary >= fallback_min_chars exists, cuts at the last word boundary
    before max_chars, strips trailing punctuation/whitespace, and appends '.'.
    """
    clean = text.strip()
    if not clean or len(clean) <= max_chars:
        return clean

    best_sentence_end = -1
    for match in re.finditer(r"([.!?])(?:\s+|\n+|$)", clean[: max_chars + 1]):
        end_idx = match.end(1)
        if end_idx <= max_chars:
            best_sentence_end = end_idx

    if best_sentence_end > 0 and (
        best_sentence_end >= fallback_min_chars or max_chars < fallback_min_chars
    ):
        return clean[:best_sentence_end].strip()

    # Fallback to word boundary
    sub = clean[:max_chars]
    last_space = sub.rfind(" ")
    if last_space > 0:
        sub_candidate = sub[:last_space]
        cleaned_sub = re.sub(
            r",\s+(?:in|and|or|with|to|for|of|by|the|a|an)\b.*$",
            "",
            sub_candidate,
            flags=re.IGNORECASE,
        )
        cleaned_sub = re.sub(r"[,;:\-\s]+$", "", cleaned_sub)
        if cleaned_sub:
            sub = cleaned_sub
        else:
            sub = sub_candidate.rstrip()
    else:
        sub = sub.strip()

    if not sub.endswith((".", "!", "?")):
        sub += "."
    return sub


KNOWN_OPERATORS_MOTIF = {
    "ts_zscore",
    "ts_delta",
    "ts_delay",
    "ts_std_dev",
    "ts_rank",
    "ts_mean",
    "ts_decay_linear",
    "ts_decay_exp_window",
    "ts_product",
    "ts_sum",
    "rank",
    "group_rank",
    "group_neutralize",
    "zscore",
    "ts_scale",
    "divide",
    "multiply",
    "add",
    "subtract",
    "trade_when",
    "ts_regression",
    "ts_corr",
    "ts_covariance",
    "ts_skewness",
    "ts_kurtosis",
    "ts_min",
    "ts_max",
}


def summarize_expression_semantic_motif(expr: str) -> str:
    """Summarize an expression into a qualitative semantic motif directive for LLM prompts."""
    if not expr or not isinstance(expr, str):
        return "Empty or invalid expression"
    expr_str = expr.strip()
    tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", expr_str)
    ops = [
        t
        for t in tokens
        if t in KNOWN_OPERATORS_MOTIF or t.startswith("ts_") or t.startswith("group_")
    ]
    fields = [
        t
        for t in tokens
        if t not in KNOWN_OPERATORS_MOTIF
        and not t.startswith("ts_")
        and not t.startswith("group_")
        and not t.isdigit()
    ]

    unique_ops = list(dict.fromkeys(ops))
    unique_fields = list(dict.fromkeys(fields))

    if len(unique_fields) <= 1:
        field_desc = f"field '{unique_fields[0]}'" if unique_fields else "single field"
        ops_desc = f" [{', '.join(unique_ops)}]" if unique_ops else ""
        return f"Avoid single-variable time-series momentum/stats{ops_desc} on {field_desc}; combine required fields (formula: {expr_str[:80]})"
    else:
        fields_desc = ", ".join(unique_fields[:4])
        ops_desc = f" [{', '.join(unique_ops[:4])}]" if unique_ops else ""
        return f"Multi-field motif combining [{fields_desc}] using operators{ops_desc} (formula: {expr_str[:80]})"


def extract_signal_structural_fingerprint(expr: str) -> str:
    """Extract structural fingerprint of expression, prioritizing signal payload for conditional triggers.

    Maps arithmetic symbols (+, -, *, /) to function names (add, subtract, multiply, divide)
    to prevent emitting confusing pseudo-regex strings (*(*(*(...)))).
    """
    if not expr or not isinstance(expr, str):
        return ""
    try:
        node = parse_fast_expr(expr.strip())
    except Exception:
        root, child = extract_expression_skeleton(expr)
        if root and child:
            return f"{root}({child}(...))"
        return root or "custom-signal"

    op_map = {
        "*": "multiply",
        "+": "add",
        "-": "subtract",
        "/": "divide",
        ">": "greater",
        "<": "less",
        ">=": "greater_equal",
        "<=": "less_equal",
        "==": "equal",
        "!=": "not_equal",
        "&&": "and",
        "||": "or",
    }

    def _normalize_op(v: str) -> str:
        clean = v.strip().lower()
        return op_map.get(clean, clean)

    root_op = _normalize_op(node.value) if node.value else ""
    if root_op == "trade_when" and len(node.children) >= 2:
        signal_node = node.children[1]
        sig_root = _normalize_op(signal_node.value) if signal_node.value else ""
        sig_child = ""
        for sc in signal_node.children:
            if sc.kind in ("function", "operator", "binary_op") and sc.value:
                sig_child = _normalize_op(sc.value)
                break
        if sig_root and sig_child:
            return f"trade_when(signal: {sig_root}({sig_child}(...)))"
        elif sig_root:
            return f"trade_when(signal: {sig_root}(...))"
        else:
            return f"trade_when(signal: {signal_node.to_expr()})"

    child_op = ""
    grandchild_op = ""
    for child_node in node.children:
        if (
            child_node.kind in ("function", "operator", "binary_op")
            and child_node.value
        ):
            child_op = _normalize_op(child_node.value)
            for gc in child_node.children:
                if gc.kind in ("function", "operator", "binary_op") and gc.value:
                    grandchild_op = _normalize_op(gc.value)
                    break
            break
    if root_op and child_op and grandchild_op:
        return f"{root_op}({child_op}({grandchild_op}(...)))"
    elif root_op and child_op:
        return f"{root_op}({child_op}(...))"
    elif root_op:
        return f"{root_op}(...)"
    return root_op or "custom-signal"


SAFE_DENOMINATOR_PROMPT_DIRECTIVE = (
    "SAFE DENOMINATOR & UNITS CONSISTENCY REQUIREMENT:\n"
    "- MANDATORY SAFE DENOMINATOR PROTECTION: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using catalog-supported absolute magnitude bounds or safe non-zero offset wrappers to avoid UNCONSTRAINED_DIVIDE static gate rejection. Accepted guard forms: max(abs(denom), c) or add(abs(denom), c) with c >= 1e-4; a bare add(denom, c) is rejected.\n"
    "- STRICT UNITS CONSISTENCY: Strictly avoid dimensionally mismatched denominators such as comparing dimensional volume or price fields directly with scalar constants in max() comparisons, which causes WorldQuant Brain UNITS mismatch warnings. Ensure ratio denominators maintain dimensional homogeneity by either: (1) bounding dimensional fields using rolling temporal statistics of the identical metric, or (2) transforming inputs cross-sectionally into dimensionless rank space prior to bounded division.\n"
    "- Never generate raw unconstrained divide(num, denom) without denominator protection."
)


def build_safe_denominator_directive() -> str:
    """Return mandatory prompt directive requiring safe denominator protection and units consistency."""
    return SAFE_DENOMINATOR_PROMPT_DIRECTIVE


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

SHORT_HORIZON_TOPICS: tuple[str, ...] = (
    "VOLUME_LIQUIDITY",
    "PRICE_MOMENTUM_REVERSAL",
    "INTRADAY",
    "VOLATILITY_RISK",
)


def is_short_horizon_context(
    topic: str | None = None,
    target_horizon_days: int | None = None,
    packet: ResearchPacket | Any | None = None,
) -> bool:
    """Check if execution context is short/medium-horizon (horizon <= 30 days or liquidity/momentum/intraday/volatility topics)."""
    if target_horizon_days is not None and target_horizon_days <= 30:
        return True
    if packet is not None:
        if hasattr(packet, "horizon") and packet.horizon:
            val = getattr(packet.horizon, "value", None)
            if isinstance(val, int) and val <= 30:
                return True
        h_days = getattr(packet, "target_horizon_days", None)
        if isinstance(h_days, int) and h_days <= 30:
            return True
        p_topic = getattr(packet, "topic", None)
        if p_topic and any(t in str(p_topic).upper() for t in SHORT_HORIZON_TOPICS):
            return True
    if topic and any(t in str(topic).upper() for t in SHORT_HORIZON_TOPICS):
        return True
    return False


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


def is_quarterly_or_fundamental_field(name: str, meta: Any | None = None) -> bool:
    """Check if a field has a quarterly update frequency or fundamental accounting nature."""
    name_low = str(name).lower().strip()
    if meta is not None:
        cat = str(getattr(meta, "category", "") or "").upper()
        freq = str(getattr(meta, "update_frequency", "") or "").lower()
        nature = str(getattr(meta, "nature", "") or "").lower()
        if "quarterly" in freq or "flow_quarterly" in nature:
            return True
        if cat in ("FUNDAMENTAL", "FUNDAMENTAL_BASIC") or "FUNDAMENTAL" in cat:
            return True
    if (
        name_low in CANONICAL_FUNDAMENTAL_FIELDS
        or name_low in CORE_CANONICAL_FUNDAMENTAL_FIELDS
    ):
        return True
    if any(
        term in name_low
        for term in (
            "totassets",
            "inventory_turnover",
            "working_capital",
            "cashflow_op",
            "cashflow",
            "operating_income",
            "gross_margin",
            "net_margin",
            "ebitda",
            "ebit",
            "liabilities",
            "bookvalue",
            "retained_earnings",
        )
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


def build_options_sparsity_safeguard_directive(
    has_options_risk: bool = False,
    options_fields: Sequence[str] | None = None,
) -> str:
    """Return a coverage observation when sparse Option fields are present."""
    if not has_options_risk and not options_fields:
        return ""
    field_str = f" ({', '.join(options_fields)})" if options_fields else ""
    return (
        "OPTIONS UNIVERSE COVERAGE & SPARSITY SAFEGUARD:\n"
        f"- Selected option fields{field_str} have sparse coverage among smaller-capitalization "
        "stocks in the universe; sparse coverage has produced LOW_SUB_UNIVERSE_SHARPE failures.\n"
        "- Account for coverage when combining or conditioning these fields, and select the "
        "handling method from the operators available in the catalog."
    )


def extract_academic_math_context(packet: ResearchPacket) -> str:
    """Extract qualitative economic mechanisms, anomalies, and mathematical intuitions from ResearchPacket.

    Adheres strictly to LLM_PROMPT_RULES Rule 2 by providing conceptual economic mechanisms and
    anomalies rather than injecting raw hardcoded formula strings.
    """
    mechanisms: list[str] = []

    text_corpus_parts = [
        getattr(packet, "mechanism", "") or "",
        getattr(packet, "hypothesis", "") or "",
    ]
    for cond in getattr(packet, "conditioning", []) or []:
        text_corpus_parts.append(str(cond))
    for claim in getattr(packet, "claims", []) or []:
        text_corpus_parts.append(getattr(claim, "text", "") or "")

    corpus = " ".join(text_corpus_parts)
    corpus_lower = corpus.lower()

    if (
        "downside" in corpus_lower
        or "semivariance" in corpus_lower
        or "asymmetry" in corpus_lower
    ):
        mechanisms.append(
            "Downside risk asymmetry mechanism: conditional downside volatility and negative dispersion filtering"
        )
    if "yield" in corpus_lower or "macro" in corpus_lower or "rate" in corpus_lower:
        mechanisms.append(
            "Macro / Intermarket yield mechanism: cross-sectional sensitivity to rate movements and term structure shifts"
        )
    if (
        "revision" in corpus_lower
        or "consensus" in corpus_lower
        or "analyst" in corpus_lower
    ):
        mechanisms.append(
            "Analyst consensus & revision mechanism: informational drift, forecast dispersion, and earnings surprise persistence"
        )
    if (
        "accrual" in corpus_lower
        or "cashflow" in corpus_lower
        or "working_capital" in corpus_lower
        or "earnings_quality" in corpus_lower
    ):
        mechanisms.append(
            "Earnings quality & accrual anomaly: divergence between cash flow from operations and accounting accruals"
        )
    if (
        "fundamental" in corpus_lower
        or "roic" in corpus_lower
        or "ebitda" in corpus_lower
        or "efficiency" in corpus_lower
    ):
        mechanisms.append(
            "Fundamental profitability & operating efficiency: capital allocation efficiency and normalized balance sheet ratios"
        )
    if (
        "momentum" in corpus_lower
        or "trend" in corpus_lower
        or "reversal" in corpus_lower
    ):
        mechanisms.append(
            "Cross-sectional price/volume momentum: institutional lead-lag dynamics and intermediate-horizon trend persistence"
        )
    if (
        "volatility" in corpus_lower
        or "skew" in corpus_lower
        or "implied" in corpus_lower
    ):
        mechanisms.append(
            "Volatility skew & options market structure: informed hedging demand, put-call disparities, and variance risk premia"
        )

    if not mechanisms:
        mechanisms.append(
            "Quantitative economic mechanism: cross-sectional anomaly modeling derived from research claims"
        )

    unique_mechanisms = list(dict.fromkeys(mechanisms))[:6]

    lines = [
        "ACADEMIC QUANTITATIVE MECHANISMS & ECONOMIC RATIONALE:",
        "- Quantitative Mechanism Directives: " + " | ".join(unique_mechanisms),
        "- Academic Math Preservation Directive: Operationalize the academic economic mechanisms directly using valid catalog operators and dynamically selected fields without falling back into generic un-normalized price/volume smoothing.",
    ]
    return "\n".join(lines)


class _ResearchEvidenceCompressor:
    """Method-object form of `compress_research_evidence`: locals become attributes, phases become methods."""

    def __init__(self, packet: ResearchPacket) -> None:
        self.packet = packet

    def run(self) -> str:
        self.mechanism = (getattr(self.packet, "mechanism", None) or "").strip()
        if not self.mechanism:
            self.hyp = (getattr(self.packet, "hypothesis", None) or "").strip()
            if self.hyp:
                self.mechanism = f"Hypothesis premise: {self.hyp}"
            else:
                self.mechanism = "Unspecified"

        # Incorporate financial mechanism / arXiv paper sources if available
        self.sources = (
            getattr(self.packet, "source_manifest", None)
            or getattr(self.packet, "provenance_refs", None)
            or []
        )
        if self.sources and isinstance(self.sources, list):
            self.paper_sources = [
                str(s)
                for s in self.sources
                if any(
                    tag in str(s).lower()
                    for tag in ("arxiv", "sec", "nber", "paper", "http", "10.")
                )
            ]
            if self.paper_sources and "Academic Sources:" not in self.mechanism:
                self.mechanism += (
                    f" | Academic Sources: {', '.join(self.paper_sources[:3])}"
                )

        # 2. Empirical Claim (Cleaned and compressed without first-sentence truncation bias)
        self.claims_list: list[ResearchClaim] = list(
            getattr(self.packet, "claims", []) or []
        )
        self.cleaned_sentences: list[str] = []
        self.total_chars = 0

        for self.claim in self.claims_list:
            self.raw_text = getattr(self.claim, "text", "")
            self.cleaned = clean_evidence_text(self.raw_text)
            if not self.cleaned or self.cleaned.lower().startswith("source available:"):
                continue
            self.sentences = [
                s.strip() for s in re.split(r"(?<=[.!?])\s+", self.cleaned) if s.strip()
            ]
            for s in self.sentences:
                if self.is_error_or_artifact(s):
                    continue
                if not s.endswith((".", "!", "?")):
                    s += "."
                if len(s) > 450:
                    s = truncate_at_sentence_boundary(s, max_chars=450)
                if self.total_chars + len(s) > 550 and self.cleaned_sentences:
                    break
                self.cleaned_sentences.append(s)
                self.total_chars += len(s)
                if self.total_chars >= 500:
                    break
            if self.total_chars >= 500:
                break

        self.empirical_text = (
            " ".join(self.cleaned_sentences)
            if self.cleaned_sentences
            else "Insufficient evidence."
        )

        # 3. Alpha Implication (Never infer direction or horizon when unspecified)
        self.direction_val = getattr(self.packet, "expected_direction", None)
        self.direction_str = (
            str(getattr(self.direction_val, "value", self.direction_val)).upper()
            if self.direction_val is not None
            else "Unspecified"
        )
        self.horizon_val = getattr(self.packet, "horizon", None)
        if (
            self.horizon_val is not None
            and hasattr(self.horizon_val, "value")
            and hasattr(self.horizon_val, "unit")
        ):
            self.unit_attr = getattr(self.horizon_val, "unit", None)
            self.unit_val = getattr(self.unit_attr, "value", self.unit_attr)
            self.val = getattr(self.horizon_val, "value", "")
            self.horizon_str = f"{self.val} {self.unit_val}"
        elif self.horizon_val is not None:
            self.horizon_str = str(getattr(self.horizon_val, "value", self.horizon_val))
        else:
            self.horizon_str = "Unspecified"

        self.lines = [
            "STRUCTURED RESEARCH INSIGHT:",
            f"- Economic Mechanism: {truncate_at_sentence_boundary(self.mechanism, max_chars=350)}",
            f"- Empirical Claim: {truncate_at_sentence_boundary(self.empirical_text, max_chars=350)}",
            f"- Alpha Implication: Direction={self.direction_str} | Horizon={self.horizon_str} | Goal=Construct orthogonal alpha expressing this specific mechanism with controlled turnover.",
        ]
        if any(str(source).startswith("synthetic://") for source in self.sources):
            self.lines[2] = (
                "- Unverified synthetic rationale (not empirical evidence): "
                f"{truncate_at_sentence_boundary(self.empirical_text, max_chars=350)}"
            )
        return "\n".join(self.lines)

    def is_error_or_artifact(self, s: str) -> bool:
        self.low = s.lower().strip()
        self.error_markers = [
            "404 not found",
            "page not found",
            "error 404",
            "access denied",
            "forbidden",
            "internal server error",
            "502 bad gateway",
            "503 service unavailable",
            "unauthorized",
            "captcha",
            "security check",
            "enable javascript",
            "document not found",
            "not found",
        ]
        return any(m in self.low for m in self.error_markers) or len(self.low) < 15


def compress_research_evidence(packet: ResearchPacket) -> str:
    """Convert research evidence into concise structured insight:

    mechanism -> empirical claim -> alpha implication.
    Eliminates raw webpage crawl and citation homepage noise.
    Never hallucinates ungrounded research claims or defaults when evidence is absent.
    """
    return _ResearchEvidenceCompressor(packet=packet).run()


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


def summarize_catalog_capabilities(catalog: BrainCatalog | Any) -> dict[str, Any]:
    """Summarize available categories and field counts from catalog capabilities.

    Returns a dynamic dictionary containing:
        - "categories": dict[str, int] mapping category names to field counts.
        - "top_categories": list[str] sorted by field count descending.
        - "total_fields": int total count of recognized fields.
    """
    category_counts: dict[str, int] = {}
    total_fields = 0

    raw_fields = getattr(catalog, "fields", None)
    if raw_fields is None and isinstance(catalog, dict):
        raw_fields = catalog.get("fields")

    fields_list = raw_fields() if callable(raw_fields) else raw_fields
    if isinstance(fields_list, (list, tuple, set, frozenset)):
        for item in fields_list:
            total_fields += 1
            cat = ""
            if isinstance(item, dict):
                cat = str(item.get("category") or "").strip()
            else:
                cat = str(getattr(item, "category", "") or "").strip()
            if not cat:
                cat = "UNKNOWN"
            category_counts[cat] = category_counts.get(cat, 0) + 1
    elif hasattr(catalog, "field_names") or (
        isinstance(catalog, dict) and "field_names" in catalog
    ):
        raw_names = getattr(catalog, "field_names", ())
        if callable(raw_names):
            raw_names = raw_names()
        elif isinstance(catalog, dict):
            raw_names = catalog.get("field_names", ())
        if isinstance(raw_names, (list, tuple, set, frozenset)):
            total_fields = len(raw_names)
            if total_fields > 0:
                category_counts["UNKNOWN"] = total_fields

    top_categories = sorted(
        category_counts.keys(), key=lambda c: (-category_counts[c], c)
    )

    return {
        "categories": category_counts,
        "top_categories": top_categories,
        "total_fields": total_fields,
    }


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


CORE_CANONICAL_FUNDAMENTAL_FIELDS: frozenset[str] = frozenset(
    {
        "sales",
        "revenue",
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
        "operating_income",
        "ebit",
        "ebitda",
        "net_income",
        "income",
        "pretax_income",
        "debt",
        "debt_st",
        "debt_lt",
        "interest_expense",
        "enterprise_value",
        "invested_capital",
        "working_capital",
        "retained_earnings",
        "receivable",
        "inventory",
        "ppent",
        "cogs",
        "gross_margin",
        "net_margin",
        "gross_profit",
        "roe",
        "roic",
        "return_assets",
        "return_equity",
        "current_ratio",
        "asset_turnover",
        "bookvalue_ps",
        "eps",
    }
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


def _atomize_data_descriptions(descriptions: Sequence[str]) -> list[str]:
    """Split compound descriptions into single-variable atomic queries (ADR-171).

    Prevents embedding centroid drift when LLM groups multiple accounting or market metrics
    into a single long prose clause.
    """
    if not descriptions:
        return []

    atomic_queries: list[str] = []
    split_pattern = re.compile(
        r";\s*|,\s*(?:and|as well as|alongside|with)\s+|\s+(?:as well as|alongside)\s+|,\s*",
        re.IGNORECASE,
    )

    for d in descriptions:
        d_clean = str(d).strip()
        if not d_clean:
            continue
        parts = split_pattern.split(d_clean)
        expanded_parts: list[str] = []
        for p in parts:
            if " and " in p and not any(
                term in p.lower()
                for term in (
                    "profit and loss",
                    "research and development",
                    "bid and ask",
                )
            ):
                expanded_parts.extend(re.split(r"\s+and\s+", p, flags=re.IGNORECASE))
            else:
                expanded_parts.append(p)

        for p in expanded_parts:
            p_strip = p.strip()
            p_strip = re.sub(
                r"^(?:and|with|as well as|alongside|or)\s+",
                "",
                p_strip,
                flags=re.IGNORECASE,
            ).strip()
            p_strip = re.sub(
                r"\s+(?:and|with|as well as|alongside|or)$",
                "",
                p_strip,
                flags=re.IGNORECASE,
            ).strip()
            if len(p_strip) >= 6:
                atomic_queries.append(p_strip)

    seen: set[str] = set()
    result: list[str] = []
    for q in atomic_queries:
        q_low = q.lower()
        if q_low not in seen:
            seen.add(q_low)
            result.append(q)
    return result or [str(d).strip() for d in descriptions if str(d).strip()]


class _VectorDescriptionRetrieval:
    """Method-object form of `retrieve_fields_by_vector_descriptions`: locals become attributes, phases become methods."""

    def __init__(
        self,
        catalog: BrainCatalog | Any,
        packet: ResearchPacket,
        topic: str | None,
        region: str | None,
        delay: int | None,
        universe: str | None,
        min_coverage: float | None,
        excluded_field_names: list[str] | set[str] | None,
        expected_lineage_id: str | None,
        expected_context_snapshot_hash: str | None,
        regular_inputs_only: bool,
    ) -> None:
        self.catalog = catalog
        self.packet = packet
        self.topic = topic
        self.region = region
        self.delay = delay
        self.universe = universe
        self.min_coverage = min_coverage
        self.excluded_field_names = excluded_field_names
        self.expected_lineage_id = expected_lineage_id
        self.expected_context_snapshot_hash = expected_context_snapshot_hash
        self.regular_inputs_only = regular_inputs_only

    def run(self) -> list[str]:
        self._check_lineage()

        self._collect_descriptions()
        self._index_catalog_fields()
        self._prepare_vector_search()

        # ADR-179: Concept-by-Concept Stratified Atomic Allocation
        # Guaranteed representation: ensure every atomic description in descriptions contributes
        # at least 1-2 representative fields, preventing options from monopolizing volume/analyst.
        if self.descriptions:
            self._search_per_description()

        # Global fallback if fewer than 3 fields selected across all descriptions
        self._search_combined_fallback()

        # Check if a classification / grouping field is present
        self._ensure_group_and_frequency_mix()

        # Return between 4 and 8 fields for balanced, parsimonious context
        return self.selected[:8]

    def field_value(self, meta: Any, key: str, default: Any = None) -> Any:
        return (
            meta.get(key, default)
            if isinstance(meta, dict)
            else getattr(meta, key, default)
        )

    def try_add(self, f: str) -> bool:
        self.f_clean = str(f).strip()
        self.f_low = self.f_clean.lower()
        self.meta_item = self.field_meta_by_name.get(self.f_low)
        if (
            not self.f_clean
            or self.f_low in self.seen
            or self.f_low in self.excluded_set
            or self.meta_item is None
            or self.f_low
            not in {name.lower() for name in self.available_catalog_fields}
        ):
            return False
        # ADR-178 / ADR-179: Dataset-Level Diversity Quota (<= 4 fields per dataset_id)
        self.ds_id = (
            str(self.field_value(self.meta_item, "dataset_id") or "").strip().lower()
        )
        if not self.ds_id:
            self.cat_val = (
                str(self.field_value(self.meta_item, "category") or "").strip().lower()
            )
            self.ds_id = f"cat_{self.cat_val}" if self.cat_val else "general"
        if self.dataset_field_counts.get(self.ds_id, 0) >= self.max_fields_per_dataset:
            return False
        if (
            self.regular_inputs_only
            and self.field_value(self.meta_item, "is_event") is True
        ):
            return False
        if self.region:
            self.field_region = self.field_value(self.meta_item, "region")
            if not self.field_region or str(self.field_region).upper() not in {
                str(self.region).upper(),
                "GLO",
                "GLOBAL",
            }:
                return False
        if self.delay is not None:
            self.field_delay = self.field_value(self.meta_item, "delay")
            self.min_delay = self.field_value(self.meta_item, "min_delay")
            self.max_delay = self.field_value(self.meta_item, "max_delay")
            if self.field_delay is not None and int(self.field_delay) != int(
                self.delay
            ):
                return False
            if (
                self.field_delay is None
                and self.min_delay is not None
                and int(self.delay) < int(self.min_delay)
            ):
                return False
            if (
                self.field_delay is None
                and self.max_delay is not None
                and int(self.delay) > int(self.max_delay)
            ):
                return False
            if (
                self.field_delay is None
                and self.min_delay is None
                and self.max_delay is None
            ):
                return False
        if self.universe:
            self.field_universe = self.field_value(self.meta_item, "universe")
            if not self.field_universe or not _universe_covers(
                self.field_universe, self.universe
            ):
                return False
        self.coverage = self.field_value(self.meta_item, "coverage")
        if self.min_coverage is not None and (
            self.coverage is None or float(self.coverage) < self.min_coverage
        ):
            return False
        if self.short_horizon and is_field_incompatible_with_short_horizon(
            self.f_clean, self.meta_item, is_pure_liquidity_topic=self.pure_liquidity
        ):
            return False
        self.canonical_name = str(
            self.field_value(self.meta_item, "name")
            or self.field_value(self.meta_item, "field_name")
            or self.f_clean
        )
        self.selected.append(self.canonical_name)
        self.seen.add(self.f_low)
        self.dataset_field_counts[self.ds_id] = (
            self.dataset_field_counts.get(self.ds_id, 0) + 1
        )
        return True

    def _check_lineage(self) -> None:
        """Reject stale lineage/snapshot requests."""
        self.lineage_id = getattr(self.packet, "lineage_id", None)
        self.snapshot_hash = getattr(self.packet, "context_snapshot_hash", None)
        if (
            self.expected_lineage_id is not None
            and self.lineage_id != self.expected_lineage_id
        ):
            raise ValueError("stale hypothesis lineage context")
        if (
            self.expected_context_snapshot_hash is not None
            and self.snapshot_hash != self.expected_context_snapshot_hash
        ):
            raise ValueError("stale hypothesis context snapshot")

    def _collect_descriptions(self) -> None:
        """Collect atomized target data descriptions and catalog names."""
        self.raw_names = getattr(self.catalog, "field_names", ())
        self.names_value = (
            self.raw_names() if callable(self.raw_names) else self.raw_names
        )
        if isinstance(self.names_value, (set, list, tuple, frozenset)):
            self.available_catalog_fields = {str(n) for n in self.names_value if str(n)}
        else:
            self.available_catalog_fields = set()

        self.excluded_set = {str(f).lower() for f in (self.excluded_field_names or [])}

        self.raw_descriptions: list[str] = []
        if (
            hasattr(self.packet, "target_field_descriptions")
            and self.packet.target_field_descriptions
        ):
            self.raw_descriptions.extend(
                str(d) for d in self.packet.target_field_descriptions if d
            )
        elif (
            hasattr(self.packet, "target_data_descriptions")
            and self.packet.target_data_descriptions
        ):
            self.raw_descriptions.extend(
                str(d) for d in self.packet.target_data_descriptions if d
            )
        elif (
            hasattr(self.packet, "target_field_keywords")
            and self.packet.target_field_keywords
        ):
            self.raw_descriptions.extend(
                str(k) for k in self.packet.target_field_keywords if k
            )
        elif getattr(self.packet, "hypothesis", None):
            self.raw_descriptions.append(str(self.packet.hypothesis))

        self.descriptions: list[str] = _atomize_data_descriptions(self.raw_descriptions)

    def _index_catalog_fields(self) -> None:
        """Index catalog fields by name and drop fields excluded by policy."""

        self.catalog_fields = list(getattr(self.catalog, "fields", ()) or ())
        self.field_meta_by_name: dict[str, Any] = {}
        for item in self.catalog_fields:
            name = (
                item.get("name") or item.get("field_name") or ""
                if isinstance(item, dict)
                else getattr(item, "name", None) or getattr(item, "field_name", "")
            )
            if name:
                self.field_meta_by_name[str(name).lower()] = item
        if not self.available_catalog_fields:
            self.available_catalog_fields = {
                str(name)
                for name in (
                    item.get("name") or item.get("field_name") or ""
                    if isinstance(item, dict)
                    else getattr(item, "name", None) or getattr(item, "field_name", "")
                    for item in self.catalog_fields
                )
                if name
            }

    def _prepare_vector_search(self) -> None:
        """Prepare horizon context and the vector store client."""
        from brain_research.adapters.vector_store import (
            get_embedding_model,
            get_vector_store_client,
        )

        self.short_horizon = is_short_horizon_context(
            topic=self.topic, packet=self.packet
        )

        self.selected: list[str] = []
        self.seen: set[str] = set()
        self.dataset_field_counts: dict[str, int] = {}
        self.max_fields_per_dataset = 4

        self.pure_liquidity = bool(
            any(
                term in str(self.topic or "").upper()
                for term in ("VOLUME_LIQUIDITY", "INTRADAY")
            )
            or any(
                term in str(getattr(self.packet, "topic", "") or "").upper()
                for term in ("VOLUME_LIQUIDITY", "INTRADAY")
            )
        )

        # ADR-170: Stratified Multi-Intent VFR Allocation
        # Rather than flattening all candidate fields into a single list and truncating,
        # perform dedicated vector search per targeted description to guarantee representation
        # across each distinct economic pillar of the hypothesis (e.g. Analyst + Option).
        self.vs_client = None
        self.vs_model = None
        try:
            self.vs_client = get_vector_store_client()
            self.vs_model = get_embedding_model()
        except Exception:
            logger.debug(
                "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                exc_info=True,
            )
            pass

    def _search_per_description(self) -> None:
        """Run one vector search per target description."""
        from brain_research.adapters.vector_store import (
            batch_search_field_descriptions,
            search_vector_datafields,
        )

        for self.desc in self.descriptions:
            self.picked_for_desc = 0
            # A. Try client-based search_vector_datafields if available
            if self.vs_client is not None and self.vs_model is not None:
                try:
                    self.results = search_vector_datafields(
                        query=self.desc,
                        top_k=8,
                        filter_regular=self.regular_inputs_only,
                        client=self.vs_client,
                        model=self.vs_model,
                    )
                    for item in self.results:
                        self.fname = (
                            item.get("name")
                            if isinstance(item, dict)
                            else getattr(item, "name", None)
                        )
                        if self.fname and self.try_add(self.fname):
                            self.picked_for_desc += 1
                            if self.picked_for_desc >= 2:
                                break
                except Exception:
                    logger.debug(
                        "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                        exc_info=True,
                    )
                    pass

            # B. If this description still has 0 fields, query batch_search_field_descriptions
            if self.picked_for_desc == 0:
                try:
                    self.batch_fields = batch_search_field_descriptions(
                        descriptions=[self.desc],
                        top_k=5,
                        filter_regular=self.regular_inputs_only,
                    )
                    for f in self.batch_fields:
                        if self.try_add(f):
                            self.picked_for_desc += 1
                            if self.picked_for_desc >= 2:
                                break
                except Exception:
                    logger.debug(
                        "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                        exc_info=True,
                    )
                    pass

    def _search_combined_fallback(self) -> None:
        """Fallback search over the combined descriptions."""
        from brain_research.adapters.vector_store import (
            batch_search_field_descriptions,
        )

        if len(self.selected) < 3:
            try:
                self.raw_vector_fields = batch_search_field_descriptions(
                    descriptions=self.descriptions,
                    top_k=5,
                    filter_regular=self.regular_inputs_only,
                )
                for f in self.raw_vector_fields:
                    self.try_add(f)
            except Exception:
                logger.debug(
                    "Suppressed exception in retrieve_fields_by_vector_descriptions()",
                    exc_info=True,
                )
                pass

    def _ensure_group_and_frequency_mix(self) -> None:
        """Ensure a group field and a frequency-balanced selection."""
        self.group_names = {"subindustry", "industry", "sector", "country", "exchange"}
        for item in self.catalog_fields:
            self.fname = self.field_value(item, "name") or self.field_value(
                item, "field_name", ""
            )
            self.fcat = str(self.field_value(item, "category", "") or "").upper()
            self.frole = str(self.field_value(item, "field_role", "") or "").upper()
            self.ftype = str(self.field_value(item, "data_type", "") or "").upper()
            if (
                self.fcat in {"CLASSIFICATION", "GROUP"}
                or self.frole in {"GROUP", "CLASSIFICATION"}
                or self.ftype == "GROUP"
            ):
                self.group_names.add(self.fname.lower())

        self.has_group = any(s.lower() in self.group_names for s in self.selected)
        if not self.has_group:
            for self.cand_grp in ("subindustry", "industry", "sector"):
                if self.try_add(self.cand_grp):
                    break

        # ADR-170: Dynamic Frequency Catalytic Pairing
        # When selected fields contain low-frequency fundamental/analyst metrics (quarterly/monthly/low),
        # ensure at least one daily catalytic market metric (returns, volume, vwap, adv20) is present
        # to provide timing catalysts and avoid tied-rank flatlines.
        from brain_research.domain.catalog_data import infer_field_frequency

        self.has_low_freq = any(
            infer_field_frequency(s)
            in ("quarterly", "monthly", "low", "semi_annual", "annual")
            for s in self.selected
        )
        self.has_daily_catalyst = any(
            infer_field_frequency(s) in ("daily_market", "daily_matrix")
            or s.lower() in ("returns", "volume", "vwap", "open", "close", "adv20")
            for s in self.selected
        )
        if self.has_low_freq and not self.has_daily_catalyst:
            for self.catalyst_cand in ("returns", "volume", "adv20", "vwap", "close"):
                if self.try_add(self.catalyst_cand):
                    break

        # If still fewer than 4 fields, provide baseline liquid scale field
        if len(self.selected) < 4:
            for self.scale_cand in ("adv20", "volume", "close", "vwap", "cap"):
                if self.try_add(self.scale_cand):
                    if len(self.selected) >= 4:
                        break


def retrieve_fields_by_vector_descriptions(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float | None = None,
    excluded_field_names: list[str] | set[str] | None = None,
    expected_lineage_id: str | None = None,
    expected_context_snapshot_hash: str | None = None,
    regular_inputs_only: bool = True,
) -> list[str]:
    """Retrieve 4 to 6 elite fields matching hypothesis target_field_descriptions.

    Pure Vector-Semantic Field Retrieval (VFR):
    1. Extracts target_field_descriptions from packet (falls back to target_data_descriptions).
    2. Runs batch_search_field_descriptions against Qdrant vector store.
    3. Filters out excluded and event fields.
    4. Guarantees presence of 1 canonical grouping field (subindustry / industry / sector).
    5. Returns exactly 4 to 6 elite fields.
    """
    return _VectorDescriptionRetrieval(
        catalog=catalog,
        packet=packet,
        topic=topic,
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        excluded_field_names=excluded_field_names,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    ).run()


class _SemanticFieldRetrieval:
    """Method-object form of `retrieve_semantic_fields`: locals become attributes, phases become methods."""

    def __init__(
        self,
        catalog: BrainCatalog | Any,
        packet: ResearchPacket,
        topic: str | None,
        min_fields: int,
        max_fields: int,
        region: str | None,
        delay: int | None,
        universe: str | None,
        min_coverage: float | None,
        target_keywords: list[str] | None,
        target_categories: list[str] | None,
        excluded_field_names: list[str] | set[str] | None,
        required_intent_fields: list[str] | set[str] | None,
        expected_lineage_id: str | None,
        expected_context_snapshot_hash: str | None,
        regular_inputs_only: bool,
    ) -> None:
        self.catalog = catalog
        self.packet = packet
        self.topic = topic
        self.min_fields = min_fields
        self.max_fields = max_fields
        self.region = region
        self.delay = delay
        self.universe = universe
        self.min_coverage = min_coverage
        self.target_keywords = target_keywords
        self.target_categories = target_categories
        self.excluded_field_names = excluded_field_names
        self.required_intent_fields = required_intent_fields
        self.expected_lineage_id = expected_lineage_id
        self.expected_context_snapshot_hash = expected_context_snapshot_hash
        self.regular_inputs_only = regular_inputs_only

    def run(self) -> list[str]:
        early = self._check_lineage_and_names()
        if early is not None:
            return early
        self._load_field_metadata()

        self._resolve_request_context()

        self.req_intent_set = {
            str(f).lower() for f in (self.required_intent_fields or [])
        }
        self.excluded_set = {
            str(f).lower() for f in (self.excluded_field_names or [])
        } - self.req_intent_set
        self.available: set[str] = set()
        self.event_fields_excluded: list[str] = []
        self._collect_available_fields()

        self.fallback_path = "none"
        # Never relax the metadata scope to satisfy a field-count preference. A
        # smaller prompt with valid region/delay/universe/license is safer than
        # silently handing the LLM incompatible fields.
        if len(self.available) < self.min_fields:
            self.fallback_path = "insufficient_scoped_fields"

        self._build_query_tokens()

        # Calculate token document frequency for BM25-like weighting
        self._build_document_index()

        # Deterministic semantic projection: expand controlled concept aliases and
        # compare them with field metadata. RRF combines this rank with the
        # lexical/BM25-like rank without adding a model/dependency to retrieval.
        self._compute_semantic_scores()

        self._rank_by_lexical_and_semantic()

        # Field categorization helpers for stratified quotas and unit safety

        # ADR-135: Canonical GICS Classification Hierarchy Priority
        # Subindustry (Tier 1) and Industry (Tier 2) are universally supported GICS groupings
        # in WorldQuant Brain for sub-universe risk evaluation. Prioritize them over vendor-specific
        # experimental clusters (Tier 10) to prevent degenerate partitions.
        self._partition_fields()

        self._seed_selection()

        # Target Keyword / Opportunity Proxy Coverage:
        # Ensure every explicit target keyword (e.g. beta, correlation, cashflow, roic) has its best
        # available clean catalog field included, preventing unmatched proxy starvation and synthetic approximations.
        self._apply_explicit_keywords()

        # Determine category characteristics for Category-Adaptive Quotas (Decision 49)
        self._classify_category_mode()

        # 3. Stratified Quotas (Category-Adaptive Quotas, Decision 49 & Remediation 3)
        self._apply_category_quotas()

        # 4. Fill remaining slots up to target_count with highest-scoring valid candidates
        # under strict Metric Stem Deduplication (max 1 variant per stem family)
        self._order_and_scale_anchors()

        # 5. Fallback only if distinct stems are fewer than min_fields.
        # Allow up to 2 fields per metric stem family and expose the path.
        self._fill_to_minimum()

        # Keep retrieval relevance order; downstream rendering may group by
        # category, but the list is also consumed as ranked context.
        self._apply_short_horizon_filter()
        return self._build_selection_result()

    def tokens(self, value: object) -> set[str]:
        return _expand_concept_tokens(value)

    def lexical_score_field(self, name: str) -> float:
        self.meta = self.metadata[name]
        self.has_meta = self.meta is not None
        self.cat = str(getattr(self.meta, "category", "") or "").upper()
        self.desc = str(getattr(self.meta, "description", "") or "").strip()

        self._score_relevance(name)

        # Coverage bonus (favour high universe coverage; ADR-132 calibrates canonical fundamental6 0.50 placeholder to 0.90)
        self._score_field_quality(name)

        # Metadata quality weighting:
        # Heavily penalize unknown fields with no description or unknown category
        if not self.has_meta or self.cat in {"UNKNOWN", ""}:
            if self.score == 0.0:
                # No relevance at all -> exclude
                return -100.0
            self.score -= 5.0
        else:
            # Reward well-specified metadata
            if self.desc and self.desc.lower() != "unknown":
                self.score += 1.5
            if self.cat not in {"UNKNOWN", "OTHER"}:
                self.score += 1.0

        # ADR-130: Horizon & Update Frequency Alignment
        self._score_horizon_and_coverage(name)

        return self.score

    def score_field(self, name: str) -> float:
        self.v_r = self.vector_ranks.get(name, 999)
        self.rrf = (
            (1.0 / (60 + self.lexical_ranks[name]))
            + (1.0 / (60 + self.semantic_ranks[name]))
            + (1.0 / (60 + self.v_r))
        )
        self.vector_bonus = (
            10.0 if name in self.vector_ranks and self.vector_ranks[name] <= 20 else 0.0
        )
        return (
            self.lexical_score_field(name)
            + 8.0 * self.semantic_scores[name]
            + self.vector_bonus
            + 20.0 * self.rrf
        )

    def is_group(self, name: str) -> bool:
        self.meta = self.metadata.get(name)
        if not self.meta:
            return name.lower() in {
                "subindustry",
                "industry",
                "sector",
                "country",
                "exchange",
            }
        self.cat = str(getattr(self.meta, "category", "") or "").upper()
        self.field_type = str(getattr(self.meta, "data_type", "") or "").upper()
        self.role = str(getattr(self.meta, "field_role", "") or "").upper()
        return (
            bool(getattr(self.meta, "self.is_group", False))
            or self.cat in {"CLASSIFICATION", "GROUP"}
            or self.field_type == "GROUP"
            or self.role in {"GROUP", "CLASSIFICATION"}
            or name.lower()
            in {"subindustry", "industry", "sector", "country", "exchange"}
        )

    def is_price(self, name: str) -> bool:
        if self.is_group(name):
            return False
        self.name_low = name.lower()
        # Explicit non-price vendor prefixes and analyst/fundamental metric stems
        if self.name_low.startswith(
            ("anl4_", "anl_", "fn_", "fnd_", "nws_", "snt_", "opt_", "esg_")
        ):
            return False
        if any(
            bad in self.name_low
            for bad in [
                "target_price",
                "estimate",
                "guidance",
                "ebitda",
                "assets",
                "equity",
                "debt",
                "cashflow",
                "income",
                "sales",
                "eps",
            ]
        ):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        if self.cat and not (
            self.cat in {"PRICE_VOLUME", "PV"}
            or any(k in self.cat for k in ["PRICE", "VOLUME"])
        ):
            return False

        # Core Price/Volume canonical fields
        self.core_pv = {
            "close",
            "open",
            "high",
            "low",
            "volume",
            "returns",
            "return",
            "vwap",
            "adv20",
            "adv60",
            "turnover",
            "cap",
            "sharesout",
            "split",
            "dividend",
            "price",
        }
        if self.name_low in self.core_pv:
            return True

        self.toks = set(re.findall(r"[a-z0-9]+", self.name_low))
        # Exclude accounting return ratios (e.g. return_assets, return_equity, return_capital)
        if "return" in self.toks or "returns" in self.toks:
            if self.toks & {
                "assets",
                "equity",
                "capital",
                "invested",
                "roe",
                "roa",
                "roic",
            }:
                return False
        # Exclude analyst / forecast high-low metrics
        if self.toks & {"high", "low"} and self.toks & {
            "mean",
            "median",
            "std",
            "estimate",
            "analyst",
            "forecast",
            "consensus",
        }:
            return False

        return bool(
            self.toks
            & {
                "close",
                "open",
                "high",
                "low",
                "returns",
                "return",
                "vwap",
                "price",
                "volume",
                "adv20",
                "adv60",
                "turnover",
            }
        )

    def is_price_volume(self, name: str) -> bool:
        if self.is_group(name):
            return False
        self.name_low = name.lower()
        if self.name_low.startswith(
            ("anl4_", "anl_", "fn_", "fnd_", "nws_", "snt_", "opt_", "esg_")
        ):
            return False
        if any(
            bad in self.name_low
            for bad in [
                "target_price",
                "estimate",
                "guidance",
                "ebitda",
                "assets",
                "equity",
                "debt",
                "cashflow",
                "income",
                "sales",
                "eps",
            ]
        ):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        if self.cat and not (
            self.cat in {"PRICE_VOLUME", "PV"}
            or any(k in self.cat for k in ["PRICE", "VOLUME"])
        ):
            return False
        return (
            self.cat in {"PRICE_VOLUME", "PV"}
            or any(k in self.cat for k in ["PRICE", "VOLUME"])
            or self.is_price(name)
            or self.name_low
            in {
                "volume",
                "adv20",
                "adv60",
                "turnover",
                "sharesout",
                "split",
                "dividend",
            }
            or any(k in self.name_low for k in ["volume", "adv", "turnover"])
        )

    def is_fundamental(self, name: str) -> bool:
        if self.is_group(name) or self.is_price_volume(name):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        self.name_low = name.lower()
        self.fund_keywords = {
            "pe",
            "pb",
            "ps",
            "ev_ebitda",
            "book_value",
            "bookvalue",
            "roe",
            "roic",
            "roa",
            "gross_margin",
            "net_margin",
            "operating_margin",
            "sales",
            "net_income",
            "ebitda",
            "ebit",
            "assets",
            "liabilities",
            "equity",
            "fcf",
            "free_cash_flow",
            "debt",
            "debt_equity",
            "current_ratio",
            "cashflow_op",
            "working_capital",
            "capex",
            "inventory",
            "retained_earnings",
            "gross_profit",
            "operating_income",
            "cash",
            "fnd_pe",
            "fnd_pb",
            "fnd_roe",
            "fnd_roa",
            "fnd_debt_to_equity",
            "fnd_current_ratio",
        }
        return (
            any(
                k in self.cat
                for k in [
                    "FUNDAMENTAL",
                    "RATIO",
                    "FINANCIAL",
                    "BALANCE",
                    "INCOME",
                    "CASHFLOW",
                ]
            )
            or self.name_low in self.fund_keywords
            or self.name_low.startswith(("fnd_", "fn_", "fund_"))
            or any(
                k in self.name_low
                for k in ["earnings", "margin", "profit", "cashflow", "debt_to_equity"]
            )
        )

    def is_target_category(self, name: str) -> bool:
        if not self.effective_categories:
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        self.cat_key = re.sub(r"[^a-z0-9]+", "_", self.cat.lower()).strip("_")
        return self.cat_key in self.effective_categories or any(
            ec in self.cat_key or self.cat_key in ec for ec in self.effective_categories
        )

    def is_target_alt(self, name: str) -> bool:
        if (
            self.is_group(name)
            or self.is_price_volume(name)
            or self.is_fundamental(name)
        ):
            return False
        self.meta = self.metadata.get(name)
        self.cat = (
            str(getattr(self.meta, "category", "") or "").upper() if self.meta else ""
        )
        self.cat_key = re.sub(r"[^a-z0-9]+", "_", self.cat.lower()).strip("_")
        self.alt_cats = {
            c
            for c in self.effective_categories
            if not any(
                k in c
                for k in [
                    "price",
                    "volume",
                    "pv",
                    "fundamental",
                    "ratio",
                    "valuation",
                    "group",
                    "classification",
                ]
            )
        }
        if self.cat_key in self.alt_cats or any(
            ac in self.cat_key or self.cat_key in ac for ac in self.alt_cats
        ):
            return True
        if self.effective_keywords:
            self.desc = (
                str(getattr(self.meta, "description", "") or "").lower()
                if self.meta
                else ""
            )
            if any(
                _field_matches_concept(name, self.desc, self.cat, keyword)
                for keyword in self.effective_keywords
                if keyword
            ):
                return True
        return False

    def _simple_stem(self, f: str) -> str:
        s = f.lower()
        for p in ["fnd_", "fn_", "anl_", "nws_", "pv_", "opt_", "snt_", "ts_"]:
            if s.startswith(p):
                s = s[len(p) :]
        return s.split("_")[0]

    def try_add(self, f: str) -> bool:
        if f in self.selected:
            return False
        if f.lower() in self.excluded_set:
            return False
        # ADR-131 / ADR-132: Hard Low-Coverage Filter (< 0.65) with Canonical Fundamental6 Calibration and Footnote Exclusion
        self.meta_f = self.metadata.get(f)
        self.f_low_try = f.lower()
        if self.meta_f is not None:
            self.f_ds_try = str(getattr(self.meta_f, "dataset_id", "") or "").lower()
            self.f_sub_try = str(getattr(self.meta_f, "subcategory", "") or "").lower()
            if (
                self.f_ds_try == "fundamental2"
                or "footnote" in self.f_sub_try
                or self.f_low_try.startswith("fn_")
                or "deferred_tax" in self.f_low_try
            ) and self.f_low_try not in self.req_intent_set:
                return False
        self.cov_f = getattr(self.meta_f, "coverage", None) if self.meta_f else None
        if (
            self.cov_f is not None
            and self.f_low_try in CANONICAL_FUNDAMENTAL_FIELDS
            and float(self.cov_f) >= 0.50
        ):
            self.cov_f = 0.90
        if (
            self.cov_f is not None
            and float(self.cov_f) < 0.65
            and self.f_low_try not in self.req_intent_set
        ):
            return False
        self.s_stem = self._simple_stem(f)
        if self.simple_stem_counts.get(self.s_stem, 0) >= 3:
            return False
        self.stem = _metric_stem(f)
        self.is_f_canonical = f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        if self.stem in self.seen_stems:
            # If incoming field is canonical and the existing field occupying this stem is non-canonical, swap it in!
            if self.is_f_canonical:
                self.prev_field = self.stem_to_field.get(self.stem)
                if (
                    self.prev_field
                    and self.prev_field.lower() not in CANONICAL_FUNDAMENTAL_FIELDS
                ):
                    self.idx = self.selected.index(self.prev_field)
                    self.selected[self.idx] = f
                    self.stem_to_field[self.stem] = f
                    return True
            return False
        self.selected.append(f)
        self.seen_stems.add(self.stem)
        self.stem_to_field[self.stem] = f
        self.simple_stem_counts[self.s_stem] = (
            self.simple_stem_counts.get(self.s_stem, 0) + 1
        )
        return True

    def _check_lineage_and_names(self) -> list[str] | None:
        """Reject stale lineage/snapshot requests and empty catalogs."""
        self.lineage_id = getattr(self.packet, "lineage_id", None)
        self.snapshot_hash = getattr(self.packet, "context_snapshot_hash", None)
        if (
            self.expected_lineage_id is not None
            and self.lineage_id != self.expected_lineage_id
        ):
            raise ValueError("stale hypothesis lineage context")
        if (
            self.expected_context_snapshot_hash is not None
            and self.snapshot_hash != self.expected_context_snapshot_hash
        ):
            raise ValueError("stale hypothesis context snapshot")
        self.raw_names = getattr(self.catalog, "field_names", ())
        self.names_value = (
            self.raw_names() if callable(self.raw_names) else self.raw_names
        )
        if not isinstance(self.names_value, (set, list, tuple, frozenset)):
            return []
        self.all_names = {str(name) for name in self.names_value if str(name)}
        if not self.all_names:
            return []

        return None

    def _load_field_metadata(self) -> None:
        """Collect field metadata and category index from the catalog."""
        self.fields = list(getattr(self.catalog, "fields", ()) or ())
        self.metadata: dict[str, Any] = {}
        self.known_categories: dict[str, list[str]] = {}

        for self.item in self.fields:
            name = str(getattr(self.item, "name", getattr(self.item, "field_name", "")))
            if name not in self.all_names:
                continue
            self.raw_category = str(getattr(self.item, "category", "") or "").strip()
            self.cat_key = (
                re.sub(r"[^a-z0-9]+", "_", self.raw_category.lower()).strip("_")
                or "unknown"
            )
            self.metadata[name] = self.item
            if self.cat_key != "unknown":
                self.known_categories.setdefault(self.cat_key, []).append(name)

        # Fields in all_names without catalog metadata are unknown
        self.unknown_fields = self.all_names - set(self.metadata.keys())
        for name in self.unknown_fields:
            self.metadata[name] = None

    def _resolve_request_context(self) -> None:
        """Resolve requested categories and the target horizon."""
        self.raw_requested_categories: list[str] = []
        if self.target_categories:
            self.raw_requested_categories.extend(
                [str(c) for c in self.target_categories if c]
            )
        if hasattr(self.packet, "target_categories") and self.packet.target_categories:
            self.raw_requested_categories.extend(
                [str(c) for c in self.packet.target_categories if c]
            )

        # Stage 1: Hard Metadata Scope Gate (Decision 36)
        self.target_horizon_days: int | None = None
        if hasattr(self.packet, "horizon") and self.packet.horizon:
            self.val = getattr(self.packet.horizon, "value", None)
            if isinstance(self.val, int):
                self.target_horizon_days = self.val
        if self.target_horizon_days is None:
            self.target_horizon_days = getattr(self.packet, "target_horizon_days", None)

        self.short_horizon = is_short_horizon_context(
            topic=self.topic,
            target_horizon_days=self.target_horizon_days,
            packet=self.packet,
        )

    def _collect_available_fields(self) -> None:
        """Filter catalog fields by coverage, delay, universe and exclusions."""
        for name in self.all_names:
            if name.lower() in self.excluded_set:
                continue
            self.item = self.metadata.get(name)
            if self.item is not None:
                if (
                    self.regular_inputs_only
                    and getattr(self.item, "is_event", False) is True
                ):
                    self.event_fields_excluded.append(name)
                    continue
                # Check license
                if getattr(self.item, "is_licensed", True) is False:
                    continue
                # Check region if specified on field
                self.f_region = getattr(self.item, "region", None)
                if self.region and self.f_region:
                    if str(self.f_region).upper() not in {
                        str(self.region).upper(),
                        "GLO",
                        "GLOBAL",
                    }:
                        continue
                # Check delay if specified on field
                self.f_delay = getattr(self.item, "delay", None)
                if self.delay is not None and self.f_delay is not None:
                    if int(self.f_delay) != int(self.delay):
                        continue
                # Check universe if specified on field
                self.f_universe = getattr(self.item, "universe", None)
                if self.universe and self.f_universe:
                    if not _universe_covers(self.f_universe, self.universe):
                        continue
                # ADR-132 / ADR-137: Block noisy/sparse Footnote disclosures, metadata flags, and vendor bloat
                self.f_ds = str(getattr(self.item, "dataset_id", "") or "").lower()
                self.f_subcat = str(getattr(self.item, "subcategory", "") or "").lower()
                self.f_desc_low = str(
                    getattr(self.item, "description", "") or ""
                ).lower()
                self.name_low_s1 = name.lower()
                if (
                    self.f_ds == "fundamental2"
                    or "footnote" in self.f_subcat
                    or self.name_low_s1.startswith(
                        ("fn_", "fnd6_new", "fnd6_cptnew", "pv13_")
                    )
                    or self.name_low_s1.endswith(
                        (
                            "_flag",
                            "_ft",
                            "_currency",
                            "_code",
                            "_person",
                            "_bk",
                            "_company_count",
                        )
                    )
                    or "deferred_tax" in self.name_low_s1
                    or "forecast type" in self.f_desc_low
                ) and self.name_low_s1 not in self.req_intent_set:
                    continue

                # ADR-160: Enforce strict frequency and universe coverage tiering for short horizons
                self.is_pure_liq_stage1 = bool(
                    (
                        self.topic
                        and any(
                            t in str(self.topic).upper()
                            for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                        )
                    )
                    or (
                        hasattr(self.packet, "topic")
                        and any(
                            t in str(self.packet.topic or "").upper()
                            for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                        )
                    )
                )
                if self.short_horizon and is_field_incompatible_with_short_horizon(
                    name, self.item, is_pure_liquidity_topic=self.is_pure_liq_stage1
                ):
                    continue
                # Check coverage threshold with ADR-132 canonical fundamental6 calibration
                self.f_cov = getattr(self.item, "coverage", None)
                if self.min_coverage is not None and self.f_cov is not None:
                    self.eff_cov = (
                        0.90
                        if self.name_low_s1 in CANONICAL_FUNDAMENTAL_FIELDS
                        and float(self.f_cov) >= 0.50
                        else float(self.f_cov)
                    )
                    if self.eff_cov < float(self.min_coverage):
                        continue
            self.available.add(name)

    def _build_query_tokens(self) -> None:
        """Build the intent/query token set from the packet."""
        self.effective_keywords: list[str] = list(self.target_keywords or [])
        if (
            hasattr(self.packet, "target_field_keywords")
            and self.packet.target_field_keywords
        ):
            self.effective_keywords.extend(self.packet.target_field_keywords)
        # SA2 may provide structured proxy concepts before the ResearchPacket schema grows.
        for self.attr in (
            "target_proxies",
            "proxy_concepts",
            "required_field_concepts",
        ):
            self.values = getattr(self.packet, self.attr, None)
            if self.values:
                self.effective_keywords.extend(
                    str(value) for value in self.values if value
                )

        self.effective_categories: set[str] = set()
        self.mapped_target_categories: set[str] = set()

        for self.raw_cat in self.raw_requested_categories:
            self.norm_cat = re.sub(r"[^a-z0-9]+", "_", self.raw_cat.lower()).strip("_")
            if self.norm_cat:
                self.effective_categories.add(self.norm_cat)
                self.mapped_target_categories.add(self.norm_cat)

        # Extract target data descriptions if present
        self.target_data_descs: list[str] = []
        if (
            hasattr(self.packet, "target_data_descriptions")
            and self.packet.target_data_descriptions
        ):
            self.target_data_descs.extend(
                str(d) for d in self.packet.target_data_descriptions if d
            )

        # Query self.tokens from hypothesis, mechanism, topic, conditioning, keywords, and data descriptions.
        self.conditioning_list = list(getattr(self.packet, "conditioning", ()) or [])
        self.query_parts = [
            str(getattr(self.packet, "hypothesis", "") or ""),
            str(getattr(self.packet, "mechanism", "") or ""),
            self.topic or "",
            # Raw paper formula patterns are intentionally excluded from retrieval context.
            " ".join(self.conditioning_list),
            " ".join(self.effective_keywords),
            " ".join(self.target_data_descs),
        ]
        self.query = (
            self.tokens(" ".join(self.query_parts))
            - COMMON_STOPWORDS
            - DOMAIN_SCAFFOLDING_STOPWORDS
        )

    def _build_document_index(self) -> None:
        """Index field documents and document frequencies."""
        self.documents: dict[str, set[str]] = {}
        for name, self.meta in self.metadata.items():
            self.doc_str = name
            if self.meta:
                self.desc = str(getattr(self.meta, "description", "") or "")
                self.cat = str(getattr(self.meta, "category", "") or "")
                self.data_type = str(getattr(self.meta, "data_type", "") or "")
                self.doc_str += f" {self.desc} {self.cat} {self.data_type}"
            self.documents[name] = self.tokens(self.doc_str)

        self.df: dict[str, int] = {}
        for self.doc_tokens in self.documents.values():
            for t in self.doc_tokens:
                self.df[t] = self.df.get(t, 0) + 1

    def _compute_semantic_scores(self) -> None:
        """Compute semantic and vector rank scores for available fields."""
        self.semantic_scores: dict[str, float] = {}
        for name in self.available:
            self.meta = self.metadata[name]
            self.desc = (
                str(getattr(self.meta, "description", "") or "")
                if self.meta is not None
                else ""
            )
            self.cat = (
                str(getattr(self.meta, "category", "") or "")
                if self.meta is not None
                else ""
            )
            self.field_tokens = self.tokens(f"{name} {self.desc} {self.cat}")
            self.concept_scores = [
                len(self.tokens(keyword) & self.field_tokens)
                / max(1, len(self.tokens(keyword)))
                for keyword in (self.effective_keywords + self.target_data_descs)
                if self.tokens(keyword)
            ]
            self.category_scores = [
                len(self.tokens(category) & self.documents[name])
                / max(1, len(self.tokens(category)))
                for category in self.effective_categories
                if self.tokens(category)
            ]
            self.semantic_scores[name] = max(
                self.concept_scores + self.category_scores + [0.0]
            )

        self.vector_ranks: dict[str, int] = {}
        self.use_vector_search = True
        if self.use_vector_search:
            try:
                from brain_research.adapters.vector_store import (
                    search_vector_datafields,
                )

                self.q_text = " ".join([p for p in self.query_parts if p]).strip()
                if self.q_text:
                    self.v_results = search_vector_datafields(
                        self.q_text, top_k=min(100, len(self.available))
                    )
                    self.v_rank_idx = 1
                    for self.item in self.v_results:
                        self.f_name = self.item.get("name")
                        if (
                            self.f_name
                            and self.f_name in self.available
                            and self.f_name not in self.vector_ranks
                        ):
                            self.vector_ranks[self.f_name] = self.v_rank_idx
                            self.v_rank_idx += 1
            except Exception as exc:
                logger.warning(
                    "Vector store retrieval fallback to lexical/semantic scoring: %s",
                    exc,
                    exc_info=False,
                )

    def _rank_by_lexical_and_semantic(self) -> None:
        """Rank available fields by lexical and semantic score."""
        self.lexical_ranked = sorted(
            self.available, key=lambda n: (-self.lexical_score_field(n), n)
        )
        self.semantic_ranked = sorted(
            self.available, key=lambda n: (-self.semantic_scores[n], n)
        )
        self.lexical_ranks = {
            name: rank for rank, name in enumerate(self.lexical_ranked, start=1)
        }
        self.semantic_ranks = {
            name: rank for rank, name in enumerate(self.semantic_ranked, start=1)
        }

    def _partition_fields(self) -> None:
        """Partition available fields into group/price/fundamental/target buckets."""
        self._group_tier = {
            "subindustry": 1,
            "industry": 2,
            "sector": 3,
            "market": 4,
            "country": 5,
            "exchange": 6,
        }

        self.all_group_fields = sorted(
            [name for name in self.available if self.is_group(name)],
            key=lambda n: (
                self._group_tier.get(n.lower(), 10),
                -self.score_field(n),
                -len(self.query & self.tokens(n)),
                n,
            ),
        )

        self.all_price_fields = sorted(
            [name for name in self.available if self.is_price(name)],
            key=lambda n: (-self.score_field(n), n),
        )

        self.all_pv_fields = sorted(
            [name for name in self.available if self.is_price_volume(name)],
            key=lambda n: (not self.is_price(n), -self.score_field(n), n),
        )

        self.all_fund_fields = sorted(
            [name for name in self.available if self.is_fundamental(name)],
            key=lambda n: (
                0
                if n.lower() in CORE_CANONICAL_FUNDAMENTAL_FIELDS
                else (1 if n.lower() in CANONICAL_FUNDAMENTAL_FIELDS else 2),
                -self.score_field(n),
                n,
            ),
        )

        self.all_target_fields = sorted(
            [
                name
                for name in self.available
                if self.is_target_category(name) and not self.is_group(name)
            ],
            key=lambda n: (-self.score_field(n), n),
        )

        self.all_target_alt_fields = sorted(
            [name for name in self.available if self.is_target_alt(name)],
            key=lambda n: (-self.score_field(n), n),
        )

        # Rank non-group fields by semantic score
        self.candidate_fields = [n for n in self.available if not self.is_group(n)]
        self.ranked_candidates = sorted(
            self.candidate_fields,
            key=lambda n: (-self.score_field(n), n),
        )
        self.valid_candidates = [
            n for n in self.ranked_candidates if self.score_field(n) > -50.0
        ]

    def _seed_selection(self) -> None:
        """Seed the selection with group and price anchors."""
        self.target_count = max(self.min_fields, min(self.max_fields, 64))
        self.selected: list[str] = []
        self.seen_stems: set[str] = set()
        self.stem_to_field: dict[str, str] = {}
        self.simple_stem_counts: dict[str, int] = {}

        # Essential Group Gate: always preserve at least 1-2 Group fields to avoid AST Unit Gate mismatch
        self.group_target_min = min(2, len(self.all_group_fields))
        for self.g in self.all_group_fields:
            if (
                sum(1 for f in self.selected if self.is_group(f))
                >= self.group_target_min
            ):
                break
            self.try_add(self.g)

        # Price fields are mandatory only for explicit price, volume, or flow hypotheses.
        self.price_intent_tokens = {
            "price",
            "volume",
            "flow",
            "return",
            "momentum",
            "liquidity",
            "turnover",
            "volatility",
        }
        self.requires_price = bool(self.query & self.price_intent_tokens) or any(
            any(token in category.lower() for token in self.price_intent_tokens)
            for category in self.raw_requested_categories
        )
        self.price_target_min = (
            min(2, len(self.all_price_fields))
            if self.requires_price
            else min(1, len(self.all_price_fields))
        )
        for p in self.all_price_fields:
            if (
                sum(1 for f in self.selected if self.is_price(f))
                >= self.price_target_min
            ):
                break
            self.try_add(p)

    def _apply_explicit_keywords(self) -> None:
        """Select fields matching explicit target keywords first."""
        self.explicit_target_keywords = list(self.target_keywords or [])
        if (
            hasattr(self.packet, "target_field_keywords")
            and self.packet.target_field_keywords
        ):
            for kw in self.packet.target_field_keywords:
                if kw not in self.explicit_target_keywords:
                    self.explicit_target_keywords.append(kw)

        if self.explicit_target_keywords:
            for kw in self.explicit_target_keywords:
                if len(self.selected) >= self.target_count:
                    break
                self.kw_clean = str(kw).strip().lower()
                if not self.kw_clean or len(self.kw_clean) < 2:
                    continue
                self.kw_snake = re.sub(r"[^a-z0-9]+", "_", self.kw_clean).strip("_")
                self.best_kw_match: tuple[float, str] | None = None
                for f in self.available:
                    if f in self.selected or f.lower() in self.excluded_set:
                        continue
                    self.f_low = f.lower()
                    self.meta = self.metadata.get(f)
                    self.f_desc = (
                        str(getattr(self.meta, "description", "") or "").lower()
                        if self.meta
                        else ""
                    )
                    if (
                        self.kw_clean in self.f_low
                        or (self.kw_snake and self.kw_snake in self.f_low)
                        or self.kw_clean in self.f_desc
                    ):
                        self.cov = (
                            float(getattr(self.meta, "coverage", 0.0) or 0.0)
                            if self.meta
                            else 0.0
                        )
                        if (
                            self.f_low in CANONICAL_FUNDAMENTAL_FIELDS
                            and self.cov >= 0.50
                        ):
                            self.cov = max(self.cov, 0.90)
                        self.kw_score = self.cov
                        if self.f_low == self.kw_clean or (
                            self.kw_snake and self.f_low == self.kw_snake
                        ):
                            self.kw_score += 10.0
                        elif (
                            self.f_low.startswith(self.kw_clean + "_")
                            or self.f_low.endswith("_" + self.kw_clean)
                            or (
                                self.kw_snake
                                and (
                                    self.f_low.startswith(self.kw_snake + "_")
                                    or self.f_low.endswith("_" + self.kw_snake)
                                )
                            )
                        ):
                            self.kw_score += 5.0
                        elif self.kw_clean in self.f_low or (
                            self.kw_snake and self.kw_snake in self.f_low
                        ):
                            self.kw_score += 3.0
                        else:
                            self.kw_score += 1.0
                        if "guidance" in self.f_low and "guidance" not in self.kw_clean:
                            self.kw_score -= 10.0
                        if (
                            self.f_low.endswith(("_flag", "_ft"))
                            or "forecast type" in self.f_desc
                        ):
                            self.kw_score -= 20.0
                        if (
                            self.best_kw_match is None
                            or self.kw_score > self.best_kw_match[0]
                        ):
                            self.best_kw_match = (self.kw_score, f)
                if self.best_kw_match and self.best_kw_match[0] > 0.0:
                    self.try_add(self.best_kw_match[1])

    def _classify_category_mode(self) -> None:
        """Classify the request as alternative, pure price-volume or mixed."""
        self.has_explicit_fundamental = any(
            any(
                k in c.upper()
                for k in ["FUNDAMENTAL", "VALUATION", "RATIO", "QUALITY", "FINANCIAL"]
            )
            for c in self.raw_requested_categories
        )

        self.alt_keywords = [
            "NEWS",
            "SENTIMENT",
            "SOCIAL_MEDIA",
            "SHORT_INTEREST",
            "MICROSTRUCTURE",
            "ANALYST",
            "OPTION",
            "ESG",
            "MODEL",
        ]
        self.has_alternative = any(
            any(k in c.upper() for k in self.alt_keywords)
            for c in self.raw_requested_categories
        ) or any(
            any(k in c.upper() for k in self.alt_keywords)
            for c in self.mapped_target_categories
        )

        self.pv_keywords = [
            "PRICE",
            "VOLUME",
            "PV",
            "MOMENTUM",
            "REVERSAL",
            "LIQUIDITY",
            "VOLATILITY",
        ]
        self.is_pure_pv = (
            bool(self.raw_requested_categories)
            and not self.has_explicit_fundamental
            and not self.has_alternative
            and all(
                any(k in c.upper() for k in self.pv_keywords)
                for c in self.raw_requested_categories
            )
        )

        self.is_alt_category = (
            self.has_alternative
            or (bool(self.raw_requested_categories) and not self.is_pure_pv)
        ) and not self.has_explicit_fundamental

    def _apply_category_quotas(self) -> None:
        """Fill the selection under the category-specific quotas."""
        if self.is_alt_category:
            # Alternative / Short Interest / Sentiment / Analyst (no Fundamental specified):
            # Target Alternative >= 50%, Price/Volume >= 20%, Group >= 15% (capped at 2), Fundamental Anchor >= 15% (min 2)
            self._quota_alternative_data()

        elif self.is_pure_pv:
            # Purely Price/Volume (Remediation 3):
            # Price/Volume >= 60%, Group >= 20% (capped at 2), Fundamental Anchor >= 15% (min 2), Alternative/Other <= 15%
            self._quota_pure_price_volume()

        elif self.has_explicit_fundamental:
            # Fundamental dominated or explicitly Fundamental:
            # Fundamental ~40%, Target ~25%, Price/Volume ~20%, Group ~15% (capped at 2)
            self._quota_explicit_fundamental()

        else:
            # Dynamic Multi-Category Quotas when target_categories is not specified:
            # Allocate quota across available catalog categories (Analyst, News, Options, Model, etc.)
            # so that non-price/non-basic fields get ample representation (at least 50% alternative fields).
            self._quota_mixed_default()

    def _order_and_scale_anchors(self) -> None:
        """Fill remaining slots in policy order and add scale anchors."""
        if self.is_pure_pv:
            self.ordered_candidates = (
                [
                    f
                    for f in self.valid_candidates
                    if self.is_price_volume(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if not self.is_price_volume(f)
                    and not self.is_fundamental(f)
                    and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_fundamental(f) and f not in self.selected
                ]
            )
        elif self.is_alt_category:
            self.ordered_candidates = (
                [
                    f
                    for f in self.valid_candidates
                    if self.is_target_alt(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_price_volume(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_group(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_fundamental(f) and f not in self.selected
                ]
            )
        else:
            self.ordered_candidates = [
                f for f in self.valid_candidates if f not in self.selected
            ]

        for f in self.ordered_candidates:
            if len(self.selected) >= self.target_count:
                break
            self.try_add(f)

        # Baseline Scale & Normalization Anchors (Decision 75):
        # Ensure baseline scaling fields (cap, adv20, returns, volume, close, equity) are available for ratio denominators
        self.scale_anchors = (
            ["adv20", "volume", "close", "vwap", "cap"]
            if self.short_horizon
            else ["cap", "adv20", "returns", "volume", "close", "equity", "sales"]
        )
        for self.s_field in self.scale_anchors:
            if len(self.selected) >= self.target_count:
                break
            if (
                self.s_field in self.available
                and self.s_field not in self.selected
                and self.s_field.lower() not in self.excluded_set
            ):
                if sum(1 for s in self.selected if s.lower() in self.scale_anchors) < 2:
                    self.try_add(self.s_field)

    def _fill_to_minimum(self) -> None:
        """Backfill the selection up to the minimum field count."""
        if len(self.selected) < self.min_fields:
            if self.fallback_path == "none":
                self.fallback_path = "stem_dedup_relaxed"
            self.stem_counts: dict[str, int] = {}
            for s in self.selected:
                self.stem = _metric_stem(s)
                self.stem_counts[self.stem] = self.stem_counts.get(self.stem, 0) + 1
            for f in self.ordered_candidates:
                if len(self.selected) >= self.min_fields:
                    break
                if f in self.selected or f.lower() in self.excluded_set:
                    continue
                self.stem = _metric_stem(f)
                if self.stem_counts.get(self.stem, 0) < 2:
                    self.stem_counts[self.stem] = self.stem_counts.get(self.stem, 0) + 1
                    self.selected.append(f)

        # 6. Absolute safety fallback to reach min_fields if candidate pool allows
        if len(self.selected) < self.min_fields and self.available:
            if self.fallback_path == "none":
                self.fallback_path = "ranked_candidate_fill"
            self.stem_counts6: dict[str, int] = {}
            for s in self.selected:
                self.st = _metric_stem(s)
                self.stem_counts6[self.st] = self.stem_counts6.get(self.st, 0) + 1
            for f in self.ranked_candidates:
                if f not in self.selected and f.lower() not in self.excluded_set:
                    self.st = _metric_stem(f)
                    if self.stem_counts6.get(self.st, 0) < 3:
                        self.stem_counts6[self.st] = (
                            self.stem_counts6.get(self.st, 0) + 1
                        )
                        self.selected.append(f)
                if len(self.selected) >= self.min_fields:
                    break
            if len(self.selected) < self.min_fields:
                for f in self.ranked_candidates:
                    if f not in self.selected and f.lower() not in self.excluded_set:
                        self.selected.append(f)
                    if len(self.selected) >= self.min_fields:
                        break

    def _apply_short_horizon_filter(self) -> None:
        """Drop fields incompatible with a short horizon."""
        self.result = [f for f in self.selected if f.lower() not in self.excluded_set]
        if self.short_horizon:
            self.is_pure_liq_final = bool(
                (
                    self.topic
                    and any(
                        t in str(self.topic).upper()
                        for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                    )
                )
                or (
                    hasattr(self.packet, "topic")
                    and any(
                        t in str(self.packet.topic or "").upper()
                        for t in ("VOLUME_LIQUIDITY", "INTRADAY")
                    )
                )
            )
            self.result = [
                f
                for f in self.result
                if not is_field_incompatible_with_short_horizon(
                    f,
                    self.metadata.get(f),
                    is_pure_liquidity_topic=self.is_pure_liq_final,
                )
            ]

    def _build_selection_result(self) -> list[str]:
        """Attach compatibility telemetry and per-field scores to the result."""
        self.telemetry = compute_semantic_compatibility(
            target_keywords=list(dict.fromkeys(self.effective_keywords)),
            target_categories=list(dict.fromkeys(self.raw_requested_categories)),
            selected_field_names=self.result,
            catalog=self.catalog,
        )
        self.has_opt_risk, self.opt_risk_fields = check_options_coverage_sparsity(
            self.result, self.catalog
        )
        self.telemetry["has_options_sparsity_risk"] = self.has_opt_risk
        self.telemetry["sparse_options_fields"] = self.opt_risk_fields
        self.telemetry["options_sparsity_safeguard_required"] = self.has_opt_risk
        self.telemetry["fallback_path"] = self.fallback_path
        self.telemetry["regular_inputs_only"] = self.regular_inputs_only
        self.telemetry["event_fields_excluded"] = sorted(self.event_fields_excluded)
        self.telemetry["event_fields_excluded_count"] = len(self.event_fields_excluded)
        self.telemetry["target_count"] = self.target_count
        self.telemetry["selected_count"] = len(self.result)
        self.category_counts: dict[str, int] = {}
        for self.field in self.result:
            self.meta = self.metadata.get(self.field)
            category = str(getattr(self.meta, "category", "UNKNOWN") or "UNKNOWN")
            self.category_counts[category] = self.category_counts.get(category, 0) + 1
        self.telemetry["category_counts"] = self.category_counts

        # Emit field-level semantic evidence and conditional mandatory-driver status.
        self.selected_meta = {name: self.metadata.get(name) for name in self.result}
        self.field_scores: dict[str, dict[str, Any]] = {}
        for name in self.result:
            self.meta = self.selected_meta[name]
            self.desc = (
                str(getattr(self.meta, "description", "") or "")
                if self.meta is not None
                else ""
            )
            self.cat = (
                str(getattr(self.meta, "category", "") or "")
                if self.meta is not None
                else ""
            )
            self.matches = [
                kw
                for kw in self.effective_keywords
                if _field_matches_concept(name, self.desc, self.cat, kw)
            ]
            self.field_scores[name] = {
                "score": round(self.score_field(name), 4),
                "matched_proxy": self.matches[0] if self.matches else None,
                "reason": "proxy_match"
                if self.matches
                else (
                    "category_support"
                    if self.is_target_category(name)
                    else "ranked_catalog_candidate"
                ),
                "mandatory": bool(self.matches),
            }
        self.telemetry["field_scores"] = self.field_scores
        self.telemetry["quota_counters"] = {
            "selected": len(self.result),
            "target": self.target_count,
            "groups": sum(self.is_group(name) for name in self.result),
            "price_volume": sum(self.is_price_volume(name) for name in self.result),
            "target_category": sum(
                self.is_target_category(name) for name in self.result
            ),
        }
        self.telemetry["mandatory_status"] = {}
        self.telemetry["rejected_alternatives"] = []
        self.telemetry["catalog_supported"] = bool(
            self.telemetry.get("is_supported", False)
        )
        return SemanticFieldSelection(self.result, telemetry=self.telemetry)

    def _quota_alternative_data(self) -> None:
        """Quota fill for alternative-data requests."""
        self.q_target_alt = max(1, round(0.50 * self.target_count))
        self.q_pv = max(1, round(0.20 * self.target_count))
        self.q_group = min(2, max(1, round(0.15 * self.target_count)))
        self.q_fund = max(2, round(0.15 * self.target_count))

        # 3a. Target Alternative Quota (>=50%)
        for f in self.all_target_alt_fields:
            if (
                sum(1 for s in self.selected if self.is_target_alt(s))
                >= self.q_target_alt
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3b. Price/Volume Quota (>=20%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s)) >= self.q_pv
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Group Quota (>=15%, capped at 2)
        for f in self.all_group_fields:
            if (
                sum(1 for s in self.selected if self.is_group(s)) >= self.q_group
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3d. Fundamental Anchor Quota (>=15%, min 2 slots for canonical fundamental fields)
        self.canonical_fund_fields = [
            f for f in self.all_fund_fields if f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        ]
        for f in self.canonical_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s)) >= self.q_fund
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

    def _quota_pure_price_volume(self) -> None:
        """Quota fill for pure price-volume requests."""
        self.q_pv = max(1, round(0.60 * self.target_count))
        self.q_group = min(2, max(1, round(0.20 * self.target_count)))
        self.q_fund = max(2, round(0.15 * self.target_count))
        self.q_alt = max(0, round(0.10 * self.target_count))

        # 3a. Price/Volume Quota (>=60%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s)) >= self.q_pv
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3b. Group Quota (>=20%, capped at 2)
        for f in self.all_group_fields:
            if (
                sum(1 for s in self.selected if self.is_group(s)) >= self.q_group
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Fundamental Anchor Quota (>=15%, min 2 slots for canonical fundamental fields)
        self.canonical_fund_fields = [
            f for f in self.all_fund_fields if f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        ]
        for f in self.canonical_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s)) >= self.q_fund
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3d. Alternative / Other Quota
        for f in self.valid_candidates:
            if (
                not self.is_price_volume(f)
                and not self.is_group(f)
                and not self.is_fundamental(f)
            ):
                if (
                    sum(
                        1
                        for s in self.selected
                        if not self.is_price_volume(s) and not self.is_group(s)
                    )
                    >= self.q_alt
                    or len(self.selected) >= self.target_count
                ):
                    break
                self.try_add(f)

    def _quota_explicit_fundamental(self) -> None:
        """Quota fill for requests with explicit fundamental targets."""
        self.q_fund = max(1, round(0.40 * self.target_count))
        self.q_target = max(1, round(0.25 * self.target_count))
        self.q_pv = max(1, round(0.20 * self.target_count))
        self.q_group = min(2, max(1, round(0.15 * self.target_count)))

        # 3a. Target Category Quota (~25%)
        for f in self.all_target_fields:
            if (
                sum(1 for s in self.selected if self.is_target_category(s))
                >= self.q_target
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3b. Fundamental Control Quota (~40%)
        for f in self.all_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s)) >= self.q_fund
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Price/Volume Quota (~20%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s)) >= self.q_pv
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3d. Group Quota (~15%, capped at 2)
        for f in self.all_group_fields:
            if (
                sum(1 for s in self.selected if self.is_group(s)) >= self.q_group
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

    def _quota_mixed_default(self) -> None:
        """Quota fill for mixed requests with alternative categories."""
        self.min_alt_target = max(1, round(0.50 * self.target_count))
        self.max_pv_target = max(1, round(0.20 * self.target_count))
        self.max_fund_target = max(1, round(0.25 * self.target_count))

        # 3a. Alternative Field Quota (>=50%): Analyst, News, Option, ESG, Microstructure, Model, Social Media, Macro
        self.alt_fields_by_cat: dict[str, list[str]] = {}
        for f in self.valid_candidates:
            if not self.is_price_volume(f) and not self.is_group(f):
                self.meta = self.metadata.get(f)
                self.cat_name = str(getattr(self.meta, "category", "") or "").upper()
                self.c_key = re.sub(r"[^A-Z0-9]+", "_", self.cat_name).strip("_")
                self.is_basic_fund = f.lower() in {
                    "sales",
                    "equity",
                    "assets",
                    "liabilities",
                    "capex",
                    "inventory",
                    "cashflow_op",
                    "net_income",
                    "ebitda",
                    "pe",
                    "pb",
                    "ps",
                    "roe",
                    "roa",
                } or self.c_key in {"FUNDAMENTAL_BASIC"}
                if not self.is_basic_fund:
                    self.alt_fields_by_cat.setdefault(
                        self.c_key or "ALTERNATIVE", []
                    ).append(f)

        # Round-robin add alternative candidates across distinct alternative categories
        if self.alt_fields_by_cat:
            self.cat_keys = sorted(self.alt_fields_by_cat.keys())
            self.max_rounds = max(
                len(flist) for flist in self.alt_fields_by_cat.values()
            )
            self.alt_added = 0
            for self.round_idx in range(self.max_rounds):
                for self.ck in self.cat_keys:
                    flist = self.alt_fields_by_cat[self.ck]
                    if self.round_idx < len(flist):
                        if self.try_add(flist[self.round_idx]):
                            self.alt_added += 1
                        if (
                            self.alt_added >= self.min_alt_target
                            or len(self.selected) >= self.target_count
                        ):
                            break
                if (
                    self.alt_added >= self.min_alt_target
                    or len(self.selected) >= self.target_count
                ):
                    break

        # 3b. Fundamental Control Quota (up to ~25%)
        for f in self.all_fund_fields:
            if (
                sum(1 for s in self.selected if self.is_fundamental(s))
                >= self.max_fund_target
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

        # 3c. Price/Volume Quota (up to ~20%)
        for f in self.all_pv_fields:
            if (
                sum(1 for s in self.selected if self.is_price_volume(s))
                >= self.max_pv_target
                or len(self.selected) >= self.target_count
            ):
                break
            self.try_add(f)

    def _score_relevance(self, name: str) -> None:
        """Query overlap, name, category and keyword relevance (accumulates in ``self.score``)."""
        self.score = 0.0
        self.doc = self.documents[name]
        self.overlap = self.query & self.doc
        for t in self.overlap:
            self.idf = 1.0 + math.log(
                (len(self.documents) + 1.0) / (self.df.get(t, 0) + 1.0)
            )
            self.score += self.idf

        # Direct name token match bonus
        self.score += 3.0 * len(self.query & self.tokens(name))

        # Target categories bonus (Decision 36 Stage 2 Thematic Routing)
        self.cat_key = re.sub(r"[^a-z0-9]+", "_", self.cat.lower()).strip("_")
        if self.effective_categories:
            if self.cat_key in self.effective_categories or any(
                ec in self.cat_key for ec in self.effective_categories
            ):
                self.score += 5.0

            # Target keywords bonus with controlled concept/synonym expansion.
        if self.effective_keywords:
            self.kw_tokens: set[str] = set()
            for keyword in self.effective_keywords:
                self.kw_tokens.update(self.tokens(keyword))
            self.score += 4.0 * len(self.kw_tokens & self.tokens(name))

    def _score_field_quality(self, name: str) -> None:
        """Coverage, vendor-noise penalty and canonical-matrix bonus."""
        self.cov_val = getattr(self.meta, "coverage", None) if self.has_meta else None
        if (
            self.cov_val is not None
            and name.lower() in CANONICAL_FUNDAMENTAL_FIELDS
            and float(self.cov_val) >= 0.50
        ):
            self.cov_val = 0.90
        if self.cov_val is not None:
            self.score += 2.0 * float(self.cov_val)

        self.name_lower = name.lower()
        # Penalty (-3.0) for overly long vendor prefix, noisy footnote, or guidance fields
        self.is_footnote_or_guidance = any(
            term in self.name_lower
            for term in (
                "footnote",
                "guidance",
                "restatement",
                "preliminary",
                "unreconciled",
                "dbplan",
            )
        ) or any(
            term in self.desc.lower()
            for term in ("footnote", "guidance", "restatement", "preliminary")
        )
        self.is_long_vendor = (
            bool(
                re.search(
                    r"^(?:(?:anl|fn|nws|pv|opt|fnd|est|sent|mkt|mdl)[0-9]*_)+",
                    self.name_lower,
                )
            )
            and self.name_lower not in CANONICAL_FUNDAMENTAL_FIELDS
            and len(self.name_lower) > 20
        ) or (
            "_detail_estimates_" in self.name_lower or "_fs_detail_" in self.name_lower
        )
        if self.is_footnote_or_guidance or self.is_long_vendor:
            self.score -= 3.0

        # Matrix standard bonus (+3.0) for canonical fundamental fields and clean high-coverage matrix fields
        self.is_canonical = self.name_lower in CANONICAL_FUNDAMENTAL_FIELDS
        self.is_high_coverage_matrix = (
            self.cov_val is not None
            and float(self.cov_val) >= 0.85
            and not self.is_long_vendor
            and not self.is_footnote_or_guidance
        )
        if self.is_canonical or self.is_high_coverage_matrix:
            self.score += 3.0

    def _score_horizon_and_coverage(self, name: str) -> None:
        """Horizon/frequency alignment and the hard low-coverage exclusion."""
        if self.target_horizon_days is not None and self.has_meta:
            self.freq = str(getattr(self.meta, "update_frequency", "") or "").lower()
            self.nature = str(getattr(self.meta, "nature", "") or "").lower()
            self.is_daily = (
                "daily" in self.freq
                or "market_daily" in self.nature
                or self.cat in {"PRICE VOLUME", "MODEL"}
            )
            self.is_quarterly = (
                "quarterly" in self.freq
                or "flow_quarterly" in self.nature
                or "fundamental" in self.cat.lower()
            )

            if self.target_horizon_days <= 10:
                # Short horizon: boost daily market/model signals, penalize static quarterly fields
                if self.is_daily:
                    self.score += 3.5
                elif self.is_quarterly and not any(
                    term in self.name_lower
                    for term in ("revision", "surprise", "velocity", "drift")
                ):
                    self.score -= 2.5
            elif self.target_horizon_days >= 30:
                # Long horizon: boost structural fundamental quality anchors
                if self.is_quarterly:
                    self.score += 3.0

        # ADR-131: Hard Low-Coverage Health Exclusion
        # In WorldQuant Brain cross-sectional alphas, fields with coverage < 0.65 cause fatal NaN dropouts.
        # Penalize with -100.0 so that keyword matching cannot overcome low coverage, unless explicitly required.
        if (
            self.cov_val is not None
            and float(self.cov_val) < 0.65
            and self.name_lower not in self.req_intent_set
        ):
            self.score -= 100.0


def retrieve_semantic_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    min_fields: int = 10,
    max_fields: int = 25,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float | None = None,
    target_keywords: list[str] | None = None,
    target_categories: list[str] | None = None,
    excluded_field_names: list[str] | set[str] | None = None,
    required_intent_fields: list[str] | set[str] | None = None,
    expected_lineage_id: str | None = None,
    expected_context_snapshot_hash: str | None = None,
    regular_inputs_only: bool = False,
) -> list[str]:
    """Retrieve Top-K (10-25) relevant fields using hierarchical filtering and hybrid semantic scoring.

    Stage 1: Hard Metadata Scope Gate (filters region, delay, universe, coverage, license).
    Stage 2: Thematic / Category Routing (target_categories and target_keywords weighting).
    Stage 3: Hybrid BM25 & Semantic Scoring with Stem Deduplication and Group preservation.
    """
    return _SemanticFieldRetrieval(
        catalog=catalog,
        packet=packet,
        topic=topic,
        min_fields=min_fields,
        max_fields=max_fields,
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        target_keywords=target_keywords,
        target_categories=target_categories,
        excluded_field_names=excluded_field_names,
        required_intent_fields=required_intent_fields,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    ).run()


compile_alpha_generation_context = retrieve_semantic_fields


def is_derivative_composite_field(name: str) -> bool:
    """Identify if a field is a pre-calculated derivative, composite score, or model flag."""
    name_low = str(name).lower()
    derivative_tokens = (
        "derivative",
        "composite",
        "score",
        "index",
        "model_score",
        "acceleration_score",
        "rank_derivative",
        "rating_score",
    )
    return any(dt in name_low for dt in derivative_tokens)


def retrieve_candidate_field_pool(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    pool_size: int = 40,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float | None = None,
    target_keywords: list[str] | None = None,
    target_categories: list[str] | None = None,
    excluded_field_names: list[str] | set[str] | None = None,
    expected_lineage_id: str | None = None,
    expected_context_snapshot_hash: str | None = None,
    regular_inputs_only: bool = True,
) -> list[str]:
    """Stage 1: Multi-Category Coarse Retrieval to build a balanced Candidate Pool (~30-45 fields).

    Scans across all target categories in the hypothesis, ensures representation for each category,
    and maintains at least 70% raw market & accounting fields vs derivative composite scores.
    """
    raw_fields = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        topic=topic,
        min_fields=max(15, min(pool_size, 45)),
        max_fields=max(pool_size, 45),
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        target_keywords=target_keywords,
        target_categories=target_categories,
        excluded_field_names=excluded_field_names,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    )

    catalog_fields = list(getattr(catalog, "fields", []) or [])
    group_fields = [
        f.name
        for f in catalog_fields
        if getattr(f, "name", "").lower() in ("subindustry", "industry", "sector")
    ]

    pool: list[str] = []
    seen: set[str] = set()

    for g in group_fields:
        if g not in seen:
            pool.append(g)
            seen.add(g)

    max_derivatives = max(2, int(pool_size * 0.25))
    derivative_count = 0

    for f in raw_fields:
        if f in seen:
            continue
        if is_derivative_composite_field(f):
            if derivative_count >= max_derivatives:
                continue
            derivative_count += 1
        pool.append(f)
        seen.add(f)
        if len(pool) >= pool_size:
            break

    short_horizon = is_short_horizon_context(topic=topic, packet=packet)
    if len(pool) < pool_size and catalog_fields:
        for f in catalog_fields:
            fname = getattr(f, "name", str(f))
            if short_horizon and is_field_incompatible_with_short_horizon(fname, f):
                continue
            if fname not in seen and not is_derivative_composite_field(fname):
                pool.append(fname)
                seen.add(fname)
                if len(pool) >= pool_size:
                    break

    return pool


class _ThematicCurator:
    """Method-object form of `curate_thematic_datafields_with_llm`: locals become attributes, phases become methods."""

    def __init__(
        self,
        client: Any | None,
        packet: ResearchPacket,
        candidate_pool: Sequence[str],
        catalog: BrainCatalog | Any,
        target_field_count: int,
    ) -> None:
        self.client = client
        self.packet = packet
        self.candidate_pool = candidate_pool
        self.catalog = catalog
        self.target_field_count = target_field_count

    def run(self) -> ThematicDatafieldSelection:
        if self.client is not None and hasattr(self.client, "complete_json"):
            early = self._ask_data_architect()
            if early is not None:
                return early

        self._seed_groups_and_anchors()

        for f in self.candidate_pool:
            if f not in self.selected:
                self.selected.append(f)
                self.role_type = (
                    "REGIME_RISK_NORMALIZATION"
                    if (
                        "vol" in f.lower() or "skew" in f.lower() or "beta" in f.lower()
                    )
                    else "CORE_SIGNAL"
                )
                self.roles.append(
                    ThematicFieldRole(
                        field=f,
                        role=self.role_type,
                        rationale="Hypothesis expression component",
                    )
                )
                if len(self.selected) >= self.target_field_count:
                    break

        return ThematicDatafieldSelection(
            selected_fields=self.selected,
            field_roles=self.roles,
            recommended_grouping_fields=self.groups[:2],
            thematic_summary=f"Curated {len(self.selected)} fields for hypothesis: {self.packet.hypothesis[:100]}",
        )

    def _ask_data_architect(self) -> ThematicDatafieldSelection | None:
        """Ask the LLM data architect to fine-filter the candidate pool."""
        self.meta_dict = {
            getattr(f, "name", ""): f for f in getattr(self.catalog, "fields", []) or []
        }
        self.lines = []
        for self.name in self.candidate_pool:
            self.meta = self.meta_dict.get(self.name)
            self.desc = (
                str(getattr(self.meta, "description", "") or "") if self.meta else ""
            )
            self.cat = (
                str(getattr(self.meta, "category", "") or "") if self.meta else ""
            )
            self.lines.append(f"- {self.name} [Category={self.cat}]: {self.desc}")
        self.pool_str = "\n".join(self.lines)

        self.system_prompt = (
            "You are a WorldQuant BRAIN Quantitative Data Architect selecting FASTEXPR datafields "
            "from a candidate pool for an investment hypothesis. Select a cohesive set proportionate "
            "to the hypothesis; every selected field must be a name from the candidate pool.\n"
            "Assign specific econometric roles to each selected field: "
            "CORE_PRICE_ANCHOR, CORE_FUNDAMENTAL_SIGNAL, SCALE_DENOMINATOR, REGIME_RISK_NORMALIZATION, GROUPING_FIELD, or EXHAUSTION_SIGNAL.\n"
            "Return only the structured JSON matching ThematicDatafieldSelection."
        )
        self.user_prompt = (
            f"Research Hypothesis: {self.packet.hypothesis}\n"
            f"Mechanism: {getattr(self.packet, 'mechanism', '') or ''}\n"
            f"Target Categories: {', '.join(getattr(self.packet, 'target_categories', []) or [])}\n\n"
            f"Candidate Pool:\n{self.pool_str}\n\n"
            "Select distinct fields that best represent the hypothesis, scale anchors, risk filters, and grouping fields."
        )
        assert self.client is not None
        try:
            self.res = self.client.complete_json(
                system=self.system_prompt,
                user=self.user_prompt,
                response_model=ThematicDatafieldSelection,
                temperature=0.0,
            )
            if (
                isinstance(self.res, ThematicDatafieldSelection)
                and self.res.selected_fields
            ):
                return self.res
        except Exception as exc:
            logger.warning(
                "LLM Data Architect curation failed, falling back to heuristic: %s",
                exc,
            )
        return None

    def _seed_groups_and_anchors(self) -> None:
        """Seed group and scale-anchor fields into the selection."""
        self.selected: list[str] = []
        self.roles: list[ThematicFieldRole] = []

        self.groups = [
            f
            for f in self.candidate_pool
            if f.lower() in ("subindustry", "industry", "sector")
        ]
        if not self.groups:
            self.groups = ["subindustry", "industry"]
        for self.g in self.groups[:2]:
            if self.g not in self.selected:
                self.selected.append(self.g)
                self.roles.append(
                    ThematicFieldRole(
                        field=self.g,
                        role="GROUPING_FIELD",
                        rationale="Peer group neutralization",
                    )
                )

        self.short_horizon = is_short_horizon_context(packet=self.packet)
        self.scale_anchors = (
            ["cap", "adv20", "close", "volume", "vwap"]
            if self.short_horizon
            else ["assets", "sales", "equity", "cap", "adv20", "close", "volume"]
        )
        for self.s in self.scale_anchors:
            if self.s in self.candidate_pool and self.s not in self.selected:
                self.selected.append(self.s)
                self.roles.append(
                    ThematicFieldRole(
                        field=self.s,
                        role="SCALE_DENOMINATOR",
                        rationale="Safe ratio denominator",
                    )
                )
                if len([r for r in self.roles if r.role == "SCALE_DENOMINATOR"]) >= 2:
                    break


def curate_thematic_datafields_with_llm(
    client: Any | None,
    packet: ResearchPacket,
    candidate_pool: Sequence[str],
    catalog: BrainCatalog | Any,
    *,
    target_field_count: int = 16,
) -> ThematicDatafieldSelection:
    """Stage 2: LLM Data Architect fine-filtering and role classification."""
    return _ThematicCurator(
        client=client,
        packet=packet,
        candidate_pool=candidate_pool,
        catalog=catalog,
        target_field_count=target_field_count,
    ).run()


def compile_operator_contracts(
    catalog: BrainCatalog | Any,
    selected_operators: list[str] | None = None,
) -> str:
    """Compile compact operator contracts with signatures and arity constraints grouped by category."""
    op_map: dict[str, CatalogOperator] = {}
    if hasattr(catalog, "operator_map"):
        try:
            op_map = catalog.operator_map
        except Exception:
            op_map = {}
    if not op_map and hasattr(catalog, "operators"):
        raw_ops = getattr(catalog, "operators", [])
        if isinstance(raw_ops, list):
            op_map = {getattr(op, "name", str(op)): op for op in raw_ops}

    ops_to_format = (
        selected_operators if selected_operators is not None else sorted(op_map.keys())
    )
    if not ops_to_format:
        return "Allowed operators by Category:\n- None: none"

    category_groups: dict[str, list[str]] = {}

    for name in ops_to_format:
        op = op_map.get(name)
        raw_cat = getattr(op, "category", None) if op is not None else None
        if isinstance(op, dict):
            raw_cat = op.get("category")
        category = str(raw_cat).strip() if raw_cat else "Other"

        definition = getattr(op, "definition", None) if op is not None else None
        if isinstance(op, dict):
            definition = op.get("definition") or op.get("signature")

        if definition and str(definition).strip():
            rendered = str(definition).strip()
        else:
            min_args = (
                getattr(op, "min_args", None)
                if not isinstance(op, dict)
                else op.get("min_args")
            )
            max_args = (
                getattr(op, "max_args", None)
                if not isinstance(op, dict)
                else op.get("max_args")
            )
            if min_args == 1 and max_args == 1:
                rendered = f"{name}(x)"
            elif min_args == 2 and max_args == 2:
                rendered = f"{name}(x, y)"
            elif min_args is not None and max_args is not None:
                rendered = f"{name} [args: {min_args}-{max_args}]"
            else:
                rendered = name

        category_groups.setdefault(category, []).append(rendered)

    _category_priority = {
        "Time Series": 1,
        "Cross Sectional": 2,
        "Group": 3,
        "Arithmetic": 4,
        "Math": 4,
        "Transformational": 5,
        "Logical": 6,
        "Vector": 7,
    }

    sorted_categories = sorted(
        category_groups.keys(),
        key=lambda c: (_category_priority.get(c, 50), c),
    )

    lines = [f"- {cat}: {', '.join(category_groups[cat])}" for cat in sorted_categories]
    return "Allowed operators by Category:\n" + "\n".join(lines)


PRIMITIVE_OPERATORS: set[str] = {
    "ts_decay_linear",
    "ts_mean",
    "ts_sum",
    "ts_std_dev",
    "ts_delta",
    "ts_rank",
    "rank",
    "zscore",
    "scale",
    "group_rank",
    "group_neutralize",
    "group_zscore",
    "group_mean",
}


def extract_ast_depth(skeleton: str) -> int:
    """Calculate the nesting depth of an expression or structural skeleton."""
    if not skeleton or not isinstance(skeleton, str):
        return 0
    return skeleton.count("(")


def extract_negative_patterns(skeletons: Sequence[str] | set[str]) -> list[str]:
    """Filter structural skeletons for negative constraints.

    Excludes primitive 1-level and 2-level operators (e.g. ts_decay_linear alone or wrapped 2-level).
    Only retains compound structures with AST depth >= 3.
    """
    valid: list[str] = []
    for s in skeletons:
        depth = extract_ast_depth(s)
        if depth < 3:
            continue
        valid.append(s)
    return sorted(set(valid))


def sanitize_expression_tokens(
    expr: str,
    active_field_names: set[str],
    allowed_operators: set[str] | None = None,
) -> str:
    """Sanitize expression string to prevent leaking phantom field names not in active catalog."""
    if not expr or not active_field_names:
        return expr

    known_ops = allowed_operators or set()
    known_keywords = {
        "subindustry",
        "sector",
        "industry",
        "market",
        "true",
        "false",
        "nan",
        "signal",
        "trade_when",
    }

    def _replace_token(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok.replace(".", "", 1).isdigit():
            return tok
        if tok in active_field_names or tok.lower() in active_field_names:
            return tok
        if tok in known_ops or tok.lower() in known_ops or tok in PRIMITIVE_OPERATORS:
            return tok
        if tok.lower() in known_keywords:
            return tok
        return "<sanitized_field>"

    return re.sub(r"\b[A-Za-z_][A-Za-z0-9_.]*\b", _replace_token, expr)


class _CorrelationFeedbackCompressor:
    """Method-object form of `compress_correlation_feedback`: locals become attributes, phases become methods."""

    def __init__(
        self,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None,
        catalog: Any | None,
    ) -> None:
        self.known_correlations = known_correlations
        self.catalog = catalog

    def run(self) -> str:
        if self.known_correlations is None:
            return ""

        if isinstance(self.known_correlations, list):
            self.known_corrs = self.known_correlations
        else:
            self.known_corrs = getattr(
                self.known_correlations, "known_correlations", []
            )

        early = self._parse_correlation_records()
        if early is not None:
            return early

        self.combined_denoms = sorted(set(self.explicit_denoms))

        if not self.records and not self.combined_denoms:
            return ""

        self._render_feedback_lines()

        return "\n".join(self.lines)

    def _parse_correlation_records(self) -> str | None:
        """Normalize known-correlation records and toxic denominators."""
        self.is_feedback_obj = hasattr(
            self.known_correlations, "detected_toxic_denominators"
        ) or hasattr(self.known_correlations, "failed_check")

        if not self.known_corrs and not self.is_feedback_obj:
            return ""

        self.active_field_names: set[str] = set()
        if self.catalog is not None:
            if hasattr(self.catalog, "field_map") and isinstance(
                self.catalog.field_map, dict
            ):
                self.active_field_names.update(self.catalog.field_map.keys())
            if hasattr(self.catalog, "fields") and isinstance(
                self.catalog.fields, list
            ):
                for self.f in self.catalog.fields:
                    self.name = getattr(self.f, "name", None) or (
                        self.f.get("name") if isinstance(self.f, dict) else str(self.f)
                    )
                    if self.name:
                        self.active_field_names.add(str(self.name))

        self.records: list[tuple[str, str | None, float | None]] = []
        self.explicit_denoms: list[str] = list(
            getattr(self.known_correlations, "detected_toxic_denominators", [])
        )

        for self.rec in self.known_corrs:
            if isinstance(self.rec, dict):
                self.expr = self.rec.get("expression") or self.rec.get("alpha_id", "")
                self.corr_id = self.rec.get("correlated_alpha_id") or self.rec.get(
                    "target_alpha_id"
                )
                self.max_corr = self.rec.get("max_correlation") or self.rec.get(
                    "correlation"
                )
                if self.rec.get("toxic_denominators"):
                    self.explicit_denoms.extend(self.rec["toxic_denominators"])
            else:
                self.expr = getattr(self.rec, "expression", str(self.rec))
                self.corr_id = getattr(
                    self.rec, "correlated_alpha_id", None
                ) or getattr(self.rec, "target_alpha_id", None)
                self.max_corr = getattr(self.rec, "max_correlation", None) or getattr(
                    self.rec, "correlation", None
                )
            if self.expr:
                self.expr_str = str(self.expr)
                if self.active_field_names:
                    self.expr_str = sanitize_expression_tokens(
                        self.expr_str, self.active_field_names
                    )
                self.records.append(
                    (
                        self.expr_str,
                        str(self.corr_id) if self.corr_id else None,
                        float(self.max_corr) if self.max_corr is not None else None,
                    )
                )

        if self.active_field_names:
            self.explicit_denoms = [
                d for d in self.explicit_denoms if d in self.active_field_names
            ]
        return None

    def _render_feedback_lines(self) -> None:
        """Render fingerprints and negative patterns as feedback lines."""
        self.lines: list[str] = [
            "Known High Self-Correlation Directives (Server Feedback):",
            "The following structural patterns exhibited high self-correlation on the WQB server:",
        ]

        # Convert raw expressions into abstract structural patterns (NO raw formula strings to prevent Pink Elephant bias)
        self.seen_skeletons: set[str] = set()
        for self.expr, self.corr_id, self.max_corr in self.records[:3]:
            self.skeleton = extract_signal_structural_fingerprint(self.expr)
            self.seen_skeletons.add(self.skeleton)
            self.corr_target = self.corr_id or "WQB Alpha"
            if self.max_corr is not None:
                self.lines.append(
                    f"- Saturated Pattern: '{self.skeleton}' (r={self.max_corr:.2f}, correlated with {self.corr_target})"
                )
            else:
                self.lines.append(
                    f"- Saturated Pattern: '{self.skeleton}' (correlated with {self.corr_target})"
                )

        if len(self.records) > 3:
            self.remaining = len(self.records) - 3
            self.lines.append(
                f"- Note: {self.remaining} additional correlated expressions summarized above to prevent prompt saturation."
            )

        if self.combined_denoms:
            self.lines.append(
                f"- Saturated denominator tokens to avoid: {', '.join(self.combined_denoms)}"
            )

        # Prompt Integrity: ONLY render decorrelation directives header if there is actual content
        self.neg_rules: list[str] = []
        if self.combined_denoms:
            self.neg_rules.append(
                "Avoid reusing the explicitly detected saturated denominator tokens above; "
                "choose any other catalog-valid scaling approach independently."
            )
        # Filter out primitive 1-level and 2-level operators (AST depth < 3)
        self.compound_skeletons = extract_negative_patterns(self.seen_skeletons)
        if self.compound_skeletons:
            self.neg_rules.append(
                f"Decorrelate factor interactions and explore orthogonal structural topologies distinct from the saturated patterns: {', '.join(sorted(self.compound_skeletons))}."
            )
        elif self.seen_skeletons:
            self.neg_rules.append(
                "Decorrelate factor interactions and choose distinct parameter horizons to avoid high correlation with existing alphas."
            )

        if self.neg_rules:
            self.lines.append("DECORRELATION DIRECTIVES:")
            self.lines.extend(self.neg_rules)


def compress_correlation_feedback(
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None,
    catalog: Any | None = None,
) -> str:
    """Format known self-correlated alphas into structural fingerprints and negative factor patterns.

    Sanitizes phantom fields when catalog is provided and protects primitive operators from negative bans.
    Guarantees no dangling empty section headers.
    """
    return _CorrelationFeedbackCompressor(
        known_correlations=known_correlations, catalog=catalog
    ).run()


def build_objective_hierarchy() -> str:
    """Return explicit objective hierarchy prioritizing hypothesis fidelity over exploratory diversity."""
    return OBJECTIVE_HIERARCHY


def build_abstract_operator_grammar_and_intuition() -> str:
    """Return abstract FASTEXPR grammar guidance without sample formulas or archetypes."""
    return (
        "FASTEXPR GRAMMAR GUIDANCE:\n"
        "- Signals are built from time-series transformations, cross-sectional normalization and "
        "interactions; choose whichever the hypothesis mechanism implies.\n"
        "- Normalize disparate terms into a common distribution space before combining them.\n"
        "- Temporal smoothing and group neutralization are tools for meeting the policy turnover "
        "and concentration thresholds, not mandatory wrappers.\n"
        "- Ratios must use denominators with a scale comparable to the numerator and bounded away "
        "from zero."
    )


def build_dynamic_exploration_guidance(
    catalog: BrainCatalog | Any,
    injected_fields: list[str],
) -> str:
    """Generate dynamic exploration guidance strictly derived from the actually injected fields and catalog.

    Does not hardcode News Sentiment, Options, or Short Interest if absent.
    """
    fields_list = getattr(catalog, "fields", [])
    by_name = (
        {getattr(f, "name", str(f)): f for f in fields_list} if fields_list else {}
    )

    categories_in_context: set[str] = set()
    # Guidance remains structure-agnostic; categories only describe available context.
    for fname in injected_fields:
        f = by_name.get(fname)
        if f:
            raw_cat = re.sub(
                r"[^A-Z0-9]+", "_", str(getattr(f, "category", "") or "").upper()
            ).strip("_")
            if raw_cat and raw_cat not in {"UNKNOWN", "OTHER", "CLASSIFICATION"}:
                categories_in_context.add(raw_cat)

    core_cats = {"FUNDAMENTAL", "FUNDAMENTAL_BASIC", "PRICE_VOLUME"}
    alt_in_context = (
        categories_in_context - core_cats - {"UNKNOWN", "OTHER", "CLASSIFICATION"}
    )

    has_fundamental = "FUNDAMENTAL" in categories_in_context
    has_fundamental_basic = "FUNDAMENTAL_BASIC" in categories_in_context
    has_pv = "PRICE_VOLUME" in categories_in_context

    if (has_fundamental or has_fundamental_basic) and has_pv:
        if has_fundamental_basic and not has_fundamental:
            core_desc = "FUNDAMENTAL_BASIC or PRICE_VOLUME"
        else:
            core_desc = "FUNDAMENTAL or PRICE_VOLUME"
    elif has_fundamental:
        core_desc = "FUNDAMENTAL"
    elif has_fundamental_basic:
        core_desc = "FUNDAMENTAL_BASIC"
    elif has_pv:
        core_desc = "PRICE_VOLUME"
    else:
        core_desc = "PRICE_VOLUME"

    # Dynamic: Open exploration guidance derived from catalog metadata without mandatory constraints
    if not alt_in_context:
        return (
            f"CROSS-DATASET & EXPLORATION GUIDANCE: Formulate diverse signals across the batch exploring "
            f"statistical moments, regressions, non-linear transforms, and conditional triggers within {core_desc} "
            f"using the allowed field catalog."
        )

    listed_alts = ", ".join(sorted(alt_in_context))
    return (
        f"CROSS-DATASET & EXPLORATION GUIDANCE: Candidates may be built within a single domain "
        f"({core_desc}) or across the categories present in the injected fields "
        f"({listed_alts}), whichever the hypothesis mechanism supports."
    )


def bound_excluded_expressions(
    excluded_expressions: Sequence[str] | None,
    limit: int = 50,
    hypothesis_id: str | None = None,
    experiments: Sequence[Any] | None = None,
) -> list[str]:
    """Limit excluded expressions in LLM prompt context to at most `limit` (default 50).

    Prioritizes recent expressions matching the active hypothesis scope when experiments are available.
    """
    if not excluded_expressions:
        return []

    clean = [str(e).strip() for e in excluded_expressions if e and str(e).strip()]
    if not clean:
        return []

    if hypothesis_id and experiments:
        hyp_exprs: set[str] = set()
        for exp in experiments:
            exp_hyp = getattr(exp, "hypothesis_id", None) or (
                getattr(exp.candidate, "hypothesis_id", None)
                if hasattr(exp, "candidate") and exp.candidate
                else None
            )
            if exp_hyp == hypothesis_id:
                expr = getattr(exp, "expression", None) or (
                    getattr(exp.candidate, "expression", None)
                    if hasattr(exp, "candidate") and exp.candidate
                    else None
                )
                if expr:
                    hyp_exprs.add(str(expr).strip())

        matching = [e for e in clean if e in hyp_exprs]
        if matching:
            if len(matching) >= limit:
                return matching[-limit:]
            remaining = [e for e in clean if e not in hyp_exprs]
            needed = limit - len(matching)
            return remaining[-needed:] + matching if needed > 0 else matching

    return clean[-limit:]
