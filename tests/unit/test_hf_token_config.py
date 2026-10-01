"""Unit tests for HF_TOKEN configuration and environment synchronization."""

import os

import pytest
from pydantic import SecretStr

from brain_research.adapters.vector_store import _MODEL_CACHE, get_embedding_model
from brain_research.config import Settings, load_settings


def test_settings_hf_token_field(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf_dummy_token_12345")
    settings = Settings()
    assert isinstance(settings.hf_token, SecretStr)
    assert settings.hf_token.get_secret_value() == "hf_dummy_token_12345"


def test_settings_redacted_masks_hf_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf_dummy_token_12345")
    settings = Settings()
    redacted = settings.redacted()
    assert redacted.get("hf_token") == "<redacted>"


def test_load_settings_syncs_env_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_TOKEN", "hf_sync_test_token")
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)

    _ = load_settings()
    assert os.environ.get("HF_TOKEN") == "hf_sync_test_token"
    assert os.environ.get("HUGGING_FACE_HUB_TOKEN") == "hf_sync_test_token"


def test_get_embedding_model_ensures_hf_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import MagicMock

    monkeypatch.setenv("HF_TOKEN", "hf_test_vector_store")
    saved_cache = dict(_MODEL_CACHE)
    _MODEL_CACHE.clear()
    try:
        monkeypatch.setattr(
            "brain_research.adapters.vector_store.SentenceTransformer",
            lambda *args, **kwargs: MagicMock(),
        )
        model = get_embedding_model("BAAI/bge-small-en-v1.5")
        assert model is not None
    finally:
        _MODEL_CACHE.clear()
        _MODEL_CACHE.update(saved_cache)
