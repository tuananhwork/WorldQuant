from __future__ import annotations

import hashlib

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.research_lab import ResearchLab
from brain_research.application.research_lab_models import ThesisProposal
from brain_research.application.research_lab_run import build_lab_source_uris
from brain_research.application.research_lab_types import ResearchLane
from brain_research.config import Settings
from brain_research.domain.models_core import utc_now
from brain_research.domain.research import SourceArtifact


def test_provider_aliases_are_normalized_at_the_lab_boundary() -> None:
    proposal = ThesisProposal.model_validate(
        {
            "title": "Delayed diffusion",
            "statement": "Delayed information incorporation creates a temporary adjustment window.",
            "mechanism": "Investors process new information at different speeds across firms.",
            "expected_direction": "Long stocks with unusual pressure",
            "holding_horizon": "One to three months",
            "conceptual_intents": ["information surprise"],
            "claim_ids": ["claim-1"],
            "predictions": ["The effect persists."],
            "falsification_conditions": ["The effect vanishes."],
            "novelty": "diffusion speed",
        }
    )

    assert proposal.expected_direction == "positive"
    assert proposal.holding_horizon_days == 20
    assert proposal.supporting_claim_ids == ["claim-1"]


def test_lab_source_pages_are_unique_and_rotate_lanes() -> None:
    sources = build_lab_source_uris(5)

    assert len(sources) == 5
    assert len(set(sources)) == 5
    assert "cat%3Aq-fin.PM+AND+%28anomaly+OR+mispricing%29" in sources[0]
    assert "cat%3Aq-fin.TR+AND+%28microstructure+OR+liquidity%29" in sources[2]
    assert build_lab_source_uris(1, start_index=1)[0] != sources[0]
    assert list(ResearchLane) == [
        ResearchLane.LITERATURE_MECHANISM,
        ResearchLane.PORTFOLIO_GAP,
        ResearchLane.CATALOG_GAP,
        ResearchLane.FAILURE_REVERSAL,
        ResearchLane.REGIME_CONDITIONED,
    ]


class _FakeClient:
    current_model_name = "test-model"

    def __init__(self) -> None:
        self.calls = 0
        self.total_usage = {"prompt_tokens": 500.0, "completion_tokens": 250.0}

    def complete_json(self, **kwargs: object) -> dict[str, object]:
        proposals = [
            (
                "Analyst Revision Diffusion",
                "Delayed analyst estimate revisions persist because information is incorporated unevenly across firms.",
                "Analyst forecast changes diffuse slowly through investor beliefs and create a temporary adjustment window.",
                "analyst estimate revisions",
            ),
            (
                "Inventory Pressure Reversal",
                "Dealer inventory pressure creates temporary price concessions after crowded trading episodes.",
                "Intermediary risk limits force short-lived concessions when inventory becomes imbalanced, followed by reversal.",
                "dealer inventory pressure",
            ),
            (
                "Capital Reinvestment Discipline",
                "Efficient reinvestment signals durable operating improvement before reported profitability catches up.",
                "Capital allocation discipline is recognized with a lag because accounting outcomes arrive after investment decisions.",
                "capital reinvestment efficiency",
            ),
            (
                "Downside Volatility Asymmetry",
                "Asymmetric downside volatility reveals constrained risk absorption and subsequent compensation.",
                "One-sided volatility indicates forced risk transfer that is priced slowly as balance-sheet capacity recovers.",
                "downside volatility asymmetry",
            ),
            (
                "Attention Shock Reversal",
                "Abrupt attention shocks overshoot fundamental information and mean revert after crowded observation.",
                "Investor attention arrives in bursts that temporarily separates trading demand from fundamentals before normalization.",
                "investor attention shock",
            ),
        ]
        title, statement, mechanism, intent = proposals[self.calls % len(proposals)]
        self.calls += 1
        return {
            "title": title,
            "statement": statement,
            "mechanism": mechanism,
            "expected_direction": "positive",
            "holding_horizon_days": 20,
            "required_intents": [intent],
            "target_categories": ["equity"],
            "supporting_claim_ids": [
                str(kwargs["user"])
                .split("Permitted supporting_claim_ids for this turn: [", 1)[1]
                .split("]", 1)[0]
            ],
            "testable_predictions": [
                "The effect persists over the proposed holding horizon."
            ],
            "falsifiers": ["The effect disappears in a clean holdout period."],
            "novelty_axis": title,
            "assumptions": ["The data is available at the declared delay."],
        }


