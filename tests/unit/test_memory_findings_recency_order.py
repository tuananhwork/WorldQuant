"""Findings shown to the hypothesis stage are the newest, not the first ever recorded."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_research import ResearchFinding

BASE = datetime(2026, 10, 1, tzinfo=UTC)


def _finding(idx: int, *, positive: bool) -> ResearchFinding:
    return ResearchFinding(
        finding_id=f"f-{idx}",
        hypothesis_id=f"hyp-{idx}",
        conclusion=f"conclusion {idx}",
        confidence=0.95 if positive else 0.4,
        failure_patterns=[] if positive else ["THRESHOLD_FAILED:sharpe"],
        created_at=BASE + timedelta(hours=idx),
    )


def test_positive_seeds_and_falsified_mechanisms_are_newest_first() -> None:
    memory = ResearchMemory()
    # Recorded oldest first, as the memory grows over time.
    memory.findings.extend(_finding(i, positive=i % 2 == 0) for i in range(10))

    seeds, falsified = memory.get_topic_scaffolded_findings(category=None)

    assert [f.hypothesis_id for f in seeds] == [
        "hyp-8",
        "hyp-6",
        "hyp-4",
        "hyp-2",
        "hyp-0",
    ]
    assert [f.hypothesis_id for f in falsified] == [
        "hyp-9",
        "hyp-7",
        "hyp-5",
        "hyp-3",
        "hyp-1",
    ]
