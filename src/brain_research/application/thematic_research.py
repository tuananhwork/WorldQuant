"""Thematic Quantitative Research Providers & Parsers.

Provides structured academic research, fundamental filings, and macroeconomic
indicators tailored to quantitative factor themes and hypotheses.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from brain_research.domain.cartography import FactorTheme
from brain_research.domain.models import (
    ExpectedDirection,
    Horizon,
    HorizonUnit,
    ResearchHypothesisPayload,
)

logger = logging.getLogger(__name__)

# Mapping from FactorTheme to arXiv quantitative finance queries
THEME_ARXIV_QUERIES: dict[FactorTheme, str] = {
    FactorTheme.PRICE_MOMENTUM_REVERSAL: 'cat:q-fin.PM AND (momentum OR reversal OR "trend following")',
    FactorTheme.VOLUME_LIQUIDITY: 'cat:q-fin.TR AND (liquidity OR "order flow" OR microstructure)',
    FactorTheme.FUNDAMENTAL_VALUATION: 'cat:q-fin.PM AND (valuation OR "earnings quality" OR "book to market" OR "free cash flow" OR "enterprise value")',
    FactorTheme.QUALITY_PROFITABILITY: 'cat:q-fin.PM AND (profitability OR "capital expenditure" OR roic OR "accruals anomaly" OR "operating leverage")',
    FactorTheme.ANALYST_SENTIMENT: 'cat:q-fin.PM AND (sentiment OR "analyst recommendation" OR "target price" OR "earnings surprise")',
    FactorTheme.VOLATILITY_RISK: 'cat:q-fin.RM AND (volatility OR skewness OR "tail risk")',
    FactorTheme.MACRO_CROSS_ASSET: 'cat:q-fin.PM AND (macro OR "yield curve" OR inflation)',
}

THEME_ARXIV_QUERIES_ROTATION: dict[FactorTheme, list[str]] = {
    FactorTheme.PRICE_MOMENTUM_REVERSAL: [
        'cat:q-fin.PM AND (momentum OR reversal OR "trend following")',
        'cat:q-fin.PM AND ("cross-sectional momentum" OR "time series momentum" OR "residual momentum")',
        'cat:q-fin.PM AND ("short-term reversal" OR "medium-term momentum" OR "moving average cross")',
    ],
    FactorTheme.VOLUME_LIQUIDITY: [
        'cat:q-fin.TR AND (liquidity OR "order flow" OR microstructure)',
        'cat:q-fin.TR AND ("volume anomaly" OR "illiquidity premium" OR "bid-ask spread")',
        'cat:q-fin.TR AND ("turnover anomaly" OR "short interest" OR "borrow fee")',
    ],
    FactorTheme.FUNDAMENTAL_VALUATION: [
        'cat:q-fin.PM AND (valuation OR "earnings quality" OR "book to market" OR "free cash flow" OR "enterprise value")',
        'cat:q-fin.PM AND ("book to price" OR "sales to price" OR "cash flow yield" OR "dividend yield")',
        'cat:q-fin.PM AND ("asset growth" OR "working capital" OR "earnings yield" OR "ebitda to ev")',
    ],
    FactorTheme.QUALITY_PROFITABILITY: [
        'cat:q-fin.PM AND (profitability OR "capital expenditure" OR roic OR "accruals anomaly" OR "operating leverage")',
        'cat:q-fin.PM AND ("gross profitability" OR "return on equity" OR "return on assets" OR "capital efficiency")',
        'cat:q-fin.PM AND ("operating margin" OR "cash flow quality" OR "payout ratio" OR "leverage ratio")',
    ],
    FactorTheme.ANALYST_SENTIMENT: [
        'cat:q-fin.PM AND (sentiment OR "analyst recommendation" OR "target price" OR "earnings surprise")',
        'cat:q-fin.PM AND ("forecast dispersion" OR "earnings revision" OR "analyst disagreement" OR "recommendation change")',
        'cat:q-fin.PM AND ("earnings announcement" OR "post-earnings announcement drift" OR "PEAD" OR "revenue surprise")',
    ],
    FactorTheme.VOLATILITY_RISK: [
        'cat:q-fin.RM AND (volatility OR skewness OR "tail risk")',
        'cat:q-fin.RM AND ("idiosyncratic volatility" OR "volatility risk premium" OR "downside risk")',
        'cat:q-fin.RM AND ("realized volatility" OR "implied volatility" OR "var risk")',
    ],
    FactorTheme.MACRO_CROSS_ASSET: [
        'cat:q-fin.PM AND (macro OR "yield curve" OR inflation)',
        'cat:q-fin.PM AND ("cross-asset momentum" OR "interest rate risk" OR "exchange rate")',
        'cat:q-fin.PM AND ("macroeconomic surprise" OR "monetary policy" OR "credit spread")',
    ],
}

# Mapping from FactorTheme to FRED macro series
THEME_FRED_SERIES: dict[FactorTheme, list[str]] = {
    FactorTheme.PRICE_MOMENTUM_REVERSAL: [
        "DTWEXBGS",
        "BAMLH0A0HYM2",
        "VIXCLS",
        "T10Y2Y",
    ],
    FactorTheme.VOLUME_LIQUIDITY: [
        "RRPONTSYD",
        "COMPAPER",
        "TEDRATE",
        "WALCL",
        "VIXCLS",
    ],
    FactorTheme.FUNDAMENTAL_VALUATION: [
        "BAMLH0A0HYM2",
        "BAA10Y",
        "ISRATIO",
        "CP",
        "T10Y2Y",
    ],
    FactorTheme.QUALITY_PROFITABILITY: [
        "A939RX0Q048SBEA",
        "A068RC1Q027SBEA",
        "CP",
        "PCE",
        "T10Y2Y",
    ],
    FactorTheme.ANALYST_SENTIMENT: ["UMCSENT", "PPIACO", "M2SL", "BUSLOANS", "T10Y2Y"],
    FactorTheme.VOLATILITY_RISK: ["VIXCLS", "VXNCLS", "OVXCLS", "GVZCLS", "T10Y2Y"],
    FactorTheme.MACRO_CROSS_ASSET: [
        "T10Y2Y",
        "T10Y3M",
        "FEDFUNDS",
        "CPIAUCSL",
        "DGS10",
    ],
}

# Diverse research providers per FactorTheme (NBER, SEC, BoE, Quantpedia, Fed, ECB, EIA, World Bank)
THEME_DIVERSE_SOURCES: dict[FactorTheme, list[str]] = {
    FactorTheme.FUNDAMENTAL_VALUATION: [
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=10-K&company=&dateb=&owner=include&count=40&output=atom",
        "https://www.nber.org/rss/new.xml",
        "https://quantpedia.com/feed/",
    ],
    FactorTheme.QUALITY_PROFITABILITY: [
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=10-K&company=&dateb=&owner=include&count=40&output=atom",
        "https://www.nber.org/rss/new.xml",
        "https://quantpedia.com/feed/",
    ],
    FactorTheme.ANALYST_SENTIMENT: [
        "https://quantpedia.com/feed/",
        "https://www.nber.org/rss/new.xml",
    ],
    FactorTheme.PRICE_MOMENTUM_REVERSAL: [
        "https://quantpedia.com/feed/",
        "https://www.nber.org/rss/new.xml",
    ],
    FactorTheme.VOLUME_LIQUIDITY: [
        "https://quantpedia.com/feed/",
        "https://www.bankofengland.co.uk/rss/publications",
    ],
    FactorTheme.VOLATILITY_RISK: [
        "https://www.bankofengland.co.uk/rss/publications",
        "https://www.federalreserve.gov/feeds/press_all.xml",
        "https://www.ecb.europa.eu/rss/press.html",
    ],
    FactorTheme.MACRO_CROSS_ASSET: [
        "https://www.bankofengland.co.uk/rss/publications",
        "https://www.federalreserve.gov/feeds/press_all.xml",
        "https://www.ecb.europa.eu/rss/press.html",
        "https://www.eia.gov/rss/todayinenergy.xml",
        "https://api.worldbank.org/v2/country/USA/indicator/NY.GDP.MKTP.KD.ZG?format=json&per_page=5",
    ],
}


def _clean_query_string(query: str) -> str:
    """Format query for arXiv API URL encoding without destructive escaping."""
    return urllib.parse.quote_plus(query, safe=":+()")


def compute_dynamic_arxiv_offset(
    run_id: str | None = None,
    historical_runs_count: int = 0,
    iteration_index: int | None = None,
) -> int:
    """Compute dynamic arXiv start index preventing 24h cache lock-in."""
    seed_int = 0
    if run_id:
        seed_int = int(hashlib.md5(run_id.encode("utf-8")).hexdigest()[:4], 16)
    iter_offset = int(iteration_index or 0) * 3
    base_offset = (historical_runs_count * 3) % 45
    hash_offset = ((seed_int % 15) * 3) if seed_int else 0
    raw_offset = (hash_offset + base_offset + iter_offset) % 50
    if (
        run_id
        or historical_runs_count > 0
        or (iteration_index is not None and iteration_index > 0)
    ) and raw_offset == 0:
        raw_offset = 3
    return raw_offset


def build_thematic_sources(
    theme: FactorTheme | str | None,
    hypothesis: str | None = None,
    allowed_hosts: Iterable[str] | None = None,
    start: int = 0,
    start_index: int | None = None,
    iteration_index: int | None = None,
    max_results: int = 3,
    rejection_reasons: Iterable[str] | None = None,
    custom_queries: dict[Any, str] | None = None,
    dynamic_keywords: list[str] | None = None,
    run_id: str | None = None,
    historical_runs_count: int = 0,
) -> list[str]:
    """Build structured query URIs tailored to the factor theme or hypothesis with dynamic pagination."""
    th_enum: FactorTheme | None = None
    if isinstance(theme, FactorTheme):
        th_enum = theme
    elif isinstance(theme, str):
        try:
            th_enum = FactorTheme(theme)
        except ValueError:
            th_enum = None

    normalized_allowed = {
        h.lower().rstrip(".")
        for h in (allowed_hosts or [])
        if isinstance(h, str) and h.strip()
    }

    # Dynamic pagination: 0 <= start <= 200 with dynamic offset (supports explicit start_index offset or dynamic run context)
    if start_index is not None:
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

    # 1. Determine arXiv quantitative query (supports flexible dynamic paper keyword mapping & rotation)
    if custom_queries and theme and theme in custom_queries:
        arxiv_q = custom_queries[theme]
    elif custom_queries and th_enum and th_enum in custom_queries:
        arxiv_q = custom_queries[th_enum]
    elif dynamic_keywords:
        # ADR-201: Prioritize dynamic datafield & concept keywords over static rotation
        kw_terms = " OR ".join(
            f'"{kw}"' if " " in kw else kw for kw in dynamic_keywords
        )
        arxiv_q = f"cat:q-fin.PM AND ({kw_terms})"
    elif th_enum and th_enum in THEME_ARXIV_QUERIES_ROTATION:
        rot_list = THEME_ARXIV_QUERIES_ROTATION[th_enum]
        query_idx = (
            effective_start // 3
            + int(iteration_index or 0)
            + (int(start_index) // 20 if start_index else 0)
        ) % len(rot_list)
        arxiv_q = rot_list[query_idx]
    elif th_enum and th_enum in THEME_ARXIV_QUERIES:
        arxiv_q = THEME_ARXIV_QUERIES[th_enum]
    elif hypothesis:
        normalized_hypothesis = hypothesis.lower()
        for cand_th in FactorTheme:
            th_kw = cand_th.value.lower().split("_")
            if any(k in normalized_hypothesis for k in th_kw if len(k) > 3):
                th_enum = cand_th
                break
        words = re.findall(r"\b[a-zA-Z]{3,}\b", normalized_hypothesis)
        stopwords = {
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
        filtered_kw = [w for w in words if w not in stopwords]
        if filtered_kw:
            unique_kw = list(dict.fromkeys(filtered_kw))[:5]
            kw_str = " OR ".join(unique_kw)
            arxiv_q = f"cat:q-fin.PM AND ({kw_str})"
        else:
            arxiv_q = "cat:q-fin.PM AND (alpha OR factor OR cross-sectional)"
    else:
        arxiv_q = "cat:q-fin.PM AND (alpha OR factor OR cross-sectional)"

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
        fred_series = THEME_FRED_SERIES.get(
            th_enum, ["DTWEXBGS", "T10Y2Y"]
        ) if th_enum else ["DTWEXBGS", "T10Y2Y"]
        series_idx = (effective_start // 3) % len(fred_series)
        chosen_series = fred_series[series_idx]
        sources.append(
            f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={chosen_series}"
        )
    elif not normalized_allowed or "export.arxiv.org" in normalized_allowed:
        # Add a second academic query from a distinct category for diversity when macro is rejected
        secondary_theme = (
            FactorTheme.VOLUME_LIQUIDITY
            if th_enum != FactorTheme.VOLUME_LIQUIDITY
            else FactorTheme.VOLATILITY_RISK
        )
        secondary_query = THEME_ARXIV_QUERIES[secondary_theme]
        sources.append(
            "https://export.arxiv.org/api/query?search_query="
            f"{_clean_query_string(secondary_query)}&start={effective_start}&max_results={max_results}"
            "&sortBy=submittedDate&sortOrder=descending"
        )

    # 3. Add diverse research provider source (NBER, SEC, BoE, Quantpedia, Fed, ECB, EIA, World Bank)
    candidate_providers = (
        THEME_DIVERSE_SOURCES.get(th_enum)
        if th_enum and th_enum in THEME_DIVERSE_SOURCES
        else ["https://www.nber.org/rss/new.xml", "https://quantpedia.com/feed/"]
    )
    if candidate_providers:
        provider_idx = (effective_start // 3) % len(candidate_providers)
        chosen_provider_url = candidate_providers[provider_idx]
        provider_host = (
            (urllib.parse.urlparse(chosen_provider_url).hostname or "")
            .lower()
            .rstrip(".")
        )
        if not normalized_allowed or provider_host in normalized_allowed:
            if chosen_provider_url not in sources:
                sources.append(chosen_provider_url)

    return sources


def parse_arxiv_atom(xml_text: str) -> list[dict[str, Any]]:
    """Parse arXiv Atom XML response into structured academic paper records."""
    papers: list[dict[str, Any]] = []
    if not xml_text or "<feed" not in xml_text:
        return papers

    try:
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", ns):
            title_node = entry.find("atom:title", ns)
            summary_node = entry.find("atom:summary", ns)
            published_node = entry.find("atom:published", ns)
            id_node = entry.find("atom:id", ns)

            title = (
                " ".join(title_node.text.split())
                if title_node is not None and title_node.text
                else ""
            )
            summary = (
                " ".join(summary_node.text.split())
                if summary_node is not None and summary_node.text
                else ""
            )
            published = (
                published_node.text.strip()
                if published_node is not None and published_node.text
                else ""
            )
            link = id_node.text.strip() if id_node is not None and id_node.text else ""
            categories = [
                c.attrib.get("term", "")
                for c in entry.findall("atom:category", ns)
                if c.attrib.get("term")
            ]

            if title:
                papers.append(
                    {
                        "title": title,
                        "summary": summary,
                        "published": published,
                        "link": link,
                        "categories": categories,
                    }
                )
    except Exception as exc:
        logger.warning("Failed to parse arXiv Atom XML: %s", exc)

    return papers


def parse_rss_feed(xml_text: str) -> list[dict[str, Any]]:
    """Parse RSS 2.0 feed response into structured paper/article records."""
    papers: list[dict[str, Any]] = []
    if not xml_text or ("<rss" not in xml_text and "<channel" not in xml_text):
        return papers

    try:
        root = ET.fromstring(xml_text)
        items = root.findall(".//item")
        for item in items:
            title_node = item.find("title")
            link_node = item.find("link")
            desc_node = item.find("{http://purl.org/rss/1.0/modules/content/}encoded")
            if desc_node is None:
                desc_node = item.find("description")
            pub_node = item.find("pubDate")

            title = (
                " ".join(title_node.text.split())
                if title_node is not None and title_node.text
                else ""
            )
            link = (
                link_node.text.strip()
                if link_node is not None and link_node.text
                else ""
            )
            raw_desc = (
                desc_node.text.strip()
                if desc_node is not None and desc_node.text
                else ""
            )
            summary = re.sub("<[^<]+?>", "", raw_desc).strip()
            published = (
                pub_node.text.strip() if pub_node is not None and pub_node.text else ""
            )

            if title:
                papers.append(
                    {
                        "title": title,
                        "summary": summary,
                        "published": published,
                        "link": link,
                        "categories": ["research-publication"],
                    }
                )
    except Exception as exc:
        logger.warning("Failed to parse RSS 2.0 XML: %s", exc)

    return papers


def parse_sec_atom(xml_text: str) -> list[dict[str, Any]]:
    """Parse SEC EDGAR Atom response into structured filing records."""
    filings: list[dict[str, Any]] = []
    if not xml_text or "<feed" not in xml_text:
        return filings

    try:
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall("atom:entry", ns):
            title_node = entry.find("atom:title", ns)
            summary_node = entry.find("atom:summary", ns)
            updated_node = entry.find("atom:updated", ns)
            link_node = entry.find("atom:link", ns)

            title = (
                " ".join(title_node.text.split())
                if title_node is not None and title_node.text
                else ""
            )
            summary = (
                " ".join(summary_node.text.split())
                if summary_node is not None and summary_node.text
                else ""
            )
            updated = (
                updated_node.text.strip()
                if updated_node is not None and updated_node.text
                else ""
            )
            link = link_node.attrib.get("href", "") if link_node is not None else ""

            if title:
                filings.append(
                    {
                        "title": title,
                        "summary": summary,
                        "published": updated,
                        "link": link,
                        "categories": ["sec-corporate-filing"],
                    }
                )
    except Exception as exc:
        logger.warning("Failed to parse SEC EDGAR Atom XML: %s", exc)

    return filings


def fetch_arxiv_papers(
    theme: FactorTheme | str | None = None,
    hypothesis: str | None = None,
    start: int = 0,
    start_index: int | None = None,
    iteration_index: int | None = None,
    max_results: int = 5,
    seen_titles: Iterable[str] | None = None,
    seen_ids: Iterable[str] | None = None,
    xml_text: str | None = None,
    timeout_seconds: float = 10.0,
    custom_queries: dict[Any, str] | None = None,
    dynamic_keywords: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch and parse arXiv papers with dynamic pagination and deduplication against seen titles/IDs."""
    if xml_text is not None:
        if not xml_text or "Rate exceeded" in xml_text or "<feed" not in xml_text:
            logger.warning(
                "arXiv response indicates rate limit or invalid Atom feed: %s",
                (xml_text or "")[:200],
            )
            return []
        raw_papers = parse_arxiv_atom(xml_text)
    else:
        sources = build_thematic_sources(
            theme=theme,
            hypothesis=hypothesis,
            start=start,
            start_index=start_index,
            iteration_index=iteration_index,
            max_results=max_results,
            custom_queries=custom_queries,
            dynamic_keywords=dynamic_keywords,
        )
        arxiv_uris = [s for s in sources if "export.arxiv.org" in s]
        if not arxiv_uris:
            return []
        url = arxiv_uris[0]
        try:
            import httpx

            with httpx.Client(
                timeout=timeout_seconds,
                follow_redirects=True,
                headers={
                    "User-Agent": "WorldQuantBrainResearch/0.1 (research@worldquantbrain.com)"
                },
            ) as client:
                resp = client.get(url)
                resp.raise_for_status()
                text = resp.text
                if "Rate exceeded" in text or "<feed" not in text:
                    logger.warning(
                        "arXiv rate limit or invalid Atom response from %s: %s",
                        url,
                        text[:200],
                    )
                    return []
                raw_papers = parse_arxiv_atom(text)
        except Exception as exc:
            logger.warning("Failed to fetch arXiv papers from %s: %s", url, exc)
            return []

    if not raw_papers:
        return []

    seen_titles_norm = (
        {t.strip().lower() for t in seen_titles if isinstance(t, str)}
        if seen_titles
        else set()
    )
    seen_ids_norm = (
        {i.strip().lower() for i in seen_ids if isinstance(i, str)}
        if seen_ids
        else set()
    )

    if not seen_titles_norm and not seen_ids_norm:
        return raw_papers

    filtered = [
        p
        for p in raw_papers
        if p.get("title", "").strip().lower() not in seen_titles_norm
        and p.get("link", "").strip().lower() not in seen_ids_norm
    ]
    return filtered


