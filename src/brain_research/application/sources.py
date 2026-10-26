"""Academic and macro research source builders and parsers (ADR-218).

Pure data-driven source discovery without hardcoded taxonomies.
"""

from __future__ import annotations

import hashlib
import logging
import re
import urllib.parse
from collections.abc import Sequence

from brain_research.application.sources_evidence import (
    extract_source_evidence,
)

logger = logging.getLogger(__name__)

DEFAULT_ARXIV_QUERY: str = (
    "cat:q-fin.PM AND (alpha OR factor OR cross-sectional OR equity)"
)
DEFAULT_FRED_SERIES: list[str] = ["DTWEXBGS", "T10Y2Y", "VIXCLS"]
DEFAULT_DIVERSE_SOURCES: list[str] = [
    "https://www.sec.gov/news/pressreleases.rss",
    "https://www.nber.org/rss/new.xml",
    "https://quantpedia.com/feed/",
    "https://www.bankofengland.co.uk/rss/publications",
    "https://www.federalreserve.gov/feeds/press_all.xml",
]


def _clean_query_string(query: str) -> str:
    """Normalize query text for URL encoding while preserving boolean operators."""
    cleaned = re.sub(r"\s+", " ", query.strip())
    return urllib.parse.quote_plus(cleaned)


def compute_dynamic_arxiv_offset(
    run_id: str | None = None,
    historical_runs_count: int = 0,
    iteration_index: int | None = None,
    stride: int = 5,
) -> int:
    """Compute deterministic arXiv pagination offset from run identity and cycle count."""
    base_offset = 0
    if run_id:
        digest = hashlib.md5(run_id.encode("utf-8")).hexdigest()
        base_offset = (int(digest[:8], 16) % 20) * stride

    hist_offset = (historical_runs_count % 10) * stride
    iter_offset = ((iteration_index or 0) % 15) * stride
    return base_offset + hist_offset + iter_offset


_QUERY_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "are",
        "was",
        "were",
        "been",
        "being",
        "have",
        "has",
        "had",
        "does",
        "did",
        "doing",
        "would",
        "should",
        "could",
        "ought",
        "than",
        "then",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "all",
        "any",
        "both",
        "each",
        "few",
        "more",
        "most",
        "other",
        "some",
        "such",
        "only",
        "own",
        "same",
        "so",
        "too",
        "very",
        "can",
        "will",
        "just",
        "dont",
        "should",
        "now",
        "alpha",
        "factor",
        "signal",
        "strategy",
        "using",
        "used",
        "based",
        "high",
        "low",
    }
)


def _arxiv_query(
    dynamic_keywords: Sequence[str] | None, hypothesis: str | None, topic: str | None
) -> str:
    """Pick the arXiv quantitative query from keywords, then hypothesis, then topic."""
    # 1. Determine arXiv quantitative query dynamically from keywords / hypothesis / topic
    if dynamic_keywords:
        kw_terms = " OR ".join(
            f'"{kw}"' if " " in kw else kw for kw in dynamic_keywords
        )
        arxiv_q = f"cat:q-fin.PM AND ({kw_terms})"
    elif hypothesis:
        normalized_hypothesis = hypothesis.lower()
        words = re.findall(r"\b[a-zA-Z]{3,}\b", normalized_hypothesis)
        stopwords = _QUERY_STOPWORDS
        filtered_kw = [w for w in words if w not in stopwords]
        if filtered_kw:
            unique_kw = list(dict.fromkeys(filtered_kw))[:5]
            kw_str = " OR ".join(unique_kw)
            arxiv_q = f"cat:q-fin.PM AND ({kw_str})"
        else:
            arxiv_q = DEFAULT_ARXIV_QUERY
    elif topic:
        topic_clean = str(topic).lower().replace("_", " ")
        arxiv_q = f"cat:q-fin.PM AND ({topic_clean})"
    else:
        arxiv_q = DEFAULT_ARXIV_QUERY
    return arxiv_q


