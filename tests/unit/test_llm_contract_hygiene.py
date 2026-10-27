"""Guards keeping LLM contracts free of mirrored fields, shims and mock leakage."""

from __future__ import annotations

import re
from pathlib import Path

from brain_research.llm_contracts.generation.schemas import GeneratedAlphaBatch
from brain_research.llm_contracts.hypothesis.schemas import HypothesisFormulation
from brain_research.llm_contracts.synthesis.schemas import LLMResearchIdea

SRC = Path(__file__).resolve().parents[2] / "src" / "brain_research"
LEGACY_CONCEPT_FIELDS = (
    "target_data_descriptions",
    "target_field_descriptions",
    "target_atomic_concepts",
)


def test_concept_lists_have_a_single_field() -> None:
    for model in (HypothesisFormulation, LLMResearchIdea):
        assert "target_concepts" in model.model_fields
        assert not set(LEGACY_CONCEPT_FIELDS) & set(model.model_fields)


def test_generated_batch_schema_exposes_candidates_only() -> None:
    schema = GeneratedAlphaBatch.model_json_schema()
    assert "candidates" in schema["properties"]
    assert "expressions" not in schema["properties"]
    batch = GeneratedAlphaBatch.model_validate(
        {"hypothesis": "h", "candidates": [{"expression": "rank(close)"}]}
    )
    assert batch.expressions == ["rank(close)"]


def test_production_code_has_no_legacy_concept_names_or_mock_probes() -> None:
    offenders: list[str] = []
    probe = re.compile(r'hasattr\([^)]*,\s*"complete_json"\)|is_mock_obj')
    legacy = re.compile("|".join(LEGACY_CONCEPT_FIELDS))
    for path in SRC.rglob("*.py"):
        text = path.read_text()
        if probe.search(text) or legacy.search(text):
            offenders.append(str(path.relative_to(SRC)))
    assert offenders == []


def test_no_obfuscated_legacy_key_shims() -> None:
    pattern = re.compile(r'"".join\(\[\s*"th"')
    offenders = [
        str(p.relative_to(SRC))
        for p in SRC.rglob("*.py")
        if pattern.search(p.read_text())
    ]
    assert offenders == []
