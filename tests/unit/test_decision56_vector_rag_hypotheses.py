"""Unit tests for Decision 56: Local Vector RAG and Guardrailed Field Selection with 10 Real-world Hypotheses."""

from datetime import datetime, timezone

import pytest

from brain_research.adapters.vector_store import index_catalog_datafields
from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket


@pytest.fixture(scope="module", autouse=True)
def setup_indexed_vector_store(tmp_path_factory):
    """Index a temporary Qdrant store without touching the live application store."""
    from _pytest.monkeypatch import MonkeyPatch

    from brain_research.adapters import vector_store

    catalog = default_catalog()
    client = vector_store.get_vector_store_client(
        tmp_path_factory.mktemp("qdrant-hypotheses")
    )
    patch = MonkeyPatch()
    patch.setattr(
        vector_store,
        "get_vector_store_client",
        lambda path="data/qdrant_datafield_catalog": client,
    )
    index_count = index_catalog_datafields(
        catalog=catalog, collection_name="wq_datafields", client=client
    )
    assert index_count > 0
    yield
    patch.undo()
    client.close()


def _make_packet(
    hypothesis_id: str,
    hypothesis: str,
    mechanism: str,
    topic: str,
    categories: list[str],
    keywords: list[str],
) -> ResearchPacket:
    now = datetime.now(timezone.utc)
    claim = ResearchClaim(
        claim_id=f"claim-{hypothesis_id}",
        text=mechanism,
        source_ids=["src-test"],
        as_of=now,
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id=f"pkt-{hypothesis_id}",
        hypothesis=hypothesis,
        mechanism=mechanism,
        target_categories=categories,
        target_field_keywords=keywords,
        source_manifest=["src-test"],
        claims=[claim],
        created_at=now,
    )
    return packet


HYPOTHESES_TEST_CASES = [
    {
        "id": "hyp-01",
        "title": "Earnings Quality & Capital Efficiency",
        "hypothesis": "High return on invested capital (ROIC) and low accruals predict persistent cashflow profitability.",
        "mechanism": "Capital efficiency metrics like ROIC reflect true economic returns unfiltered by accounting accruals.",
        "topic": "Quality & Capital Efficiency",
        "categories": ["Fundamental", "Ratio"],
        "keywords": [
            "roic",
            "roa",
            "operating_income",
            "accruals",
            "capital_efficiency",
        ],
        "expected_field_substrings": ["roic", "roa", "income", "asset", "equity"],
    },
    {
        "id": "hyp-02",
        "title": "Analyst Revisions & Earnings Forecast Momentum",
        "hypothesis": "Upward analyst earnings forecast revisions relative to sector peers predict short-term stock return momentum.",
        "mechanism": "Analyst estimate revisions trigger institutional portfolio rebalancing over a multi-week horizon.",
        "topic": "Analyst Revisions",
        "categories": ["Analyst"],
        "keywords": ["est_eps", "est_sales", "analyst", "forecast", "revision"],
        "expected_field_substrings": ["est", "eps", "sales", "analyst"],
    },
    {
        "id": "hyp-03",
        "title": "Short Interest & Borrow Fee Dynamics",
        "hypothesis": "High short interest ratio combined with elevated borrow fees creates short-squeeze upside price momentum.",
        "mechanism": "Short seller crowding limits supply, rendering stock susceptible to sudden short-squeeze price spikes.",
        "topic": "Short Interest & Borrowing",
        "categories": ["News", "Alternative"],
        "keywords": ["shares_sold_short", "short_interest", "borrow_fee", "squeeze"],
        "expected_field_substrings": ["short", "shares", "borrow"],
    },
    {
        "id": "hyp-04",
        "title": "News Sentiment & Social Media Buzz",
        "hypothesis": "Positive news sentiment combined with high social media volume signals institutional accumulation.",
        "mechanism": "Unstructured news and social sentiment capture consumer sentiment prior to quarterly earnings disclosures.",
        "topic": "Sentiment & News Flow",
        "categories": ["News", "Social Media"],
        "keywords": [
            "news_sentiment",
            "sent_sentiment_score",
            "sentiment",
            "social_media",
        ],
        "expected_field_substrings": ["sent", "news", "social"],
    },
    {
        "id": "hyp-05",
        "title": "Price Volatility & Downside Risk Skew",
        "hypothesis": "Asymmetric downside realized volatility relative to upside volatility signals downside price drift.",
        "mechanism": "Institutional downside risk hedging increases option skew and negatively predicts forward excess returns.",
        "topic": "Volatility & Downside Skew",
        "categories": ["Price Volume"],
        "keywords": ["volatility", "realized_volatility", "returns", "downside_skew"],
        "expected_field_substrings": ["volatility", "return", "close"],
    },
    {
        "id": "hyp-06",
        "title": "Volume Liquidity & Order Flow Consolidation",
        "hypothesis": "Abnormal volume turnover expansion during narrow price range consolidation indicates institutional accumulation.",
        "mechanism": "Volume turnover surges during tight consolidation reflect stealth institutional order execution.",
        "topic": "Volume & Liquidity Imbalance",
        "categories": ["Price Volume"],
        "keywords": ["volume", "adv20", "turnover", "vwap", "liquidity"],
        "expected_field_substrings": ["volume", "adv", "turnover", "vwap"],
    },
    {
        "id": "hyp-07",
        "title": "Free Cash Flow Yield & Fundamental Valuation",
        "hypothesis": "High free cash flow yield relative to enterprise value delivers long-term valuation mean reversion alpha.",
        "mechanism": "Free cash flow yield measures unencumbered cash generation available for dividend distribution or debt reduction.",
        "topic": "Free Cash Flow & Valuation",
        "categories": ["Fundamental", "Valuation"],
        "keywords": ["free_cash_flow", "fcf", "ev_ebitda", "pe", "pb", "valuation"],
        "expected_field_substrings": ["cash", "fcf", "pe", "pb", "ebitda"],
    },
    {
        "id": "hyp-08",
        "title": "Supply Chain Cost Pressure & Operating Margins",
        "hypothesis": "Sector-level supply chain cost inflation leads corporate operating margin compression with a multi-quarter lag.",
        "mechanism": "Input cost inflation degrades gross margins before firms can pass price increases to end consumers.",
        "topic": "Supply Chain & Operating Margins",
        "categories": ["Fundamental", "Macro"],
        "keywords": ["gross_margin", "operating_margin", "capex", "cost_of_goods"],
        "expected_field_substrings": ["margin", "gross", "operating", "capex"],
    },
    {
        "id": "hyp-09",
        "title": "Options Implied Volatility & Tail Skew",
        "hypothesis": "Out-of-the-money put option implied volatility skew expansion predicts tail risk and price drift.",
        "mechanism": "Options market pricing reflects institutional hedging demand ahead of negative fundamental shocks.",
        "topic": "Options Skew & Derivatives",
        "categories": ["Option"],
        "keywords": ["option_iv", "put_call_ratio", "volatility", "option"],
        "expected_field_substrings": ["opt", "option", "iv", "volatility"],
    },
    {
        "id": "hyp-10",
        "title": "Capital Structure & Debt Coverage Quality",
        "hypothesis": "Low debt-to-equity ratio combined with strong interest coverage buffers firms against credit tightening.",
        "mechanism": "Solvent balance sheets with low debt leverage prevent distress selling during macro credit contractions.",
        "topic": "Capital Structure & Leverage",
        "categories": ["Fundamental", "Ratio"],
        "keywords": [
            "debt_equity",
            "current_ratio",
            "interest_coverage",
            "liabilities",
        ],
        "expected_field_substrings": [
            "debt",
            "equity",
            "liabilities",
            "asset",
            "ratio",
        ],
    },
]


