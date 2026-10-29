"""Langfuse tool observations for the data cartographer's catalog tools."""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import OBS_CARTOGRAPHER_TOOL_PREFIX
from brain_research.application.tracing_scores import tool_result_status
from brain_research.llm_contracts.tools.base import BaseTool

logger = logging.getLogger(__name__)


class TracedTool(BaseTool[Any, Any]):
    """Run a wrapped tool inside a ``cartographer.tool.<name>`` observation of type ``tool``.

    Every caller (the agentic task loop and the manual fallback loop) goes
    through ``execute_raw``, so each tool call shows up once in the trace tree
    with its arguments, a bounded result and a WARNING level on tool errors.
    """

    def __init__(self, inner: BaseTool[Any, Any]) -> None:
        self.inner = inner
        self.name = inner.name
        self.description = inner.description
        self.args_schema = inner.args_schema

    def execute_raw(self, raw_args: dict[str, Any]) -> Any:
        with LangfuseTracer.trace_node(
            name=f"{OBS_CARTOGRAPHER_TOOL_PREFIX}{self.name}",
            as_type="tool",
            input_data=raw_args,
            metadata={"tool": self.name},
        ) as obs:
            result = self.inner.execute_raw(raw_args)
            if obs is not None and hasattr(obs, "update"):
                try:
                    obs.update(**tool_result_status(result))
                except Exception:
                    logger.debug("Suppressed exception in TracedTool", exc_info=True)
            return result

    def run(self, args: BaseModel) -> Any:
        return self.inner.run(args)
