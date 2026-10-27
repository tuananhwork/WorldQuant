"""Alpha default catalog: CatalogField, CatalogOperator, BrainCatalog, _default_catalog_base."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any

from pydantic import Field, model_validator
from typing_extensions import Self

from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models_core import StrictModel
from brain_research.llm_contracts.refinement import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)

logger = logging.getLogger(__name__)


class CatalogField(StrictModel):
    """A field exposed by the account's current BRAIN data catalog."""

    name: str = Field(min_length=1, max_length=128)
    category: str = Field(min_length=1, max_length=128)
    description: str = ""
    data_type: str = "unknown"
    recommended_operators: list[str] = Field(default_factory=list)
    # Optional rich metadata supplied by live catalogs. Legacy/custom catalogs may omit it.
    field_role: str | None = None
    nature: str | None = None
    update_frequency: str | None = None
    handling_hint: str | None = None
    supported_horizons: list[int] = Field(default_factory=list)
    horizons: list[int] = Field(default_factory=list)
    min_delay: int | None = Field(default=None, ge=0)
    max_delay: int | None = Field(default=None, ge=0)
    is_event: bool | None = None
    event_status: str | None = None
    denominator_safe: bool | None = None
    field_name: str | None = None
    unit: str | None = None
    # Hierarchical scope and dataset attributes (Decision 36)
    dataset_id: str | None = None
    subcategory: str | None = None
    region: str | None = None
    universe: str | None = None
    delay: int | None = Field(default=None, ge=0)
    coverage: float | None = Field(default=None, ge=0.0, le=1.0)
    date_coverage: float | None = Field(default=None, ge=0.0, le=1.0)
    scope: list[str] = Field(default_factory=list)
    metadata_status: str = "unknown"
    is_licensed: bool = True

    @model_validator(mode="after")
    def _sync_field_name(self) -> Self:
        if not self.field_name:
            self.field_name = self.name
        if not self.supported_horizons and self.horizons:
            self.supported_horizons = list(self.horizons)
        if self.is_event is None and self.event_status is not None:
            self.is_event = str(self.event_status).lower() in {
                "event",
                "event_type",
                "event-type",
                "true",
            }
        return self

    @model_validator(mode="before")
    @classmethod
    def _normalize_scope(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("scope"), str):
            data = dict(data)
            data["scope"] = [
                item.strip() for item in data["scope"].split(",") if item.strip()
            ]
        return data


