#!/usr/bin/env python3
"""Run 10 live real-world LLM rounds through ResearchAgent -> HypothesisAgent -> DataCartographerAgent.

Audits whether the datafields selected by the DataCartographerAgent achieve 100%
concept-to-datafield parity across diverse research hypotheses.

Usage:
    uv run python scripts/probe_data_cartographer_pipeline.py --rounds 10
"""

from __future__ import annotations

# ruff: noqa: E402
import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

# Add project root to path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from brain_research.agents.data_cartographer.agent import (
    DataCartographerAgent,  # noqa: E402
)
from brain_research.application.llm import (  # noqa: E402
    OpenAICompatibleClient,
)
from brain_research.application.research_synthesis import (  # noqa: E402
    PureLLMResearchGenerator,
    assemble_research_packet_from_llm_idea,
)
from brain_research.config import load_settings  # noqa: E402
from brain_research.domain.alpha import resolve_active_catalog  # noqa: E402
from brain_research.domain.manager import FactorTheme  # noqa: E402
from brain_research.domain.models_research import ResearchGoal
from brain_research.domain.run_state import GraphStateModel, initial_state  # noqa: E402
from brain_research.graph.nodes.hypothesis_nodes import (  # noqa: E402
    _hypothesis_agent,
)
from brain_research.llm_contracts.cartography import DataCartographyContract

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("probe_pipeline")


