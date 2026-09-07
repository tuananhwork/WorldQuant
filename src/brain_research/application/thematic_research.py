"""Thematic Quantitative Research Providers & Parsers.

Provides structured academic research, fundamental filings, and macroeconomic
indicators tailored to quantitative factor themes and hypotheses.
"""

from __future__ import annotations

import json
import logging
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
    FactorTheme.FUNDAMENTAL_VALUATION: 'cat:q-fin.PM AND (valuation OR "earnings quality" OR "book to market")',
    FactorTheme.QUALITY_PROFITABILITY: 'cat:q-fin.PM AND (profitability OR "capital expenditure" OR roic)',
    FactorTheme.ANALYST_SENTIMENT: 'cat:q-fin.PM AND (sentiment OR "analyst recommendation" OR forecast)',
    FactorTheme.VOLATILITY_RISK: 'cat:q-fin.RM AND (volatility OR skewness OR "tail risk")',
    FactorTheme.MACRO_CROSS_ASSET: 'cat:q-fin.PM AND (macro OR "yield curve" OR inflation)',
}

# Mapping from FactorTheme to FRED macro series
THEME_FRED_SERIES: dict[FactorTheme, list[str]] = {
    FactorTheme.MACRO_CROSS_ASSET: ["T10Y2Y", "FEDFUNDS"],
    FactorTheme.VOLATILITY_RISK: ["VIXCLS", "T10Y2Y"],
    FactorTheme.PRICE_MOMENTUM_REVERSAL: ["T10Y2Y"],
    FactorTheme.VOLUME_LIQUIDITY: ["VIXCLS"],
    FactorTheme.FUNDAMENTAL_VALUATION: ["T10Y2Y"],
    FactorTheme.QUALITY_PROFITABILITY: ["T10Y2Y"],
    FactorTheme.ANALYST_SENTIMENT: ["T10Y2Y"],
}

# Mapping from FactorTheme to SEC company CIKs and US-GAAP concepts
THEME_SEC_CONCEPTS: dict[FactorTheme, list[tuple[str, str]]] = {
    FactorTheme.FUNDAMENTAL_VALUATION: [("0000320193", "Revenues")],  # Apple Inc. Revenues
    FactorTheme.QUALITY_PROFITABILITY: [("0000789019", "Revenues")],  # Microsoft Corp. Revenues
}


def _clean_query_string(query: str) -> str:
    """Format query for arXiv API URL encoding without destructive escaping."""
    return urllib.parse.quote_plus(query, safe=":+()")


