"""Script executing 10 real LLM calls through the Research -> LLM Hypothesis Formulation -> Dense Vector RAG Field Selection pipeline.

Logs raw prompts, raw LLM outputs, vector retrieval scores, and final selected prompt fields to real_llm_10_runs_hypothesis_field_selection.log.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from brain_research.adapters.vector_store import (
    index_catalog_datafields,
    search_vector_datafields,
)
from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.application.generation import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.hypothesis import HypothesisFormulation

# Ensure environment has LLM API key for local proxy
os.environ["LLM_API_KEY"] = os.environ.get("LLM_API_KEY", "sk-cliproxy-local")

LOG_FILE = Path("real_llm_10_runs_hypothesis_field_selection.log")

RESEARCH_TOPICS = [
    {
        "id": "topic-01",
        "title": "Earnings Quality & Capital Efficiency",
        "claim": "Firms with high ROIC and low accruals quality exhibit persistent cashflow profitability and excess cross-sectional returns.",
        "categories": ["Fundamental", "Ratio"],
    },
    {
        "id": "topic-02",
        "title": "Analyst Forecast Revisions & Estimate Momentum",
        "claim": "Upward analyst earnings forecast revisions relative to sector peers predict short-term stock return momentum.",
        "categories": ["Analyst"],
    },
    {
        "id": "topic-03",
        "title": "Short Interest Squeeze & Borrow Fee Dynamics",
        "claim": "High short interest ratio combined with escalating borrow fees creates short-squeeze upside price momentum.",
        "categories": ["News", "Alternative"],
    },
    {
        "id": "topic-04",
        "title": "News Sentiment & Social Media Buzz Discrepancy",
        "claim": "Positive news sentiment spikes combined with high social media volume signal institutional accumulation ahead of earnings.",
        "categories": ["News", "Social Media"],
    },
    {
        "id": "topic-05",
        "title": "Realized Downside Volatility & Option Volatility Skew",
        "claim": "Asymmetric downside realized volatility relative to upside volatility signals institutional hedging demand and downside return drift.",
        "categories": ["Price Volume"],
    },
    {
        "id": "topic-06",
        "title": "Volume Liquidity Imbalance & Consolidation Breakouts",
        "claim": "Abnormal volume turnover expansion during narrow price range consolidation indicates stealth institutional order execution.",
        "categories": ["Price Volume"],
    },
    {
        "id": "topic-07",
        "title": "Free Cash Flow Yield & Capital Allocation Efficiency",
        "claim": "High free cash flow yield relative to enterprise value delivers long-term valuation mean reversion alpha.",
        "categories": ["Fundamental", "Valuation"],
    },
    {
        "id": "topic-08",
        "title": "Supply Chain Cost Pressure & Operating Margin Compression",
        "claim": "Sector-level supply chain cost pressure metrics lead corporate operating margin compression with a multi-quarter lag.",
        "categories": ["Fundamental", "Macro"],
    },
    {
        "id": "topic-09",
        "title": "Options Implied Volatility Surface & Put/Call Skew",
        "claim": "Out-of-the-money put option implied volatility skew expansion predicts tail risk and negative price drift.",
        "categories": ["Option"],
    },
    {
        "id": "topic-10",
        "title": "Capital Structure Leverage & Interest Coverage Buffer",
        "claim": "Low debt-to-equity ratio combined with strong interest coverage buffers firms against credit tightening and delivers risk-adjusted returns.",
        "categories": ["Fundamental", "Ratio"],
    },
]

SYSTEM_PROMPT = """You are a WorldQuant BRAIN quantitative alpha researcher formulating a falsifiable economic hypothesis.
Given a research claim, formulate a detailed economic hypothesis formulation containing:
1. title: Concise descriptive title
2. statement: Economically grounded falsifiable hypothesis statement
3. mechanism: Quantitative mechanism explaining why the driver creates alpha
4. target_categories: Primary catalog categories (e.g. Fundamental, Analyst, News, Price Volume, Option, Social Media)
5. target_field_keywords: Relevant catalog data field names/keywords (e.g. roic, roa, est_eps, borrow_fee, news_sentiment, volume, vwap, debt_equity)
6. expected_direction: Expected direction ("positive" or "negative")
7. falsification_criteria: Falsification criteria list
Return a strict JSON conforming to HypothesisFormulation."""


def main():
    settings = Settings()
    catalog = default_catalog()
    client = OpenAICompatibleClient(settings)

    print("Indexing catalog into local Qdrant Vector DB (BAAI/bge-small-en-v1.5)...")
    index_count = index_catalog_datafields(catalog=catalog, collection_name="wq_datafields")
    print(f"Indexed {index_count} catalog fields into vector store.")

    logs = []
    logs.append("=================================================================================")
    logs.append("=== RAW LOG: 10 REAL LLM CALLS ON RESEARCH -> HYPOTHESIS -> DATAFIELDS SELECTION ===")
    logs.append("=================================================================================")
    logs.append(f"Timestamp: {datetime.now(timezone.utc).isoformat()}")
    logs.append(f"LLM Base URL: {settings.llm_base_url}")
    logs.append(f"LLM Model Name: {client.current_model_name}")
    logs.append(f"Catalog Total Fields Count: {len(catalog.fields)}")
    logs.append("=" * 81)
    logs.append("")

    group_fields = {"subindustry", "industry", "sector", "country", "exchange"}

    for idx, topic_info in enumerate(RESEARCH_TOPICS, start=1):
        print(f"[{idx}/10] Calling Real LLM for Topic: {topic_info['title']}...")
        now = datetime.now(timezone.utc)
        user_prompt = f"Research Topic: {topic_info['title']}\nResearch Claim: {topic_info['claim']}\nPreferred Categories: {topic_info['categories']}"

        # 1. REAL LLM CALL via complete_json
        formulation: HypothesisFormulation = client.complete_json(
            system=SYSTEM_PROMPT,
            user=user_prompt,
            response_model=HypothesisFormulation,
            temperature=0.5,
            strict_schema=False,
        )

        # 2. Build ResearchPacket using LLM formulation outputs
        claim = ResearchClaim(
            claim_id=f"claim-{idx:02d}",
            text=formulation.mechanism or topic_info["claim"],
            source_ids=[f"src-{idx:02d}"],
            as_of=now,
            leakage_checked=True,
        )
        packet = ResearchPacket(
            packet_id=f"pkt-{idx:02d}",
            hypothesis=formulation.statement,
            mechanism=formulation.mechanism or topic_info["claim"],
            target_categories=formulation.target_categories or topic_info["categories"],
            target_field_keywords=formulation.target_field_keywords or [],
            source_manifest=[f"src-{idx:02d}"],
            claims=[claim],
            created_at=now,
        )

        # 3. Dense Vector Search Preview
        q_text = f"{formulation.statement} {formulation.mechanism or ''} {' '.join(formulation.target_field_keywords or [])}".strip()
        vector_matches = search_vector_datafields(q_text, top_k=10, collection_name="wq_datafields")

        # 4. Hybrid Retrieval + RRF + Quotas Datafields Selection
        selected_fields = retrieve_semantic_fields(
            catalog=catalog,
            packet=packet,
            topic=topic_info["title"],
            min_fields=10,
            max_fields=25,
            target_categories=packet.target_categories,
            target_keywords=packet.target_field_keywords,
        )

        has_group = any(f.lower() in group_fields for f in selected_fields)

        # Append Raw Log Entry
        logs.append("#################################################################################")
        logs.append(f"### RUN #{idx:02d} / 10 | TOPIC: {topic_info['title']}")
        logs.append("#################################################################################")
        logs.append(f"Timestamp: {datetime.now(timezone.utc).isoformat()}")
        logs.append(f"Raw Input Topic Claim: {topic_info['claim']}")
        logs.append("")
        logs.append("--- [RAW LLM SYSTEM PROMPT] ---")
        logs.append(SYSTEM_PROMPT)
        logs.append("")
        logs.append("--- [RAW LLM USER PROMPT] ---")
        logs.append(user_prompt)
        logs.append("")
        logs.append("--- [RAW LLM RESPONSE PAYLOAD (HypothesisFormulation)] ---")
        logs.append(json.dumps(formulation.model_dump(mode="json"), indent=2))
        logs.append("")
        logs.append("--- [LOCAL DENSE VECTOR RAG PREVIEW (Top 10 Qdrant BGE-Small Matches)] ---")
        for v_idx, match in enumerate(vector_matches, start=1):
            logs.append(f"  Rank {v_idx:02d} | Similarity Score: {match['score']:.4f} | Name: {match['name']} | Category: {match['category']} | Description: {match['description'][:70]}")
        logs.append("")
        logs.append("--- [FINAL SELECTION: DENSE VECTOR RAG + BM25 RRF + QUOTAS + STEM DEDUP] ---")
        logs.append(f"Total Selected Datafields Count: {len(selected_fields)}")
        logs.append(f"Group Field Preserved Check: {has_group}")
        logs.append("Selected Prompt Fields List:")
        logs.append(json.dumps(selected_fields, indent=2))
        logs.append("")
        logs.append("=" * 81)
        logs.append("")

    with open(LOG_FILE, "w", encoding="utf-8") as f_out:
        f_out.write("\n".join(logs))

    print(f"\nSUCCESS! 10 Real LLM calls completed. Raw log saved to {LOG_FILE.absolute()}")


if __name__ == "__main__":
    main()