def run_single_live_round(
    round_idx: int,
    theme: FactorTheme,
    settings: Any,
    client: OpenAICompatibleClient,
    catalog: Any,
) -> dict[str, Any]:
    """Execute one live round: Research -> Hypothesis -> DataCartographer."""
    logger.info("=== STARTING LIVE ROUND %02d (Theme: %s) ===", round_idx + 1, theme.value)
    t0 = time.time()

    # 1. Research Agent (Pure LLM Idea Generation)
    research_gen = PureLLMResearchGenerator(client=client, settings=settings, catalog=catalog)
    idea = research_gen.generate_idea(
        theme=theme.value,
    )
    logger.info("Round %02d: Research Idea formulated: '%s'", round_idx + 1, idea.anomaly_name)

    packet = assemble_research_packet_from_llm_idea(idea=idea, catalog=catalog, theme=theme.value)

    # 2. Hypothesis Agent (Hypothesis & Atomic Concept Formulation via production node)
    goal = ResearchGoal(
        goal_id=f"goal-probe-round-{round_idx + 1}",
        description=f"Explore {idea.anomaly_name}",
        max_hypotheses=1,
    )
    st_model = GraphStateModel.from_state(initial_state(run_id=f"run-probe-round-{round_idx + 1}"))
    st_model = st_model.model_copy(
        update={
            "research_packet": packet,
            "research_goal": goal,
            "catalog": catalog,
            "research_topic": theme.value,
        }
    )
    hyp_node_res = _hypothesis_agent(st_model.to_state(), llm_client=client)
    merged_hyp_state = {**st_model.to_state(), **hyp_node_res}
    updated_hyp_model = GraphStateModel.from_state(merged_hyp_state)
    hypothesis = updated_hyp_model.current_hypothesis
    if not hypothesis:
        raise RuntimeError(f"Hypothesis formulation produced no current_hypothesis for round {round_idx + 1}")
    logger.info("Round %02d: Hypothesis formulated: '%s'", round_idx + 1, hypothesis.title)
    concepts = hypothesis.target_data_descriptions or []
    logger.info("Round %02d: Required Atomic Concepts (%d): %s", round_idx + 1, len(concepts), concepts)

    # 3. DataCartographer Agent (Autonomous Exploration & Mapping)
    cartographer = DataCartographerAgent(llm_client=client, catalog=catalog, max_turns=6)
    hyp_dict = hypothesis.model_dump(mode="json")
    alloc_contract = {
        "target_categories": list(hypothesis.target_categories or []),
        "target_datasets": ["analyst4", "fundamental6", "option8", "pv1"],
    }
    runtime_env = {"target_universe": "TOP3000", "market_delay": 1, "min_required_coverage": 0.65}

    contract: DataCartographyContract = cartographer.explore_and_map(
        hypothesis=hyp_dict,
        allocation_contract=alloc_contract,
        runtime_environment=runtime_env,
    )

    elapsed = time.time() - t0
    logger.info("Round %02d: DataCartography completed in %.2fs with %d fields", round_idx + 1, elapsed, len(contract.final_selected_fields))

    # Evaluate concept coverage parity
    field_obj_map = {f.name.lower(): f for f in catalog.fields}
    covered_concepts = []
    uncovered_concepts = []

    for c in concepts:
        c_low = c.lower()
        matched = False
        for f_name in contract.final_selected_fields:
            f_meta = field_obj_map.get(f_name.lower())
            if not f_meta:
                continue
            desc_low = str(f_meta.description or "").lower()
            name_low = f_name.lower()
            # Check semantic match between field and concept
            c_tokens = set(c_low.split())
            if any(t in name_low or t in desc_low for t in c_tokens if len(t) > 3):
                matched = True
                break
        if matched:
            covered_concepts.append(c)
        else:
            uncovered_concepts.append(c)

    # Check dataset distribution
    by_dataset: dict[str, int] = {}
    for f in contract.final_selected_fields:
        f_meta = field_obj_map.get(f.lower())
        ds = f_meta.dataset_id if f_meta else "unknown"
        by_dataset[ds] = by_dataset.get(ds, 0) + 1

    return {
        "round": round_idx + 1,
        "theme": theme.value,
        "anomaly_title": idea.anomaly_name,
        "hypothesis_statement": hypothesis.statement,
        "required_concepts_count": len(concepts),
        "required_concepts": concepts,
        "selected_fields_count": len(contract.final_selected_fields),
        "selected_fields": contract.final_selected_fields,
        "mapped_concepts": [m.model_dump(mode="json") for m in contract.mapped_concepts],
        "dataset_distribution": by_dataset,
        "grouping_field": contract.suggested_grouping_field,
        "elapsed_seconds": round(elapsed, 2),
        "parity_covered_count": len(covered_concepts),
        "parity_uncovered_count": len(uncovered_concepts),
        "parity_ratio": round(len(covered_concepts) / len(concepts) if concepts else 1.0, 2),
        "uncovered_concepts_sample": uncovered_concepts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe DataCartographer pipeline across live LLM rounds")
    parser.add_argument("--rounds", type=int, default=10, help="Number of live rounds to run (default: 10)")
    parser.add_argument("--output", type=str, default=".local/data_cartographer_probe_results.json", help="Output JSON path")
    args = parser.parse_args()

    settings = load_settings()
    catalog = resolve_active_catalog()
    logger.info("Loaded active catalog with %d fields", len(catalog.fields))

    themes = [
        FactorTheme.PRICE_MOMENTUM_REVERSAL,
        FactorTheme.VOLUME_LIQUIDITY,
        FactorTheme.FUNDAMENTAL_VALUATION,
        FactorTheme.QUALITY_PROFITABILITY,
        FactorTheme.ANALYST_SENTIMENT,
        FactorTheme.VOLATILITY_RISK,
        FactorTheme.MACRO_CROSS_ASSET,
        FactorTheme.PRICE_MOMENTUM_REVERSAL,
        FactorTheme.FUNDAMENTAL_VALUATION,
        FactorTheme.ANALYST_SENTIMENT,
    ]

    results = []
    with OpenAICompatibleClient(settings) as client:
        for idx in range(min(args.rounds, len(themes))):
            theme = themes[idx]
            try:
                res = run_single_live_round(
                    round_idx=idx,
                    theme=theme,
                    settings=settings,
                    client=client,
                    catalog=catalog,
                )
                results.append(res)
            except Exception as exc:
                logger.error("Round %02d failed with exception: %s", idx + 1, exc, exc_info=True)
                results.append({"round": idx + 1, "theme": theme.value, "status": "FAILED", "error": str(exc)})

    # Save results
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    logger.info("Saved %d round results to %s", len(results), out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
