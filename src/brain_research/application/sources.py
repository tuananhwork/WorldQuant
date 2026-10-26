"""Academic and macro research source builders and parsers (ADR-218).

Pure data-driven source discovery without hardcoded taxonomies.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from datetime import datetime, timezone
from typing import Any

from brain_research.domain.models_research import (
    ExpectedDirection,
    Horizon,
    HorizonUnit,
    ResearchHypothesisPayload,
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
    """Parse SEC EDGAR company facts or concept JSON into fundamental accounting metrics."""
    try:
        data = json.loads(json_text)
        entity_name = data.get("entityName", "Unknown Entity")
        tag = data.get("tag", "Financial Metric")

        if "units" in data and isinstance(data["units"], dict):
            usd_list = data["units"].get("USD", [])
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

        us_gaap = data.get("facts", {}).get("us-gaap", {})
        rev_val = None
        recent_filed = None
        rev_key = (
            "Revenues"
            if "Revenues" in us_gaap
            else "RevenueFromContractWithCustomerExcludingAssessedTax"
        )
        if rev_key in us_gaap:
            for u in reversed(us_gaap[rev_key].get("units", {}).get("USD", [])):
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
            for u in reversed(us_gaap["NetIncomeLoss"].get("units", {}).get("USD", [])):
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


class _SourceEvidenceExtraction:
    """Method-object form of `extract_source_evidence`: locals become attributes, phases become methods."""

    def __init__(
        self,
        text: str,
        uri: str,
        seen_titles: Iterable[str] | None,
        seen_ids: Iterable[str] | None,
    ) -> None:
        self.text = text
        self.uri = uri
        self.seen_titles = seen_titles
        self.seen_ids = seen_ids

    def run(self) -> tuple[str, set[str], datetime | None]:
        self.patterns: set[str] = set()
        self.pub_date: datetime | None = None

        self.seen_titles_norm = {
            t.strip().lower()
            for t in (self.seen_titles or [])
            if isinstance(t, str) and t.strip()
        }
        self.seen_ids_norm = {
            i.strip().lower()
            for i in (self.seen_ids or [])
            if isinstance(i, str) and i.strip()
        }

        # Check 1: arXiv Atom XML
        early = self._extract_arxiv_evidence()
        if early is not None:
            return early

        # Check 2: FRED CSV Series
        early = self._extract_fred_evidence()
        if early is not None:
            return early

        # Check 3: SEC Company Facts or Concepts JSON
        early = self._extract_sec_facts_evidence()
        if early is not None:
            return early

        # Check 4: SEC EDGAR 10-K Atom Feed
        early = self._extract_sec_atom_evidence()
        if early is not None:
            return early

        # Check 5: RSS Feeds (Quantpedia, NBER, Bank of England, Fed)
        early = self._extract_rss_evidence()
        if early is not None:
            return early

        return self.text[:2000], self.patterns, None

    def _is_paper_seen(self, title: str, pid: str = "", plink: str = "") -> bool:
        t_norm = title.strip().lower()
        id_norm = pid.strip().lower()
        link_norm = plink.strip().lower()
        if t_norm and t_norm in self.seen_titles_norm:
            return True
        if id_norm and id_norm in self.seen_ids_norm:
            return True
        if link_norm and link_norm in self.seen_ids_norm:
            return True
        return False

    def _extract_arxiv_evidence(self) -> tuple[str, set[str], datetime | None] | None:
        """Extract unseen arXiv paper evidence and its publication date."""
        if (
            "<feed" in self.text
            and "<entry" in self.text
            and not ("edgar" in self.uri.lower() or "sec.gov" in self.uri.lower())
        ):
            self.papers = parse_arxiv_atom(self.text)
            if self.papers:
                self.fresh_papers = [
                    p
                    for p in self.papers
                    if not self._is_paper_seen(
                        p.get("title", ""), p.get("id", ""), p.get("link", "")
                    )
                ]
                self.candidate_papers = (
                    self.fresh_papers
                    if (self.seen_titles_norm or self.seen_ids_norm)
                    else self.papers
                )
                if self.candidate_papers:
                    self.lines: list[str] = [
                        "[Academic Quantitative Research via arXiv]"
                    ]
                    for i, p in enumerate(self.candidate_papers[:3]):
                        self.cats = ", ".join(p.get("categories", []))
                        self.lines.append(
                            f"- Paper {i + 1}: '{p.get('title', '')}' (Categories: {self.cats})"
                        )
                        if p.get("published"):
                            self.lines.append(f"  Published: {p['published']}")
                            if self.pub_date is None:
                                try:
                                    self.pub_date = datetime.fromisoformat(
                                        p["published"].replace("Z", "+00:00")
                                    )
                                except Exception:
                                    logger.debug(
                                        "Suppressed exception in extract_source_evidence()",
                                        exc_info=True,
                                    )
                                    pass
                        self.lines.append(f"  Abstract: {p.get('summary', '')[:1500]}")
                    return "\n".join(self.lines), self.patterns, self.pub_date
                return "", self.patterns, None
        return None

    def _extract_fred_evidence(self) -> tuple[str, set[str], datetime | None] | None:
        """Summarize a FRED macro series."""
        if "observation_date" in self.text:
            self.sid = (
                self.uri.split("id=")[-1].split("&")[0] if "id=" in self.uri else ""
            )
            self.macro = parse_fred_csv(self.text, series_id=self.sid)
            if self.macro.get("latest_value") is not None:
                if self.macro.get("latest_date"):
                    try:
                        self.pub_date = datetime.fromisoformat(
                            self.macro["latest_date"]
                        ).replace(tzinfo=timezone.utc)
                    except Exception:
                        logger.debug(
                            "Suppressed exception in extract_source_evidence()",
                            exc_info=True,
                        )
                        pass
                self.evidence = (
                    f"[FRED Macro Data: Series {self.macro['series_id']}]\n"
                    f"- As of: {self.macro['latest_date']}\n"
                    f"- Latest Observation: {self.macro['latest_value']}\n"
                    f"- Economic Regime: {self.macro['regime']}"
                )
                return self.evidence, self.patterns, self.pub_date
        return None

    def _extract_sec_facts_evidence(
        self,
    ) -> tuple[str, set[str], datetime | None] | None:
        """Summarize SEC EDGAR fundamental facts."""
        if ('"tag"' in self.text and '"units"' in self.text) or (
            '"facts"' in self.text and '"us-gaap"' in self.text
        ):
            self.facts = parse_sec_facts(self.text)
            if self.facts.get("entity_name") and self.facts.get("val") is not None:
                if self.facts.get("filed"):
                    try:
                        self.pub_date = datetime.fromisoformat(
                            self.facts["filed"]
                        ).replace(tzinfo=timezone.utc)
                    except Exception:
                        logger.debug(
                            "Suppressed exception in extract_source_evidence()",
                            exc_info=True,
                        )
                        pass
                self.filed_info = (
                    f" | Filed: {self.facts['filed']}"
                    if self.facts.get("filed")
                    else ""
                )
                self.sec_text = (
                    f"[SEC EDGAR Fundamental Filings] Entity: {self.facts['entity_name']} | "
                    f"Metric: {self.facts.get('tag')} | "
                    f"Recent Value: {self.facts.get('val'):,} USD{self.filed_info}"
                )
                return self.sec_text, self.patterns, self.pub_date
        return None

    def _extract_sec_atom_evidence(
        self,
    ) -> tuple[str, set[str], datetime | None] | None:
        """Summarize SEC EDGAR Atom filing entries."""
        if "<feed" in self.text and (
            "edgar" in self.uri.lower()
            or "sec.gov" in self.uri.lower()
            or "10-k" in self.text.lower()
        ):
            self.filings = parse_sec_atom(self.text)
            if self.filings:
                self.lines = ["[SEC EDGAR Filing Information via Atom Feed]"]
                for i, self.f in enumerate(self.filings[:3]):
                    self.lines.append(f"- Filing {i + 1}: '{self.f.get('title', '')}'")
                    if self.f.get("published"):
                        self.lines.append(f"  Filed: {self.f['published']}")
                        if self.pub_date is None:
                            try:
                                self.pub_date = datetime.fromisoformat(
                                    self.f["published"].replace("Z", "+00:00")
                                )
                            except Exception:
                                logger.debug(
                                    "Suppressed exception in extract_source_evidence()",
                                    exc_info=True,
                                )
                                pass
                    self.lines.append(f"  Summary: {self.f.get('summary', '')[:500]}")
                return "\n".join(self.lines), self.patterns, self.pub_date
        return None

    def _extract_rss_evidence(self) -> tuple[str, set[str], datetime | None] | None:
        """Summarize an economic RSS feed."""
        if "<rss" in self.text or "<channel" in self.text:
            self.articles = parse_rss_feed(self.text)
            if self.articles:
                self.lines = ["[Economic Research & Commentary via RSS Feed]"]
                for i, self.a in enumerate(self.articles[:3]):
                    self.lines.append(f"- Item {i + 1}: '{self.a.get('title', '')}'")
                    if self.a.get("published"):
                        self.lines.append(f"  Published: {self.a['published']}")
                    self.lines.append(f"  Summary: {self.a.get('summary', '')[:500]}")
                return "\n".join(self.lines), self.patterns, self.pub_date
        return None


def extract_source_evidence(
    text: str,
    uri: str = "",
    seen_titles: Iterable[str] | None = None,
    seen_ids: Iterable[str] | None = None,
) -> tuple[str, set[str], datetime | None]:
    """Extract structured evidence and publication date from scientific and macro texts."""
    return _SourceEvidenceExtraction(
        text=text, uri=uri, seen_titles=seen_titles, seen_ids=seen_ids
    ).run()


# Backward-compatible alias
extract_thematic_evidence = extract_source_evidence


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
    seen_titles: Iterable[str] | None = None,
    seen_ids: Iterable[str] | None = None,
    selected_index: int | None = None,
) -> ResearchHypothesisPayload | None:
    """Extract falsifiable economic hypothesis from research text."""
    papers: list[dict[str, Any]] = []
    if (
        "<feed" in text
        and "<entry" in text
        and not ("sec.gov" in uri.lower() or "edgar" in uri.lower())
    ):
        papers = parse_arxiv_atom(text)
    elif "<rss" in text or "<channel" in text:
        papers = parse_rss_feed(text)

    if papers:
        relevant_papers = [p for p in papers if _is_single_stock_equity_relevant(p)]
        candidate_pool = relevant_papers if relevant_papers else papers

        seen_titles_norm = {
            t.strip().lower() for t in (seen_titles or []) if isinstance(t, str)
        }
        seen_ids_norm = {
            i.strip().lower() for i in (seen_ids or []) if isinstance(i, str)
        }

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

        fresh_papers = [p for p in candidate_pool if not _is_paper_seen(p)]
        effective_pool = fresh_papers if fresh_papers else candidate_pool

        idx = (
            (selected_index % len(effective_pool))
            if selected_index is not None and effective_pool
            else 0
        )
        paper = effective_pool[idx]
        paper_title = paper.get("title", "Market Inefficiency")
        summary = paper.get("summary", "")

        proxies = ["volume", "close", "returns"]
        if "momentum" in paper_title.lower() or "accrual" in paper_title.lower():
            proxies.insert(0, "momentum_returns")

        return ResearchHypothesisPayload(
            anomaly_name=paper_title,
            economic_mechanism=(
                f"Cross-sectional return predictability based on {paper_title}: "
                f"{summary[:300].strip()}... Arbitrage constraints allow return dispersion to persist."
            ),
            expected_direction=ExpectedDirection.POSITIVE,
            horizon=Horizon(unit=HorizonUnit.DAYS, value=20),
            target_proxies=proxies,
            source_citation=paper_title,
        )

    if "observation_date" in text:
        sid = uri.split("id=")[-1].split("&")[0] if "id=" in uri else "T10Y2Y"
        return ResearchHypothesisPayload(
            anomaly_name=f"Macro Yield Curve Dynamics ({sid})",
            economic_mechanism=f"Macroeconomic regime transitions derived from {sid} create cross-sectional risk premia dispersion.",
            expected_direction=ExpectedDirection.POSITIVE,
            horizon=Horizon(unit=HorizonUnit.DAYS, value=20),
            target_proxies=["macro_yield_curve", "returns"],
            source_citation=f"FRED Series {sid}",
        )

    return None