def test_five_live_shaped_turns_are_admitted_without_duplicates(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        artifact_root=tmp_path / "artifacts",
        research_allowed_hosts=["example.org"],
    )

    def fetch(source) -> SourceArtifact:
        evidence = [
            "analyst estimate revisions diffuse unevenly across firms",
            "dealer inventory pressure creates temporary price concessions",
            "capital reinvestment efficiency precedes reported profitability",
            "downside volatility asymmetry reveals constrained risk absorption",
            "investor attention shock overshoots fundamental information",
        ][int(source.source_id.rsplit("-", 1)[-1]) - 1]
        content = f"<feed><entry><title>{source.source_id}</title><summary>Cited evidence: {evidence} in cross-sectional equity research.</summary></entry></feed>"
        raw = content.encode()
        return SourceArtifact(
            source_id=source.source_id,
            uri=source.uri,
            tier="academic-paper",
            retrieved_at=utc_now(),
            content_type="application/atom+xml",
            sha256=hashlib.sha256(raw).hexdigest(),
            byte_size=len(raw),
            text=content,
        )

    report_path = tmp_path / "reports" / "lab.json"
    lab = ResearchLab(
        settings,
        client=_FakeClient(),
        source_fetcher=fetch,
        artifact_store=FileArtifactStore(settings.artifact_root),
        generate_expressions=False,
    )
    report = lab.run(
        topic="cross-sectional equity alpha discovery",
        turns=5,
        run_id="test-independent-five",
        source_uris=[f"https://example.org/source-{index}" for index in range(5)],
        report_path=report_path,
    )

    assert report.independent is True
    assert len(report.turns) == 5
    assert report.source_fetch_count == 5
    assert report.unique_source_count == 5
    assert report.unique_mechanism_count == 5
    assert report.unique_expression_count == 0
    assert report.duplicate_pairs == []
    assert len({turn.source_sha256 for turn in report.turns}) == 5
    assert len({turn.mechanism_signature for turn in report.turns}) == 5
    assert all(turn.independent_of_prior for turn in report.turns)
    assert all(not turn.citation_repaired for turn in report.turns)
    assert all(turn.transferability_status == "DIRECT" for turn in report.turns), [
        (turn.title, turn.transferability_status, turn.transferability_reason)
        for turn in report.turns
    ]
    assert report_path.is_file()


def test_lab_rejects_invented_citation_instead_of_rebinding_single_source(
    tmp_path,
) -> None:
    import pytest

    class InvalidCitationClient(_FakeClient):
        def complete_json(self, **kwargs: object) -> dict[str, object]:
            proposal = super().complete_json(**kwargs)
            proposal["supporting_claim_ids"] = ["invented-claim"]
            return proposal

    def fetch(source) -> SourceArtifact:
        return SourceArtifact(
            source_id=source.source_id,
            uri=source.uri,
            tier="academic-paper",
            retrieved_at=utc_now(),
            content_type="text/plain",
            sha256="a" * 64,
            byte_size=80,
            text="Analyst estimate revisions diffuse unevenly across equity firms.",
        )

    settings = Settings(
        _env_file=None,
        artifact_root=tmp_path / "artifacts",
        research_allowed_hosts=["example.org"],
    )
    lab = ResearchLab(
        settings,
        client=InvalidCitationClient(),
        source_fetcher=fetch,
        artifact_store=FileArtifactStore(settings.artifact_root),
        generate_expressions=False,
        max_proposal_attempts=1,
    )
    with pytest.raises(RuntimeError, match="outside the evidence dossier"):
        lab.run(
            topic="Equity diffusion",
            turns=1,
            run_id="invalid-citation",
            source_uris=["https://example.org/source"],
            report_path=tmp_path / "report.json",
        )
