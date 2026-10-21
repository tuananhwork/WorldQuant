"""Data Cartography Agentic Task."""

from __future__ import annotations

from typing import Any

from brain_research.llm_contracts.base_agentic import BaseAgenticTask
from brain_research.llm_contracts.cartography.prompts import (
    CARTOGRAPHY_SYSTEM_PROMPT,
    build_cartography_user_prompt,
)
from brain_research.llm_contracts.cartography.schemas import (
    CartographyInput,
    DataCartographyContract,
)
from brain_research.llm_contracts.tools.base import BaseTool


class DataCartographyTask(BaseAgenticTask[CartographyInput, DataCartographyContract]):
    """Agentic task that explores the catalog using tools and formulates a DataCartographyContract."""

    task_name = "DataCartographyContract"
    input_schema = CartographyInput
    output_schema = DataCartographyContract
    max_turns = 6
    default_temperature = 0.2

    def __init__(
        self, tools: list[BaseTool[Any, Any]], fallback_synthesizer: Any = None
    ) -> None:
        super().__init__(tools)
        self._fallback_synthesizer = fallback_synthesizer

    def build_system_prompt(self, payload: CartographyInput) -> str:
        return CARTOGRAPHY_SYSTEM_PROMPT

    def build_user_prompt(self, payload: CartographyInput) -> str:
        return build_cartography_user_prompt(payload)

    def fallback_synthesis(
        self, payload: CartographyInput, observations: list[Any]
    ) -> DataCartographyContract:
        raise RuntimeError("Data cartography exhausted structured synthesis attempts")
