from __future__ import annotations

from brain_research.config import Settings


def test_live_pipeline_defaults_to_enforced_contract_admission() -> None:
    settings = Settings(_env_file=None)

    assert settings.wqb_alpha_pipeline_v2_mode == "enforced"
