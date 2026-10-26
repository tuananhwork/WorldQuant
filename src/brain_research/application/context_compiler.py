"""Context Compiler for Alpha Generation.

Compiles research evidence, semantic fields, operator contracts, and decorrelation
directives into compact, structured prompts for the Alpha Generation LLM without
context pollution or dangling sections.
"""

from __future__ import annotations

import html
import logging
import re
from collections.abc import Sequence
from typing import Any

from brain_research.application.context_compiler_scoring import (
    _SemanticFieldRetrievalScoring,
)
from brain_research.application.context_compiler_support import (
    CANONICAL_FUNDAMENTAL_FIELDS,
    _metric_stem,
    _universe_covers,
    is_field_incompatible_with_short_horizon,
)
from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.transformations import (
    extract_expression_skeleton,
)
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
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
        from brain_research.domain.catalog_inference import infer_field_frequency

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


class _SemanticFieldRetrieval(_SemanticFieldRetrievalScoring):
    """Method-object form of `retrieve_semantic_fields`: locals become attributes, phases become methods."""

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


def build_abstract_operator_grammar_and_intuition() -> str:
    """Return abstract FASTEXPR grammar guidance without sample formulas or archetypes."""
    return (
        "FASTEXPR GRAMMAR GUIDANCE:\n"
        "- Signals are built from time-series transformations, cross-sectional normalization and "
        "interactions; choose whichever the hypothesis mechanism implies.\n"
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
            f"CROSS-DATASET & EXPLORATION GUIDANCE: Formulate diverse signals across the batch within "
            f"{core_desc} using the allowed field catalog."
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
