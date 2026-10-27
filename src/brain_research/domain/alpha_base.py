"""Alpha base: _ExpressionValidatorBase."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from brain_research.domain.alpha_support import (
    ExpressionValidationError,
    _Parsed,
)
from brain_research.llm_contracts.refinement import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)

if TYPE_CHECKING:
    from brain_research.domain.alpha import _Token
if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class _ExpressionValidatorBase:
    canonical: _Parsed
    error_details: list[ExpressionValidationError]
    errors: list[str]
    fields: list[str]
    max_observed_depth: int
    metadata: dict[str, tuple[Any, ...]]
    normalized: str
    operator_map: dict[str, tuple[int, int, tuple[str, ...], str | None]]
    operators: list[str]
    position: int
    rank_nesting_count: int
    tokens: tuple[_Token, ...]

    def __init__(
        self,
        catalog_version: str,
        field_names_frozen: frozenset[str],
        field_metadata: tuple[tuple[Any, ...], ...],
        operators_frozen: tuple[tuple[str, int, int, tuple[str, ...], str | None], ...],
        expression: str,
        max_depth: int,
        max_rank_nesting: int,
    ) -> None:
        self.catalog_version = catalog_version
        self.field_names_frozen = field_names_frozen
        self.field_metadata = field_metadata
        self.operators_frozen = operators_frozen
        self.expression = expression
        self.max_depth = max_depth
        self.max_rank_nesting = max_rank_nesting