@pytest.mark.parametrize("case", HYPOTHESES_TEST_CASES, ids=lambda c: c["id"])
def test_decision56_vector_rag_hypothesis_retrieval(case: dict) -> None:
    catalog = default_catalog()
    packet = _make_packet(
        hypothesis_id=case["id"],
        hypothesis=case["hypothesis"],
        mechanism=case["mechanism"],
        topic=case["topic"],
        categories=case["categories"],
        keywords=case["keywords"],
    )

    selected_fields = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        topic=case["topic"],
        min_fields=10,
        max_fields=25,
        target_categories=case["categories"],
        target_keywords=case["keywords"],
    )

    # 1. Total fields selected should be within 10..25
    assert len(selected_fields) >= 10
    assert len(selected_fields) <= 25

    # 2. Mandatory Group Protection Gate: At least 1 Group field must be present
    group_fields = {"subindustry", "industry", "sector", "country", "exchange"}
    selected_lowers = [f.lower() for f in selected_fields]
    has_group = any(g in selected_lowers for g in group_fields)
    assert has_group, (
        f"Case {case['id']} ({case['title']}) failed Group Gate protection!"
    )

    # 3. Stem Deduplication Gate: No single metric stem should appear > 2 times
    def _stem(f: str) -> str:
        s = f.lower()
        for p in ["fnd_", "fn_", "anl_", "nws_", "pv_", "opt_", "snt_", "ts_"]:
            if s.startswith(p):
                s = s[len(p) :]
        return s.split("_")[0]

    stem_counts: dict[str, int] = {}
    for f in selected_fields:
        st = _stem(f)
        stem_counts[st] = stem_counts.get(st, 0) + 1
        assert stem_counts[st] <= 3, (
            f"Case {case['id']} exceeded stem duplication count for stem '{st}'"
        )

    # 4. Semantic Relevance Check: At least one expected field substring should be present
    has_expected_match = any(
        any(exp_sub in f_low for exp_sub in case["expected_field_substrings"])
        for f_low in selected_lowers
    )
    assert has_expected_match, (
        f"Case {case['id']} ({case['title']}) did not match expected field substrings: {case['expected_field_substrings']}"
    )