def _append_topical_provider(
    sources: list[str],
    topic: str | None,
    normalized_allowed: set[str],
    effective_start: int,
) -> None:
    """Append one allowed secondary provider chosen from the topic, else rotated by offset."""
    candidate_providers = [
        u
        for u in DEFAULT_DIVERSE_SOURCES
        if not normalized_allowed
        or (urllib.parse.urlparse(u).hostname or "").lower().rstrip(".")
        in normalized_allowed
    ]
    if candidate_providers:
        topic_lower = str(topic or "").lower()
        if any(
            k in topic_lower for k in ("valuation", "fundamental", "accounting", "10-k")
        ):
            sec_urls = [u for u in candidate_providers if "sec.gov" in u]
            if sec_urls and sec_urls[0] not in sources:
                sources.append(sec_urls[0])
        elif any(
            k in topic_lower for k in ("macro", "yield", "rate", "fed", "central")
        ):
            macro_urls = [u for u in candidate_providers if "bankofengland" in u] + [
                u for u in candidate_providers if "federalreserve" in u or "nber" in u
            ]
            if macro_urls and macro_urls[0] not in sources:
                sources.append(macro_urls[0])
        elif any(k in topic_lower for k in ("volatility", "risk")):
            fed_urls = [u for u in candidate_providers if "federalreserve" in u]
            if fed_urls and fed_urls[0] not in sources:
                sources.append(fed_urls[0])
        else:
            provider_idx = (effective_start // 3) % len(candidate_providers)
            chosen_provider_url = candidate_providers[provider_idx]
            if chosen_provider_url not in sources:
                sources.append(chosen_provider_url)


def build_research_sources(
    topic: str | None = None,
    hypothesis: str | None = None,
    *,
    allowed_hosts: set[str] | list[str] | None = None,
    start: int = 0,
    start_index: int | None = None,
    iteration_index: int | None = None,
    run_id: str | None = None,
    historical_runs_count: int = 0,
    max_results: int = 5,
    rejection_reasons: list[str] | None = None,
    dynamic_keywords: list[str] | None = None,
) -> list[str]:
    """Build dynamic source URIs for arXiv, FRED, and financial feeds based on free-form research topic."""
    normalized_allowed: set[str] = (
        {
            h.strip().lower().rstrip(".")
            for h in allowed_hosts
            if h and isinstance(h, str)
        }
        if allowed_hosts
        else set()
    )

    if start_index is not None and start_index >= 0:
        effective_start = max(0, int(start_index))
    elif run_id is not None or historical_runs_count > 0 or iteration_index is not None:
        effective_start = compute_dynamic_arxiv_offset(
            run_id=run_id,
            historical_runs_count=historical_runs_count,
            iteration_index=iteration_index,
        )
    elif start > 0:
        effective_start = max(0, int(start))
    else:
        effective_start = 0

    sources: list[str] = []

    # 1. Determine arXiv quantitative query dynamically from keywords / hypothesis / topic
    arxiv_q = _arxiv_query(dynamic_keywords, hypothesis, topic)

    arxiv_url = (
        f"https://export.arxiv.org/api/query?search_query={_clean_query_string(arxiv_q)}"
        f"&start={effective_start}&max_results={max_results}&sortBy=submittedDate&sortOrder=descending"
    )

    if not normalized_allowed or "export.arxiv.org" in normalized_allowed:
        sources.append(arxiv_url)

    # 2. Determine FRED Macro Series or Secondary Academic Source
    has_macro_rejection = bool(
        rejection_reasons
        and any(
            "macro" in str(r).lower() or "t10y2y" in str(r).lower()
            for r in rejection_reasons
        )
    )
    if (
        not normalized_allowed or "fred.stlouisfed.org" in normalized_allowed
    ) and not has_macro_rejection:
        series_idx = (effective_start // 3) % len(DEFAULT_FRED_SERIES)
        chosen_series = DEFAULT_FRED_SERIES[series_idx]
        sources.append(
            f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={chosen_series}"
        )
    elif not normalized_allowed or "export.arxiv.org" in normalized_allowed:
        secondary_query = "cat:q-fin.TR AND (liquidity OR microstructure OR order_flow)"
        sources.append(
            f"https://export.arxiv.org/api/query?search_query={_clean_query_string(secondary_query)}"
            f"&start={effective_start}&max_results={max_results}&sortBy=submittedDate&sortOrder=descending"
        )

    # 3. Diverse secondary news and economic release sources
    _append_topical_provider(sources, topic, normalized_allowed, effective_start)

    return sources


# Backward-compatible alias
extract_thematic_evidence = extract_source_evidence
