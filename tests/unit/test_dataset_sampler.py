"""Tests for DatasetReservoirSampler — Phase 1 TDD.

These tests verify that the new dataset-driven allocation replaces the
21 hardcoded DYNAMIC_THEME_TEMPLATES.

Red-Green-Refactor pattern.
"""

import json
import tempfile

from brain_research.application.dataset_sampler import (
    DatasetMeta,
)


def _make_sample_datasets_json(datasets: list[dict]) -> str:
    """Write a temporary datasets.json file and return the path."""
    content = {
        "source": "test",
        "endpoint": "/data-sets",
        "fetched_at": "2026-10-07T00:00:00+00:00",
        "count": len(datasets),
        "datasets": datasets,
    }
    tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
    json.dump(content, tmp)
    tmp.close()
    return tmp.name


SAMPLE_DATASETS = [
    {
        "id": "pv1",
        "name": "Price Volume Data",
        "description": "OHLCV price data",
        "category": {"id": "pv", "name": "Price/Volume"},
        "subcategory": {"id": "pv-pv", "name": "Price"},
        "region": "USA",
        "delay": 0,
        "alphaCount": 372,
        "userCount": 223,
        "fieldCount": 21,
        "dateCoverage": 1.0,
        "coverage": 0.99,
        "valueScore": 0.9,
        "themes": [],
        "researchPapers": [],
        "dateUpdated": "2026-01-01",
    },
    {
        "id": "fundamental6",
        "name": "Company Fundamental Data",
        "description": "Balance sheet, income statement, cash flow",
        "category": {"id": "fundamental", "name": "Fundamental"},
        "subcategory": {"id": "fund-basic", "name": "Fundamental Basic"},
        "region": "USA",
        "delay": 1,
        "alphaCount": 21586,
        "userCount": 10648,
        "fieldCount": 886,
        "dateCoverage": 1.0,
        "coverage": 0.95,
        "valueScore": 1.0,
        "themes": [],
        "researchPapers": [],
        "dateUpdated": "2026-01-01",
    },
    {
        "id": "analyst4",
        "name": "Analyst Estimate Data",
        "description": "Consensus estimates and revisions",
        "category": {"id": "analyst", "name": "Analyst"},
        "subcategory": {"id": "analyst-est", "name": "Analyst Estimates"},
        "region": "USA",
        "delay": 1,
        "alphaCount": 5400,
        "userCount": 2622,
        "fieldCount": 1324,
        "dateCoverage": 1.0,
        "coverage": 0.73,
        "valueScore": 1.0,
        "themes": [],
        "researchPapers": [],
        "dateUpdated": "2026-01-01",
    },
    {
        "id": "news18",
        "name": "Ravenpack News Data",
        "description": "Structured news sentiment and relevance",
        "category": {"id": "news", "name": "News"},
        "subcategory": {"id": "news-sent", "name": "News Sentiment"},
        "region": "USA",
        "delay": 1,
        "alphaCount": 608,
        "userCount": 172,
        "fieldCount": 121,
        "dateCoverage": 1.0,
        "coverage": 0.55,
        "valueScore": 0.8,
        "themes": [],
        "researchPapers": [],
        "dateUpdated": "2026-01-01",
    },
    {
        "id": "option8",
        "name": "Volatility Data",
        "description": "Implied volatility surface and options metrics",
        "category": {"id": "option", "name": "Option"},
        "subcategory": {"id": "opt-vol", "name": "Volatility"},
        "region": "USA",
        "delay": 1,
        "alphaCount": 2193,
        "userCount": 1185,
        "fieldCount": 64,
        "dateCoverage": 1.0,
        "coverage": 0.60,
        "valueScore": 0.9,
        "themes": [],
        "researchPapers": [],
        "dateUpdated": "2026-01-01",
    },
    {
        "id": "fundamental2",
        "name": "Report Footnotes",
        "description": "Footnotes from financial reports",
        "category": {"id": "fundamental", "name": "Fundamental"},
        "subcategory": {"id": "fund-footnotes", "name": "Report Footnotes"},
        "region": "USA",
        "delay": 0,
        "alphaCount": 47,
        "userCount": 21,
        "fieldCount": 766,
        "dateCoverage": 0.8,
        "coverage": 0.40,
        "valueScore": 0.6,
        "themes": [],
        "researchPapers": [],
        "dateUpdated": "2026-01-01",
    },
    {
        "id": "socialmedia12",
        "name": "Sentiment Data",
        "description": "Social media sentiment scores",
        "category": {"id": "socialmedia", "name": "Social Media"},
        "subcategory": {"id": "sm-sent", "name": "Sentiment"},
        "region": "USA",
        "delay": 1,
        "alphaCount": 787,
        "userCount": 438,
        "fieldCount": 18,
        "dateCoverage": 1.0,
        "coverage": 0.70,
        "valueScore": 0.8,
        "themes": [],
        "researchPapers": [],
        "dateUpdated": "2026-01-01",
    },
]


class TestDatasetMeta:
    """Tests for DatasetMeta dataclass."""

    def test_dataset_meta_from_dict(self):
        """DatasetMeta can be constructed from a raw datasets.json dict."""
        raw = SAMPLE_DATASETS[0]
        meta = DatasetMeta.from_dict(raw)
        assert meta.dataset_id == "pv1"
        assert meta.name == "Price Volume Data"
        assert meta.category == "pv"
        assert meta.field_count == 21

    def test_dataset_meta_alpha_count(self):
        """DatasetMeta.alpha_count reflects usage frequency for novelty scoring."""
        raw = SAMPLE_DATASETS[1]  # fundamental6 with high alpha count
        meta = DatasetMeta.from_dict(raw)
        assert meta.alpha_count == 21586
        assert meta.user_count == 10648
