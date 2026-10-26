"""Tests verifying Qdrant concurrency in-memory fallback and Strategist objective trade-off prompt (ADR-207)."""

from __future__ import annotations

from unittest.mock import patch

from brain_research.adapters.vector_store import get_vector_store_client
from brain_research.llm_contracts.strategist.prompts import STRATEGIST_SYSTEM_PROMPT


def test_get_vector_store_client_falls_back_when_file_locked() -> None:
    """Verify that get_vector_store_client creates an in-memory instance if disk directory is locked."""
    with patch("os.makedirs"):
        with patch(
            "qdrant_client.QdrantClient.__init__",
            side_effect=[RuntimeError("Storage folder is already accessed"), None],
        ):
            with patch(
                "brain_research.adapters.vector_store.ensure_catalog_indexed"
            ) as mock_index:
                client = get_vector_store_client(path="/tmp/mock_locked_qdrant_path")
                assert client is not None
                mock_index.assert_called_once()


def test_strategist_system_prompt_has_objective_turnover_tradeoff_guidance() -> None:
    """Verify Strategist prompt explains high turnover dampening on Fitness without discouraging turnover compression."""
    assert "turnover" in STRATEGIST_SYSTEM_PROMPT.lower()
    assert "Fitness = Sharpe * sqrt(" in STRATEGIST_SYSTEM_PROMPT
    assert "operator recipes" in STRATEGIST_SYSTEM_PROMPT
    assert "never penalized" not in STRATEGIST_SYSTEM_PROMPT.lower()
