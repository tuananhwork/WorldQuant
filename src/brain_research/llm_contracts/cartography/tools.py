"""Pydantic-driven tools for catalog exploration (ADR-197)."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from brain_research.llm_contracts.base import StrictContractModel
from brain_research.llm_contracts.tools.base import BaseTool


class ConceptSearchArgs(StrictContractModel):
    concept_query: str = Field(
        description="Natural language description of the target financial variable"
    )
    category: str | None = Field(default=None, description="Optional category filter")
    min_coverage: float = Field(
        default=0.65, ge=0.0, le=1.0, description="Minimum data coverage threshold"
    )
    top_k: int = Field(
        default=8, ge=1, le=20, description="Maximum number of fields to return"
    )


class ExactSearchArgs(StrictContractModel):
    terms: str = Field(
        description="Space-separated keywords to search for across field names"
    )
    category: str | None = Field(default=None, description="Optional category filter")
    limit: int = Field(
        default=10, ge=1, le=30, description="Maximum number of fields to return"
    )


class DatasetBrowseArgs(StrictContractModel):
    dataset_id: str = Field(
        description="Exact dataset ID to browse (e.g. 'pv1', 'analyst4')"
    )
    limit: int = Field(
        default=15, ge=1, le=50, description="Maximum number of fields to return"
    )


class InspectSpecsArgs(StrictContractModel):
    field_names: list[str] = Field(
        description="List of candidate field names to inspect"
    )


class ConceptSearchTool(BaseTool[ConceptSearchArgs, list[dict[str, Any]]]):
    name = "find_fields_by_semantic_concept"
    description = "Search catalog datafields using vector semantic similarity matching financial concepts."
    args_schema = ConceptSearchArgs

    def __init__(self, tools_backend: Any) -> None:
        self.backend = tools_backend

    def run(self, args: ConceptSearchArgs) -> list[dict[str, Any]]:
        from typing import cast

        res = self.backend.find_fields_by_semantic_concept(
            concept_query=args.concept_query,
            category=args.category,
            min_coverage=args.min_coverage,
            top_k=args.top_k,
        )
        return cast(list[dict[str, Any]], res)


class ExactSearchTool(BaseTool[ExactSearchArgs, list[dict[str, Any]]]):
    name = "search_fields_by_exact_terms"
    description = (
        "Search datafields by exact term matching across names and descriptions."
    )
    args_schema = ExactSearchArgs

    def __init__(self, tools_backend: Any) -> None:
        self.backend = tools_backend

    def run(self, args: ExactSearchArgs) -> list[dict[str, Any]]:
        from typing import cast

        res = self.backend.search_fields_by_exact_terms(
            terms=args.terms,
            category=args.category,
            limit=args.limit,
        )
        return cast(list[dict[str, Any]], res)


class DatasetBrowseTool(BaseTool[DatasetBrowseArgs, list[dict[str, Any]]]):
    name = "explore_dataset_catalog"
    description = "Browse datafields belonging directly to an allocated dataset ID."
    args_schema = DatasetBrowseArgs

    def __init__(self, tools_backend: Any) -> None:
        self.backend = tools_backend

    def run(self, args: DatasetBrowseArgs) -> list[dict[str, Any]]:
        from typing import cast

        res = self.backend.explore_dataset_catalog(
            dataset_id=args.dataset_id,
            limit=args.limit,
        )
        return cast(list[dict[str, Any]], res)


class InspectSpecsTool(BaseTool[InspectSpecsArgs, list[dict[str, Any]]]):
    name = "inspect_field_specs"
    description = "Inspect detailed technical specifications (coverage, delay, data_type, nature) for fields."
    args_schema = InspectSpecsArgs

    def __init__(self, tools_backend: Any) -> None:
        self.backend = tools_backend

    def run(self, args: InspectSpecsArgs) -> list[dict[str, Any]]:
        from typing import cast

        res = self.backend.inspect_field_specs(
            field_names=args.field_names,
        )
        return cast(list[dict[str, Any]], res)
