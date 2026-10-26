"""Unit tests for dynamic LLM model configuration and resolution."""

from unittest.mock import MagicMock, patch

import httpx

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings


def test_settings_loads_dynamic_llm_model_name(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_NAME", "gemini-2.0-flash")
    settings = Settings()
    assert settings.llm_model_name == "gemini-2.0-flash"

    monkeypatch.setenv("LLM_MODEL_NAME", "claude-3-5-sonnet")
    settings2 = Settings()
    assert settings2.llm_model_name == "claude-3-5-sonnet"


def test_openai_compatible_client_resolves_gemini_and_other_models():
    # 1. Exact match in available models
    settings_gemini = Settings(llm_model_name="gemini-2.0-flash")
    client = OpenAICompatibleClient(settings_gemini)
    client.models = lambda: ["gemini-2.0-flash", "gpt-4o"]
    assert client.model_name == "gemini-2.0-flash"

    # 2. Prefix match
    settings_prefix = Settings(llm_model_name="gemini-1.5-pro")
    client_prefix = OpenAICompatibleClient(settings_prefix)
    client_prefix.models = lambda: ["gemini-1.5-pro-002", "gpt-4o"]
    assert client_prefix.model_name == "gemini-1.5-pro-002"

    # 3. Model not in available list (fallback to configured model)
    settings_custom = Settings(llm_model_name="custom-finetuned-model")
    client_custom = OpenAICompatibleClient(settings_custom)
    client_custom.models = lambda: ["gpt-4o"]
    assert client_custom.model_name == "custom-finetuned-model"

    # 4. /models endpoint returns HTTP error
    settings_err = Settings(llm_model_name="gemini-2.0-flash")
    client_err = OpenAICompatibleClient(settings_err)

    def bad_models():
        raise httpx.ConnectError("Proxy connection failed")

    client_err.models = bad_models
    assert client_err.model_name == "gemini-2.0-flash"


def test_autonomous_service_accepts_dynamic_gemini_model(tmp_path, monkeypatch):
    from brain_research.application.service import AutonomousRunService

    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loop.db'}",
            llm_model_name="gemini-2.0-flash-high",
        )
    )

    def fake_build_autonomous_workflow(*args, **kwargs):
        class FakeGraph:
            def invoke(self, state, config):
                return {
                    "run_id": state.get("run_id"),
                    "status": "COMPLETED",
                    "current_node": "done",
                }

        return FakeGraph()

    monkeypatch.setattr(
        "brain_research.application.service_run_once.build_autonomous_workflow",
        fake_build_autonomous_workflow,
    )
    monkeypatch.setattr(
        AutonomousRunService,
        "_build_research_packet",
        lambda self, uris, **kwargs: MagicMock(
            packet_id="p1",
            claims=[],
            evidence_quality=MagicMock(value="HIGH"),
            fallback_reason=None,
            requested_sources_count=0,
            successful_sources_count=0,
            source_urls={},
        ),
    )

    with patch(
        "brain_research.application.service_run_once.OpenAICompatibleClient"
    ) as mock_client_cls:
        mock_client = MagicMock()
        mock_client.model_name = "gemini-2.0-flash-high"
        mock_client_cls.return_value.__enter__.return_value = mock_client

        # Should not raise BrowserContractError for gemini model
        result = service.run_once(run_id="test-gemini-run")
        assert result is not None