def fetch_thematic_papers(
    theme: FactorTheme | str | None = None,
    hypothesis: str | None = None,
    start: int = 0,
    start_index: int | None = None,
    iteration_index: int | None = None,
    max_results: int = 5,
    seen_titles: Iterable[str] | None = None,
    seen_ids: Iterable[str] | None = None,
    xml_text: str | None = None,
    timeout_seconds: float = 10.0,
    custom_queries: dict[Any, str] | None = None,
    dynamic_keywords: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch thematic papers via arXiv Atom API."""
    return fetch_arxiv_papers(
        theme=theme,
        hypothesis=hypothesis,
        start=start,
        start_index=start_index,
        iteration_index=iteration_index,
        max_results=max_results,
        seen_titles=seen_titles,
        seen_ids=seen_ids,
        xml_text=xml_text,
        timeout_seconds=timeout_seconds,
        custom_queries=custom_queries,
        dynamic_keywords=dynamic_keywords,
    )


def parse_fred_csv(csv_text: str, series_id: str = "") -> dict[str, Any]:
    """Parse FRED CSV series into latest macro observation and regime insight."""
    lines = [line.strip() for line in csv_text.splitlines() if line.strip()]
    if not lines or len(lines) < 2:
        return {
            "series_id": series_id,
            "latest_date": "",
            "latest_value": None,
            "regime": "No data",
        }

    header = lines[0].split(",")
    inferred_sid = series_id or (header[1] if len(header) > 1 else "MACRO")

    latest_date = ""
    latest_val: float | None = None
    for line in reversed(lines[1:]):
        parts = line.split(",")
        if len(parts) >= 2:
            date_str, val_str = parts[0].strip(), parts[1].strip()
            if val_str and val_str != ".":
                try:
                    latest_val = float(val_str)
                    latest_date = date_str
                    break
                except ValueError:
                    continue

    regime = "Neutral"
    if latest_val is not None:
        if inferred_sid == "T10Y2Y":
            regime = (
                "Normal slope / Low recession risk"
                if latest_val >= 0
                else "Inverted yield curve / High recession risk"
            )
        elif inferred_sid == "VIXCLS":
            regime = (
                "High market volatility / Stress"
                if latest_val > 25
                else "Low-to-moderate market volatility"
            )
        else:
            regime = f"Latest observation: {latest_val}"

    return {
        "series_id": inferred_sid,
        "latest_date": latest_date,
        "latest_value": latest_val,
        "regime": regime,
    }


def parse_sec_facts(json_text: str) -> dict[str, Any]:
    """Parse SEC EDGAR company facts or concept JSON into fundamental accounting metrics with Point-in-Time filing dates."""
    try:
        data = json.loads(json_text)
        entity_name = data.get("entityName", "Unknown Entity")
        tag = data.get("tag", "Financial Metric")

        # Case 1: Company Concept API shape
        if "units" in data and isinstance(data["units"], dict):
            units_dict = data["units"]
            usd_list = units_dict.get("USD", [])
            recent_val = None
            recent_fy = None
            recent_filed = None
            for u in reversed(usd_list):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    recent_val = u["val"]
                    recent_fy = u.get("fy")
                    recent_filed = u.get("filed") or (
                        u.get("acceptanceDateTime", "")[:10]
                        if u.get("acceptanceDateTime")
                        else None
                    )
                    break
            return {
                "entity_name": entity_name,
                "tag": tag,
                "val": recent_val,
                "fy": recent_fy,
                "filed": recent_filed,
                "revenues": recent_val,
                "net_income": None,
            }

        # Case 2: Full Company Facts shape
        us_gaap = data.get("facts", {}).get("us-gaap", {})
        rev_val = None
        recent_filed = None
        rev_key = (
            "Revenues"
            if "Revenues" in us_gaap
            else "RevenueFromContractWithCustomerExcludingAssessedTax"
        )
        if rev_key in us_gaap:
            units = us_gaap[rev_key].get("units", {}).get("USD", [])
            for u in reversed(units):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    rev_val = u["val"]
                    recent_filed = u.get("filed") or (
                        u.get("acceptanceDateTime", "")[:10]
                        if u.get("acceptanceDateTime")
                        else None
                    )
                    break

        net_val = None
        if "NetIncomeLoss" in us_gaap:
            units = us_gaap["NetIncomeLoss"].get("units", {}).get("USD", [])
            for u in reversed(units):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    net_val = u["val"]
                    if not recent_filed:
                        recent_filed = u.get("filed") or (
                            u.get("acceptanceDateTime", "")[:10]
                            if u.get("acceptanceDateTime")
                            else None
                        )
                    break

        return {
            "entity_name": entity_name,
            "tag": "Revenues/NetIncome",
            "val": rev_val or net_val,
            "revenues": rev_val,
            "net_income": net_val,
            "filed": recent_filed,
        }
    except Exception as exc:
        logger.warning("Failed to parse SEC facts JSON: %s", exc)
        return {
            "entity_name": "Unknown",
            "tag": "Unknown",
            "val": None,
            "revenues": None,
            "net_income": None,
            "filed": None,
        }


def extract_thematic_evidence(
    text: str,
    uri: str = "",
    seen_titles: Iterable[str] | None = None,
    seen_ids: Iterable[str] | None = None,
) -> tuple[str, set[str], datetime | None]:
    """Extract structured evidence and publication date without fake FASTEXPR extraction."""
    patterns: set[str] = set()
    pub_date: datetime | None = None

    seen_titles_norm = {
        t.strip().lower()
        for t in (seen_titles or [])
        if isinstance(t, str) and t.strip()
    }
    seen_ids_norm = {
        i.strip().lower() for i in (seen_ids or []) if isinstance(i, str) and i.strip()
    }

    def _is_paper_seen(title: str, pid: str = "", plink: str = "") -> bool:
        t_norm = title.strip().lower()
        id_norm = pid.strip().lower()
        link_norm = plink.strip().lower()
        if t_norm and t_norm in seen_titles_norm:
            return True
        if id_norm and id_norm in seen_ids_norm:
            return True
        if link_norm and link_norm in seen_ids_norm:
            return True
        if t_norm and seen_titles_norm:
            for st in seen_titles_norm:
                if len(st) >= 20 and (t_norm.startswith(st) or st in t_norm):
                    return True
        return False

    # Check 1: arXiv Atom XML
    if (
        "<feed" in text
        and "<entry" in text
        and not ("edgar" in uri.lower() or "sec.gov" in uri.lower())
    ):
        papers = parse_arxiv_atom(text)
        if papers:
            fresh_papers = [
                p
                for p in papers
                if not _is_paper_seen(
                    p.get("title", ""), p.get("id", ""), p.get("link", "")
                )
            ]
            candidate_papers = (
                fresh_papers if (seen_titles_norm or seen_ids_norm) else papers
            )
            if candidate_papers:
                lines: list[str] = ["[Academic Quantitative Research via arXiv]"]
                for i, p in enumerate(candidate_papers[:3]):
                    cats = ", ".join(p.get("categories", []))
                    paper_title = p.get("title", "")
                    lines.append(
                        f"- Paper {i + 1}: '{paper_title}' (Categories: {cats})"
                    )
                    if p.get("published"):
                        lines.append(f"  Published: {p['published']}")
                        if pub_date is None:
                            try:
                                # arXiv format: 2023-08-22T09:15:43Z
                                pub_date = datetime.fromisoformat(
                                    p["published"].replace("Z", "+00:00")
                                )
                            except Exception:
                                pass
                    lines.append(f"  Abstract: {p.get('summary', '')[:1500]}")

                return "\n".join(lines), patterns, pub_date
            return "", patterns, None

    # Check 2: FRED CSV Series
    if "observation_date" in text:
        # Extract series ID from uri or header
        sid = ""
        if "id=" in uri:
            sid = uri.split("id=")[-1].split("&")[0]
        macro = parse_fred_csv(text, series_id=sid)
        if macro.get("latest_value") is not None:
            if macro.get("latest_date"):
                try:
                    pub_date = datetime.fromisoformat(macro["latest_date"]).replace(
                        tzinfo=timezone.utc
                    )
                except Exception:
                    pass
            macro_text = (
                f"[FRED Macroeconomic Data] Series: {macro['series_id']} | "
                f"As-of: {macro['latest_date']} | Latest Value: {macro['latest_value']} | "
                f"Market Regime Insight: {macro['regime']}"
            )
            return macro_text, patterns, pub_date

    # Check 3: SEC Company Facts or Concepts JSON
    if ('"tag"' in text and '"units"' in text) or (
        '"facts"' in text and '"us-gaap"' in text
    ):
        facts = parse_sec_facts(text)
        if facts.get("entity_name") and facts.get("val") is not None:
            if facts.get("filed"):
                try:
                    pub_date = datetime.fromisoformat(facts["filed"]).replace(
                        tzinfo=timezone.utc
                    )
                except Exception:
                    pass
            filed_info = f" | Filed: {facts['filed']}" if facts.get("filed") else ""
            sec_text = (
                f"[SEC EDGAR Fundamental Filings] Entity: {facts['entity_name']} | "
                f"Metric: {facts.get('tag')} | "
                f"Recent Value: {facts.get('val'):,} USD{filed_info}"
            )
            return sec_text, patterns, pub_date

    # Check 4: SEC EDGAR 10-K Atom Feed
    if "<feed" in text and (
        "edgar" in uri.lower() or "sec.gov" in uri.lower() or "10-k" in text.lower()
    ):
        filings = parse_sec_atom(text)
        if filings:
            fresh_filings = [
                f
                for f in filings
                if not _is_paper_seen(
                    f.get("title", ""), f.get("id", ""), f.get("link", "")
                )
            ]
            candidate_filings = (
                fresh_filings if (seen_titles_norm or seen_ids_norm) else filings
            )
            if candidate_filings:
                sec_lines = ["[SEC EDGAR Corporate Filings (10-K)]"]
                for i, f in enumerate(candidate_filings[:3]):
                    sec_lines.append(f"- Filing {i + 1}: '{f['title']}'")
                    if f.get("published"):
                        sec_lines.append(f"  Filed: {f['published']}")
                        if pub_date is None:
                            try:
                                pub_date = datetime.fromisoformat(
                                    f["published"].replace("Z", "+00:00")
                                )
                            except Exception:
                                pass
                    sec_lines.append(f"  Summary: {f['summary'][:1000]}")
                return "\n".join(sec_lines), patterns, pub_date
            return "", patterns, None

    # Check 5: RSS 2.0 Feed XML (NBER, Bank of England, Quantpedia, Fed Board, ECB, EIA)
    if "<rss" in text or "<channel" in text:
        rss_items = parse_rss_feed(text)
        if rss_items:
            fresh_items = [
                p
                for p in rss_items
                if not _is_paper_seen(
                    p.get("title", ""), p.get("id", ""), p.get("link", "")
                )
            ]
            candidate_items = (
                fresh_items if (seen_titles_norm or seen_ids_norm) else rss_items
            )
            if candidate_items:
                host_label = urllib.parse.urlparse(uri).hostname or "Research Feed"
                rss_lines = [f"[Research Publications / RSS Feed: {host_label}]"]
                for i, p in enumerate(candidate_items[:3]):
                    rss_lines.append(f"- Article {i + 1}: '{p['title']}'")
                    if p.get("published"):
                        rss_lines.append(f"  Published: {p['published']}")
                    rss_lines.append(f"  Summary: {p['summary'][:1000]}")
                return "\n".join(rss_lines), patterns, pub_date
            return "", patterns, None
    # Fallback to general text
    return text, patterns, pub_date


def _is_single_stock_equity_relevant(paper: dict[str, Any]) -> bool:
    """Check if paper focuses on single-stock / firm-level anomalies rather than macro asset allocation or non-financial economics."""
    title = (paper.get("title") or "").lower()
    summary = (paper.get("summary") or "").lower()
    combined = f"{title} {summary}"

    macro_multi_asset_signatures = (
        "stock/bond/gold",
        "60/40",
        "asset allocation",
        "dynamic asset allocation",
        "multi-asset",
        "stock/bond",
        "bond portfolio",
        "sovereign bond",
        "osha",
        "workplace safety",
        "disability insurance",
        "flood insurance",
        "public housing",
        "medicaid",
        "medicare",
        "minimum wage",
        "unemployment benefits",
        "child tax credit",
    )
    return not any(sig in combined for sig in macro_multi_asset_signatures)


def extract_economic_hypothesis(
    text: str,
    uri: str = "",
    selected_index: int | None = None,
    seen_titles: Iterable[str] | None = None,
    seen_ids: Iterable[str] | None = None,
    custom_keyword_map: dict[str, str] | None = None,
    dynamic_keywords: list[str] | None = None,
) -> ResearchHypothesisPayload | None:
    """Extract structured economic hypothesis components from academic paper or macro observations."""
    papers: list[dict[str, Any]] = []
    if "<feed" in text and (
        "edgar" in uri.lower() or "sec.gov" in uri.lower() or "10-k" in text.lower()
    ):
        papers = parse_sec_atom(text)
    elif "<feed" in text and "<entry" in text:
        papers = parse_arxiv_atom(text)
    elif "<rss" in text or "<channel" in text:
        papers = parse_rss_feed(text)

    if papers:
        seen_titles_norm = (
            {t.strip().lower() for t in seen_titles if isinstance(t, str)}
            if seen_titles
            else set()
        )
        seen_ids_norm = (
            {i.strip().lower() for i in seen_ids if isinstance(i, str)}
            if seen_ids
            else set()
        )

        # Prioritize single-stock equity papers over multi-asset macro allocation
        equity_papers = [
            cand for cand in papers if _is_single_stock_equity_relevant(cand)
        ]
        pool = equity_papers if equity_papers else papers

        p: dict[str, Any]

        def _is_paper_seen(cand: dict[str, Any]) -> bool:
            cand_title = cand.get("title", "").strip().lower()
            cand_link = cand.get("link", "").strip().lower()
            cand_id = cand.get("id", "").strip().lower()
            if cand_link and cand_link in seen_ids_norm:
                return True
            if cand_id and cand_id in seen_ids_norm:
                return True
            if cand_title and cand_title in seen_titles_norm:
                return True
            if cand_title and seen_titles_norm:
                for st in seen_titles_norm:
                    if len(st) >= 15 and (
                        cand_title.startswith(st) or st in cand_title
                    ):
                        return True
            return False

        rot_fallback = int(
            hashlib.sha256((uri + text[:200]).encode("utf-8")).hexdigest()[:8], 16
        )
        if seen_titles_norm or seen_ids_norm:
            unseen = [cand for cand in pool if not _is_paper_seen(cand)]
            if unseen:
                idx = (
                    (selected_index % len(unseen))
                    if selected_index is not None and len(unseen) > 0
                    else (rot_fallback % len(unseen))
                )
                p = unseen[idx]
            else:
                idx = (
                    (selected_index % len(pool))
                    if selected_index is not None and len(pool) > 0
                    else (rot_fallback % len(pool))
                )
                p = pool[idx]
        elif selected_index is not None and len(pool) > 0:
            p = pool[selected_index % len(pool)]
        else:
            p = pool[rot_fallback % len(pool)]

        title = (p.get("title") or "Academic Market Anomaly").strip()
        summary = (p.get("summary") or "").strip()
        pub = p.get("published", "")
        lower = f"{title} {summary}".lower()

        # Expected direction
        if any(
            kw in lower
            for kw in (
                "reversal",
                "mean-revert",
                "mean reversion",
                "contrarian",
                "overreaction",
                "negative relation",
                "negatively correlated",
                "downside",
                "short",
            )
        ):
            direction = ExpectedDirection.NEGATIVE
        else:
            direction = ExpectedDirection.POSITIVE

        # Horizon
        if any(
            kw in lower
            for kw in (
                "intraday",
                "high-frequency",
                "microstructure",
                "order flow",
                "tick data",
                "tick-level",
                "daily",
                "1-day",
                "overnight",
                "1d",
            )
        ):
            horizon = Horizon(value=1, unit=HorizonUnit.DAYS)
        elif any(
            kw in lower
            for kw in (
                "5-day",
                "5d",
                "1-week",
                "one-week",
                "weekly",
                "short-term reversal",
                "short-term",
                "short term",
            )
        ):
            horizon = Horizon(value=5, unit=HorizonUnit.DAYS)
        elif any(
            kw in lower
            for kw in (
                "long-term",
                "long term",
                "quarterly",
                "annual",
                "macro",
                "multi-year",
                "60-day",
                "60d",
                "quarter",
                "fundamental drift",
            )
        ):
            horizon = Horizon(value=60, unit=HorizonUnit.DAYS)
        else:
            horizon = Horizon(value=20, unit=HorizonUnit.DAYS)

        # Proxies
        proxies: list[str] = []
        kw_map = [
            ("momentum", "momentum_returns"),
            ("reversal", "short_term_reversal"),
            ("trend", "trend_following"),
            ("liquidity", "volume_liquidity"),
            ("volume", "volume_liquidity"),
            ("volatility", "volatility_dispersion"),
            ("tail risk", "tail_risk_hedge"),
            ("skewness", "skewness_risk"),
            ("earnings", "earnings_surprise"),
            ("analyst", "analyst_revisions"),
            ("recommendation", "analyst_recommendations"),
            ("valuation", "valuation_multiples"),
            ("book to market", "book_to_market"),
            ("sentiment", "sentiment_score"),
            ("order flow", "order_flow_imbalance"),
            ("microstructure", "bid_ask_spread"),
            ("spread", "bid_ask_spread"),
            ("quality", "capital_efficiency"),
            ("profitability", "operating_profitability"),
            ("roic", "return_on_invested_capital"),
            ("dividend yield", "dividend_yield"),
            ("earnings yield", "earnings_yield"),
            ("yield curve", "macro_yield_curve"),
            ("treasury yield", "macro_yield_curve"),
            ("bond yield", "macro_yield_curve"),
            ("inflation", "inflation_expectation"),
        ]
        effective_kw_map = list(kw_map)
        if custom_keyword_map:
            for kw, prx in custom_keyword_map.items():
                effective_kw_map.insert(0, (kw.lower(), prx))
        if dynamic_keywords:
            for kw in dynamic_keywords:
                safe_proxy = re.sub(r"\W+", "_", kw.lower()).strip("_")
                if safe_proxy:
                    effective_kw_map.insert(0, (kw.lower(), safe_proxy))

        for kw, proxy in effective_kw_map:
            if kw in lower and proxy not in proxies:
                proxies.append(proxy)

        # Flexible dynamic paper keyword extraction from paper text
        paper_terms = re.findall(r"\b[a-zA-Z]{4,}\b", lower)
        stopwords = {
            "academic",
            "market",
            "anomaly",
            "paper",
            "abstract",
            "study",
            "results",
            "finding",
            "findings",
            "authors",
            "model",
            "using",
            "used",
            "shows",
            "show",
            "table",
            "data",
            "period",
            "sample",
            "cross",
            "sectional",
            "return",
            "returns",
            "stock",
            "stocks",
            "firm",
            "firms",
            "price",
            "prices",
            "evidence",
            "under",
            "extend",
            "framework",
            "atmaz",
            "incorporate",
            "based",
            "further",
            "which",
            "their",
            "these",
            "those",
            "there",
            "where",
            "after",
            "before",
            "during",
            "first",
            "second",
            "third",
            "higher",
            "lower",
            "significant",
            "statistically",
            "empirical",
            "analysis",
            "test",
            "tests",
            "tested",
            "author",
            "article",
            "method",
            "methods",
            "summary",
            "conclusion",
            "propose",
            "proposes",
            "proposed",
            "investigate",
            "investigates",
            "examine",
            "examines",
            "demonstrate",
            "demonstrates",
            "shown",
            "find",
            "finds",
            "found",
            "approach",
            "between",
            "through",
        }
        for term in paper_terms:
            if term not in stopwords and len(proxies) < 16:
                derived_proxy = f"{term}_factor"
                if derived_proxy not in proxies:
                    proxies.append(derived_proxy)

        if not proxies:
            proxies = ["volatility", "liquidity", "returns", "volume"]

        citation = f"arXiv: {title} ({pub[:10] if pub else 'n.d.'})"

        return ResearchHypothesisPayload(
            anomaly_name=title[:256],
            economic_mechanism=(summary[:4000] or title),
            expected_direction=direction,
            horizon=horizon,
            target_proxies=proxies[:16],
            source_citation=citation[:512],
        )

    if "observation_date" in text:
        sid = ""
        if "id=" in uri:
            sid = uri.split("id=")[-1].split("&")[0]
        macro = parse_fred_csv(text, series_id=sid)
        if macro.get("latest_value") is not None:
            return ResearchHypothesisPayload(
                anomaly_name=f"Macro Regime: {macro['series_id']}",
                economic_mechanism=(
                    f"Macroeconomic regime conditioning from FRED series {macro['series_id']} "
                    f"(latest value: {macro['latest_value']}, regime insight: {macro['regime']})."
                ),
                expected_direction=ExpectedDirection.POSITIVE,
                horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
                target_proxies=["macro_yield_curve", "macro_regime"],
                source_citation=f"FRED: {macro['series_id']} ({macro['latest_date']})",
            )

    return None


class ThematicResearchIngestor:
    """Ingest, paginate, and parse quantitative academic research and macroeconomic data."""

    def __init__(
        self,
        allowed_hosts: Iterable[str] | None = None,
    ) -> None:
        self.allowed_hosts = allowed_hosts

    def build_sources(
        self,
        theme: FactorTheme | str | None,
        hypothesis: str | None = None,
        start: int = 0,
        start_index: int | None = None,
        iteration_index: int | None = None,
        max_results: int = 3,
        custom_queries: dict[Any, str] | None = None,
        dynamic_keywords: list[str] | None = None,
    ) -> list[str]:
        """Build structured query URIs tailored to the factor theme or hypothesis."""
        return build_thematic_sources(
            theme=theme,
            hypothesis=hypothesis,
            allowed_hosts=self.allowed_hosts,
            start=start,
            start_index=start_index,
            iteration_index=iteration_index,
            max_results=max_results,
            custom_queries=custom_queries,
            dynamic_keywords=dynamic_keywords,
        )

    def fetch_arxiv_papers(
        self,
        theme: FactorTheme | str | None = None,
        hypothesis: str | None = None,
        start: int = 0,
        start_index: int | None = None,
        iteration_index: int | None = None,
        max_results: int = 5,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        xml_text: str | None = None,
        timeout_seconds: float = 10.0,
        custom_queries: dict[Any, str] | None = None,
        dynamic_keywords: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch and parse arXiv papers with dynamic pagination and deduplication."""
        return fetch_arxiv_papers(
            theme=theme,
            hypothesis=hypothesis,
            start=start,
            start_index=start_index,
            iteration_index=iteration_index,
            max_results=max_results,
            seen_titles=seen_titles,
            seen_ids=seen_ids,
            xml_text=xml_text,
            timeout_seconds=timeout_seconds,
            custom_queries=custom_queries,
            dynamic_keywords=dynamic_keywords,
        )

    def fetch_thematic_papers(
        self,
        theme: FactorTheme | str | None = None,
        hypothesis: str | None = None,
        start: int = 0,
        start_index: int | None = None,
        iteration_index: int | None = None,
        max_results: int = 5,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        xml_text: str | None = None,
        timeout_seconds: float = 10.0,
        custom_queries: dict[Any, str] | None = None,
        dynamic_keywords: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch thematic papers via arXiv Atom API."""
        return fetch_thematic_papers(
            theme=theme,
            hypothesis=hypothesis,
            start=start,
            start_index=start_index,
            iteration_index=iteration_index,
            max_results=max_results,
            seen_titles=seen_titles,
            seen_ids=seen_ids,
            xml_text=xml_text,
            timeout_seconds=timeout_seconds,
            custom_queries=custom_queries,
            dynamic_keywords=dynamic_keywords,
        )

    def extract_economic_hypothesis(
        self,
        text: str,
        uri: str = "",
        selected_index: int | None = None,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        custom_keyword_map: dict[str, str] | None = None,
        dynamic_keywords: list[str] | None = None,
    ) -> ResearchHypothesisPayload | None:
        """Extract structured economic hypothesis components."""
        return extract_economic_hypothesis(
            text=text,
            uri=uri,
            selected_index=selected_index,
            seen_titles=seen_titles,
            seen_ids=seen_ids,
            custom_keyword_map=custom_keyword_map,
            dynamic_keywords=dynamic_keywords,
        )
