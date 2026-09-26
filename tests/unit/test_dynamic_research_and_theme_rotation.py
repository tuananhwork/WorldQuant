"""Unit tests for Stateful Theme Rotation, Dynamic arXiv Ingestion, and Rate-Limit Defense.

Validates:
1. Stateful cross-run ThemeSelector rotation driven by historical database records.
2. Dynamic arXiv query pagination avoiding static start=0 and 24-hour cache lock-in.
3. Deduplication of academic evidence via seen_titles and seen_ids in extract_thematic_evidence.
4. SourceCollector HTTP/2 enablement, arXiv rate limiting (>= 3.0s), and backoff defense.
"""

from pathlib import Path

from brain_research.application.research import SourceCollector
from brain_research.application.service import AutonomousRunService
from brain_research.application.thematic_research import (
    build_thematic_sources,
    compute_dynamic_arxiv_offset,
    extract_thematic_evidence,
)
from brain_research.config import Settings
from brain_research.domain.cartography import FactorCartography, FactorTheme
from brain_research.domain.research import SourceSpec
from brain_research.persistence.runtime import DomainStateRepository

SAMPLE_ARXIV_ATOM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>arXiv Search</title>
  <entry>
    <id>http://arxiv.org/abs/2301.00001v1</id>
    <title>Momentum and Trend Following in Cross-Sectional Equities</title>
    <summary>This paper investigates momentum factors in global stock markets.</summary>
    <published>2023-01-10T12:00:00Z</published>
    <category term="q-fin.PM"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2301.00002v1</id>
    <title>High Frequency Order Flow and Liquidity Provisions</title>
    <summary>We analyze microstructure signals and order book dynamics.</summary>
    <published>2023-01-11T14:30:00Z</published>
    <category term="q-fin.TR"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2301.00003v1</id>
    <title>Post-Earnings Announcement Drift and Machine Learning Forecasts</title>
    <summary>Novel PEAD anomaly extraction using gradient boosted trees.</summary>
    <published>2023-01-12T09:15:00Z</published>
    <category term="q-fin.PM"/>
  </entry>
