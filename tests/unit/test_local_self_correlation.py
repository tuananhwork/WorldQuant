"""Local self-correlation reproduces the platform figure and fills in when /check is pending.

The platform's SELF_CORRELATION is the Pearson correlation of daily PnL with each submitted
alpha over the four years ending at the last shared trading day (verified against /check on
three live alphas to within 0.0011).
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session

from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter
from brain_research.application.self_correlation import (
    apply_self_correlation,
    read_self_correlation,
)
from brain_research.config import Settings
from brain_research.domain.correlation_proxy import LocalCorrelationProxy
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.persistence.models import KnownOsDailyPnlRecord
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)


def _days(start: date, count: int) -> list[str]:
    out: list[str] = []
    day = start
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def _five_year_pair() -> tuple[dict[str, float], dict[str, float]]:
    """Identical over the last four years, opposite before that."""
    dates = _days(date(2019, 1, 1), 1305)
    cutoff = "2020-01-01"
    base = {d: math.sin(i / 7.0) + 0.3 * math.cos(i / 3.0) for i, d in enumerate(dates)}
    other = {d: (-v if d < cutoff else v) for d, v in base.items()}
    return base, other


def test_correlation_uses_the_trailing_four_year_window() -> None:
    candidate, submitted = _five_year_pair()
    proxy = LocalCorrelationProxy(os_alpha_daily_pnl_history={"os-1": submitted})

    _, max_corr, alpha_id = proxy.check_candidate_correlation(candidate, threshold=0.7)

    assert alpha_id == "os-1"
    assert max_corr == pytest.approx(1.0, abs=1e-3)


def test_an_alpha_is_never_correlated_with_itself() -> None:
    candidate, submitted = _five_year_pair()
    proxy = LocalCorrelationProxy(
        os_alpha_daily_pnl_history={"self": candidate, "os-1": submitted}
    )

    _, max_corr, alpha_id = proxy.check_candidate_correlation(
        candidate, threshold=0.7, exclude_alpha_id="self"
    )

    assert alpha_id == "os-1"


class _Browser:
    def __init__(
        self, check: dict[str, Any] | None, local: tuple[float, str] | None
    ) -> None:
        self.check = check
        self.local = local
        self.local_calls = 0

    def fetch_alpha_check(self, alpha_id: str) -> dict[str, dict[str, Any]]:
        return {"SELF_CORRELATION": self.check} if self.check is not None else {}

    def local_self_correlation(self, alpha_id: str) -> tuple[float, str | None] | None:
        self.local_calls += 1
        return self.local


def _decision() -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id="cand-1",
        policy_version="p",
        passed=True,
        scorecard={"sharpe": 1.25},
    )


def test_platform_value_wins_when_the_check_has_finished() -> None:
    browser = _Browser({"result": "PASS", "value": 0.41}, local=(0.9, "os-1"))

    reading = read_self_correlation(browser, "alpha-1", limit=0.7)

    assert (reading.source, reading.value, reading.passed) == ("PLATFORM", 0.41, True)
    assert browser.local_calls == 0


def test_pending_platform_check_falls_back_to_local_and_rejects_over_the_limit() -> (
    None
):
    browser = _Browser({"result": "PENDING", "value": None}, local=(0.715, "kqVwV1eP"))

    reading = read_self_correlation(browser, "alpha-1", limit=0.7)
    decision = apply_self_correlation(_decision(), reading)

    assert reading.source == "LOCAL"
    assert decision.passed is False
    assert decision.scorecard["self_correlation"] == 0.715
    assert decision.self_correlation_source == "LOCAL"
    assert decision.rejection_reasons[-1].startswith("WQ_CHECK_FAILED:SELF_CORRELATION")


def test_local_value_under_the_limit_keeps_the_pass_and_records_the_value() -> None:
    reading = read_self_correlation(
        _Browser(None, local=(0.45, "os-2")), "a", limit=0.7
    )

    decision = apply_self_correlation(_decision(), reading)

    assert decision.passed is True
    assert decision.scorecard["self_correlation"] == 0.45


def test_malformed_local_result_counts_as_unavailable() -> None:
    browser = _Browser(None, local=None)
    browser.local = "not-a-reading"  # type: ignore[assignment]

    assert read_self_correlation(browser, "a", limit=0.7).source == "UNAVAILABLE"


def test_gated_decision_survives_graph_state_validation() -> None:
    from brain_research.domain.run_state import GraphStateModel

    reading = read_self_correlation(
        _Browser(None, local=(0.45, "os-2")), "a", limit=0.7
    )
    decision = apply_self_correlation(_decision(), reading)

    state = GraphStateModel(run_id="run-1", evaluation=decision)
    restored = GraphStateModel.from_state(state.to_state())

    assert restored.evaluation is not None
    assert restored.evaluation.self_correlation_source == "LOCAL"


def test_no_platform_or_local_data_leaves_the_decision_unchanged() -> None:
    reading = read_self_correlation(
        _Browser(None, local=None), "a", limit=0.7, sleep=lambda _: None
    )

    assert reading.source == "UNAVAILABLE"
    assert apply_self_correlation(_decision(), reading) == _decision()


def test_adapter_computes_local_value_from_stored_os_pnl(tmp_path: Path) -> None:
    candidate, submitted = _five_year_pair()
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'corr.db'}", wqb_cookie_string="c=1"
    )
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    with Session(engine) as s:
        s.add(
            KnownOsDailyPnlRecord(
                alpha_id="os-1",
                daily_pnl_json=submitted,
                updated_at=datetime(2026, 10, 28, tzinfo=UTC),
            )
        )
        s.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/alphas/cand-alpha/recordsets/daily-pnl")
        return httpx.Response(
            200, json={"records": [[d, v] for d, v in candidate.items()]}
        )

    adapter = BrainDirectApiAdapter(
        settings, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )

    result = adapter.local_self_correlation("cand-alpha")

    assert result is not None
    assert result[0] == pytest.approx(1.0, abs=1e-3)
    assert result[1] == "os-1"


def test_is_pass_report_names_the_self_correlation_source() -> None:
    from brain_research.application.alpha_pass_report import is_pass_payload
    from brain_research.domain.run_events import format_progress_line

    reading = read_self_correlation(
        _Browser(None, local=(0.45, "os-2")), "a", limit=0.7
    )
    payload = is_pass_payload(apply_self_correlation(_decision(), reading), "a", 0.7)

    assert payload["self_correlation_status"] == "PASS"
    assert payload["self_correlation_source"] == "LOCAL"
    assert "self_correlation_source=LOCAL" in format_progress_line(
        "run-1", "evaluate", "EVALUATION_COMPLETED", payload
    )


class _LaggingBrowser(_Browser):
    """Daily PnL is not published yet on the first local attempts (live: E563W0QP)."""

    def __init__(self, ready_after: int) -> None:
        super().__init__(
            {"result": "PENDING", "value": None}, local=(0.634, "RR7PbAd1")
        )
        self.ready_after = ready_after

    def local_self_correlation(self, alpha_id: str) -> tuple[float, str | None] | None:
        self.local_calls += 1
        return self.local if self.local_calls > self.ready_after else None

    def daily_pnl_ready(self, alpha_id: str) -> bool:
        return self.local_calls >= self.ready_after


def test_local_estimate_waits_briefly_for_the_daily_pnl() -> None:
    browser = _LaggingBrowser(ready_after=2)
    waits: list[float] = []

    reading = read_self_correlation(browser, "a", limit=0.7, sleep=waits.append)

    assert (reading.source, reading.value) == ("LOCAL", 0.634)
    assert browser.local_calls == 3
    assert waits and all(w > 0 for w in waits)


def test_local_estimate_gives_up_after_its_retries() -> None:
    browser = _LaggingBrowser(ready_after=99)

    reading = read_self_correlation(browser, "a", limit=0.7, sleep=lambda _: None)

    assert reading.source == "UNAVAILABLE"
    assert browser.local_calls <= 5


def test_local_estimate_also_waits_when_the_platform_has_no_check_yet() -> None:
    # Live (88RAvV27, E563W0QP): right after simulation /check returned no checks at all;
    # what matters is that the daily PnL is not published yet.
    browser = _LaggingBrowser(ready_after=1)
    browser.check = None

    reading = read_self_correlation(browser, "a", limit=0.7, sleep=lambda _: None)

    assert (reading.source, reading.value) == ("LOCAL", 0.634)


def test_no_wait_when_the_daily_pnl_is_already_published() -> None:
    browser = _Browser(None, local=None)
    browser.daily_pnl_ready = lambda alpha_id: True  # type: ignore[attr-defined]
    waits: list[float] = []

    read_self_correlation(browser, "a", limit=0.7, sleep=waits.append)

    assert waits == []


def test_graph_browser_agent_exposes_the_self_correlation_sources() -> None:
    # The live graph wraps the adapter in BrowserAgent; without delegation every reading
    # was UNAVAILABLE (d5WqPO6w, 88RAvV27, E563W0QP) because the wrapper lacked the methods.
    from brain_research.agents.browser_agent import BrowserAgent

    adapter = _LaggingBrowser(ready_after=0)
    agent = BrowserAgent(adapter)  # type: ignore[arg-type]

    reading = read_self_correlation(agent, "a", limit=0.7, sleep=lambda _: None)

    assert (reading.source, reading.value) == ("LOCAL", 0.634)


def test_browser_agent_without_adapter_support_reports_unavailable() -> None:
    from unittest.mock import create_autospec

    from brain_research.agents.browser_agent import BrowserAgent
    from brain_research.application.contracts import BrowserAdapter

    agent = BrowserAgent(create_autospec(BrowserAdapter, instance=True))

    reading = read_self_correlation(agent, "a", limit=0.7, sleep=lambda _: None)

    assert reading.source == "UNAVAILABLE"
