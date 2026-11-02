"""CLI commands: doctor command."""

from __future__ import annotations

import argparse
import json
import logging

from brain_research.config import load_settings

logger = logging.getLogger(__name__)


def _doctor(_: argparse.Namespace) -> int:
    settings = load_settings()
    info = settings.redacted()
    cat_path = settings.artifact_root / "catalog_snapshot.json"
    if not cat_path.is_file():
        alt_cat = settings.artifact_root / "fields" / "catalog_snapshot.json"
        if alt_cat.is_file():
            cat_path = alt_cat
    if cat_path.is_file():
        try:
            from brain_research.adapters.direct_api import (
                _is_rich_catalog,
                _normalize_catalog_snapshot_payload,
            )
            from brain_research.domain.alpha_default_catalog import BrainCatalog

            raw_catalog = json.loads(cat_path.read_text(encoding="utf-8"))
            cat = BrainCatalog.model_validate(
                _normalize_catalog_snapshot_payload(raw_catalog)
            )
            rich_count = sum(
                1
                for f in cat.fields
                if f.category not in {"unknown", "account", ""}
                and bool(f.description.strip())
            )
            info["catalog_status"] = {
                "snapshot_exists": True,
                "version": cat.catalog_version,
                "total_fields": len(cat.fields),
                "rich_metadata_fields": rich_count,
                "operators_count": len(cat.operators),
                "runtime_usable": _is_rich_catalog(cat),
            }
        except Exception as exc:
            info["catalog_status"] = {"snapshot_exists": True, "error": str(exc)}
    else:
        info["catalog_status"] = {"snapshot_exists": False}

    op_path = settings.artifact_root / "operators_snapshot.json"
    if not op_path.is_file():
        alt_op = settings.artifact_root / "operators" / "operators_snapshot.json"
        if alt_op.is_file():
            op_path = alt_op
    if op_path.is_file():
        try:
            op_data = json.loads(op_path.read_text(encoding="utf-8"))
            info["operators_snapshot_status"] = {
                "snapshot_exists": True,
                "fetched_at": op_data.get("fetched_at"),
                "record_count": op_data.get("record_count"),
                "sha256": op_data.get("sha256"),
            }
        except Exception as exc:
            info["operators_snapshot_status"] = {
                "snapshot_exists": True,
                "error": str(exc),
            }
    else:
        info["operators_snapshot_status"] = {"snapshot_exists": False}

    try:
        from brain_research.adapters.vector_store import get_vector_store_client

        v_client = get_vector_store_client()
        if v_client.collection_exists("wq_datafields"):
            c_info = v_client.get_collection("wq_datafields")
            p_cnt = (
                getattr(c_info, "points_count", None)
                or getattr(c_info, "vectors_count", 0)
                or 0
            )
            info["vector_catalog_status"] = {
                "collection_exists": True,
                "points_count": p_cnt,
            }
        else:
            info["vector_catalog_status"] = {
                "collection_exists": False,
                "points_count": 0,
            }
    except Exception as exc:
        info["vector_catalog_status"] = {"error": str(exc)}

    from brain_research.domain.platform_checks import thresholds_below_platform_minima

    delays = [
        int(preset["delay"])
        for preset in settings.wqb_simulation_matrix
        if str(preset.get("delay", "")).strip().isdigit()
    ]
    info["platform_minima_warnings"] = thresholds_below_platform_minima(
        settings.evaluation_min_sharpe, settings.evaluation_min_fitness, delays
    )

    print(json.dumps(info, sort_keys=True, default=str))
    return 0


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Attach this module's commands to the root parser."""
    doctor = subparsers.add_parser("doctor")
    doctor.set_defaults(handler=_doctor)
