"""Unit tests for CLI theme specification, 0-indexed iterations, and memory-driven paper rotation."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.cartography import FactorTheme
from main import build_parser


def test_cli_parser_supports_theme() -> None:
    """AC-1: CLI run command must accept an optional --theme flag."""
    parser = build_parser()
    args = parser.parse_args(["run", "--theme", "volume_liquidity"])
    assert args.theme == "volume_liquidity"

    args_default = parser.parse_args(["run"])
    assert args_default.theme is None


def test_run_once_iteration_1_uses_0_indexed_theme(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-2: iteration-1 must map to iter_num=0, selecting ANALYST_SENTIMENT (index 0)."""
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'test_0_indexed.db'}",
            wqb_adapter_mode="fixture",
        )
    )

    resolved_theme_calls: list[FactorTheme | str | None] = []
    iteration_idx_calls: list[int | None] = []

    def fake_resolve_sources(
        theme: FactorTheme | str | None = None,
        hypothesis: str | None = None,
        start_index: int | None = None,
        iteration_index: int | None = None,
    ) -> list[str]:
        resolved_theme_calls.append(theme)
        iteration_idx_calls.append(iteration_index)
        return ["https://export.arxiv.org/api/query?search_query=test"]

    monkeypatch.setattr(service, "_resolve_sources", fake_resolve_sources)

    built_packets: list[dict[str, Any]] = []

    def fake_build_research_packet(uris: list[str], **kwargs: Any) -> Any:
        built_packets.append(kwargs)
        mock_packet = MagicMock()
        mock_packet.hypothesis = "test hypothesis"
        mock_packet.has_falsifiable_contract = True
        mock_packet.hypothesis_payload = None
        return mock_packet

    monkeypatch.setattr(service, "_build_research_packet", fake_build_research_packet)

    class DummyGraph:
        def invoke(self, state: Any, *args: Any, **kwargs: Any) -> Any:
            return state

    monkeypatch.setattr(
        "brain_research.application.service.build_autonomous_workflow",
        lambda **kwargs: DummyGraph(),
    )
    monkeypatch.setattr(service, "_persist", lambda state: None)

    try:
        service.run_once(iteration_id="iteration-1")
    finally:
        service.close()

    assert len(resolved_theme_calls) == 1
    # iteration-1 -> index 0 -> ANALYST_SENTIMENT
    assert resolved_theme_calls[0] == FactorTheme.ANALYST_SENTIMENT
    assert iteration_idx_calls[0] == 0


def test_run_once_loads_memory_and_passes_seen_titles_and_cartography(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-3: _run_once must load memory prior to packet building and pass seen_titles and cartography."""
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'test_memory.db'}",
            wqb_adapter_mode="fixture",
        )
    )

    fake_memory = {
        "cartography": {
            "theme_experiment_counts": {"analyst_sentiment": 10},
        },
        "hypotheses": [
            {
                "hypothesis_id": "hyp-1",
                "goal_id": "goal-1",
                "title": "Seen Paper A",
                "statement": "Statement A",
                "status": "ACTIVE",
            },
            {
                "hypothesis_id": "hyp-2",
                "goal_id": "goal-1",
                "title": "Seen Paper B",
                "statement": "Statement B",
                "status": "ACTIVE",
            },
        ],
        "findings": [
            {
                "finding_id": "find-1",
                "hypothesis_id": "hyp-1",
                "conclusion": "Conclusion C",
                "evidence_summary": "Seen Paper C",
            }
        ],
    }
    monkeypatch.setattr(service.repository, "load_research_memory", lambda: fake_memory)

    built_kwargs: list[dict[str, Any]] = []

    def fake_build_research_packet(uris: list[str], **kwargs: Any) -> Any:
        built_kwargs.append(kwargs)
        mock_packet = MagicMock()
        mock_packet.hypothesis = "test hypothesis"
        mock_packet.has_falsifiable_contract = True
        mock_packet.hypothesis_payload = None
        return mock_packet

    monkeypatch.setattr(service, "_build_research_packet", fake_build_research_packet)
    monkeypatch.setattr(
        service, "_resolve_sources", lambda *args, **kwargs: ["synthetic://test"]
    )

    class DummyGraph:
        def invoke(self, state: Any, *args: Any, **kwargs: Any) -> Any:
            return state

    monkeypatch.setattr(
        "brain_research.application.service.build_autonomous_workflow",
        lambda **kwargs: DummyGraph(),
    )
    monkeypatch.setattr(service, "_persist", lambda state: None)

    try:
        service.run_once(iteration_id="iteration-1")
    finally:
        service.close()

    assert len(built_kwargs) == 1
    seen_titles = built_kwargs[0].get("seen_titles")
    assert seen_titles is not None
    assert "Seen Paper A" in seen_titles
    assert "Seen Paper B" in seen_titles


def test_run_once_respects_explicit_theme(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-1b: When theme is explicitly passed, _run_once must honor it."""
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'test_explicit_theme.db'}",
            wqb_adapter_mode="fixture",
        )
    )

    resolved_theme_calls: list[FactorTheme | str | None] = []

    def fake_resolve_sources(
        theme: FactorTheme | str | None = None,
        hypothesis: str | None = None,
        start_index: int | None = None,
        iteration_index: int | None = None,
    ) -> list[str]:
        resolved_theme_calls.append(theme)
        return ["https://export.arxiv.org/api/query?search_query=test"]

    monkeypatch.setattr(service, "_resolve_sources", fake_resolve_sources)

    def fake_build_research_packet(uris: list[str], **kwargs: Any) -> Any:
        mock_packet = MagicMock()
        mock_packet.hypothesis = "test hypothesis"
        mock_packet.has_falsifiable_contract = True
        mock_packet.hypothesis_payload = None
        return mock_packet

    monkeypatch.setattr(service, "_build_research_packet", fake_build_research_packet)

    class DummyGraph:
        def invoke(self, state: Any, *args: Any, **kwargs: Any) -> Any:
            return state

    monkeypatch.setattr(
        "brain_research.application.service.build_autonomous_workflow",
        lambda **kwargs: DummyGraph(),
    )
    monkeypatch.setattr(service, "_persist", lambda state: None)

    try:
        service.run_once(theme="volume_liquidity")
    finally:
        service.close()

    assert len(resolved_theme_calls) == 1
    assert resolved_theme_calls[0] == "volume_liquidity"
