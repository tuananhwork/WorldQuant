"""API routes: catalog."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Query

from brain_research.domain.catalog_field_table import BRAIN_FIELDS_CATALOG
from brain_research.domain.catalog_operators import BRAIN_OPERATORS_CATALOG

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/catalog/summary")
@router.get("/api/catalog/search")
def search_catalog(
    query: str | None = Query(default=None), category: str | None = Query(default=None)
) -> dict[str, Any]:
    """Search 4,500+ BRAIN data fields and 66 quantitative operators."""
    ops = BRAIN_OPERATORS_CATALOG
    fields = BRAIN_FIELDS_CATALOG

    if query:
        q = query.lower()
        ops = [
            o
            for o in ops
            if q in o["name"].lower()
            or q in o["description"].lower()
            or q in o["category"].lower()
            or q in o.get("signature", "").lower()
            or q in o.get("example", "").lower()
        ]
        fields = [
            f
            for f in fields
            if q in f["name"].lower()
            or q in f["description"].lower()
            or q in f["category"].lower()
        ]

    if category:
        cat = category.lower()
        ops = [o for o in ops if cat == o["category"].lower()]
        fields = [f for f in fields if cat == f["category"].lower()]

    return {
        "total_operators": len(ops),
        "total_fields": len(fields),
        "operators": ops,
        "fields": fields,
    }


@router.get("/api/catalog/operators")
def list_operators(
    query: str | None = Query(default=None), category: str | None = Query(default=None)
) -> dict[str, Any]:
    """List all supported WorldQuant FASTEXPR operators."""
    ops = BRAIN_OPERATORS_CATALOG
    if query:
        q = query.lower()
        ops = [
            o
            for o in ops
            if q in o["name"].lower()
            or q in o["description"].lower()
            or q in o["category"].lower()
            or q in o.get("signature", "").lower()
            or q in o.get("example", "").lower()
        ]
    if category:
        cat = category.lower()
        ops = [o for o in ops if cat == o["category"].lower()]
    return {
        "total": len(ops),
        "operators": ops,
    }


@router.get("/api/catalog/fields")
def list_fields(
    query: str | None = Query(default=None), category: str | None = Query(default=None)
) -> dict[str, Any]:
    """List all core BRAIN data fields."""
    fields = BRAIN_FIELDS_CATALOG
    if query:
        q = query.lower()
        fields = [
            f
            for f in fields
            if q in f["name"].lower()
            or q in f["description"].lower()
            or q in f["category"].lower()
        ]
    if category:
        cat = category.lower()
        fields = [f for f in fields if cat == f["category"].lower()]
    return {
        "total": len(fields),
        "fields": fields,
    }
