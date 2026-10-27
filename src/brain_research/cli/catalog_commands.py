"""CLI commands: catalog commands."""

from __future__ import annotations

import argparse
import json
import logging

from brain_research.config import Settings, load_settings

logger = logging.getLogger(__name__)


def _catalog_check(args: argparse.Namespace) -> int:
    from brain_research.adapters.catalog_sync import (
        check_catalog_delta,
        load_operators_snapshot,
    )

    settings = load_settings()
    try:
        check_ops = getattr(args, "check_operators", False)
        delta = check_catalog_delta(settings, check_operators=check_ops)
        output = delta.to_dict()
        cached_ops = load_operators_snapshot(settings, ttl_seconds=None)
        if cached_ops is not None:
            _, op_meta = cached_ops
            output["operators_snapshot"] = {
                "exists": True,
                "fetched_at": op_meta.get("fetched_at"),
                "record_count": op_meta.get("record_count"),
                "sha256": op_meta.get("sha256"),
            }
        print(json.dumps(output, indent=2, sort_keys=True))
        if delta.status == "NEW_FIELDS_AVAILABLE":
            print(
                f"\n[NOTICE] {len(delta.new_fields)} new field(s) available on WorldQuant BRAIN platform. "
                "Run 'python main.py catalog sync' to download rich metadata.",
                flush=True,
            )
        elif delta.status == "NEW_OPERATORS_AVAILABLE":
            print(
                f"\n[NOTICE] {len(delta.new_operators)} new operator(s) available on WorldQuant BRAIN platform. "
                "Run 'python main.py catalog sync --operators-only' to update operators.",
                flush=True,
            )
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "status": "FAILED"}, indent=2))
        return 1


def _print_json(payload: dict[str, object]) -> None:
    print(json.dumps(payload, indent=2), flush=True)


def _sync_vector_index() -> int:
    print(
        "Starting vector embedding indexing for local catalog snapshot...", flush=True
    )
    try:
        from brain_research.adapters.vector_store import index_catalog_datafields
        from brain_research.domain.alpha import resolve_active_catalog

        count = index_catalog_datafields(resolve_active_catalog())
    except Exception as exc:
        _print_json({"error": str(exc), "status": "FAILED"})
        return 1
    _print_json(
        {
            "status": "SUCCESS",
            "indexed_fields_count": count,
            "collection": "wq_datafields",
        }
    )
    return 0


def _sync_operators_only(settings: Settings) -> int:
    from brain_research.adapters.catalog_sync import sync_operators

    print(
        f"Starting operators catalog sync from {settings.wqb_api_base_url}...",
        flush=True,
    )
    try:
        ops = sync_operators(settings, force_refresh=True)
    except Exception as exc:
        _print_json({"error": str(exc), "status": "FAILED"})
        return 1
    _print_json(
        {"status": "SUCCESS", "operators_count": len(ops), "endpoint": "/operators"}
    )
    return 0


def _print_sync_progress(loaded: int, total: int, page: int) -> None:
    pct = (loaded / total * 100) if total else 0
    print(
        f"  [Page {page:02d}] Synced {loaded}/{total} fields ({pct:.1f}%)...",
        flush=True,
    )


def _sync_full_catalog(settings: Settings, args: argparse.Namespace) -> int:
    from brain_research.adapters.catalog_sync import sync_rich_catalog

    print(
        f"Starting rich catalog sync from {settings.wqb_api_base_url} (delay={args.delay}s)...",
        flush=True,
    )
    try:
        catalog = sync_rich_catalog(
            settings,
            delay_seconds=args.delay,
            force_refresh_operators=getattr(args, "force_operators", False),
            progress_callback=_print_sync_progress,
        )
    except Exception as exc:
        _print_json({"error": str(exc), "status": "FAILED"})
        return 1
    indexed_vec_count = 0
    try:
        from brain_research.adapters.vector_store import index_catalog_datafields

        indexed_vec_count = index_catalog_datafields(catalog)
    except Exception as vec_exc:
        logger.debug("Automatic vector indexing on catalog sync skipped: %s", vec_exc)
    _print_json(
        {
            "status": "SUCCESS",
            "catalog_version": catalog.catalog_version,
            "fields_count": len(catalog.fields),
            "operators_count": len(catalog.operators),
            "vector_indexed_count": indexed_vec_count,
        }
    )
    return 0


def _catalog_sync(args: argparse.Namespace) -> int:
    settings = load_settings()
    if getattr(args, "vector_only", False):
        return _sync_vector_index()
    if getattr(args, "operators_only", False):
        return _sync_operators_only(settings)
    return _sync_full_catalog(settings, args)


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Attach this module's commands to the root parser."""
    catalog_cmd = subparsers.add_parser(
        "catalog", help="manage local rich data catalog snapshot"
    )
    catalog_sub = catalog_cmd.add_subparsers(dest="catalog_action", required=True)

    catalog_check = catalog_sub.add_parser(
        "check", help="check if WorldQuant platform has new data fields or operators"
    )
    catalog_check.add_argument(
        "--check-operators",
        action="store_true",
        default=False,
        help="also query /operators to inspect operator delta",
    )
    catalog_check.set_defaults(handler=_catalog_check)

    catalog_sync_parser = catalog_sub.add_parser(
        "sync", help="manually sync rich metadata for all data fields and operators"
    )
    catalog_sync_parser.add_argument(
        "--delay",
        type=float,
        default=2.1,
        help="seconds to pause between pagination requests (default: 2.1)",
    )
    catalog_sync_parser.add_argument(
        "--force-operators",
        action="store_true",
        default=False,
        help="force refresh operators from /operators even if local snapshot is valid",
    )
    catalog_sync_parser.add_argument(
        "--operators-only",
        action="store_true",
        default=False,
        help="only sync operators snapshot without paging data fields",
    )
    catalog_sync_parser.add_argument(
        "--vector-only",
        action="store_true",
        default=False,
        help="index local catalog snapshot into vector store without network fetch",
    )
    catalog_sync_parser.set_defaults(handler=_catalog_sync)
