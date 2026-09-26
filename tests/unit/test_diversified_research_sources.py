"""Unit tests for diversified research sources and multi-provider parsing in thematic_research."""

from brain_research.application.thematic_research import (
    build_thematic_sources,
    extract_economic_hypothesis,
    extract_thematic_evidence,
    parse_rss_feed,
    parse_sec_atom,
)
from brain_research.domain.cartography import FactorTheme


def test_build_thematic_sources_includes_diversified_providers():
    """Verify build_thematic_sources returns diversified providers (SEC, NBER, Quantpedia, BoE, Fed, etc.)."""
    sources_fundamental = build_thematic_sources(
        FactorTheme.FUNDAMENTAL_VALUATION, iteration_index=0
    )
    assert any("sec.gov" in s for s in sources_fundamental)

    sources_macro = build_thematic_sources(
        FactorTheme.MACRO_CROSS_ASSET, iteration_index=0
    )
    assert any("bankofengland.co.uk" in s for s in sources_macro)

    sources_vol = build_thematic_sources(FactorTheme.VOLATILITY_RISK, iteration_index=1)
    assert any("federalreserve.gov" in s for s in sources_vol)


def test_parse_rss_feed_extracts_structured_items():
    """Verify parse_rss_feed extracts title, link, summary, and published date from RSS 2.0."""
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>NBER Working Papers</title>
        <item>
          <title>Paper 1: Asset Pricing Frictions</title>
          <link>https://www.nber.org/papers/w35000</link>
          <description>Abstract detailing cross-sectional asset pricing anomaly.</description>
          <pubDate>Mon, 01 Sep 2026 00:00:00 GMT</pubDate>
        </item>
      </channel>
    </rss>"""

    items = parse_rss_feed(rss_xml)
    assert len(items) == 1
    assert items[0]["title"] == "Paper 1: Asset Pricing Frictions"
    assert items[0]["link"] == "https://www.nber.org/papers/w35000"
    assert (
        "Asset Pricing Frictions" in items[0]["summary"]
        or "cross-sectional" in items[0]["summary"]
    )


def test_parse_sec_atom_extracts_corporate_filings():
    """Verify parse_sec_atom extracts SEC 10-K filings."""
    sec_atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>SEC EDGAR Current Filings</title>
      <entry>
        <title>10-K - APPLE INC (0000320193)</title>
        <updated>2026-09-10T18:00:00Z</updated>
        <link href="https://www.sec.gov/Archives/edgar/data/320193/000032019326000001/0000320193-26-000001-index.htm"/>
        <summary type="html">Annual Report for Period Ending 2026</summary>
      </entry>
    </feed>"""

    filings = parse_sec_atom(sec_atom)
    assert len(filings) == 1
    assert "APPLE INC" in filings[0]["title"]
    assert "sec.gov" in filings[0]["link"]


def test_extract_economic_hypothesis_from_rss_feed():
    """Verify extract_economic_hypothesis extracts a hypothesis payload from an RSS feed artifact."""
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <item>
          <title>Discretionary Accruals and Earnings Reversal</title>
          <description>Firms with high discretionary accruals experience short-term earnings reversal and cross-sectional underperformance.</description>
          <pubDate>Mon, 01 Sep 2026 00:00:00 GMT</pubDate>
          <link>https://quantpedia.com/strategies/accrual-reversal</link>
        </item>
      </channel>
    </rss>"""

    payload = extract_economic_hypothesis(rss_xml, uri="https://quantpedia.com/feed/")
    assert payload is not None
    assert "Discretionary Accruals" in payload.anomaly_name


def test_extract_thematic_evidence_from_rss_and_sec_atom():
    """Verify extract_thematic_evidence formats evidence text for RSS feeds and SEC Atom XML."""
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <item>
          <title>Bank of England Macro Financial Stability Paper</title>
          <description>Macroeconomic liquidity risk and term premium shocks.</description>
          <pubDate>2026-09-01T12:00:00Z</pubDate>
        </item>
      </channel>
    </rss>"""

    text, patterns, pub_date = extract_thematic_evidence(
        rss_xml, uri="https://www.bankofengland.co.uk/rss/publications"
    )
    assert "Bank of England" in text
    assert "Macro Financial Stability Paper" in text

    sec_atom = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>10-K Annual Report - MICROSOFT CORP</title>
        <updated>2026-09-10T12:00:00Z</updated>
        <summary>Annual report for 2026 fiscal year</summary>
      </entry>
    </feed>"""

    sec_text, sec_patterns, sec_pub = extract_thematic_evidence(
        sec_atom, uri="https://www.sec.gov/cgi-bin/browse-edgar"
    )
    assert "SEC EDGAR" in sec_text
    assert "MICROSOFT CORP" in sec_text