class CatalogOperator(StrictModel):
    """An operator and its supported positional argument count and rich metadata."""

    name: str = Field(min_length=1, max_length=128)
    min_args: int = Field(default=0, ge=0, le=16)
    max_args: int = Field(default=16, ge=0, le=16)
    # Rich metadata from WorldQuant BRAIN /operators API
    category: str | None = None
    scope: list[str] = Field(default_factory=list)
    definition: str | None = None
    description: str | None = None
    documentation: str | None = None
    level: str | None = None
    input_units: list[str] = Field(default_factory=list)
    output_unit: str | None = None
    signature: str | None = None
    example: str | None = None
    supports_event_inputs: bool | None = None
    supports_events: bool | None = None
    supported_horizons: list[int] = Field(default_factory=list)
    lookback_min: int | None = Field(default=None, ge=1)
    lookback_max: int | None = Field(default=None, ge=1)
    metadata_status: str = "authoritative"

    @model_validator(mode="before")
    @classmethod
    def _normalize_operator_payload(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Normalize scope: e.g. "REGULAR" -> ["REGULAR"]
            scope = data.get("scope")
            if isinstance(scope, str):
                data["scope"] = [scope.strip()]
            elif isinstance(scope, list):
                data["scope"] = [str(s).strip() for s in scope if str(s).strip()]

            # Normalize documentation: if dict or list, serialize to str
            doc = data.get("documentation")
            if doc is not None and not isinstance(doc, str):
                try:
                    data["documentation"] = json.dumps(doc)
                except Exception:
                    data["documentation"] = str(doc)

            # Sync signature and definition
            sig = data.get("signature")
            defn = data.get("definition")
            if sig and not defn:
                data["definition"] = sig
            elif defn and not sig:
                data["signature"] = defn
            if (
                data.get("supports_event_inputs") is None
                and data.get("supports_events") is not None
            ):
                data["supports_event_inputs"] = data["supports_events"]
        return data


class BrainCatalog(StrictModel):
    """Versioned allowlist used by the static expression validator."""

    catalog_version: str = Field(min_length=1, max_length=128)
    fields: list[CatalogField] = Field(min_length=1)
    operators: list[CatalogOperator] = Field(min_length=1)
    settings: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _enrich_snapshot_operators(cls, data: Any) -> Any:
        if isinstance(data, dict):
            raw_ops = data.get("operators")
            if isinstance(raw_ops, list):
                from brain_research.domain.operator_enrichment import (
                    enrich_catalog_operator,
                )

                enriched: list[Any] = []
                for op in raw_ops:
                    if isinstance(op, dict):
                        op_obj = CatalogOperator.model_validate(op)
                        if op_obj.min_args == 0 and op_obj.max_args == 16:
                            enriched.append(enrich_catalog_operator(op_obj))
                        else:
                            enriched.append(op_obj)
                    elif isinstance(op, CatalogOperator):
                        if op.min_args == 0 and op.max_args == 16:
                            enriched.append(enrich_catalog_operator(op))
                        else:
                            enriched.append(op)
                    else:
                        enriched.append(op)
                data["operators"] = enriched
        return data

    @property
    def field_names(self) -> set[str]:
        return {field.name for field in self.fields}

    @property
    def operator_map(self) -> dict[str, CatalogOperator]:
        return {operator.name: operator for operator in self.operators}

    @property
    def field_map(self) -> dict[str, CatalogField]:
        return {field.name: field for field in self.fields}

    @property
    def grouping_fields(self) -> list[str]:
        """Return names of valid categorical or group fields in the catalog."""
        canonical_order = [
            "subindustry",
            "industry",
            "sector",
            "market",
            "exchange",
            "country",
            "currency",
        ]
        discovered: list[str] = []
        for field in self.fields:
            name_low = field.name.lower()
            cat = str(getattr(field, "category", "") or "").upper()
            dtype = str(getattr(field, "data_type", "") or "").lower()
            role = str(getattr(field, "field_role", "") or "").lower()
            if (
                dtype in {"group", "classification"}
                or cat in {"CLASSIFICATION", "GROUP"}
                or role in {"group", "classification"}
                or name_low in canonical_order
            ):
                if field.name not in discovered:
                    discovered.append(field.name)

        def _sort_key(name: str) -> tuple[int, str]:
            n_low = name.lower()
            if n_low in canonical_order:
                return (canonical_order.index(n_low), name)
            return (10, name)

        return sorted(discovered, key=_sort_key)

    @property
    def curated_grouping_fields(self) -> list[str]:
        """Return clean canonical grouping fields for LLM prompts without pv13_* bloat."""
        curated = [
            name
            for name in self.grouping_fields
            if not name.lower().startswith("pv13_")
        ]
        return curated[:8] or ["subindustry", "industry", "sector"]


@lru_cache(maxsize=1)
def _default_catalog_base() -> BrainCatalog:
    from brain_research.domain.catalog_field_table import BRAIN_FIELDS_CATALOG
    from brain_research.domain.catalog_operators import BRAIN_OPERATORS_CATALOG

    all_fields = [
        CatalogField(
            name=f["name"],
            category=str(f["category"]),
            description=f.get("description", ""),
            data_type=f.get("data_type", "matrix"),
            recommended_operators=f.get("recommended_operators", []),
            field_name=f.get("field_name", f["name"]),
            unit=f.get("unit")
            or (
                "price"
                if f["name"] in {"close", "open", "high", "low", "vwap"}
                else "volume"
                if f["name"] in {"volume", "adv20", "adv60", "sharesout"}
                else "Group"
                if f.get("data_type") in {"group", "classification"}
                or str(f.get("category")).upper() in {"CLASSIFICATION", "GROUP"}
                or f["name"] in GROUP_FIELDS
                else "dimensionless"
                if str(f.get("category"))
                in {
                    "FINANCIAL_RATIOS",
                    "ESG_SUSTAINABILITY",
                    "NEWS_SENTIMENT",
                    "MICROSTRUCTURE_SHORT",
                }
                or f["name"] in {"returns"}
                else None
            ),
        )
        for f in BRAIN_FIELDS_CATALOG
    ]

    all_operators = [
        CatalogOperator(
            name=op["name"],
            min_args=op["min_args"],
            max_args=op["max_args"],
            category=op.get("category"),
            definition=op.get("signature") or op.get("definition"),
            description=op.get("description"),
            # Do not impose a fixed price-only contract on add/subtract: their
            # operands must simply have the same known unit (including dimensionless).
            input_units=op.get("input_units", []),
            output_unit=op.get(
                "output_unit",
                "dimensionless"
                if op["name"]
                in {
                    "rank",
                    "group_rank",
                    "group_zscore",
                    "group_scale",
                    "ts_rank",
                    "ts_zscore",
                    "ts_skewness",
                    "ts_kurtosis",
                }
                else "propagate"
                if op["name"]
                in {
                    "ts_mean",
                    "ts_std_dev",
                    "ts_delta",
                    "ts_delay",
                    "ts_decay_linear",
                    "ts_decay_exp_window",
                    "ts_min",
                    "ts_max",
                    "ts_backfill",
                    "ts_av_diff",
                    "group_mean",
                    "group_neutralize",
                }
                else None,
            ),
        )
        for op in BRAIN_OPERATORS_CATALOG
    ]

    return BrainCatalog(
        catalog_version="local-baseline-v2",
        fields=all_fields,
        operators=all_operators,
        settings={"language": "FASTEXPR"},
    )
