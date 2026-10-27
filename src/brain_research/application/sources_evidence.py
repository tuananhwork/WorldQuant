"""Sources evidence: _SourceEvidenceExtraction, extract_source_evidence, _is_single_stock_equity_relevant, extract_economic_hypothesis."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from brain_research.application.sources_parsers import (
    parse_arxiv_atom,
    parse_fred_csv,
    parse_rss_feed,
    parse_sec_atom,
    parse_sec_facts,
)
from brain_research.domain.models_research import (
    ExpectedDirection,
    Horizon,
    HorizonUnit,
    ResearchHypothesisPayload,
)

logger = logging.getLogger(__name__)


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