</feed>
"""


def test_stateful_cross_run_theme_rotation(tmp_path: Path):
    """AC-1: AutonomousRunService cycles through all 7 themes across independent runs."""
    db_path = tmp_path / "test_theme_rotation.db"
    settings = Settings(database_url=f"sqlite:///{db_path}")
    service = AutonomousRunService(settings)
    repo = service.repository

    expected_cycle = [
        FactorTheme.ANALYST_SENTIMENT,
        FactorTheme.QUALITY_PROFITABILITY,
        FactorTheme.VOLATILITY_RISK,
        FactorTheme.FUNDAMENTAL_VALUATION,
        FactorTheme.MACRO_CROSS_ASSET,
        FactorTheme.VOLUME_LIQUIDITY,
        FactorTheme.PRICE_MOMENTUM_REVERSAL,
    ]

    try:
        # Before any runs are saved, historical count is 0 -> Theme 0 (ANALYST_SENTIMENT)
        assert repo.count_completed_runs() == 0
        resolved_0 = service._resolve_theme_cross_run(iteration_id="iteration-1")
        assert resolved_0 == expected_cycle[0]

        # Simulate successive completed runs in the database
        for i in range(1, 14):
            repo.save_state(
                run_id=f"run-{i:03d}",
                iteration_id="iteration-1",
                policy_version="1.0.0",
                status="COMPLETED_WITHOUT_SUBMISSION",
                state={"theme": expected_cycle[(i - 1) % len(expected_cycle)].value},
            )
            assert repo.count_completed_runs() == i

            # Independent new run at iteration-1 should pick the rotated theme
            next_theme = service._resolve_theme_cross_run(iteration_id="iteration-1")
            expected_theme = expected_cycle[i % len(expected_cycle)]
            assert next_theme == expected_theme, (
                f"At run {i}, expected theme {expected_theme} but got {next_theme}"
            )

        # Verify multi-iteration within a single run shifts relative to historical_offset
        # Current completed runs = 13 (13 % 7 = 6 -> PRICE_MOMENTUM_REVERSAL for iter 0)
        # iter 0 (iteration-1): (13 + 0) % 7 = 6 -> PRICE_MOMENTUM_REVERSAL
        # iter 1 (iteration-2): (13 + 1) % 7 = 0 -> ANALYST_SENTIMENT
        # iter 2 (iteration-3): (13 + 2) % 7 = 1 -> QUALITY_PROFITABILITY
        assert (
            service._resolve_theme_cross_run(iteration_id="iteration-1")
            == FactorTheme.PRICE_MOMENTUM_REVERSAL
        )
        assert (
            service._resolve_theme_cross_run(iteration_id="iteration-2")
            == FactorTheme.ANALYST_SENTIMENT
        )
        assert (
            service._resolve_theme_cross_run(iteration_id="iteration-3")
            == FactorTheme.QUALITY_PROFITABILITY
        )
    finally:
        service.close()


def test_repository_theme_tracking_methods(tmp_path: Path):
    """Verify DomainStateRepository count_completed_runs, get_completed_run_themes and exploration counts."""
    db_path = tmp_path / "test_repo_theme.db"
    settings = Settings(database_url=f"sqlite:///{db_path}")
    repo = DomainStateRepository(settings.database_url)

    assert repo.count_completed_runs() == 0
    assert repo.get_completed_run_themes() == []
    assert repo.get_theme_exploration_counts() == {}

    repo.save_state(
        run_id="run-001",
        iteration_id="iteration-1",
        policy_version="1.0.0",
        status="COMPLETED_WITHOUT_SUBMISSION",
        state={"theme": FactorTheme.ANALYST_SENTIMENT.value},
    )
    repo.save_state(
        run_id="run-002",
        iteration_id="iteration-1",
        policy_version="1.0.0",
        status="COMPLETED_WITHOUT_SUBMISSION",
        state={"theme": FactorTheme.QUALITY_PROFITABILITY.value},
    )

    assert repo.count_completed_runs() == 2
    themes = repo.get_completed_run_themes()
    assert FactorTheme.ANALYST_SENTIMENT.value in themes
    assert FactorTheme.QUALITY_PROFITABILITY.value in themes

    counts = repo.get_theme_exploration_counts()
    assert counts.get(FactorTheme.ANALYST_SENTIMENT.value) == 1
    assert counts.get(FactorTheme.QUALITY_PROFITABILITY.value) == 1


def test_dynamic_arxiv_offset_calculation():
    """AC-3: arXiv query URLs contain dynamic non-zero start offset varying across runs."""
    # Test compute_dynamic_arxiv_offset produces distinct, non-zero offsets
    run_ids = [f"run-prod-{idx}" for idx in range(10)]
    offsets = [compute_dynamic_arxiv_offset(run_id=rid) for rid in run_ids]

    # Must never be static 0
    assert all(offset > 0 for offset in offsets), f"Found zero offset: {offsets}"
    # Must have variety across distinct run_ids
    assert len(set(offsets)) >= 4, f"Offsets lack diversity: {offsets}"

    # Test build_thematic_sources embeds the dynamic start index into the arXiv URL
    sources_1 = build_thematic_sources(
        theme=FactorTheme.ANALYST_SENTIMENT,
        run_id="run-prod-001",
        historical_runs_count=0,
    )
    arxiv_urls_1 = [s for s in sources_1 if "export.arxiv.org" in s]
    assert arxiv_urls_1, "Expected an arXiv query URL"
    assert "start=0" not in arxiv_urls_1[0], (
        f"URL unexpectedly contains start=0: {arxiv_urls_1[0]}"
    )

    sources_2 = build_thematic_sources(
        theme=FactorTheme.ANALYST_SENTIMENT,
        run_id="run-prod-002",
        historical_runs_count=3,
    )
    arxiv_urls_2 = [s for s in sources_2 if "export.arxiv.org" in s]
    assert arxiv_urls_2, "Expected an arXiv query URL"
    assert arxiv_urls_1[0] != arxiv_urls_2[0], (
        "Consecutive runs should produce distinct arXiv query URLs"
    )


def test_extract_thematic_evidence_filters_seen_titles():
    """AC-4: extract_thematic_evidence strictly removes papers present in seen_titles or seen_ids."""
    # Case 1: Pass seen_titles containing Paper 1 and Paper 2
    seen_titles = [
        "Momentum and Trend Following in Cross-Sectional Equities",
        "High Frequency Order Flow and Liquidity Provisions",
    ]

    evidence_text, _, pub_date = extract_thematic_evidence(
        SAMPLE_ARXIV_ATOM_XML,
        uri="https://export.arxiv.org/api/query?search_query=test",
        seen_titles=seen_titles,
    )

    # Paper 1 and Paper 2 must be completely excluded
    assert "Momentum and Trend Following" not in evidence_text
    assert "High Frequency Order Flow" not in evidence_text

    # Paper 3 must be extracted as the novel paper
    assert (
        "Post-Earnings Announcement Drift and Machine Learning Forecasts"
        in evidence_text
    )
    assert (
        "Paper 1: 'Post-Earnings Announcement Drift and Machine Learning Forecasts'"
        in evidence_text
    )
    assert pub_date is not None

    # Case 2: Pass seen_ids containing Paper 3
    evidence_by_id, _, _ = extract_thematic_evidence(
        SAMPLE_ARXIV_ATOM_XML,
        uri="https://export.arxiv.org/api/query?search_query=test",
        seen_ids=["http://arxiv.org/abs/2301.00003v1"],
    )
    assert "Post-Earnings Announcement Drift" not in evidence_by_id
    assert "Momentum and Trend Following" in evidence_by_id

    # Case 3: All papers are seen -> returns empty string
    all_seen = [
        "Momentum and Trend Following in Cross-Sectional Equities",
        "High Frequency Order Flow and Liquidity Provisions",
        "Post-Earnings Announcement Drift and Machine Learning Forecasts",
    ]
    empty_evidence, _, _ = extract_thematic_evidence(
        SAMPLE_ARXIV_ATOM_XML,
        uri="https://export.arxiv.org/api/query?search_query=test",
        seen_titles=all_seen,
    )
    assert empty_evidence == ""


def test_source_collector_http2_and_rate_limit(monkeypatch, tmp_path: Path):
    """AC-5: SourceCollector enables HTTP/2, configures friendly headers, and enforces 3.0s arXiv delay."""
    client_init_kwargs: dict[str, object] = {}

    class MockResponse:
        content = SAMPLE_ARXIV_ATOM_XML.encode("utf-8")
        headers = {"content-type": "application/atom+xml"}

        def raise_for_status(self):
            return None

    class MockClient:
        def __init__(self, **kwargs):
            client_init_kwargs.update(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def get(self, uri):
            return MockResponse()

    monkeypatch.setattr("httpx.Client", MockClient)
    monkeypatch.setattr(
        "brain_research.application.research._host_resolves_private",
        lambda _host: False,
    )

    # Reset class timestamp before testing
    SourceCollector._last_arxiv_fetch_timestamp = 0.0

    sleep_calls: list[float] = []
    monkeypatch.setattr("time.sleep", lambda s: sleep_calls.append(s))

    settings = Settings(
        artifact_root=str(tmp_path / "artifacts"), research_cache_enabled=False
    )
    collector = SourceCollector(
        settings, allowed_hosts={"export.arxiv.org"}, enable_cache=False
    )

    spec = SourceSpec(
        source_id="arxiv-query-1",
        uri="https://export.arxiv.org/api/query?search_query=cat:q-fin.PM",
        tier="academic-paper",
        allowlisted=True,
    )

    # Fetch 1: No previous call, so no throttle sleep needed
    artifact1 = collector.fetch(spec)
    assert artifact1.byte_size > 0
    assert client_init_kwargs.get("http2") is True
    assert "User-Agent" in client_init_kwargs.get("headers", {})
    assert "Accept" in client_init_kwargs.get("headers", {})

    # Fetch 2 immediately: should trigger rate-limiting sleep of ~3.0 seconds
    collector.fetch(spec)
    assert len(sleep_calls) >= 1
    assert sleep_calls[0] >= 2.9, f"Expected sleep >= 2.9s but got {sleep_calls[0]}"


def test_theme_rotation_mab_strategy(tmp_path: Path):
    """AC-2: ThemeSelector in MAB mode prioritizes unexplored themes or UCB1 scores across runs."""
    db_path = tmp_path / "test_mab_theme.db"
    settings = Settings(database_url=f"sqlite:///{db_path}")
    service = AutonomousRunService(settings)

    try:
        cartography = FactorCartography()
        # Record 5 experiments in ANALYST_SENTIMENT and QUALITY_PROFITABILITY
        for _ in range(5):
            cartography.record_experiment(FactorTheme.ANALYST_SENTIMENT, passed=True)
            cartography.record_experiment(
                FactorTheme.QUALITY_PROFITABILITY, passed=False
            )

        # MAB should select one of the unexplored themes (not ANALYST_SENTIMENT or QUALITY_PROFITABILITY)
        picked_theme = service._resolve_theme_cross_run(
            cartography=cartography,
            strategy="mab",
            iteration_id="iteration-1",
        )
        assert picked_theme not in {
            FactorTheme.ANALYST_SENTIMENT,
            FactorTheme.QUALITY_PROFITABILITY,
        }
    finally:
        service.close()


def test_build_thematic_sources_explicit_start_index_precedence():
    """Verify that explicit start_index overrides dynamic pagination."""
    sources = build_thematic_sources(
        theme=FactorTheme.PRICE_MOMENTUM_REVERSAL,
        start_index=42,
        run_id="run-arbitrary-999",
        historical_runs_count=10,
    )
    arxiv_url = next(s for s in sources if "export.arxiv.org" in s)
    assert "start=42" in arxiv_url


def test_extract_thematic_evidence_prefix_matching():
    """AC-4: Verify extract_thematic_evidence filters titles matching 20+ character prefixes."""
    # Prefix with length >= 20
    seen = ["Momentum and Trend Following in Cross-Sectional"]
    text, _, _ = extract_thematic_evidence(
        SAMPLE_ARXIV_ATOM_XML,
        uri="https://export.arxiv.org/api/query?search_query=test",
        seen_titles=seen,
    )
    assert "Momentum and Trend Following" not in text
    assert "High Frequency Order Flow" in text


def test_source_collector_backoff_and_retry_on_406(monkeypatch, tmp_path: Path):
    """AC-5: Verify SourceCollector executes retry with backoff and jitter on HTTP 406/429."""
    import httpx

    call_count = 0

    class Mock406Response:
        status_code = 406

        def raise_for_status(self):
            request = httpx.Request("GET", "https://export.arxiv.org/api/query")
            raise httpx.HTTPStatusError(
                "406 Not Acceptable", request=request, response=self
            )

    class MockSuccessResponse:
        content = SAMPLE_ARXIV_ATOM_XML.encode("utf-8")
        headers = {"content-type": "application/atom+xml"}

        def raise_for_status(self):
            return None

    class FlakyClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def get(self, uri):
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                return Mock406Response()
            return MockSuccessResponse()

    monkeypatch.setattr("httpx.Client", FlakyClient)

    # Reset rate limiting timestamp
    SourceCollector._last_arxiv_fetch_timestamp = 0.0

    sleep_calls = []
    monkeypatch.setattr("time.sleep", lambda s: sleep_calls.append(s))

    settings = Settings(
        artifact_root=str(tmp_path / "artifacts"), research_cache_enabled=False
    )
    collector = SourceCollector(
        settings,
        allowed_hosts={"export.arxiv.org"},
        enable_cache=False,
        max_retries=3,
        backoff_factor=0.01,
    )

    spec = SourceSpec(
        source_id="arxiv-flaky",
        uri="https://export.arxiv.org/api/query?search_query=cat:q-fin.PM",
        tier="academic-paper",
        allowlisted=True,
    )

    artifact = collector.fetch(spec)
    assert artifact.byte_size > 0
    assert call_count == 3
    # At least 2 retry backoff sleeps were called
    assert len(sleep_calls) >= 2