def build_thematic_sources(
    theme: FactorTheme | str | None,
    hypothesis: str | None = None,
    allowed_hosts: Iterable[str] | None = None,
) -> list[str]:
    """Build structured query URIs tailored to the factor theme or hypothesis."""
    th_enum: FactorTheme | None = None
    if isinstance(theme, FactorTheme):
        th_enum = theme
    elif isinstance(theme, str):
        try:
            th_enum = FactorTheme(theme)
        except ValueError:
            th_enum = None

    normalized_allowed = {
        h.lower().rstrip(".") for h in (allowed_hosts or []) if isinstance(h, str) and h.strip()
    }

    sources: list[str] = []

    # 1. Determine arXiv quantitative query
    if th_enum and th_enum in THEME_ARXIV_QUERIES:
        arxiv_q = THEME_ARXIV_QUERIES[th_enum]
    elif hypothesis and any(kw in hypothesis.lower() for kw in ("momentum", "reversal", "trend")):
        arxiv_q = 'cat:q-fin.PM AND (momentum OR reversal)'
    elif hypothesis and any(kw in hypothesis.lower() for kw in ("liquidity", "volume", "spread")):
        arxiv_q = 'cat:q-fin.TR AND (liquidity OR volume)'
    elif hypothesis and any(kw in hypothesis.lower() for kw in ("valuation", "value", "pe", "pb", "earnings")):
        arxiv_q = 'cat:q-fin.PM AND (valuation OR earnings)'
    elif hypothesis and any(kw in hypothesis.lower() for kw in ("profitability", "quality", "roe", "roic", "capital")):
        arxiv_q = 'cat:q-fin.PM AND (profitability OR quality)'
    elif hypothesis and any(kw in hypothesis.lower() for kw in ("volatility", "tail", "skew", "risk")):
        arxiv_q = 'cat:q-fin.RM AND (volatility OR risk)'
    else:
        arxiv_q = 'cat:q-fin.PM AND (alpha OR factor OR cross-sectional)'

    arxiv_url = (
        f"https://export.arxiv.org/api/query?search_query={_clean_query_string(arxiv_q)}"
        "&start=0&max_results=3&sortBy=submittedDate&sortOrder=descending"
    )

    if not normalized_allowed or "export.arxiv.org" in normalized_allowed:
        sources.append(arxiv_url)

    # 2. Determine FRED Macro Series
    fred_series = THEME_FRED_SERIES.get(th_enum or FactorTheme.PRICE_MOMENTUM_REVERSAL, ["T10Y2Y"])
    if not normalized_allowed or "fred.stlouisfed.org" in normalized_allowed:
        for sid in fred_series[:1]:
            sources.append(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}")

    # 3. Optional SEC EDGAR concept series (compact <=50KB per concept)
    if th_enum and th_enum in THEME_SEC_CONCEPTS:
        if not normalized_allowed or "data.sec.gov" in normalized_allowed:
            for cik, concept in THEME_SEC_CONCEPTS[th_enum]:
                sources.append(
                    f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{concept}.json"
                )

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

            title = " ".join(title_node.text.split()) if title_node is not None and title_node.text else ""
            summary = " ".join(summary_node.text.split()) if summary_node is not None and summary_node.text else ""
            published = published_node.text.strip() if published_node is not None and published_node.text else ""
            link = id_node.text.strip() if id_node is not None and id_node.text else ""
            categories = [
                c.attrib.get("term", "")
                for c in entry.findall("atom:category", ns)
                if c.attrib.get("term")
            ]

            if title:
                papers.append({
                    "title": title,
                    "summary": summary,
                    "published": published,
                    "link": link,
                    "categories": categories,
                })
    except Exception as exc:
        logger.warning("Failed to parse arXiv Atom XML: %s", exc)

    return papers


def parse_fred_csv(csv_text: str, series_id: str = "") -> dict[str, Any]:
    """Parse FRED CSV series into latest macro observation and regime insight."""
    lines = [line.strip() for line in csv_text.splitlines() if line.strip()]
    if not lines or len(lines) < 2:
        return {"series_id": series_id, "latest_date": "", "latest_value": None, "regime": "No data"}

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
            regime = "Normal slope / Low recession risk" if latest_val >= 0 else "Inverted yield curve / High recession risk"
        elif inferred_sid == "VIXCLS":
            regime = "High market volatility / Stress" if latest_val > 25 else "Low-to-moderate market volatility"
        else:
            regime = f"Latest observation: {latest_val}"

    return {
        "series_id": inferred_sid,
        "latest_date": latest_date,
        "latest_value": latest_val,
        "regime": regime,
    }


def parse_sec_facts(json_text: str) -> dict[str, Any]:
    """Parse SEC EDGAR company facts or concept JSON into fundamental accounting metrics."""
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
            for u in reversed(usd_list):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    recent_val = u["val"]
                    recent_fy = u.get("fy")
                    break
            return {
                "entity_name": entity_name,
                "tag": tag,
                "val": recent_val,
                "fy": recent_fy,
                "revenues": recent_val,
                "net_income": None,
            }

        # Case 2: Full Company Facts shape
        us_gaap = data.get("facts", {}).get("us-gaap", {})
        rev_val = None
        rev_key = "Revenues" if "Revenues" in us_gaap else "RevenueFromContractWithCustomerExcludingAssessedTax"
        if rev_key in us_gaap:
            units = us_gaap[rev_key].get("units", {}).get("USD", [])
            for u in reversed(units):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    rev_val = u["val"]
                    break

        net_val = None
        if "NetIncomeLoss" in us_gaap:
            units = us_gaap["NetIncomeLoss"].get("units", {}).get("USD", [])
            for u in reversed(units):
                if u.get("form") in ("10-K", "10-Q") and "val" in u:
                    net_val = u["val"]
                    break

        return {
            "entity_name": entity_name,
            "tag": "Revenues/NetIncome",
            "val": rev_val or net_val,
            "revenues": rev_val,
            "net_income": net_val,
        }
    except Exception as exc:
        logger.warning("Failed to parse SEC facts JSON: %s", exc)
        return {"entity_name": "Unknown", "tag": "Unknown", "val": None, "revenues": None, "net_income": None}


