"""Research-idea and strategist prompts follow the official guidance without typed priming.

The live research-idea prompt was built outside the contract, scoped research to four data
types (no News or Social Media, although both are catalog categories), listed example
frictions and typed a horizon range. Official dataset-linked paper titles now name
mechanisms per catalog category. The strategist learns the official overfitting and
robustness guidance (FAQ "OS and IS Sharpe", sub-universe test article).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from brain_research.application.research_literature import dataset_literature
from brain_research.llm_contracts.strategist.prompts import (
    build_strategist_system_prompt,
)
from brain_research.llm_contracts.synthesis.prompts import (
    build_live_research_idea_system_prompt,
    build_live_research_idea_user_prompt,
)


def _user_prompt() -> str:
    return build_live_research_idea_user_prompt(
        topic_context="",
        universe_context="Target Universe: TOP3000\n",
        memory_section="",
        experiments_section="",
        feedback_section="",
    )


def test_research_scope_is_the_catalog_not_a_typed_list_of_data_types() -> None:
    prompt = _user_prompt()

    assert "available catalog categories" in prompt
    assert "equity option volatility" not in prompt
    assert "e.g." not in prompt
    assert not re.search(r"\d+\s+to\s+\d+\s+days", prompt)


def test_literature_titles_are_rendered_per_category_without_formulas(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "research_papers"
    folder.mkdir()
    (folder / "dataset_research_papers.json").write_text(
        json.dumps(
            [
                {
                    "dataset_id": "news18",
                    "category": {"id": "news", "name": "News"},
                    "papers": [
                        {"title": "Research Paper 01: The Momentum of News"},
                        {"title": "Research Paper 01: The Momentum of News"},
                    ],
                },
                {
                    "dataset_id": "pv1",
                    "category": {"id": "pv", "name": "Price Volume"},
                    "papers": [{"title": "Research Paper 07: Liquidity Shocks"}],
                },
            ]
        ),
        encoding="utf-8",
    )

    literature = dataset_literature(tmp_path, ["NEWS", "FUNDAMENTAL"])
    assert literature == {"NEWS": ["The Momentum of News"]}

    prompt = build_live_research_idea_system_prompt(
        "Available Catalog Categories: NEWS", literature
    )
    assert "- NEWS: The Momentum of News" in prompt
    assert "Research Paper" not in prompt


def test_missing_literature_file_yields_no_section(tmp_path: Path) -> None:
    assert dataset_literature(tmp_path, ["NEWS"]) == {}
    assert "LITERATURE" not in build_live_research_idea_system_prompt("x", {})


def test_strategist_knows_the_official_overfitting_and_robustness_guidance() -> None:
    prompt = build_strategist_system_prompt()

    assert "Overfitting" in prompt and "out-of-sample" in prompt
    assert "Robustness" in prompt and "sub-universe" in prompt
