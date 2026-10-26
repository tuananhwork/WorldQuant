"""Context compiler compression helpers split from context_compiler."""

from __future__ import annotations

import html
import logging
import re
from collections.abc import Sequence
from typing import Any

from brain_research.domain.models_research import ResearchClaim, ResearchPacket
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
