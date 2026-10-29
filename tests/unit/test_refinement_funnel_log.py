"""Each refinement reports where the model's proposals went.

run33 made 104 syntax-repair calls in under two hours and 6 of 24 decisions were
REFINEMENT_PRODUCED_NO_CANDIDATES, but the log could not say which filter dropped the
proposals. One progress line per refinement now counts them.
"""

from __future__ import annotations

import logging
from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
    SyntaxRepairResponse,
)

PARENT = "group_neutralize(rank(ts_mean(close, 20)), subindustry)"
VALID = "group_neutralize(rank(ts_mean(close, 10)), subindustry)"
BROKEN = "rank(field_that_does_not_exist_xyz)"
UNRELATED = "group_neutralize(rank(ts_mean(volume, 10)), subindustry)"


class _ProgressCapture(logging.Handler):
    """Collect progress-logger lines directly; other tests may disable propagation."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())

    def __enter__(self) -> "_ProgressCapture":
        logger = logging.getLogger(PROGRESS_LOGGER_NAME)
        self._level = logger.level
        logger.setLevel(logging.INFO)
        logger.addHandler(self)
        return self

    def __exit__(self, *exc: object) -> None:
        logger = logging.getLogger(PROGRESS_LOGGER_NAME)
        logger.removeHandler(self)
        logger.setLevel(self._level)


class _FakeClient:
    model_name = "fake"

    def __init__(self) -> None:
        self.repair_calls = 0

    def complete_json(self, **kwargs: Any) -> Any:
        if kwargs["response_model"] is SyntaxRepairResponse:
            self.repair_calls += 1
            return SyntaxRepairResponse(expression=BROKEN)
        return AlphaRefinementResponse(
            refined_candidates=[
                RefinedAlphaCandidate(expression=VALID),
                RefinedAlphaCandidate(expression=BROKEN),
                RefinedAlphaCandidate(expression=VALID),
                RefinedAlphaCandidate(expression=UNRELATED),
            ]
        )


def test_refinement_logs_one_funnel_line() -> None:
    client = _FakeClient()
    agent = AlphaAgent(catalog=default_catalog(), client=client)
    parent = AlphaCandidate(
        candidate_id="cand-parent", expression=PARENT, fingerprint="fp-parent"
    )

    with _ProgressCapture() as capture:
        refined = agent.refine_candidate_with_llm(parent)

    lines = [line for line in capture.lines if "Refinement funnel" in line]
    assert len(refined) == 1
    assert client.repair_calls == 2
    assert len(lines) == 1
    assert lines[0].startswith(
        "Refinement funnel: 4 proposed, 1 accepted, 0 repaired, 1 invalid, "
        "1 duplicate, 1 off-lineage"
    )
    assert "field_that_does_not_exist_xyz" in lines[0]
    assert lines[0].endswith(
        "; first off-lineage: parent [close] child [volume] parent fields excluded: no"
    )


def test_off_lineage_detail_flags_parent_fields_removed_from_the_prompt() -> None:
    client = _FakeClient()
    agent = AlphaAgent(catalog=default_catalog(), client=client)
    parent = AlphaCandidate(
        candidate_id="cand-parent", expression=PARENT, fingerprint="fp-parent"
    )

    with _ProgressCapture() as capture:
        agent.refine_candidate_with_llm(parent, quarantined_fields=["close"])

    line = next(line for line in capture.lines if "Refinement funnel" in line)
    assert line.endswith("parent fields excluded: yes")
