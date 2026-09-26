"""Unit tests for cited source extraction and leakage-safe packet assembly."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

import brain_research.application.research as research_module
from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.research import (
    LeakagePolicyError,
    ResearchPacketBuilder,
    SourceCollector,
    SourcePolicyError,
    _research_excerpt,
)
from brain_research.config import Settings
from brain_research.domain.research import SourceArtifact, SourceSpec


def test_research_excerpt_keeps_formula_evidence_from_html():
    excerpt, patterns = _research_excerpt(
        "<html><script>ignore()</script>Price reversal "
        "-group_rank(close-open, subindustry)</html>"
    )

    assert "Price reversal" in excerpt
    assert "-group_rank(close-open, subindustry)" in patterns


def test_packet_contains_source_hash_and_formula_patterns():
    artifact = SourceArtifact(
        source_id="official",
        uri="https://worldquantbrain.com/alpha-examples",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/html",
        sha256="a" * 64,
        byte_size=64,
        text="Use -group_rank(close-open, subindustry) for reversal.",
    )

    packet = ResearchPacketBuilder().build([artifact], "reversal")

    assert packet.source_manifest == ["a" * 64]
    assert packet.formula_patterns == ["-group_rank(close-open, subindustry)"]
    assert packet.claims[0].leakage_checked is True
    assert packet.claims[0].published_at is None
    assert packet.claims[0].source_tier == "unknown"


def test_packet_rejects_future_publication_date():
    from datetime import timedelta

    retrieved = datetime.now(timezone.utc)
    artifact = SourceArtifact(
        source_id="future",
        uri="https://worldquantbrain.com/alpha-examples",
        retrieved_at=retrieved,
        publication_date=retrieved + timedelta(days=1),
        content_type="text/html",
        sha256="b" * 64,
        byte_size=10,
        text="future source",
    )

    try:
        ResearchPacketBuilder().build([artifact], "future")
    except LeakagePolicyError as exc:
        assert "publication_date_after_retrieval" in str(exc)
    else:
        raise AssertionError("future publication date must be rejected")


def test_packet_preserves_replayable_source_snapshot_reference(tmp_path):
    artifact = SourceArtifact(
        source_id="official",
        uri="https://worldquantbrain.com/alpha-examples",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/html",
        sha256="c" * 64,
        byte_size=13,
        snapshot_ref="artifact://sha256/" + "d" * 64,
        text="source snapshot",
    )

    packet = ResearchPacketBuilder().build([artifact], "replay")

    assert packet.artifact_refs == ["artifact://sha256/" + "d" * 64]


def test_source_collector_snapshots_bounded_allowlisted_content(monkeypatch, tmp_path):
    class Response:
        content = b"<html>public source</html>"
        headers = {"content-type": "text/html; charset=utf-8"}

        def raise_for_status(self):
            return None

    class Client:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, _uri):
            return Response()

    monkeypatch.setattr(research_module.httpx, "Client", Client)
    monkeypatch.setattr(research_module, "_host_resolves_private", lambda _host: False)
    collector = SourceCollector(
        Settings(
            source_max_bytes=2_000,
            artifact_root=tmp_path / "artifacts",
        ),
        {"example.org"},
        artifact_store=FileArtifactStore(tmp_path / "artifacts"),
    )

    artifact = collector.fetch(
        SourceSpec(
            source_id="example",
            uri="https://example.org/paper",
            tier="paper",
            allowlisted=True,
        )
    )

    assert artifact.content_type == "text/html"
    assert artifact.byte_size == len(Response.content)
    assert artifact.snapshot_ref is not None
    assert artifact.tier == "paper"


def test_source_collector_rejects_non_allowlisted_host(tmp_path):
    collector = SourceCollector(Settings(), {"example.org"})

    with pytest.raises(SourcePolicyError, match="not allowlisted"):
        collector.fetch(
            SourceSpec(
                source_id="private",
                uri="https://not-allowed.example/paper",
                tier="paper",
            )
        )


def test_source_collector_rejects_source_without_allowlist_attestation(tmp_path):
    collector = SourceCollector(Settings(), {"example.org"})

    with pytest.raises(SourcePolicyError, match="not allowlisted"):
        collector.fetch(
            SourceSpec(
                source_id="unattested",
                uri="https://example.org/paper",
                tier="paper",
                allowlisted=False,
            )
        )


def test_leakage_reasons_handles_naive_publication_date():
    from brain_research.application.research import _leakage_reasons

    retrieved = datetime.now(timezone.utc)
    naive_future = datetime(2099, 1, 1)  # naive datetime without tzinfo
    artifact = SourceArtifact(
        source_id="s1",
        uri="https://worldquantbrain.com/alpha",
        retrieved_at=retrieved,
        publication_date=naive_future,
        content_type="text/html",
        sha256="a" * 64,
        byte_size=10,
        text="test",
    )
    reasons = _leakage_reasons(artifact)
    assert "publication_date_after_retrieval" in reasons


def test_research_excerpt_extracts_nested_formula_expression():
    excerpt, patterns = _research_excerpt("ts_decay_linear(rank(close), 10)")
    assert "ts_decay_linear(rank(close), 10)" in patterns


def test_source_collector_rejects_pdf_extension():
    collector = SourceCollector(Settings(), {"arxiv.org"})
    spec = SourceSpec(
        source_id="pdf-ext",
        uri="https://arxiv.org/pdf/2301.00001.pdf",
        tier="academic-paper",
        allowlisted=True,
    )
    with pytest.raises(SourcePolicyError, match="Binary PDF sources are rejected"):
        collector.fetch(spec)


def test_source_collector_rejects_pdf_content_type(monkeypatch):
    class Response:
        content = b"%PDF-1.5 test binary content"
        headers = {"content-type": "application/pdf"}

        def raise_for_status(self):
            return None

    class Client:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, _uri):
            return Response()

    monkeypatch.setattr(research_module.httpx, "Client", Client)
    monkeypatch.setattr(research_module, "_host_resolves_private", lambda _host: False)
    collector = SourceCollector(Settings(), {"example.org"})
    spec = SourceSpec(
        source_id="pdf-content",
        uri="https://example.org/download?doc=123",
        tier="academic-paper",
        allowlisted=True,
    )
    with pytest.raises(SourcePolicyError, match="Binary PDF sources are rejected"):
        collector.fetch(spec)


def test_source_collector_respects_source_timeout_seconds(monkeypatch):
    captured_timeout = None

    class Client:
        def __init__(self, timeout=None, **_kwargs):
            nonlocal captured_timeout
            captured_timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, _uri):
            class Response:
                content = b"content"
                headers = {"content-type": "text/plain"}

                def raise_for_status(self):
                    return None

            return Response()

    monkeypatch.setattr(research_module.httpx, "Client", Client)
    monkeypatch.setattr(research_module, "_host_resolves_private", lambda _host: False)
    collector = SourceCollector(
        Settings(source_timeout_seconds=25.0), {"example.org"}, enable_cache=False
    )
    collector.fetch(
        SourceSpec(
            source_id="timeout-check",
            uri="https://example.org/data",
            tier="paper",
            allowlisted=True,
        )
    )
    assert captured_timeout == 25.0


def test_extract_formula_patterns_rejects_binary_junk():
    from brain_research.application.research import _extract_formula_patterns

    # Raw corrupted binary PDF bytes with unprintable characters
    binary_junk = "%PDF-1.5\n10 0 obj\ni(\x7f\x15\x00R) j(\x05\x08!Anamg) w(H2x\x06)"
    patterns = _extract_formula_patterns(binary_junk)
    assert patterns == set()


def test_source_collector_wraps_http_error_in_source_policy_error(monkeypatch):
    monkeypatch.setattr(research_module, "_host_resolves_private", lambda _host: False)

    class ErrorClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, uri):
            raise research_module.httpx.ConnectError("connection refused")

    monkeypatch.setattr(research_module.httpx, "Client", ErrorClient)
    collector = SourceCollector(Settings(), {"example.org"})

    with pytest.raises(SourcePolicyError, match="failed to fetch source"):
        collector.fetch(
            SourceSpec(
                source_id="fail",
                uri="https://example.org/paper",
                tier="paper",
                allowlisted=True,
            )
        )


def test_default_sources_returns_multi_category_curated_list():
    from brain_research.application.service import _default_sources

    sources = _default_sources()
    assert len(sources) >= 4
    assert any("sec.gov" in url for url in sources)
    assert any("arxiv.org" in url for url in sources)
    assert any("nber.org" in url for url in sources)
    assert any("stlouisfed.org" in url for url in sources)


def test_default_sources_filters_by_allowed_hosts():
    from brain_research.application.service import _default_sources

    sources = _default_sources(["sec.gov", "www.sec.gov", "arxiv.org"])
    assert len(sources) == 2
    assert "https://www.sec.gov" in sources
    assert "https://arxiv.org" in sources
    assert "https://papers.ssrn.com" not in sources


def test_default_sources_fallback_for_custom_allowed_hosts():
    from brain_research.application.service import _default_sources

    sources = _default_sources(["custom-source.org"])
    assert sources == ["https://custom-source.org"]


def test_research_agent_get_diverse_hypotheses_has_no_fixed_operator_or_field_prior() -> (
    None
):
    """Regression test proving default hypotheses output has no fixed operator/field/lookback prior."""
    from brain_research.agents.research_agent import ResearchAgent

    agent = ResearchAgent(Settings(), {"worldquantbrain.com"})
    default_hyps = agent.get_diverse_hypotheses()

    # Generic empty default: no hardcoded templates
    assert default_hyps == {}

    # Verify absence of fixed operator, field, and lookback priors
    fixed_priors = [
        # Named operators
        "group_rank",
        "group_neutralize",
        "group_scale",
        "group_zscore",
        "ts_decay_linear",
        "ts_decay_exp_window",
        "ts_std_dev",
        "ts_delta",
        "ts_rank",
        "divide",
        "multiply",
        # Named fields
        "assets",
        "sales",
        "cash",
        "debt",
        "equity",
        "pb",
        "pe",
        "roic",
        "gross_margin",
        "eps",
        "ebit",
        "ebitda",
        "net_income",
        "roe",
        "roa",
        "volume",
        "adv20",
        "returns",
        "turnover",
        "close",
        "open",
        "high",
        "low",
        # Named lookbacks
        "5-day",
        "20-day",
        "60-day",
    ]
    serialized = " ".join(f"{k} {v}" for k, v in default_hyps.items()).lower()
    for token in fixed_priors:
        assert token not in serialized

    # Explicit caller mechanism preserving API
    caller_hyps = {"custom_signal": "Explicit unconstrained research hypothesis"}
    assert agent.get_diverse_hypotheses(caller_hyps) == caller_hyps

    # Constructor-configured caller mechanism
    configured_agent = ResearchAgent(
        Settings(), {"worldquantbrain.com"}, hypotheses=caller_hyps
    )
    assert configured_agent.get_diverse_hypotheses() == caller_hyps