def extract_thematic_evidence(
    text: str, uri: str = ""
) -> tuple[str, set[str], datetime | None]:
    """Extract structured evidence and publication date without fake FASTEXPR extraction."""
    patterns: set[str] = set()
    pub_date: datetime | None = None

    # Check 1: arXiv Atom XML
    if "<feed" in text and "<entry" in text:
        papers = parse_arxiv_atom(text)
        if papers:
            lines: list[str] = ["[Academic Quantitative Research via arXiv]"]
            for i, p in enumerate(papers[:3]):
                cats = ', '.join(p['categories'])
                paper_title = p['title']
                lines.append(f"- Paper {i+1}: '{paper_title}' (Categories: {cats})")
                if p.get("published"):
                    lines.append(f"  Published: {p['published']}")
                    if pub_date is None:
                        try:
                            # arXiv format: 2023-08-22T09:15:43Z
                            pub_date = datetime.fromisoformat(p["published"].replace("Z", "+00:00"))
                        except Exception:
                            pass
                lines.append(f"  Abstract: {p['summary'][:1500]}")

            return "\n".join(lines), patterns, pub_date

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
                    pub_date = datetime.fromisoformat(macro["latest_date"]).replace(tzinfo=timezone.utc)
                except Exception:
                    pass
            macro_text = (
                f"[FRED Macroeconomic Data] Series: {macro['series_id']} | "
                f"As-of: {macro['latest_date']} | Latest Value: {macro['latest_value']} | "
                f"Market Regime Insight: {macro['regime']}"
            )
            return macro_text, patterns, pub_date

    # Check 3: SEC Company Facts or Concepts JSON
    if ('"tag"' in text and '"units"' in text) or ('"facts"' in text and '"us-gaap"' in text):
        facts = parse_sec_facts(text)
        if facts.get("entity_name") and facts.get("val") is not None:
            sec_text = (
                f"[SEC EDGAR Fundamental Filings] Entity: {facts['entity_name']} | "
                f"Metric: {facts.get('tag')} | "
                f"Recent Value: {facts.get('val'):,} USD"
            )
            return sec_text, patterns, pub_date

    # Fallback to general text
    return text, patterns, pub_date


def extract_economic_hypothesis(
    text: str, uri: str = ""
) -> ResearchHypothesisPayload | None:
    """Extract structured economic hypothesis components from academic paper or macro observations."""
    if "<feed" in text and "<entry" in text:
        papers = parse_arxiv_atom(text)
        if not papers:
            return None
        p = papers[0]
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
            )
        ):
            horizon = Horizon(value=1, unit=HorizonUnit.DAYS)
        elif any(
            kw in lower
            for kw in (
                "long-term",
                "long term",
                "quarterly",
                "annual",
                "macro",
                "multi-year",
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
            ("liquidity", "volume_liquidity"),
            ("volatility", "volatility_dispersion"),
            ("earnings", "earnings_surprise"),
            ("analyst", "analyst_revisions"),
            ("valuation", "valuation_multiples"),
            ("sentiment", "sentiment_score"),
            ("order flow", "order_flow_imbalance"),
            ("spread", "bid_ask_spread"),
            ("quality", "capital_efficiency"),
            ("profitability", "operating_profitability"),
        ]
        for kw, proxy in kw_map:
            if kw in lower and proxy not in proxies:
                proxies.append(proxy)
        if not proxies:
            proxies = ["cross_sectional_factor"]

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

