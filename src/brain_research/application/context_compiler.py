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

from pydantic import Field

from brain_research.domain.alpha import BrainCatalog, CatalogOperator
from brain_research.domain.catalog_data import THEME_CATEGORY_MAPPING, TOPIC_CLUSTERS
from brain_research.domain.models import ResearchClaim, ResearchPacket, StrictModel
from brain_research.domain.transformations import (
    extract_expression_skeleton,
    parse_fast_expr,
)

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
    "- MANDATORY SAFE DENOMINATOR PROTECTION: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using catalog-supported absolute magnitude bounds or safe non-zero offset wrappers to avoid UNCONSTRAINED_DIVIDE static gate rejection.\n"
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
        if p_topic and any(
            t in str(p_topic).upper()
            for t in SHORT_HORIZON_TOPICS
        ):
            return True
    if topic and any(
        t in str(topic).upper()
        for t in SHORT_HORIZON_TOPICS
    ):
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
    if name_low in CANONICAL_FUNDAMENTAL_FIELDS or name_low in CORE_CANONICAL_FUNDAMENTAL_FIELDS:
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
    is_pure_liquidity_topic: bool = True,
) -> bool:
    """Return True if field is strictly prohibited for short-horizon research (<= 30 days)."""
    if is_long_tenor_field(name):
        return True
    if is_pure_liquidity_topic and is_quarterly_or_fundamental_field(name, meta):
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
    field_meta = {
        getattr(f, "name", str(f)): f
        for f in catalog_fields
    }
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
    """Return prompt directive when Option fields are present, requiring interaction with universal liquidity or ts_backfill."""
    if not has_options_risk and not options_fields:
        return ""
    field_str = f" ({', '.join(options_fields)})" if options_fields else ""
    return (
        "OPTIONS UNIVERSE COVERAGE & SPARSITY SAFEGUARD:\n"
        f"- Sparse Coverage Alert: Selected option fields{field_str} exhibit significant data sparsity among smaller-capitalization stocks in the universe, which causes severe sub-universe performance collapse (LOW_SUB_UNIVERSE_SHARPE).\n"
        "- Mandatory Safeguard: When utilizing option fields in candidate expressions, you MUST either: "
        "(1) gate or interact them with a universal high-coverage market liquidity variable (such as volume or adv20), or "
        "(2) wrap the field with ts_backfill(field, lookback) to guarantee continuity and prevent sub-universe variance dropouts."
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


def compress_research_evidence(packet: ResearchPacket) -> str:
    """Convert research evidence into concise structured insight:

    mechanism -> empirical claim -> alpha implication.
    Eliminates raw webpage crawl and citation homepage noise.
    Never hallucinates ungrounded research claims or defaults when evidence is absent.
    """
    # 1. Mechanism
    mechanism = (getattr(packet, "mechanism", None) or "").strip()
    if not mechanism:
        hyp = (getattr(packet, "hypothesis", None) or "").strip()
        if hyp:
            mechanism = f"Hypothesis premise: {hyp}"
        else:
            mechanism = "Unspecified"

    # Incorporate financial mechanism / arXiv paper sources if available
    sources = (
        getattr(packet, "source_manifest", None)
        or getattr(packet, "provenance_refs", None)
        or []
    )
    if sources and isinstance(sources, list):
        paper_sources = [
            str(s)
            for s in sources
            if any(
                tag in str(s).lower()
                for tag in ("arxiv", "sec", "nber", "paper", "http", "10.")
            )
        ]
        if paper_sources and "Academic Sources:" not in mechanism:
            mechanism += f" | Academic Sources: {', '.join(paper_sources[:3])}"

    # 2. Empirical Claim (Cleaned and compressed without first-sentence truncation bias)
    claims_list: list[ResearchClaim] = list(getattr(packet, "claims", []) or [])
    cleaned_sentences: list[str] = []
    total_chars = 0

    def is_error_or_artifact(s: str) -> bool:
        low = s.lower().strip()
        error_markers = [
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
        return any(m in low for m in error_markers) or len(low) < 15

    for claim in claims_list:
        raw_text = getattr(claim, "text", "")
        cleaned = clean_evidence_text(raw_text)
        if not cleaned or cleaned.lower().startswith("source available:"):
            continue
        sentences = [
            s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()
        ]
        for s in sentences:
            if is_error_or_artifact(s):
                continue
            if not s.endswith((".", "!", "?")):
                s += "."
            if len(s) > 450:
                s = truncate_at_sentence_boundary(s, max_chars=450)
            if total_chars + len(s) > 550 and cleaned_sentences:
                break
            cleaned_sentences.append(s)
            total_chars += len(s)
            if total_chars >= 500:
                break
        if total_chars >= 500:
            break

    empirical_text = (
        " ".join(cleaned_sentences) if cleaned_sentences else "Insufficient evidence."
    )

    # 3. Alpha Implication (Never infer direction or horizon when unspecified)
    direction_val = getattr(packet, "expected_direction", None)
    direction_str = (
        str(getattr(direction_val, "value", direction_val)).upper()
        if direction_val is not None
        else "Unspecified"
    )
    horizon_val = getattr(packet, "horizon", None)
    if (
        horizon_val is not None
        and hasattr(horizon_val, "value")
        and hasattr(horizon_val, "unit")
    ):
        unit_attr = getattr(horizon_val, "unit", None)
        unit_val = getattr(unit_attr, "value", unit_attr)
        val = getattr(horizon_val, "value", "")
        horizon_str = f"{val} {unit_val}"
    elif horizon_val is not None:
        horizon_str = str(getattr(horizon_val, "value", horizon_val))
    else:
        horizon_str = "Unspecified"

    lines = [
        "STRUCTURED RESEARCH INSIGHT:",
        f"- Economic Mechanism: {truncate_at_sentence_boundary(mechanism, max_chars=350)}",
        f"- Empirical Claim: {truncate_at_sentence_boundary(empirical_text, max_chars=350)}",
        f"- Alpha Implication: Direction={direction_str} | Horizon={horizon_str} | Goal=Construct orthogonal alpha expressing this specific mechanism with controlled turnover.",
    ]
    return "\n".join(lines)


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


class ThematicFieldRole(StrictModel):
    """Semantic role assignment for a curated datafield."""

    field: str = Field(min_length=1)
    role: str = Field(
        description="Role: CORE_PRICE_ANCHOR, CORE_FUNDAMENTAL_SIGNAL, SCALE_DENOMINATOR, REGIME_RISK_NORMALIZATION, GROUPING_FIELD, EXHAUSTION_SIGNAL, etc."
    )
    rationale: str = Field(default="")


class ThematicDatafieldSelection(StrictModel):
    """Structured curation response from LLM Data Architect."""

    selected_fields: list[str] = Field(default_factory=list)
    field_roles: list[ThematicFieldRole] = Field(default_factory=list)
    recommended_grouping_fields: list[str] = Field(default_factory=list)
    thematic_summary: str = Field(default="")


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


# Concept aliases make catalog descriptions useful even when vendors use different names.
MANDATORY_DRIVER_CONCEPTS: dict[str, tuple[str, ...]] = {
    "SHORT_INTEREST": (
        "short_interest",
        "borrow_utilization",
        "days_to_cover",
        "short_volume_concentration",
    ),
}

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
    if not selected_field_names:
        return {
            "compatibility_score": 0.0,
            "is_supported": False,
            "matched_proxies": [],
            "unmatched_proxies": list(target_keywords),
        }

    metadata: dict[str, Any] = {}
    raw_fields = getattr(catalog, "fields", None)
    if raw_fields is None and isinstance(catalog, dict):
        raw_fields = catalog.get("fields")
    fields_list = raw_fields() if callable(raw_fields) else raw_fields
    if isinstance(fields_list, (list, tuple, set, frozenset)):
        for item in fields_list:
            if isinstance(item, dict):
                f_name = str(item.get("name") or item.get("field_name") or "")
            else:
                f_name = str(getattr(item, "name", getattr(item, "field_name", "")))
            if f_name:
                metadata[f_name] = item

    def _tokenize(text: str) -> set[str]:
        return _expand_concept_tokens(text)

    def _match_keyword_against_field(
        kw: str, f_name: str, f_desc: str, f_cat: str
    ) -> tuple[bool, float]:
        kw_clean = kw.lower().strip()
        kw_tokens = _tokenize(kw_clean)
        if not kw_tokens:
            kw_tokens = {kw_clean} if kw_clean else set()
        if not kw_tokens:
            return False, 0.0

        f_tokens = _tokenize(f_name) | _tokenize(f_desc) | _tokenize(f_cat)
        clean_kw = re.sub(r"[^a-z0-9]", "", kw_clean)
        clean_name = re.sub(r"[^a-z0-9]", "", f_name.lower())
        clean_desc = f_desc.lower()
        clean_cat = re.sub(r"[^a-z0-9]", "", f_cat.lower())

        # Exact or contiguous substring match
        if clean_kw and (
            clean_kw in clean_name or clean_kw in clean_desc or clean_kw in clean_cat
        ):
            return True, 1.0

        # Full token coverage
        if kw_tokens.issubset(f_tokens):
            return True, 1.0

        # Partial token coverage
        overlap = kw_tokens & f_tokens
        if overlap:
            frac = len(overlap) / len(kw_tokens)
            if len(kw_tokens) >= 3 and frac >= 0.75:
                return True, frac
            if len(kw_tokens) == 1:
                tok = next(iter(kw_tokens))
                if tok in clean_name or tok in clean_desc:
                    return True, 1.0
            # For 2-token keywords (e.g. short_interest), single token overlap (e.g. interest)
            # is a weak false proxy and does not qualify as a matched proxy.
            return False, 0.1 * frac

        return False, 0.0

    def _match_category(tc: str, fc: str) -> tuple[bool, float]:
        tc_clean = re.sub(r"[^a-z0-9]+", "_", tc.lower()).strip("_")
        fc_clean = re.sub(r"[^a-z0-9]+", "_", fc.lower()).strip("_")
        if not tc_clean or not fc_clean:
            return False, 0.0
        if tc_clean == fc_clean:
            return True, 1.0
        if tc_clean in fc_clean or fc_clean in tc_clean:
            return True, 0.85
        tc_upper = re.sub(r"[^a-zA-Z0-9]+", "_", tc).strip("_").upper()
        if tc_upper in THEME_CATEGORY_MAPPING:
            mapped_cats = [
                re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_")
                for c in THEME_CATEGORY_MAPPING[tc_upper].get("categories", [])
            ]
            if fc_clean in mapped_cats or any(
                mc in fc_clean or fc_clean in mc for mc in mapped_cats
            ):
                return True, 1.0
        tc_toks = _tokenize(tc_clean)
        fc_toks = _tokenize(fc_clean)
        if tc_toks and fc_toks:
            overlap = tc_toks & fc_toks
            if overlap:
                frac = len(overlap) / max(len(tc_toks), len(fc_toks))
                return frac >= 0.5, frac
        return False, 0.0

    field_info: list[tuple[str, str, str]] = []
    for f_name in selected_field_names:
        meta = metadata.get(f_name)
        if isinstance(meta, dict):
            f_desc = str(meta.get("description", "") or "")
            f_cat = str(meta.get("category", "") or "")
        elif meta is not None:
            f_desc = str(getattr(meta, "description", "") or "")
            f_cat = str(getattr(meta, "category", "") or "")
        else:
            f_desc = ""
            f_cat = ""
        field_info.append((f_name, f_desc, f_cat))

    matched_proxies: list[str] = []
    unmatched_proxies: list[str] = []
    kw_match_scores: list[float] = []

    for kw in target_keywords:
        is_matched = False
        best_score = 0.0
        for f_name, f_desc, f_cat in field_info:
            matched, score = _match_keyword_against_field(kw, f_name, f_desc, f_cat)
            if score > best_score:
                best_score = score
            if matched:
                is_matched = True
        if is_matched:
            matched_proxies.append(kw)
        else:
            unmatched_proxies.append(kw)
        kw_match_scores.append(best_score)

    kw_coverage = (
        (sum(kw_match_scores) / len(kw_match_scores)) if kw_match_scores else 1.0
    )

    cat_match_scores: list[float] = []
    for tc in target_categories:
        best_cat_score = 0.0
        for _, _, f_cat in field_info:
            _, score = _match_category(tc, f_cat)
            if score > best_cat_score:
                best_cat_score = score
        cat_match_scores.append(best_cat_score)

    cat_coverage = (
        (sum(cat_match_scores) / len(cat_match_scores)) if cat_match_scores else 1.0
    )

    relevant_fields = 0
    per_field_relevance: dict[str, float] = {}
    for f_name, f_desc, f_cat in field_info:
        keyword_score = max(
            (
                _match_keyword_against_field(kw, f_name, f_desc, f_cat)[1]
                for kw in target_keywords
            ),
            default=0.0,
        )
        category_score = max(
            (_match_category(tc, f_cat)[1] for tc in target_categories),
            default=0.0,
        )
        per_field_relevance[f_name] = round(max(keyword_score, category_score), 4)
        if per_field_relevance[f_name] >= 0.25:
            relevant_fields += 1
    field_relevance = (relevant_fields / len(field_info)) if field_info else 0.0

    if target_keywords and target_categories:
        raw_score = 0.50 * kw_coverage + 0.35 * cat_coverage + 0.15 * field_relevance
    elif target_keywords:
        raw_score = 0.75 * kw_coverage + 0.25 * field_relevance
    elif target_categories:
        raw_score = 0.75 * cat_coverage + 0.25 * field_relevance
    else:
        raw_score = 1.0

    compatibility_score = round(max(0.0, min(1.0, raw_score)), 4)

    # When explicit target keywords are provided, having zero matched proxies means
    # the core economic mechanism lacks backing fields, even if a generic category
    # (e.g. PRICE_VOLUME) partially matched. Enforce is_supported = False in this case.
    if target_keywords and len(matched_proxies) == 0:
        is_supported = False
    elif compatibility_score < 0.20:
        is_supported = False
    else:
        is_supported = True

    return {
        "compatibility_score": compatibility_score,
        "coverage_score": compatibility_score,
        "keyword_coverage": round(kw_coverage, 4),
        "category_coverage": round(cat_coverage, 4),
        "field_relevance": round(field_relevance, 4),
        "is_supported": is_supported,
        "matched_proxies": matched_proxies,
        "unmatched_proxies": unmatched_proxies,
        "per_field_relevance": per_field_relevance,
    }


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


def discover_theme_catalog_anchors(
    catalog: BrainCatalog | Any,
    theme: str | None = None,
    *,
    universe: str | None = "TOP3000",
    region: str | None = "USA",
    delay: int | None = 1,
    min_coverage: float = 0.65,
    max_anchors: int = 15,
) -> list[dict[str, Any]]:
    """Discover 10 to 15 verified catalog field anchors matching the research theme.

    Catalog-First Grounding (ADR-165):
    Provides verified, high-coverage data primitives from the Brain Catalog
    to ground the hypothesis agent in concrete, available reality before it formulates
    hypotheses, eliminating unanchored wishful thinking and missing-data hallucinations.
    """
    theme_upper = str(theme or "").upper().strip()
    target_cats: set[str] = set()
    if theme_upper in THEME_CATEGORY_MAPPING:
        target_cats.update(
            c.upper()
            for c in THEME_CATEGORY_MAPPING[theme_upper].get("categories", [])
        )

    if any(k in theme_upper for k in ("ANALYST", "ESTIMATE", "EARNINGS", "REVISION")):
        target_cats.add("ANALYST")
    if any(k in theme_upper for k in ("FUNDAMENTAL", "VALUATION", "PROFITABILITY", "QUALITY", "CAPITAL", "VALUE", "GROWTH", "ACCRUAL")):
        target_cats.add("FUNDAMENTAL")
    if any(k in theme_upper for k in ("OPTION", "VOLATILITY", "SKEW", "TAIL")):
        target_cats.add("OPTION")
    if any(k in theme_upper for k in ("VOLUME", "LIQUIDITY", "MICROSTRUCTURE", "PRICE", "MOMENTUM", "REVERSAL", "INTRADAY")):
        target_cats.add("PRICE VOLUME")
    if any(k in theme_upper for k in ("SENTIMENT", "NEWS", "SOCIAL", "MEDIA")):
        target_cats.update(["NEWS", "SOCIAL MEDIA"])

    if not target_cats:
        target_cats = {"FUNDAMENTAL", "ANALYST", "PRICE VOLUME"}

    scale_normalizer_names = {
        "cap", "enterprise_value", "assets", "sales", "revenue", "equity",
        "invested_capital", "common_shares_outstanding_total", "sharesout",
    }
    interaction_names = {
        "volume", "adv20", "sharesout", "returns", "vwap", "open", "close",
        "high", "low", "parkinson_volatility_10", "implied_volatility_call_20",
    }
    grouping_names = {"subindustry", "industry", "sector"}
    non_signal_tokens = {
        "cusip", "isin", "sedol", "currency", "country", "exchange", "market",
        "ticker", "cik", "figi", "id",
    }

    catalog_fields = list(getattr(catalog, "fields", ()) or ())
    anchors: list[dict[str, Any]] = []
    seen: set[str] = set()

    # Priority 1: High-coverage signal fields in target categories
    candidate_signals: list[tuple[Any, float]] = []
    for f in catalog_fields:
        fname = str(getattr(f, "name", str(f)) or "").lower()
        fcat = str(getattr(f, "category", "") or "").upper()
        cov = float(getattr(f, "coverage", 0) or 0)
        is_evt = getattr(f, "is_event", False) is True
        if is_evt or cov < min_coverage or fname in seen:
            continue
        if any(h in fname for h in ("_1080", "_720", "_360", "_270")):
            continue
        if fname.startswith("pv13_") or any(t == fname for t in non_signal_tokens):
            continue
        if fcat in target_cats and fname not in scale_normalizer_names and fname not in interaction_names and fname not in grouping_names:
            candidate_signals.append((f, cov))

    # Sort signals by coverage descending
    candidate_signals.sort(key=lambda x: -x[1])
    max_signal_count = max(4, max_anchors - 6)
    for f, cov in candidate_signals[:max_signal_count]:
        fname = str(getattr(f, "name", "")).lower()
        if fname not in seen:
            seen.add(fname)
            anchors.append({
                "name": getattr(f, "name", fname),
                "category": getattr(f, "category", ""),
                "description": getattr(f, "description", "") or fname,
                "role": "signal",
                "coverage": cov,
            })

    # Priority 2: Canonical Scale Normalizers
    for sn in ("cap", "enterprise_value", "sales", "assets", "equity"):
        field_obj = next(
            (item for item in catalog_fields if str(getattr(item, "name", "")).lower() == sn),
            None,
        )
        if field_obj and sn not in seen:
            seen.add(sn)
            anchors.append({
                "name": getattr(field_obj, "name", sn),
                "category": getattr(field_obj, "category", "Scale Normalizer"),
                "description": getattr(field_obj, "description", "") or sn,
                "role": "scale_normalizer",
                "coverage": float(getattr(field_obj, "coverage", 1.0) or 1.0),
            })

    # Priority 3: Canonical Interaction & Volume
    for iv in ("adv20", "volume", "sharesout", "returns"):
        field_obj = next(
            (item for item in catalog_fields if str(getattr(item, "name", "")).lower() == iv),
            None,
        )
        if field_obj and iv not in seen:
            seen.add(iv)
            anchors.append({
                "name": getattr(field_obj, "name", iv),
                "category": getattr(field_obj, "category", "Price Volume"),
                "description": getattr(field_obj, "description", "") or iv,
                "role": "interaction",
                "coverage": float(getattr(field_obj, "coverage", 1.0) or 1.0),
            })

    # Priority 4: Grouping
    for grp in ("subindustry", "industry", "sector"):
        field_obj = next(
            (item for item in catalog_fields if str(getattr(item, "name", "")).lower() == grp),
            None,
        )
        if field_obj and grp not in seen:
            seen.add(grp)
            anchors.append({
                "name": getattr(field_obj, "name", grp),
                "category": getattr(field_obj, "category", "Classification"),
                "description": getattr(field_obj, "description", "") or grp,
                "role": "grouping",
                "coverage": float(getattr(field_obj, "coverage", 1.0) or 1.0),
            })

    return anchors


def format_catalog_anchors_for_prompt(anchors: Sequence[dict[str, Any]]) -> str:
    """Format discovered catalog anchors into clear English context for hypothesis prompting."""
    if not anchors:
        return ""

    signals = [a for a in anchors if a.get("role") == "signal"]
    scalers = [a for a in anchors if a.get("role") == "scale_normalizer"]
    interactions = [a for a in anchors if a.get("role") == "interaction"]
    groupings = [a for a in anchors if a.get("role") == "grouping"]

    lines = [
        "VERIFIED CATALOG DATA ENTITIES (Ground your hypothesis strictly in these verified platform primitives; do not invent non-catalog data sources):"
    ]
    if signals:
        lines.append("- Primary Signal Metrics:")
        for s in signals[:8]:
            lines.append(f"  * {s['name']}: {str(s.get('description', ''))[:80]}")
    if scalers:
        lines.append("- Scale Normalizers (USD Denominators):")
        for sc in scalers[:4]:
            lines.append(f"  * {sc['name']}: {str(sc.get('description', ''))[:80]}")
    if interactions:
        lines.append("- Liquidity & Trading Activity:")
        for iv in interactions[:3]:
            lines.append(f"  * {iv['name']}: {str(iv.get('description', ''))[:80]}")
    if groupings:
        lines.append("- Categorical Grouping (for industry neutralizations):")
        lines.append(f"  * {', '.join(g['name'] for g in groupings)}")

    return "\n".join(lines)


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
                for term in ("profit and loss", "research and development", "bid and ask")
            ):
                expanded_parts.extend(re.split(r"\s+and\s+", p, flags=re.IGNORECASE))
            else:
                expanded_parts.append(p)

        for p in expanded_parts:
            p_strip = p.strip()
            p_strip = re.sub(
                r"^(?:and|with|as well as|alongside|or)\s+", "", p_strip, flags=re.IGNORECASE
            ).strip()
            p_strip = re.sub(
                r"\s+(?:and|with|as well as|alongside|or)$", "", p_strip, flags=re.IGNORECASE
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
    lineage_id = getattr(packet, "lineage_id", None)
    snapshot_hash = getattr(packet, "context_snapshot_hash", None)
    if expected_lineage_id is not None and lineage_id != expected_lineage_id:
        raise ValueError("stale hypothesis lineage context")
    if (
        expected_context_snapshot_hash is not None
        and snapshot_hash != expected_context_snapshot_hash
    ):
        raise ValueError("stale hypothesis context snapshot")

    from brain_research.adapters.vector_store import batch_search_field_descriptions

    raw_names = getattr(catalog, "field_names", ())
    names_value = raw_names() if callable(raw_names) else raw_names
    if isinstance(names_value, (set, list, tuple, frozenset)):
        available_catalog_fields = {str(n) for n in names_value if str(n)}
    else:
        available_catalog_fields = set()

    excluded_set = {str(f).lower() for f in (excluded_field_names or [])}

    raw_descriptions: list[str] = []
    if hasattr(packet, "target_field_descriptions") and packet.target_field_descriptions:
        raw_descriptions.extend(str(d) for d in packet.target_field_descriptions if d)
    elif hasattr(packet, "target_data_descriptions") and packet.target_data_descriptions:
        raw_descriptions.extend(str(d) for d in packet.target_data_descriptions if d)
    elif hasattr(packet, "target_field_keywords") and packet.target_field_keywords:
        raw_descriptions.extend(str(k) for k in packet.target_field_keywords if k)
    elif getattr(packet, "hypothesis", None):
        raw_descriptions.append(str(packet.hypothesis))

    descriptions: list[str] = _atomize_data_descriptions(raw_descriptions)
    from brain_research.adapters.vector_store import (
        get_embedding_model,
        get_vector_store_client,
        search_vector_datafields,
    )
    catalog_fields = list(getattr(catalog, "fields", ()) or ())
    field_meta_by_name: dict[str, Any] = {}
    for item in catalog_fields:
        name = (
            item.get("name") or item.get("field_name") or ""
            if isinstance(item, dict)
            else getattr(item, "name", None) or getattr(item, "field_name", "")
        )
        if name:
            field_meta_by_name[str(name).lower()] = item
    if not available_catalog_fields:
        available_catalog_fields = {
            str(name)
            for name in (
                item.get("name") or item.get("field_name") or ""
                if isinstance(item, dict)
                else getattr(item, "name", None) or getattr(item, "field_name", "")
                for item in catalog_fields
            )
            if name
        }
    short_horizon = is_short_horizon_context(topic=topic, packet=packet)

    selected: list[str] = []
    seen: set[str] = set()
    dataset_field_counts: dict[str, int] = {}
    max_fields_per_dataset = 4

    def field_value(meta: Any, key: str, default: Any = None) -> Any:
        return meta.get(key, default) if isinstance(meta, dict) else getattr(meta, key, default)

    pure_liquidity = bool(
        any(term in str(topic or "").upper() for term in ("VOLUME_LIQUIDITY", "INTRADAY"))
        or any(
            term in str(getattr(packet, "topic", "") or "").upper()
            for term in ("VOLUME_LIQUIDITY", "INTRADAY")
        )
    )

    def try_add(f: str) -> bool:
        f_clean = str(f).strip()
        f_low = f_clean.lower()
        meta_item = field_meta_by_name.get(f_low)
        if (
            not f_clean
            or f_low in seen
            or f_low in excluded_set
            or meta_item is None
            or f_low not in {name.lower() for name in available_catalog_fields}
        ):
            return False
        # ADR-178 / ADR-179: Dataset-Level Diversity Quota (<= 4 fields per dataset_id)
        ds_id = str(field_value(meta_item, "dataset_id") or "").strip().lower()
        if not ds_id:
            cat_val = str(field_value(meta_item, "category") or "").strip().lower()
            ds_id = f"cat_{cat_val}" if cat_val else "general"
        if dataset_field_counts.get(ds_id, 0) >= max_fields_per_dataset:
            return False
        if regular_inputs_only and field_value(meta_item, "is_event") is True:
            return False
        if region:
            field_region = field_value(meta_item, "region")
            if not field_region or str(field_region).upper() not in {
                str(region).upper(), "GLO", "GLOBAL"
            }:
                return False
        if delay is not None:
            field_delay = field_value(meta_item, "delay")
            min_delay = field_value(meta_item, "min_delay")
            max_delay = field_value(meta_item, "max_delay")
            if field_delay is not None and int(field_delay) != int(delay):
                return False
            if field_delay is None and min_delay is not None and int(delay) < int(min_delay):
                return False
            if field_delay is None and max_delay is not None and int(delay) > int(max_delay):
                return False
            if field_delay is None and min_delay is None and max_delay is None:
                return False
        if universe:
            field_universe = field_value(meta_item, "universe")
            if not field_universe or not _universe_covers(field_universe, universe):
                return False
        coverage = field_value(meta_item, "coverage")
        if min_coverage is not None and (
            coverage is None or float(coverage) < min_coverage
        ):
            return False
        if short_horizon and is_field_incompatible_with_short_horizon(
            f_clean, meta_item, is_pure_liquidity_topic=pure_liquidity
        ):
            return False
        canonical_name = str(
            field_value(meta_item, "name") or field_value(meta_item, "field_name") or f_clean
        )
        selected.append(canonical_name)
        seen.add(f_low)
        dataset_field_counts[ds_id] = dataset_field_counts.get(ds_id, 0) + 1
        return True

    # ADR-170: Stratified Multi-Intent VFR Allocation
    # Rather than flattening all candidate fields into a single list and truncating,
    # perform dedicated vector search per targeted description to guarantee representation
    # across each distinct economic pillar of the hypothesis (e.g. Analyst + Option).
    vs_client = None
    vs_model = None
    try:
        vs_client = get_vector_store_client()
        vs_model = get_embedding_model()
    except Exception:
        pass

    # ADR-179: Concept-by-Concept Stratified Atomic Allocation
    # Guaranteed representation: ensure every atomic description in descriptions contributes
    # at least 1-2 representative fields, preventing options from monopolizing volume/analyst.
    if descriptions:
        for desc in descriptions:
            picked_for_desc = 0
            # A. Try client-based search_vector_datafields if available
            if vs_client is not None and vs_model is not None:
                try:
                    results = search_vector_datafields(
                        query=desc,
                        top_k=8,
                        filter_regular=regular_inputs_only,
                        client=vs_client,
                        model=vs_model,
                    )
                    for item in results:
                        fname = item.get("name") if isinstance(item, dict) else getattr(item, "name", None)
                        if fname and try_add(fname):
                            picked_for_desc += 1
                            if picked_for_desc >= 2:
                                break
                except Exception:
                    pass

            # B. If this description still has 0 fields, query batch_search_field_descriptions
            if picked_for_desc == 0:
                try:
                    batch_fields = batch_search_field_descriptions(
                        descriptions=[desc],
                        top_k=5,
                        filter_regular=regular_inputs_only,
                    )
                    for f in batch_fields:
                        if try_add(f):
                            picked_for_desc += 1
                            if picked_for_desc >= 2:
                                break
                except Exception:
                    pass

    # Global fallback if fewer than 3 fields selected across all descriptions
    if len(selected) < 3:
        try:
            raw_vector_fields = batch_search_field_descriptions(
                descriptions=descriptions,
                top_k=5,
                filter_regular=regular_inputs_only,
            )
            for f in raw_vector_fields:
                try_add(f)
        except Exception:
            pass

    # Check if a classification / grouping field is present
    group_names = {"subindustry", "industry", "sector", "country", "exchange"}
    for item in catalog_fields:
        fname = field_value(item, "name") or field_value(item, "field_name", "")
        fcat = str(field_value(item, "category", "") or "").upper()
        frole = str(field_value(item, "field_role", "") or "").upper()
        ftype = str(field_value(item, "data_type", "") or "").upper()
        if fcat in {"CLASSIFICATION", "GROUP"} or frole in {"GROUP", "CLASSIFICATION"} or ftype == "GROUP":
            group_names.add(fname.lower())

    has_group = any(s.lower() in group_names for s in selected)
    if not has_group:
        for cand_grp in ("subindustry", "industry", "sector"):
            if try_add(cand_grp):
                break

    # ADR-170: Dynamic Frequency Catalytic Pairing
    # When selected fields contain low-frequency fundamental/analyst metrics (quarterly/monthly/low),
    # ensure at least one daily catalytic market metric (returns, volume, vwap, adv20) is present
    # to provide timing catalysts and avoid tied-rank flatlines.
    from brain_research.domain.catalog_data import infer_field_frequency
    has_low_freq = any(
        infer_field_frequency(s) in ("quarterly", "monthly", "low", "semi_annual", "annual")
        for s in selected
    )
    has_daily_catalyst = any(
        infer_field_frequency(s) in ("daily_market", "daily_matrix")
        or s.lower() in ("returns", "volume", "vwap", "open", "close", "adv20")
        for s in selected
    )
    if has_low_freq and not has_daily_catalyst:
        for catalyst_cand in ("returns", "volume", "adv20", "vwap", "close"):
            if try_add(catalyst_cand):
                break

    # If still fewer than 4 fields, provide baseline liquid scale field
    if len(selected) < 4:
        for scale_cand in ("adv20", "volume", "close", "vwap", "cap"):
            if try_add(scale_cand):
                if len(selected) >= 4:
                    break

    # Return between 4 and 8 fields for balanced, parsimonious context
    return selected[:8]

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
    lineage_id = getattr(packet, "lineage_id", None)
    snapshot_hash = getattr(packet, "context_snapshot_hash", None)
    if expected_lineage_id is not None and lineage_id != expected_lineage_id:
        raise ValueError("stale hypothesis lineage context")
    if (
        expected_context_snapshot_hash is not None
        and snapshot_hash != expected_context_snapshot_hash
    ):
        raise ValueError("stale hypothesis context snapshot")
    raw_names = getattr(catalog, "field_names", ())
    names_value = raw_names() if callable(raw_names) else raw_names
    if not isinstance(names_value, (set, list, tuple, frozenset)):
        return []
    all_names = {str(name) for name in names_value if str(name)}
    if not all_names:
        return []

    fields = list(getattr(catalog, "fields", ()) or ())
    metadata: dict[str, Any] = {}
    known_categories: dict[str, list[str]] = {}

    for item in fields:
        name = str(getattr(item, "name", getattr(item, "field_name", "")))
        if name not in all_names:
            continue
        raw_category = str(getattr(item, "category", "") or "").strip()
        cat_key = (
            re.sub(r"[^a-z0-9]+", "_", raw_category.lower()).strip("_") or "unknown"
        )
        metadata[name] = item
        if cat_key != "unknown":
            known_categories.setdefault(cat_key, []).append(name)

    # Fields in all_names without catalog metadata are unknown
    unknown_fields = all_names - set(metadata.keys())
    for name in unknown_fields:
        metadata[name] = None

    raw_requested_categories: list[str] = []
    if target_categories:
        raw_requested_categories.extend([str(c) for c in target_categories if c])
    if hasattr(packet, "target_categories") and packet.target_categories:
        raw_requested_categories.extend([str(c) for c in packet.target_categories if c])

    # Stage 1: Hard Metadata Scope Gate (Decision 36)
    target_horizon_days: int | None = None
    if hasattr(packet, "horizon") and packet.horizon:
        val = getattr(packet.horizon, "value", None)
        if isinstance(val, int):
            target_horizon_days = val
    if target_horizon_days is None:
        target_horizon_days = getattr(packet, "target_horizon_days", None)

    short_horizon = is_short_horizon_context(
        topic=topic,
        target_horizon_days=target_horizon_days,
        packet=packet,
    )

    req_intent_set = {str(f).lower() for f in (required_intent_fields or [])}
    excluded_set = {
        str(f).lower() for f in (excluded_field_names or [])
    } - req_intent_set
    available: set[str] = set()
    event_fields_excluded: list[str] = []
    for name in all_names:
        if name.lower() in excluded_set:
            continue
        item = metadata.get(name)
        if item is not None:
            if regular_inputs_only and getattr(item, "is_event", False) is True:
                event_fields_excluded.append(name)
                continue
            # Check license
            if getattr(item, "is_licensed", True) is False:
                continue
            # Check region if specified on field
            f_region = getattr(item, "region", None)
            if region and f_region:
                if str(f_region).upper() not in {str(region).upper(), "GLO", "GLOBAL"}:
                    continue
            # Check delay if specified on field
            f_delay = getattr(item, "delay", None)
            if delay is not None and f_delay is not None:
                if int(f_delay) != int(delay):
                    continue
            # Check universe if specified on field
            f_universe = getattr(item, "universe", None)
            if universe and f_universe:
                if not _universe_covers(f_universe, universe):
                    continue
            # ADR-132 / ADR-137: Block noisy/sparse Footnote disclosures, metadata flags, and vendor bloat
            f_ds = str(getattr(item, "dataset_id", "") or "").lower()
            f_subcat = str(getattr(item, "subcategory", "") or "").lower()
            f_desc_low = str(getattr(item, "description", "") or "").lower()
            name_low_s1 = name.lower()
            if (
                f_ds == "fundamental2"
                or "footnote" in f_subcat
                or name_low_s1.startswith(("fn_", "fnd6_new", "fnd6_cptnew", "pv13_"))
                or name_low_s1.endswith(("_flag", "_ft", "_currency", "_code", "_person", "_bk", "_company_count"))
                or "deferred_tax" in name_low_s1
                or "forecast type" in f_desc_low
            ) and name_low_s1 not in req_intent_set:
                continue

            # ADR-160: Enforce strict frequency and universe coverage tiering for short horizons
            is_pure_liq_stage1 = bool(
                (topic and any(t in str(topic).upper() for t in ("VOLUME_LIQUIDITY", "INTRADAY")))
                or (hasattr(packet, "topic") and any(t in str(packet.topic or "").upper() for t in ("VOLUME_LIQUIDITY", "INTRADAY")))
            )
            if short_horizon and is_field_incompatible_with_short_horizon(name, item, is_pure_liquidity_topic=is_pure_liq_stage1):
                continue
            # Check coverage threshold with ADR-132 canonical fundamental6 calibration
            f_cov = getattr(item, "coverage", None)
            if min_coverage is not None and f_cov is not None:
                eff_cov = (
                    0.90
                    if name_low_s1 in CANONICAL_FUNDAMENTAL_FIELDS and float(f_cov) >= 0.50
                    else float(f_cov)
                )
                if eff_cov < float(min_coverage):
                    continue
        available.add(name)

    fallback_path = "none"
    # Never relax the metadata scope to satisfy a field-count preference. A
    # smaller prompt with valid region/delay/universe/license is safer than
    # silently handing the LLM incompatible fields.
    if len(available) < min_fields:
        fallback_path = "insufficient_scoped_fields"

    def tokens(value: object) -> set[str]:
        return _expand_concept_tokens(value)

    effective_keywords: list[str] = list(target_keywords or [])
    if hasattr(packet, "target_field_keywords") and packet.target_field_keywords:
        effective_keywords.extend(packet.target_field_keywords)
    # SA2 may provide structured proxy concepts before the ResearchPacket schema grows.
    for attr in ("target_proxies", "proxy_concepts", "required_field_concepts"):
        values = getattr(packet, attr, None)
        if values:
            effective_keywords.extend(str(value) for value in values if value)

    effective_categories: set[str] = set()
    mapped_target_categories: set[str] = set()

    for raw_cat in raw_requested_categories:
        clean_key = re.sub(r"[^a-zA-Z0-9]+", "_", raw_cat).strip("_").upper()
        norm_cat = re.sub(r"[^a-z0-9]+", "_", raw_cat.lower()).strip("_")
        if norm_cat:
            effective_categories.add(norm_cat)

        if clean_key in THEME_CATEGORY_MAPPING:
            theme_info = THEME_CATEGORY_MAPPING[clean_key]
            for mapped_cat in theme_info.get("categories", []):
                m_norm = re.sub(r"[^a-z0-9]+", "_", mapped_cat.lower()).strip("_")
                if m_norm:
                    effective_categories.add(m_norm)
                    mapped_target_categories.add(m_norm)
            for kw in theme_info.get("keywords", []):
                if kw and kw not in effective_keywords:
                    effective_keywords.append(kw)
        elif norm_cat:
            mapped_target_categories.add(norm_cat)

    # Extract target data descriptions if present
    target_data_descs: list[str] = []
    if hasattr(packet, "target_data_descriptions") and packet.target_data_descriptions:
        target_data_descs.extend(str(d) for d in packet.target_data_descriptions if d)

    # Query tokens from hypothesis, mechanism, topic, conditioning, keywords, and data descriptions.
    conditioning_list = list(getattr(packet, "conditioning", ()) or [])
    query_parts = [
        str(getattr(packet, "hypothesis", "") or ""),
        str(getattr(packet, "mechanism", "") or ""),
        topic or "",
        # Raw paper formula patterns are intentionally excluded from retrieval context.
        " ".join(conditioning_list),
        " ".join(effective_keywords),
        " ".join(target_data_descs),
    ]
    query = tokens(" ".join(query_parts)) - COMMON_STOPWORDS - DOMAIN_SCAFFOLDING_STOPWORDS

    # Calculate token document frequency for BM25-like weighting
    documents: dict[str, set[str]] = {}
    for name, meta in metadata.items():
        doc_str = name
        if meta:
            desc = str(getattr(meta, "description", "") or "")
            cat = str(getattr(meta, "category", "") or "")
            data_type = str(getattr(meta, "data_type", "") or "")
            doc_str += f" {desc} {cat} {data_type}"
        documents[name] = tokens(doc_str)

    df: dict[str, int] = {}
    for doc_tokens in documents.values():
        for t in doc_tokens:
            df[t] = df.get(t, 0) + 1

    topic_cluster_fields = set(TOPIC_CLUSTERS.get(topic, [])) if topic else set()

    def lexical_score_field(name: str) -> float:
        meta = metadata[name]
        has_meta = meta is not None
        cat = str(getattr(meta, "category", "") or "").upper()
        desc = str(getattr(meta, "description", "") or "").strip()

        score = 0.0
        doc = documents[name]
        overlap = query & doc
        for t in overlap:
            idf = 1.0 + math.log((len(documents) + 1.0) / (df.get(t, 0) + 1.0))
            score += idf

        # Direct name token match bonus
        score += 3.0 * len(query & tokens(name))

        if name in topic_cluster_fields:
            score += 4.0

        # Target categories bonus (Decision 36 Stage 2 Thematic Routing)
        cat_key = re.sub(r"[^a-z0-9]+", "_", cat.lower()).strip("_")
        if effective_categories:
            if cat_key in effective_categories or any(
                ec in cat_key for ec in effective_categories
            ):
                score += 5.0

            # Target keywords bonus with controlled concept/synonym expansion.
        if effective_keywords:
            kw_tokens: set[str] = set()
            for keyword in effective_keywords:
                kw_tokens.update(tokens(keyword))
            score += 4.0 * len(kw_tokens & tokens(name))

        # Coverage bonus (favour high universe coverage; ADR-132 calibrates canonical fundamental6 0.50 placeholder to 0.90)
        cov_val = getattr(meta, "coverage", None) if has_meta else None
        if cov_val is not None and name.lower() in CANONICAL_FUNDAMENTAL_FIELDS and float(cov_val) >= 0.50:
            cov_val = 0.90
        if cov_val is not None:
            score += 2.0 * float(cov_val)

        name_lower = name.lower()
        # Penalty (-3.0) for overly long vendor prefix, noisy footnote, or guidance fields
        is_footnote_or_guidance = any(
            term in name_lower
            for term in (
                "footnote",
                "guidance",
                "restatement",
                "preliminary",
                "unreconciled",
                "dbplan",
            )
        ) or any(
            term in desc.lower()
            for term in ("footnote", "guidance", "restatement", "preliminary")
        )
        is_long_vendor = (
            bool(
                re.search(
                    r"^(?:(?:anl|fn|nws|pv|opt|fnd|est|sent|mkt|mdl)[0-9]*_)+",
                    name_lower,
                )
            )
            and name_lower not in CANONICAL_FUNDAMENTAL_FIELDS
            and len(name_lower) > 20
        ) or ("_detail_estimates_" in name_lower or "_fs_detail_" in name_lower)
        if is_footnote_or_guidance or is_long_vendor:
            score -= 3.0

        # Matrix standard bonus (+3.0) for canonical fundamental fields and clean high-coverage matrix fields
        is_canonical = name_lower in CANONICAL_FUNDAMENTAL_FIELDS
        is_high_coverage_matrix = (
            cov_val is not None
            and float(cov_val) >= 0.85
            and not is_long_vendor
            and not is_footnote_or_guidance
        )
        if is_canonical or is_high_coverage_matrix:
            score += 3.0

        # Metadata quality weighting:
        # Heavily penalize unknown fields with no description or unknown category
        if not has_meta or cat in {"UNKNOWN", ""}:
            if score == 0.0:
                # No relevance at all -> exclude
                return -100.0
            score -= 5.0
        else:
            # Reward well-specified metadata
            if desc and desc.lower() != "unknown":
                score += 1.5
            if cat not in {"UNKNOWN", "OTHER"}:
                score += 1.0

        # ADR-130: Horizon & Update Frequency Alignment
        if target_horizon_days is not None and has_meta:
            freq = str(getattr(meta, "update_frequency", "") or "").lower()
            nature = str(getattr(meta, "nature", "") or "").lower()
            is_daily = "daily" in freq or "market_daily" in nature or cat in {"PRICE VOLUME", "MODEL"}
            is_quarterly = "quarterly" in freq or "flow_quarterly" in nature or "fundamental" in cat.lower()

            if target_horizon_days <= 10:
                # Short horizon: boost daily market/model signals, penalize static quarterly fields
                if is_daily:
                    score += 3.5
                elif is_quarterly and not any(term in name_lower for term in ("revision", "surprise", "velocity", "drift")):
                    score -= 2.5
            elif target_horizon_days >= 30:
                # Long horizon: boost structural fundamental quality anchors
                if is_quarterly:
                    score += 3.0

        # ADR-131: Hard Low-Coverage Health Exclusion
        # In WorldQuant Brain cross-sectional alphas, fields with coverage < 0.65 cause fatal NaN dropouts.
        # Penalize with -100.0 so that keyword matching cannot overcome low coverage, unless explicitly required.
        if cov_val is not None and float(cov_val) < 0.65 and name_lower not in req_intent_set:
            score -= 100.0

        return score
    # Deterministic semantic projection: expand controlled concept aliases and
    # compare them with field metadata. RRF combines this rank with the
    # lexical/BM25-like rank without adding a model/dependency to retrieval.
    semantic_scores: dict[str, float] = {}
    for name in available:
        meta = metadata[name]
        desc = str(getattr(meta, "description", "") or "") if meta is not None else ""
        cat = str(getattr(meta, "category", "") or "") if meta is not None else ""
        field_tokens = tokens(f"{name} {desc} {cat}")
        concept_scores = [
            len(tokens(keyword) & field_tokens) / max(1, len(tokens(keyword)))
            for keyword in (effective_keywords + target_data_descs)
            if tokens(keyword)
        ]
        category_scores = [
            len(tokens(category) & documents[name]) / max(1, len(tokens(category)))
            for category in effective_categories
            if tokens(category)
        ]
        semantic_scores[name] = max(concept_scores + category_scores + [0.0])

    vector_ranks: dict[str, int] = {}
    use_vector_search = True
    if use_vector_search:
        try:
            from brain_research.adapters.vector_store import search_vector_datafields

            q_text = " ".join([p for p in query_parts if p]).strip()
            if q_text:
                v_results = search_vector_datafields(
                    q_text, top_k=min(100, len(available))
                )
                v_rank_idx = 1
                for item in v_results:
                    f_name = item.get("name")
                    if f_name and f_name in available and f_name not in vector_ranks:
                        vector_ranks[f_name] = v_rank_idx
                        v_rank_idx += 1
        except Exception as exc:
            logger.warning(
                "Vector store retrieval fallback to lexical/semantic scoring: %s",
                exc,
                exc_info=False,
            )

    lexical_ranked = sorted(available, key=lambda n: (-lexical_score_field(n), n))
    semantic_ranked = sorted(available, key=lambda n: (-semantic_scores[n], n))
    lexical_ranks = {name: rank for rank, name in enumerate(lexical_ranked, start=1)}
    semantic_ranks = {name: rank for rank, name in enumerate(semantic_ranked, start=1)}

    def score_field(name: str) -> float:
        v_r = vector_ranks.get(name, 999)
        rrf = (
            (1.0 / (60 + lexical_ranks[name]))
            + (1.0 / (60 + semantic_ranks[name]))
            + (1.0 / (60 + v_r))
        )
        vector_bonus = (
            10.0 if name in vector_ranks and vector_ranks[name] <= 20 else 0.0
        )
        return (
            lexical_score_field(name)
            + 8.0 * semantic_scores[name]
            + vector_bonus
            + 20.0 * rrf
        )

    # Field categorization helpers for stratified quotas and unit safety
    def is_group(name: str) -> bool:
        meta = metadata.get(name)
        if not meta:
            return name.lower() in {
                "subindustry",
                "industry",
                "sector",
                "country",
                "exchange",
            }
        cat = str(getattr(meta, "category", "") or "").upper()
        field_type = str(getattr(meta, "data_type", "") or "").upper()
        role = str(getattr(meta, "field_role", "") or "").upper()
        return (
            bool(getattr(meta, "is_group", False))
            or cat in {"CLASSIFICATION", "GROUP"}
            or field_type == "GROUP"
            or role in {"GROUP", "CLASSIFICATION"}
            or name.lower()
            in {"subindustry", "industry", "sector", "country", "exchange"}
        )

    def is_price(name: str) -> bool:
        if is_group(name):
            return False
        name_low = name.lower()
        # Explicit non-price vendor prefixes and analyst/fundamental metric stems
        if name_low.startswith(
            ("anl4_", "anl_", "fn_", "fnd_", "nws_", "snt_", "opt_", "esg_")
        ):
            return False
        if any(
            bad in name_low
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
        meta = metadata.get(name)
        cat = str(getattr(meta, "category", "") or "").upper() if meta else ""
        if cat and not (
            cat in {"PRICE_VOLUME", "PV"} or any(k in cat for k in ["PRICE", "VOLUME"])
        ):
            return False

        # Core Price/Volume canonical fields
        core_pv = {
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
        if name_low in core_pv:
            return True

        toks = set(re.findall(r"[a-z0-9]+", name_low))
        # Exclude accounting return ratios (e.g. return_assets, return_equity, return_capital)
        if "return" in toks or "returns" in toks:
            if toks & {"assets", "equity", "capital", "invested", "roe", "roa", "roic"}:
                return False
        # Exclude analyst / forecast high-low metrics
        if toks & {"high", "low"} and toks & {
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
            toks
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

    def is_price_volume(name: str) -> bool:
        if is_group(name):
            return False
        name_low = name.lower()
        if name_low.startswith(
            ("anl4_", "anl_", "fn_", "fnd_", "nws_", "snt_", "opt_", "esg_")
        ):
            return False
        if any(
            bad in name_low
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
        meta = metadata.get(name)
        cat = str(getattr(meta, "category", "") or "").upper() if meta else ""
        if cat and not (
            cat in {"PRICE_VOLUME", "PV"} or any(k in cat for k in ["PRICE", "VOLUME"])
        ):
            return False
        return (
            cat in {"PRICE_VOLUME", "PV"}
            or any(k in cat for k in ["PRICE", "VOLUME"])
            or is_price(name)
            or name_low
            in {
                "volume",
                "adv20",
                "adv60",
                "turnover",
                "sharesout",
                "split",
                "dividend",
            }
            or any(k in name_low for k in ["volume", "adv", "turnover"])
        )

    def is_fundamental(name: str) -> bool:
        if is_group(name) or is_price_volume(name):
            return False
        meta = metadata.get(name)
        cat = str(getattr(meta, "category", "") or "").upper() if meta else ""
        name_low = name.lower()
        fund_keywords = {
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
                k in cat
                for k in [
                    "FUNDAMENTAL",
                    "RATIO",
                    "FINANCIAL",
                    "BALANCE",
                    "INCOME",
                    "CASHFLOW",
                ]
            )
            or name_low in fund_keywords
            or name_low.startswith(("fnd_", "fn_", "fund_"))
            or any(
                k in name_low
                for k in ["earnings", "margin", "profit", "cashflow", "debt_to_equity"]
            )
        )

    def is_target_category(name: str) -> bool:
        if not effective_categories:
            return False
        meta = metadata.get(name)
        cat = str(getattr(meta, "category", "") or "").upper() if meta else ""
        cat_key = re.sub(r"[^a-z0-9]+", "_", cat.lower()).strip("_")
        return cat_key in effective_categories or any(
            ec in cat_key or cat_key in ec for ec in effective_categories
        )

    def is_target_alt(name: str) -> bool:
        if is_group(name) or is_price_volume(name) or is_fundamental(name):
            return False
        meta = metadata.get(name)
        cat = str(getattr(meta, "category", "") or "").upper() if meta else ""
        cat_key = re.sub(r"[^a-z0-9]+", "_", cat.lower()).strip("_")
        alt_cats = {
            c
            for c in effective_categories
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
        if cat_key in alt_cats or any(
            ac in cat_key or cat_key in ac for ac in alt_cats
        ):
            return True
        if effective_keywords:
            desc = str(getattr(meta, "description", "") or "").lower() if meta else ""
            if any(
                _field_matches_concept(name, desc, cat, keyword)
                for keyword in effective_keywords
                if keyword
            ):
                return True
        return False

    # ADR-135: Canonical GICS Classification Hierarchy Priority
    # Subindustry (Tier 1) and Industry (Tier 2) are universally supported GICS groupings
    # in WorldQuant Brain for sub-universe risk evaluation. Prioritize them over vendor-specific
    # experimental clusters (Tier 10) to prevent degenerate partitions.
    _group_tier = {
        "subindustry": 1,
        "industry": 2,
        "sector": 3,
        "market": 4,
        "country": 5,
        "exchange": 6,
    }

    all_group_fields = sorted(
        [name for name in available if is_group(name)],
        key=lambda n: (
            _group_tier.get(n.lower(), 10),
            -score_field(n),
            -len(query & tokens(n)),
            n,
        ),
    )

    all_price_fields = sorted(
        [name for name in available if is_price(name)],
        key=lambda n: (-score_field(n), n),
    )

    all_pv_fields = sorted(
        [name for name in available if is_price_volume(name)],
        key=lambda n: (not is_price(n), -score_field(n), n),
    )

    all_fund_fields = sorted(
        [name for name in available if is_fundamental(name)],
        key=lambda n: (
            0
            if n.lower() in CORE_CANONICAL_FUNDAMENTAL_FIELDS
            else (1 if n.lower() in CANONICAL_FUNDAMENTAL_FIELDS else 2),
            -score_field(n),
            n,
        ),
    )

    all_target_fields = sorted(
        [name for name in available if is_target_category(name) and not is_group(name)],
        key=lambda n: (-score_field(n), n),
    )

    all_target_alt_fields = sorted(
        [name for name in available if is_target_alt(name)],
        key=lambda n: (-score_field(n), n),
    )

    # Rank non-group fields by semantic score
    candidate_fields = [n for n in available if not is_group(n)]
    ranked_candidates = sorted(
        candidate_fields,
        key=lambda n: (-score_field(n), n),
    )
    valid_candidates = [n for n in ranked_candidates if score_field(n) > -50.0]

    target_count = max(min_fields, min(max_fields, 64))
    selected: list[str] = []
    seen_stems: set[str] = set()
    stem_to_field: dict[str, str] = {}
    simple_stem_counts: dict[str, int] = {}

    def _simple_stem(f: str) -> str:
        s = f.lower()
        for p in ["fnd_", "fn_", "anl_", "nws_", "pv_", "opt_", "snt_", "ts_"]:
            if s.startswith(p):
                s = s[len(p) :]
        return s.split("_")[0]

    def try_add(f: str) -> bool:
        if f in selected:
            return False
        if f.lower() in excluded_set:
            return False
        # ADR-131 / ADR-132: Hard Low-Coverage Filter (< 0.65) with Canonical Fundamental6 Calibration and Footnote Exclusion
        meta_f = metadata.get(f)
        f_low_try = f.lower()
        if meta_f is not None:
            f_ds_try = str(getattr(meta_f, "dataset_id", "") or "").lower()
            f_sub_try = str(getattr(meta_f, "subcategory", "") or "").lower()
            if (
                f_ds_try == "fundamental2"
                or "footnote" in f_sub_try
                or f_low_try.startswith("fn_")
                or "deferred_tax" in f_low_try
            ) and f_low_try not in req_intent_set:
                return False
        cov_f = getattr(meta_f, "coverage", None) if meta_f else None
        if cov_f is not None and f_low_try in CANONICAL_FUNDAMENTAL_FIELDS and float(cov_f) >= 0.50:
            cov_f = 0.90
        if cov_f is not None and float(cov_f) < 0.65 and f_low_try not in req_intent_set:
            return False
        s_stem = _simple_stem(f)
        if simple_stem_counts.get(s_stem, 0) >= 3:
            return False
        stem = _metric_stem(f)
        is_f_canonical = f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        if stem in seen_stems:
            # If incoming field is canonical and the existing field occupying this stem is non-canonical, swap it in!
            if is_f_canonical:
                prev_field = stem_to_field.get(stem)
                if (
                    prev_field
                    and prev_field.lower() not in CANONICAL_FUNDAMENTAL_FIELDS
                ):
                    idx = selected.index(prev_field)
                    selected[idx] = f
                    stem_to_field[stem] = f
                    return True
            return False
        selected.append(f)
        seen_stems.add(stem)
        stem_to_field[stem] = f
        simple_stem_counts[s_stem] = simple_stem_counts.get(s_stem, 0) + 1
        return True

    # Essential Group Gate: always preserve at least 1-2 Group fields to avoid AST Unit Gate mismatch
    group_target_min = min(2, len(all_group_fields))
    for g in all_group_fields:
        if sum(1 for f in selected if is_group(f)) >= group_target_min:
            break
        try_add(g)

    # Price fields are mandatory only for explicit price, volume, or flow hypotheses.
    price_intent_tokens = {
        "price",
        "volume",
        "flow",
        "return",
        "momentum",
        "liquidity",
        "turnover",
        "volatility",
    }
    requires_price = bool(query & price_intent_tokens) or any(
        any(token in category.lower() for token in price_intent_tokens)
        for category in raw_requested_categories
    )
    price_target_min = (
        min(2, len(all_price_fields))
        if requires_price
        else min(1, len(all_price_fields))
    )
    for p in all_price_fields:
        if sum(1 for f in selected if is_price(f)) >= price_target_min:
            break
        try_add(p)

    # Target Keyword / Opportunity Proxy Coverage:
    # Ensure every explicit target keyword (e.g. beta, correlation, cashflow, roic) has its best
    # available clean catalog field included, preventing unmatched proxy starvation and synthetic approximations.
    explicit_target_keywords = list(target_keywords or [])
    if hasattr(packet, "target_field_keywords") and packet.target_field_keywords:
        for kw in packet.target_field_keywords:
            if kw not in explicit_target_keywords:
                explicit_target_keywords.append(kw)

    if explicit_target_keywords:
        for kw in explicit_target_keywords:
            if len(selected) >= target_count:
                break
            kw_clean = str(kw).strip().lower()
            if not kw_clean or len(kw_clean) < 2:
                continue
            kw_snake = re.sub(r"[^a-z0-9]+", "_", kw_clean).strip("_")
            best_kw_match: tuple[float, str] | None = None
            for f in available:
                if f in selected or f.lower() in excluded_set:
                    continue
                f_low = f.lower()
                meta = metadata.get(f)
                f_desc = (
                    str(getattr(meta, "description", "") or "").lower() if meta else ""
                )
                if kw_clean in f_low or (kw_snake and kw_snake in f_low) or kw_clean in f_desc:
                    cov = float(getattr(meta, "coverage", 0.0) or 0.0) if meta else 0.0
                    if f_low in CANONICAL_FUNDAMENTAL_FIELDS and cov >= 0.50:
                        cov = max(cov, 0.90)
                    kw_score = cov
                    if f_low == kw_clean or (kw_snake and f_low == kw_snake):
                        kw_score += 10.0
                    elif (
                        f_low.startswith(kw_clean + "_")
                        or f_low.endswith("_" + kw_clean)
                        or (kw_snake and (f_low.startswith(kw_snake + "_") or f_low.endswith("_" + kw_snake)))
                    ):
                        kw_score += 5.0
                    elif kw_clean in f_low or (kw_snake and kw_snake in f_low):
                        kw_score += 3.0
                    else:
                        kw_score += 1.0
                    if "guidance" in f_low and "guidance" not in kw_clean:
                        kw_score -= 10.0
                    if f_low.endswith(("_flag", "_ft")) or "forecast type" in f_desc:
                        kw_score -= 20.0
                    if best_kw_match is None or kw_score > best_kw_match[0]:
                        best_kw_match = (kw_score, f)
            if best_kw_match and best_kw_match[0] > 0.0:
                try_add(best_kw_match[1])

    # Determine theme characteristics for Thematic-Adaptive Quotas (Decision 49)
    has_explicit_fundamental = any(
        any(
            k in c.upper()
            for k in ["FUNDAMENTAL", "VALUATION", "RATIO", "QUALITY", "FINANCIAL"]
        )
        for c in raw_requested_categories
    )

    alt_keywords = [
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
    has_alternative = any(
        any(k in c.upper() for k in alt_keywords) for c in raw_requested_categories
    ) or any(
        any(k in c.upper() for k in alt_keywords) for c in mapped_target_categories
    )

    pv_keywords = [
        "PRICE",
        "VOLUME",
        "PV",
        "MOMENTUM",
        "REVERSAL",
        "LIQUIDITY",
        "VOLATILITY",
    ]
    is_pure_pv = (
        bool(raw_requested_categories)
        and not has_explicit_fundamental
        and not has_alternative
        and all(
            any(k in c.upper() for k in pv_keywords) for c in raw_requested_categories
        )
    )

    is_alt_theme = (
        has_alternative or (bool(raw_requested_categories) and not is_pure_pv)
    ) and not has_explicit_fundamental

    # 3. Stratified Quotas (Thematic-Adaptive Quotas, Decision 49 & Remediation 3)
    if is_alt_theme:
        # Alternative / Short Interest / Sentiment / Analyst (no Fundamental specified):
        # Target Alternative >= 50%, Price/Volume >= 20%, Group >= 15% (capped at 2), Fundamental Anchor >= 15% (min 2)
        q_target_alt = max(1, round(0.50 * target_count))
        q_pv = max(1, round(0.20 * target_count))
        q_group = min(2, max(1, round(0.15 * target_count)))
        q_fund = max(2, round(0.15 * target_count))

        # 3a. Target Alternative Quota (>=50%)
        for f in all_target_alt_fields:
            if (
                sum(1 for s in selected if is_target_alt(s)) >= q_target_alt
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3b. Price/Volume Quota (>=20%)
        for f in all_pv_fields:
            if (
                sum(1 for s in selected if is_price_volume(s)) >= q_pv
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3c. Group Quota (>=15%, capped at 2)
        for f in all_group_fields:
            if (
                sum(1 for s in selected if is_group(s)) >= q_group
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3d. Fundamental Anchor Quota (>=15%, min 2 slots for canonical fundamental fields)
        canonical_fund_fields = [
            f for f in all_fund_fields if f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        ]
        for f in canonical_fund_fields:
            if (
                sum(1 for s in selected if is_fundamental(s)) >= q_fund
                or len(selected) >= target_count
            ):
                break
            try_add(f)

    elif is_pure_pv:
        # Purely Price/Volume (Remediation 3):
        # Price/Volume >= 60%, Group >= 20% (capped at 2), Fundamental Anchor >= 15% (min 2), Alternative/Other <= 15%
        q_pv = max(1, round(0.60 * target_count))
        q_group = min(2, max(1, round(0.20 * target_count)))
        q_fund = max(2, round(0.15 * target_count))
        q_alt = max(0, round(0.10 * target_count))

        # 3a. Price/Volume Quota (>=60%)
        for f in all_pv_fields:
            if (
                sum(1 for s in selected if is_price_volume(s)) >= q_pv
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3b. Group Quota (>=20%, capped at 2)
        for f in all_group_fields:
            if (
                sum(1 for s in selected if is_group(s)) >= q_group
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3c. Fundamental Anchor Quota (>=15%, min 2 slots for canonical fundamental fields)
        canonical_fund_fields = [
            f for f in all_fund_fields if f.lower() in CANONICAL_FUNDAMENTAL_FIELDS
        ]
        for f in canonical_fund_fields:
            if (
                sum(1 for s in selected if is_fundamental(s)) >= q_fund
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3d. Alternative / Other Quota
        for f in valid_candidates:
            if not is_price_volume(f) and not is_group(f) and not is_fundamental(f):
                if (
                    sum(
                        1
                        for s in selected
                        if not is_price_volume(s) and not is_group(s)
                    )
                    >= q_alt
                    or len(selected) >= target_count
                ):
                    break
                try_add(f)

    elif has_explicit_fundamental:
        # Fundamental dominated or explicitly Fundamental:
        # Fundamental ~40%, Target ~25%, Price/Volume ~20%, Group ~15% (capped at 2)
        q_fund = max(1, round(0.40 * target_count))
        q_target = max(1, round(0.25 * target_count))
        q_pv = max(1, round(0.20 * target_count))
        q_group = min(2, max(1, round(0.15 * target_count)))

        # 3a. Target Category Quota (~25%)
        for f in all_target_fields:
            if (
                sum(1 for s in selected if is_target_category(s)) >= q_target
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3b. Fundamental Control Quota (~40%)
        for f in all_fund_fields:
            if (
                sum(1 for s in selected if is_fundamental(s)) >= q_fund
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3c. Price/Volume Quota (~20%)
        for f in all_pv_fields:
            if (
                sum(1 for s in selected if is_price_volume(s)) >= q_pv
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3d. Group Quota (~15%, capped at 2)
        for f in all_group_fields:
            if (
                sum(1 for s in selected if is_group(s)) >= q_group
                or len(selected) >= target_count
            ):
                break
            try_add(f)

    else:
        # Dynamic Multi-Category Quotas when target_categories is not specified:
        # Allocate quota across available catalog categories (Analyst, News, Options, Model, etc.)
        # so that non-price/non-basic fields get ample representation (at least 50% alternative fields).
        min_alt_target = max(1, round(0.50 * target_count))
        max_pv_target = max(1, round(0.20 * target_count))
        max_fund_target = max(1, round(0.25 * target_count))

        # 3a. Alternative Field Quota (>=50%): Analyst, News, Option, ESG, Microstructure, Model, Social Media, Macro
        alt_fields_by_cat: dict[str, list[str]] = {}
        for f in valid_candidates:
            if not is_price_volume(f) and not is_group(f):
                meta = metadata.get(f)
                cat_name = str(getattr(meta, "category", "") or "").upper()
                c_key = re.sub(r"[^A-Z0-9]+", "_", cat_name).strip("_")
                is_basic_fund = f.lower() in {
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
                } or c_key in {"FUNDAMENTAL_BASIC"}
                if not is_basic_fund:
                    alt_fields_by_cat.setdefault(c_key or "ALTERNATIVE", []).append(f)

        # Round-robin add alternative candidates across distinct alternative categories
        if alt_fields_by_cat:
            cat_keys = sorted(alt_fields_by_cat.keys())
            max_rounds = max(len(flist) for flist in alt_fields_by_cat.values())
            alt_added = 0
            for round_idx in range(max_rounds):
                for ck in cat_keys:
                    flist = alt_fields_by_cat[ck]
                    if round_idx < len(flist):
                        if try_add(flist[round_idx]):
                            alt_added += 1
                        if alt_added >= min_alt_target or len(selected) >= target_count:
                            break
                if alt_added >= min_alt_target or len(selected) >= target_count:
                    break

        # 3b. Fundamental Control Quota (up to ~25%)
        for f in all_fund_fields:
            if (
                sum(1 for s in selected if is_fundamental(s)) >= max_fund_target
                or len(selected) >= target_count
            ):
                break
            try_add(f)

        # 3c. Price/Volume Quota (up to ~20%)
        for f in all_pv_fields:
            if (
                sum(1 for s in selected if is_price_volume(s)) >= max_pv_target
                or len(selected) >= target_count
            ):
                break
            try_add(f)

    # 4. Fill remaining slots up to target_count with highest-scoring valid candidates
    # under strict Metric Stem Deduplication (max 1 variant per stem family)
    if is_pure_pv:
        ordered_candidates = (
            [f for f in valid_candidates if is_price_volume(f) and f not in selected]
            + [
                f
                for f in valid_candidates
                if not is_price_volume(f)
                and not is_fundamental(f)
                and f not in selected
            ]
            + [f for f in valid_candidates if is_fundamental(f) and f not in selected]
        )
    elif is_alt_theme:
        ordered_candidates = (
            [f for f in valid_candidates if is_target_alt(f) and f not in selected]
            + [f for f in valid_candidates if is_price_volume(f) and f not in selected]
            + [f for f in valid_candidates if is_group(f) and f not in selected]
            + [f for f in valid_candidates if is_fundamental(f) and f not in selected]
        )
    else:
        ordered_candidates = [f for f in valid_candidates if f not in selected]

    for f in ordered_candidates:
        if len(selected) >= target_count:
            break
        try_add(f)

    # Baseline Scale & Normalization Anchors (Decision 75):
    # Ensure baseline scaling fields (cap, adv20, returns, volume, close, equity) are available for ratio denominators
    scale_anchors = (
        ["adv20", "volume", "close", "vwap", "cap"]
        if short_horizon
        else ["cap", "adv20", "returns", "volume", "close", "equity", "sales"]
    )
    for s_field in scale_anchors:
        if len(selected) >= target_count:
            break
        if (
            s_field in available
            and s_field not in selected
            and s_field.lower() not in excluded_set
        ):
            if sum(1 for s in selected if s.lower() in scale_anchors) < 2:
                try_add(s_field)

    # 5. Fallback only if distinct stems are fewer than min_fields.
    # Allow up to 2 fields per metric stem family and expose the path.
    if len(selected) < min_fields:
        if fallback_path == "none":
            fallback_path = "stem_dedup_relaxed"
        stem_counts: dict[str, int] = {}
        for s in selected:
            stem = _metric_stem(s)
            stem_counts[stem] = stem_counts.get(stem, 0) + 1
        for f in ordered_candidates:
            if len(selected) >= min_fields:
                break
            if f in selected or f.lower() in excluded_set:
                continue
            stem = _metric_stem(f)
            if stem_counts.get(stem, 0) < 2:
                stem_counts[stem] = stem_counts.get(stem, 0) + 1
                selected.append(f)

    # 6. Absolute safety fallback to reach min_fields if candidate pool allows
    if len(selected) < min_fields and available:
        if fallback_path == "none":
            fallback_path = "ranked_candidate_fill"
        stem_counts6: dict[str, int] = {}
        for s in selected:
            st = _metric_stem(s)
            stem_counts6[st] = stem_counts6.get(st, 0) + 1
        for f in ranked_candidates:
            if f not in selected and f.lower() not in excluded_set:
                st = _metric_stem(f)
                if stem_counts6.get(st, 0) < 3:
                    stem_counts6[st] = stem_counts6.get(st, 0) + 1
                    selected.append(f)
            if len(selected) >= min_fields:
                break
        if len(selected) < min_fields:
            for f in ranked_candidates:
                if f not in selected and f.lower() not in excluded_set:
                    selected.append(f)
                if len(selected) >= min_fields:
                    break

    # Keep retrieval relevance order; downstream rendering may group by
    # category, but the list is also consumed as ranked context.
    result = [f for f in selected if f.lower() not in excluded_set]
    if short_horizon:
        is_pure_liq_final = bool(
            (topic and any(t in str(topic).upper() for t in ("VOLUME_LIQUIDITY", "INTRADAY")))
            or (hasattr(packet, "topic") and any(t in str(packet.topic or "").upper() for t in ("VOLUME_LIQUIDITY", "INTRADAY")))
        )
        result = [
            f for f in result
            if not is_field_incompatible_with_short_horizon(f, metadata.get(f), is_pure_liquidity_topic=is_pure_liq_final)
        ]
    telemetry = compute_semantic_compatibility(
        target_keywords=list(dict.fromkeys(effective_keywords)),
        target_categories=list(dict.fromkeys(raw_requested_categories)),
        selected_field_names=result,
        catalog=catalog,
    )
    has_opt_risk, opt_risk_fields = check_options_coverage_sparsity(result, catalog)
    telemetry["has_options_sparsity_risk"] = has_opt_risk
    telemetry["sparse_options_fields"] = opt_risk_fields
    telemetry["options_sparsity_safeguard_required"] = has_opt_risk
    telemetry["fallback_path"] = fallback_path
    telemetry["regular_inputs_only"] = regular_inputs_only
    telemetry["event_fields_excluded"] = sorted(event_fields_excluded)
    telemetry["event_fields_excluded_count"] = len(event_fields_excluded)
    telemetry["target_count"] = target_count
    telemetry["selected_count"] = len(result)
    category_counts: dict[str, int] = {}
    for field in result:
        meta = metadata.get(field)
        category = str(getattr(meta, "category", "UNKNOWN") or "UNKNOWN")
        category_counts[category] = category_counts.get(category, 0) + 1
    telemetry["category_counts"] = category_counts

    # Emit field-level semantic evidence and conditional mandatory-driver status.
    selected_meta = {name: metadata.get(name) for name in result}
    field_scores: dict[str, dict[str, Any]] = {}
    for name in result:
        meta = selected_meta[name]
        desc = str(getattr(meta, "description", "") or "") if meta is not None else ""
        cat = str(getattr(meta, "category", "") or "") if meta is not None else ""
        matches = [
            kw
            for kw in effective_keywords
            if _field_matches_concept(name, desc, cat, kw)
        ]
        field_scores[name] = {
            "score": round(score_field(name), 4),
            "matched_proxy": matches[0] if matches else None,
            "reason": "proxy_match"
            if matches
            else (
                "category_support"
                if is_target_category(name)
                else "ranked_catalog_candidate"
            ),
            "mandatory": bool(matches),
        }
    telemetry["field_scores"] = field_scores
    telemetry["quota_counters"] = {
        "selected": len(result),
        "target": target_count,
        "groups": sum(is_group(name) for name in result),
        "price_volume": sum(is_price_volume(name) for name in result),
        "target_category": sum(is_target_category(name) for name in result),
    }
    mandatory_status: dict[str, bool] = {}
    rejected_alternatives: list[str] = []
    for theme, concepts in MANDATORY_DRIVER_CONCEPTS.items():
        if theme not in {
            re.sub(r"[^A-Z0-9]+", "_", c).strip("_").upper()
            for c in raw_requested_categories
        }:
            continue
        concept_hits = {
            concept: any(
                _field_matches_concept(
                    name,
                    str(getattr(metadata.get(name), "description", "") or ""),
                    str(getattr(metadata.get(name), "category", "") or ""),
                    concept,
                )
                for name in result
            )
            for concept in concepts
        }
        mandatory_status[theme] = all(concept_hits.values())
        if not mandatory_status[theme]:
            rejected_alternatives.extend(
                [
                    name
                    for name in result
                    if not any(
                        _field_matches_concept(
                            name,
                            str(getattr(metadata.get(name), "description", "") or ""),
                            str(getattr(metadata.get(name), "category", "") or ""),
                            concept,
                        )
                        for concept in concepts
                    )
                ]
            )
    telemetry["mandatory_status"] = mandatory_status
    telemetry["rejected_alternatives"] = sorted(set(rejected_alternatives))
    telemetry["catalog_supported"] = bool(
        telemetry.get("is_supported", False) and all(mandatory_status.values())
    )
    if mandatory_status and not telemetry["catalog_supported"]:
        telemetry["is_supported"] = False
    return SemanticFieldSelection(result, telemetry=telemetry)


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


def curate_thematic_datafields_with_llm(
    client: Any | None,
    packet: ResearchPacket,
    candidate_pool: Sequence[str],
    catalog: BrainCatalog | Any,
    *,
    target_field_count: int = 16,
) -> ThematicDatafieldSelection:
    """Stage 2: LLM Data Architect fine-filtering and role classification."""
    if client is not None and hasattr(client, "complete_json"):
        meta_dict = {
            getattr(f, "name", ""): f for f in getattr(catalog, "fields", []) or []
        }
        lines = []
        for name in candidate_pool:
            meta = meta_dict.get(name)
            desc = str(getattr(meta, "description", "") or "") if meta else ""
            cat = str(getattr(meta, "category", "") or "") if meta else ""
            lines.append(f"- {name} [Category={cat}]: {desc}")
        pool_str = "\n".join(lines)

        system_prompt = (
            "You are a WorldQuant BRAIN Quantitative Data Architect selecting 12 to 18 optimal "
            "FASTEXPR datafields from a candidate pool for an investment hypothesis.\n"
            "Assign specific econometric roles to each selected field: "
            "CORE_PRICE_ANCHOR, CORE_FUNDAMENTAL_SIGNAL, SCALE_DENOMINATOR, REGIME_RISK_NORMALIZATION, GROUPING_FIELD, or EXHAUSTION_SIGNAL.\n"
            "Return only the structured JSON matching ThematicDatafieldSelection."
        )
        user_prompt = (
            f"Research Hypothesis: {packet.hypothesis}\n"
            f"Mechanism: {getattr(packet, 'mechanism', '') or ''}\n"
            f"Target Categories: {', '.join(getattr(packet, 'target_categories', []) or [])}\n\n"
            f"Candidate Pool:\n{pool_str}\n\n"
            "Select 12 to 18 distinct fields that best represent the hypothesis, scale anchors, risk filters, and grouping fields."
        )
        try:
            res = client.complete_json(
                system=system_prompt,
                user=user_prompt,
                response_model=ThematicDatafieldSelection,
                temperature=0.0,
            )
            if isinstance(res, ThematicDatafieldSelection) and res.selected_fields:
                return res
        except Exception as exc:
            logger.warning("LLM Data Architect curation failed, falling back to heuristic: %s", exc)

    selected: list[str] = []
    roles: list[ThematicFieldRole] = []

    groups = [
        f for f in candidate_pool if f.lower() in ("subindustry", "industry", "sector")
    ]
    if not groups:
        groups = ["subindustry", "industry"]
    for g in groups[:2]:
        if g not in selected:
            selected.append(g)
            roles.append(
                ThematicFieldRole(
                    field=g,
                    role="GROUPING_FIELD",
                    rationale="Peer group neutralization",
                )
            )

    short_horizon = is_short_horizon_context(packet=packet)
    scale_anchors = (
        ["cap", "adv20", "close", "volume", "vwap"]
        if short_horizon
        else ["assets", "sales", "equity", "cap", "adv20", "close", "volume"]
    )
    for s in scale_anchors:
        if s in candidate_pool and s not in selected:
            selected.append(s)
            roles.append(
                ThematicFieldRole(
                    field=s,
                    role="SCALE_DENOMINATOR",
                    rationale="Safe ratio denominator",
                )
            )
            if len([r for r in roles if r.role == "SCALE_DENOMINATOR"]) >= 2:
                break

    for f in candidate_pool:
        if f not in selected:
            selected.append(f)
            role_type = (
                "REGIME_RISK_NORMALIZATION"
                if ("vol" in f.lower() or "skew" in f.lower() or "beta" in f.lower())
                else "CORE_SIGNAL"
            )
            roles.append(
                ThematicFieldRole(
                    field=f,
                    role=role_type,
                    rationale="Hypothesis expression component",
                )
            )
            if len(selected) >= target_field_count:
                break

    return ThematicDatafieldSelection(
        selected_fields=selected,
        field_roles=roles,
        recommended_grouping_fields=groups[:2],
        thematic_summary=f"Curated {len(selected)} fields for hypothesis: {packet.hypothesis[:100]}",
    )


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


def compress_correlation_feedback(
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None,
    catalog: Any | None = None,
) -> str:
    """Format known self-correlated alphas into structural fingerprints and negative factor patterns.

    Sanitizes phantom fields when catalog is provided and protects primitive operators from negative bans.
    Guarantees no dangling empty section headers.
    """
    if known_correlations is None:
        return ""

    if isinstance(known_correlations, list):
        known_corrs = known_correlations
    else:
        known_corrs = getattr(known_correlations, "known_correlations", [])

    is_feedback_obj = hasattr(
        known_correlations, "detected_toxic_denominators"
    ) or hasattr(known_correlations, "failed_check")

    if not known_corrs and not is_feedback_obj:
        return ""

    active_field_names: set[str] = set()
    if catalog is not None:
        if hasattr(catalog, "field_map") and isinstance(catalog.field_map, dict):
            active_field_names.update(catalog.field_map.keys())
        if hasattr(catalog, "fields") and isinstance(catalog.fields, list):
            for f in catalog.fields:
                name = getattr(f, "name", None) or (
                    f.get("name") if isinstance(f, dict) else str(f)
                )
                if name:
                    active_field_names.add(str(name))

    records: list[tuple[str, str | None, float | None]] = []
    explicit_denoms: list[str] = list(
        getattr(known_correlations, "detected_toxic_denominators", [])
    )

    for rec in known_corrs:
        if isinstance(rec, dict):
            expr = rec.get("expression") or rec.get("alpha_id", "")
            corr_id = rec.get("correlated_alpha_id") or rec.get("target_alpha_id")
            max_corr = rec.get("max_correlation") or rec.get("correlation")
            if rec.get("toxic_denominators"):
                explicit_denoms.extend(rec["toxic_denominators"])
        else:
            expr = getattr(rec, "expression", str(rec))
            corr_id = getattr(rec, "correlated_alpha_id", None) or getattr(
                rec, "target_alpha_id", None
            )
            max_corr = getattr(rec, "max_correlation", None) or getattr(
                rec, "correlation", None
            )
        if expr:
            expr_str = str(expr)
            if active_field_names:
                expr_str = sanitize_expression_tokens(expr_str, active_field_names)
            records.append(
                (
                    expr_str,
                    str(corr_id) if corr_id else None,
                    float(max_corr) if max_corr is not None else None,
                )
            )

    if active_field_names:
        explicit_denoms = [d for d in explicit_denoms if d in active_field_names]

    combined_denoms = sorted(set(explicit_denoms))

    if not records and not combined_denoms:
        return ""

    lines: list[str] = [
        "Known High Self-Correlation Directives (Server Feedback):",
        "The following structural patterns exhibited high self-correlation on the WQB server:",
    ]

    # Convert raw expressions into abstract structural patterns (NO raw formula strings to prevent Pink Elephant bias)
    seen_skeletons: set[str] = set()
    for expr, corr_id, max_corr in records[:3]:
        skeleton = extract_signal_structural_fingerprint(expr)
        seen_skeletons.add(skeleton)
        corr_target = corr_id or "WQB Alpha"
        if max_corr is not None:
            lines.append(
                f"- Saturated Pattern: '{skeleton}' (r={max_corr:.2f}, correlated with {corr_target})"
            )
        else:
            lines.append(
                f"- Saturated Pattern: '{skeleton}' (correlated with {corr_target})"
            )

    if len(records) > 3:
        remaining = len(records) - 3
        lines.append(
            f"- Note: {remaining} additional correlated expressions summarized above to prevent prompt saturation."
        )

    if combined_denoms:
        lines.append(
            f"- Saturated denominator tokens to avoid: {', '.join(combined_denoms)}"
        )

    # Prompt Integrity: ONLY render decorrelation directives header if there is actual content
    neg_rules: list[str] = []
    if combined_denoms:
        neg_rules.append(
            "Avoid reusing the explicitly detected saturated denominator tokens above; "
            "choose any other catalog-valid scaling approach independently."
        )
    # Filter out primitive 1-level and 2-level operators (AST depth < 3)
    compound_skeletons = extract_negative_patterns(seen_skeletons)
    if compound_skeletons:
        neg_rules.append(
            f"Decorrelate factor interactions and explore orthogonal structural topologies distinct from the saturated patterns: {', '.join(sorted(compound_skeletons))}."
        )
    elif seen_skeletons:
        neg_rules.append(
            "Decorrelate factor interactions and choose distinct parameter horizons to avoid high correlation with existing alphas."
        )

    if neg_rules:
        lines.append("DECORRELATION DIRECTIVES:")
        lines.extend(neg_rules)

    return "\n".join(lines)


def build_objective_hierarchy() -> str:
    """Return explicit objective hierarchy prioritizing hypothesis fidelity over exploratory diversity."""
    return (
        "OBJECTIVE HIERARCHY (Strict Priority Order):\n"
        "1. HYPOTHESIS FIDELITY: Every generated expression must directly embody the economic mechanism "
        "and empirical insight provided in the context.\n"
        "2. FASTEXPR VALIDITY: Expressions must strictly satisfy FASTEXPR syntax, operator arity bounds, "
        "and catalog field constraints.\n"
        "3. DECORRELATION: Strictly avoid prohibited structural skeletons, saturated denominators, and canonical traps.\n"
        "4. DIVERSITY: Explore mathematically distinct candidate variations across the batch WITHOUT deviating "
        "from the core economic mechanism."
    )


def build_abstract_operator_grammar_and_intuition() -> str:
    """Return abstract FASTEXPR grammar rules and economic intuition guidelines without sample formulas."""
    return (
        "FASTEXPR OPERATOR GRAMMAR & ECONOMIC INTUITION GUIDELINES:\n"
        "- Signal Grammar: Construct multi-factor signals by combining time-series transformations "
        "(trend, rolling statistics, momentum), cross-sectional normalization (ranking, group neutralization), "
        "and non-linear interactions across orthogonal economic dimensions.\n"
        "- Economic Intuition Dimensions:\n"
        "  * Quality & Profitability: Relate balance sheet health, operating margins, or capital return flows to firm scale.\n"
        "  * Value & Multiples: Compare fundamental earnings/cashflow flows against market pricing and enterprise scale.\n"
        "  * Momentum & Trend: Measure directional return velocity, moving average spreads, and cross-sectional acceleration.\n"
        "  * Volatility & Tail Risk: Exploit variance differentials, volatility skews, and market regime conditions.\n"
        "  * Liquidity & Microstructure: Analyze trading volume imbalances, turnover dynamics, and order-flow friction.\n"
        "- Parsimonious Composition: Build concise expressions (2 to 3 interacting components). Combine normalized terms additively "
        "or through bounded ratios rather than deep unconstrained polynomial products.\n"
        "- Cross-Sectional & Group Normalization: Normalize disparate fundamental, pricing, and risk terms cross-sectionally within industry or subindustry groups prior to combining or interacting them.\n"
        "- Temporal Smoothing & Neutralization: Apply temporal smoothing and cross-sectional group neutralization to maintain portfolio turnover within policy limits and prevent concentrated instrument weights.\n"
        "- Uniform Portfolio Weighting (Anti-Concentration): Ensure final signals have balanced cross-sectional distributions across small, mid, and large caps by applying cross-sectional ranking or peer-group neutralization across industry or subindustry classifications before temporal smoothing. Avoid dividing by unnormalized raw market variables directly; normalize denominator fields cross-sectionally or use bounded ratios."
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

    canonical_order = [
        "OPTION",
        "OPTIONS",
        "NEWS",
        "NEWS_SENTIMENT",
        "ANALYST",
        "ANALYST_ESTIMATES",
        "SOCIAL_MEDIA",
        "MODEL",
        "MICROSTRUCTURE_SHORT",
    ]
    ordered_alts = [c for c in canonical_order if c in alt_in_context]
    remaining_alts = sorted(alt_in_context - set(canonical_order))
    target_alts = ordered_alts[:4] if ordered_alts else remaining_alts

    return (
        f"CROSS-DATASET & EXPLORATION GUIDANCE: Diverse candidate signals may explore both deep single-domain "
        f"formulations ({core_desc}) and orthogonal cross-dataset combinations (e.g. {', '.join(target_alts)}) "
        f"leveraging catalog-resolved statistical operators, conditional filters, and moment estimators. "
        f"Formulate diverse signals across the batch exploring statistical moments, regressions, "
        f"non-linear transforms, and conditional triggers."
    )


def bound_excluded_expressions(
    excluded_expressions: Sequence[str] | None,
    limit: int = 50,
    hypothesis_id: str | None = None,
    experiments: Sequence[Any] | None = None,
) -> list[str]:
    """Limit excluded expressions in LLM prompt context to at most `limit` (default 50).

    Prioritizes recent expressions matching the active hypothesis scope/theme when experiments are available.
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
