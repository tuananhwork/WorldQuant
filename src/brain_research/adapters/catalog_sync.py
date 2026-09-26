"""WorldQuant BRAIN rich catalog synchronization and delta inspection."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

import httpx

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api import _is_event_like_metadata, _operator_specs
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
)
from brain_research.config import Settings
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
    OperatorsSnapshot,
)

logger = logging.getLogger(__name__)

OPERATORS_SNAPSHOT_FILENAME = "operators_snapshot.json"
DEFAULT_OPERATORS_TTL_SECONDS = 7 * 86400  # 7 days
DEFAULT_RICH_CATALOG_PAGE_DELAY_SECONDS = 2.1


def _rate_limit_delay(response: httpx.Response, fallback: float) -> float:
    """Return a bounded retry delay from numeric rate-limit headers."""
    valid_delays: list[float] = []
    for header in ("Retry-After", "ratelimit-reset"):
        raw_value = response.headers.get(header)
        if raw_value is None:
            continue
        try:
            delay = float(raw_value.strip())
        except TypeError, ValueError:
            continue
        if math.isfinite(delay) and delay >= 0:
            valid_delays.append(delay)
    if not valid_delays:
        return fallback
    selected_delay = max(valid_delays)
    return selected_delay + 0.1 if selected_delay <= 1.0 else selected_delay


@dataclass(frozen=True)
class CatalogDelta:
    """Represents the difference between local snapshot and live WorldQuant catalog."""

    status: Literal[
        "UP_TO_DATE", "NEW_FIELDS_AVAILABLE", "LOCAL_ONLY", "NEW_OPERATORS_AVAILABLE"
    ]
    local_count: int
    live_count: int
    new_fields: list[str]
    removed_fields: list[str]
    observed_at: str
    local_operators_count: int = 0
    live_operators_count: int = 0
    new_operators: list[str] = field(default_factory=list)
    removed_operators: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "local_count": self.local_count,
            "live_count": self.live_count,
            "new_fields_count": len(self.new_fields),
            "new_fields": self.new_fields[:50],
            "removed_fields_count": len(self.removed_fields),
            "removed_fields": self.removed_fields[:50],
            "local_operators_count": self.local_operators_count,
            "live_operators_count": self.live_operators_count,
            "new_operators_count": len(self.new_operators),
            "new_operators": self.new_operators[:50],
            "removed_operators_count": len(self.removed_operators),
            "removed_operators": self.removed_operators[:50],
            "observed_at": self.observed_at,
        }


def load_operators_snapshot(
    settings: Settings,
    *,
    ttl_seconds: float | None = DEFAULT_OPERATORS_TTL_SECONDS,
    force_refresh: bool = False,
) -> tuple[list[CatalogOperator], dict[str, Any]] | None:
    """Load operator snapshot from local artifact store if valid and within TTL."""
    if force_refresh:
        return None
    snapshot_path = settings.artifact_root / OPERATORS_SNAPSHOT_FILENAME
    if not snapshot_path.is_file():
        alt_path = settings.artifact_root / "operators" / OPERATORS_SNAPSHOT_FILENAME
        if alt_path.is_file():
            snapshot_path = alt_path
        else:
            return None
    try:
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
        fetched_at_str = data.get("fetched_at")
        if not fetched_at_str:
            logger.warning(
                "Operator snapshot missing fetched_at timestamp; invalidating cache"
            )
            return None

        if ttl_seconds is not None:
            fetched_at = datetime.fromisoformat(fetched_at_str)
            if fetched_at.tzinfo is None:
                fetched_at = fetched_at.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - fetched_at).total_seconds()
            if age > ttl_seconds:
                logger.info(
                    "Local operator snapshot expired (age=%.1fs > ttl=%.1fs)",
                    age,
                    ttl_seconds,
                )
                return None

        raw_ops = data.get("operators", [])
        if not isinstance(raw_ops, list) or not raw_ops:
            logger.warning("Local operator snapshot contains no operators")
            return None

        operators = [CatalogOperator.model_validate(op) for op in raw_ops]
        return operators, data
    except Exception as exc:
        logger.warning("Failed to parse local operators snapshot: %s", exc)
        return None


def save_operators_snapshot(
    settings: Settings,
    operators: list[CatalogOperator],
    *,
    raw_payload: str | bytes | None = None,
) -> Path:
    """Atomically persist rich operator catalog to local snapshot."""
    snapshot_path = settings.artifact_root / OPERATORS_SNAPSHOT_FILENAME
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)

    if raw_payload is not None:
        raw_bytes = (
            raw_payload.encode("utf-8") if isinstance(raw_payload, str) else raw_payload
        )
        payload_hash = hashlib.sha256(raw_bytes).hexdigest()
    else:
        canonical = json.dumps([op.model_dump() for op in operators], sort_keys=True)
        payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    snapshot = OperatorsSnapshot(
        source="worldquant_brain_api",
        endpoint="/operators",
        fetched_at=datetime.now(timezone.utc).isoformat(),
        record_count=len(operators),
        sha256=payload_hash,
        operators=operators,
    )

    payload_json = snapshot.model_dump_json(indent=2)
    tmp_path = snapshot_path.with_suffix(".json.tmp")
    tmp_path.write_text(payload_json, encoding="utf-8")
    tmp_path.replace(snapshot_path)
    sub_dir = settings.artifact_root / "operators"
    if sub_dir.is_dir():
        sub_snap = sub_dir / OPERATORS_SNAPSHOT_FILENAME
        sub_tmp = sub_snap.with_suffix(".json.tmp")
        sub_tmp.write_text(payload_json, encoding="utf-8")
        sub_tmp.replace(sub_snap)
    logger.info(
        "Saved %d operators to local snapshot: %s (hash=%s)",
        len(operators),
        snapshot_path,
        payload_hash[:12],
    )
    return snapshot_path


def sync_operators(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    auth_session: BrainAuthSession | None = None,
    force_refresh: bool = False,
    ttl_seconds: float | None = DEFAULT_OPERATORS_TTL_SECONDS,
) -> list[CatalogOperator]:
    """Fetch operators from local snapshot or live API with robust parsing and TTL."""
    if not force_refresh:
        cached = load_operators_snapshot(
            settings, ttl_seconds=ttl_seconds, force_refresh=False
        )
        if cached is not None:
            operators, _ = cached
            logger.info(
                "Loaded %d operators from local snapshot (cache hit)", len(operators)
            )
            return operators

    auth = auth_session or BrainAuthSession(settings)
    client = http_client or httpx.Client(timeout=settings.wqb_request_timeout_seconds)
    should_close_client = http_client is None

    try:
        cookie_header = auth.get_cookie_header(client=client)
        headers = {
            "Cookie": cookie_header,
            "Accept": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.2",
        }
        base = settings.wqb_api_base_url.rstrip("/")
        url = f"{base}/operators"

        resp = None
        for attempt in range(3):
            try:
                resp = client.get(url, headers=headers)
            except httpx.RequestError as exc:
                if attempt == 2:
                    raise BrowserContractError(
                        f"Network error fetching /operators: {exc}"
                    ) from exc
                time.sleep(2.0 * (attempt + 1))
                continue

            if resp.status_code in {401, 403} and attempt == 0:
                has_creds = bool(
                    settings.wqb_email
                    and settings.wqb_password
                    and settings.wqb_email.get_secret_value().strip()
                    and settings.wqb_password.get_secret_value().strip()
                )
                if has_creds:
                    headers["Cookie"] = auth.get_cookie_header(
                        force_refresh=True, client=client
                    )
                    continue
            if resp.status_code == 429 and attempt < 2:
                time.sleep(_rate_limit_delay(resp, 3.0 * (attempt + 1)))
                continue
            break

        if resp is None:
            raise BrowserContractError("No response received from /operators")
        if resp.status_code in {401, 403}:
            raise BrowserAuthenticationRequiredError(
                f"WorldQuant BRAIN authentication failed (HTTP {resp.status_code})"
            )
        if resp.status_code != 200:
            raise BrowserContractError(
                f"Failed to fetch /operators (HTTP {resp.status_code}): {resp.text[:200]}"
            )

        raw_payload = resp.text
        operators = _operator_specs(resp.json())
        if not operators:
            raise BrowserContractError("No valid operators returned from /operators")

        save_operators_snapshot(settings, operators, raw_payload=raw_payload)
        return operators
    finally:
        if should_close_client:
            client.close()


def _map_recommended_operators(data_type: str, category: str) -> list[str]:
    """Return neutral recommendations until operator compatibility is verified.

    Coarse field type/category metadata cannot establish a preferred operator;
    leaving this empty prevents catalog synchronization from biasing generation.
    """
    _ = data_type, category
    return []


def check_catalog_delta(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    auth_session: BrainAuthSession | None = None,
    check_operators: bool = False,
) -> CatalogDelta:
    """Inspect whether the live WorldQuant platform exposes new fields without paging."""
    catalog_path = settings.artifact_root / "catalog_snapshot.json"
    if not catalog_path.is_file():
        alt_cat = settings.artifact_root / "fields" / "catalog_snapshot.json"
        if alt_cat.is_file():
            catalog_path = alt_cat
    local_ids: set[str] = set()
    local_op_names: set[str] = set()

    if catalog_path.is_file():
        try:
            local_cat = BrainCatalog.model_validate_json(
                catalog_path.read_text(encoding="utf-8")
            )
            local_ids = {f.name for f in local_cat.fields}
            local_op_names = {op.name for op in local_cat.operators}
        except Exception as exc:
            logger.warning(
                "Failed to parse local catalog snapshot for delta check: %s", exc
            )

    # Also inspect operators snapshot if present
    cached_ops = load_operators_snapshot(settings, ttl_seconds=None)
    if cached_ops is not None:
        local_op_names.update(op.name for op in cached_ops[0])

    auth = auth_session or BrainAuthSession(settings)
    client = http_client or httpx.Client(timeout=settings.wqb_request_timeout_seconds)
    should_close_client = http_client is None

    try:
        cookie_header = auth.get_cookie_header(client=client)
        headers = {
            "Cookie": cookie_header,
            "Accept": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.2",
        }
        base = settings.wqb_api_base_url.rstrip("/")
        url = base + "/data-fields/summary"
        resp = None
        for attempt in range(3):
            resp = client.get(url, headers=headers)
            if resp.status_code in {401, 403} and attempt == 0:
                has_creds = bool(
                    settings.wqb_email
                    and settings.wqb_password
                    and settings.wqb_email.get_secret_value().strip()
                    and settings.wqb_password.get_secret_value().strip()
                )
                if has_creds:
                    headers["Cookie"] = auth.get_cookie_header(
                        force_refresh=True, client=client
                    )
                    continue
            if resp.status_code == 429 and attempt < 2:
                time.sleep(_rate_limit_delay(resp, 3.0 * (attempt + 1)))
                continue
            break

        if resp is None:
            raise BrowserContractError("No response received from /data-fields/summary")
        if resp.status_code in {401, 403}:
            raise BrowserAuthenticationRequiredError(
                f"WorldQuant BRAIN authentication failed (HTTP {resp.status_code})"
            )
        if resp.status_code != 200:
            raise BrowserContractError(
                f"Failed to fetch /data-fields/summary (HTTP {resp.status_code}): {resp.text[:200]}"
            )

        summary_data = resp.json()
        live_ids: set[str] = set()
        if isinstance(summary_data, list):
            for item in summary_data:
                if (
                    isinstance(item, dict)
                    and "id" in item
                    and isinstance(item["id"], str)
                ):
                    live_ids.add(item["id"].strip())
                elif isinstance(item, str):
                    live_ids.add(item.strip())
        elif isinstance(summary_data, dict):
            dict_items = summary_data.get("results") or summary_data.get("data") or []
            if isinstance(dict_items, list):
                for item in dict_items:
                    if isinstance(item, dict) and "id" in item:
                        live_ids.add(str(item["id"]).strip())

        new_fields = sorted(live_ids - local_ids)
        removed_fields = sorted(local_ids - live_ids)
        now_iso = datetime.now(timezone.utc).isoformat()

        # Optional operator delta check
        live_op_names: set[str] = set()
        new_operators: list[str] = []
        removed_operators: list[str] = []

        if check_operators:
            try:
                resp_ops = client.get(f"{base}/operators", headers=headers)
                if resp_ops.status_code == 200:
                    ops_raw = resp_ops.json()
                    if isinstance(ops_raw, list):
                        for item in ops_raw:
                            if isinstance(item, dict) and "name" in item:
                                live_op_names.add(str(item["name"]).strip())
                            elif isinstance(item, str):
                                live_op_names.add(item.strip())
                    new_operators = sorted(live_op_names - local_op_names)
                    removed_operators = sorted(local_op_names - live_op_names)
            except Exception as exc:
                logger.warning("Failed to check operators delta: %s", exc)

        status: Literal[
            "UP_TO_DATE",
            "NEW_FIELDS_AVAILABLE",
            "LOCAL_ONLY",
            "NEW_OPERATORS_AVAILABLE",
        ]
        if not live_ids and local_ids:
            status = "LOCAL_ONLY"
        elif new_fields:
            status = "NEW_FIELDS_AVAILABLE"
        elif new_operators:
            status = "NEW_OPERATORS_AVAILABLE"
        else:
            status = "UP_TO_DATE"

        return CatalogDelta(
            status=status,
            local_count=len(local_ids),
            live_count=len(live_ids),
            new_fields=new_fields,
            removed_fields=removed_fields,
            observed_at=now_iso,
            local_operators_count=len(local_op_names),
            live_operators_count=len(live_op_names) if check_operators else 0,
            new_operators=new_operators,
            removed_operators=removed_operators,
        )
    finally:
        if should_close_client:
            client.close()


def sync_rich_catalog(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    auth_session: BrainAuthSession | None = None,
    delay_seconds: float = DEFAULT_RICH_CATALOG_PAGE_DELAY_SECONDS,
    max_retries: int = 3,
    force_refresh_operators: bool = False,
    progress_callback: Callable[[int, int, int], None] | None = None,
) -> BrainCatalog:
    """Manually page through WorldQuant /data-fields to build a comprehensive rich snapshot."""
    auth = auth_session or BrainAuthSession(settings)
    client = http_client or httpx.Client(timeout=settings.wqb_request_timeout_seconds)
    should_close_client = http_client is None

    try:
        cookie_header = auth.get_cookie_header(client=client)
        headers = {
            "Cookie": cookie_header,
            "Accept": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.2",
        }
        base = settings.wqb_api_base_url.rstrip("/")

        # 1. Fetch operators (local-first via sync_operators with TTL/force refresh)
        operators = sync_operators(
            settings,
            http_client=client,
            auth_session=auth,
            force_refresh=force_refresh_operators,
        )

        # 2. Paged fetch of rich data fields
        page_limit = 50
        offset = 0
        total_count = None
        all_fields_dict: dict[str, CatalogField] = {}
        page_num = 0

        while total_count is None or offset < total_count:
            page_num += 1
            url = (
                f"{base}/data-fields?"
                f"delay=1&instrumentType=EQUITY&limit={page_limit}&offset={offset}"
                f"&region=USA&universe=TOP3000"
            )

            # Retry loop for rate limits
            resp = None
            for attempt in range(max_retries):
                try:
                    resp = client.get(url, headers=headers)
                except httpx.RequestError as exc:
                    if attempt == max_retries - 1:
                        raise BrowserContractError(
                            f"Network error fetching data-fields offset {offset}: {exc}"
                        ) from exc
                    time.sleep(2.0 * (attempt + 1))
                    continue

                if resp.status_code == 429:
                    backoff = _rate_limit_delay(resp, 5.0 * (attempt + 1))
                    logger.warning(
                        "Rate limit (429) hit on page %d (offset %d). Sleeping %.1fs...",
                        page_num,
                        offset,
                        backoff,
                    )
                    time.sleep(backoff)
                    continue

                if resp.status_code in {500, 502, 503, 504}:
                    time.sleep(2.0 * (attempt + 1))
                    continue

                break

            if resp is None or resp.status_code != 200:
                code = resp.status_code if resp else "NO_RESPONSE"
                raise BrowserContractError(
                    f"Failed to fetch data fields page {page_num} (HTTP {code})"
                )

            data = resp.json()
            if total_count is None:
                total_count = data.get("count", 0)

            results = data.get("results", [])
            if not results:
                break

            for item in results:
                name = str(item.get("id", "")).strip()
                if not name:
                    continue

                desc = str(item.get("description", "")).strip()[:256]
                cat_raw = item.get("category")
                if isinstance(cat_raw, dict):
                    cat_name = str(cat_raw.get("name", "unknown")).strip()
                elif isinstance(cat_raw, str):
                    cat_name = cat_raw.strip()
                else:
                    cat_name = "unknown"

                dtype_raw = str(item.get("type", "unknown")).strip()
                data_type = dtype_raw.lower() if dtype_raw else "unknown"
                ops = _map_recommended_operators(data_type, cat_name)

                raw_ds = item.get("dataset")
                dataset_name = (
                    str(raw_ds.get("name", "")).strip()
                    if isinstance(raw_ds, dict)
                    else str(item.get("dataset_name", "")).strip()
                )
                ds_id = (
                    raw_ds.get("id")
                    if isinstance(raw_ds, dict)
                    else item.get("dataset_id")
                )
                raw_sub = item.get("subcategory")
                sub_id = (
                    (raw_sub.get("name") or raw_sub.get("id"))
                    if isinstance(raw_sub, dict)
                    else item.get("subcategory")
                )
                region_val = item.get("region")
                univ_val = item.get("universe")
                delay_val = None
                if item.get("delay") is not None:
                    try:
                        delay_val = int(item["delay"])
                    except ValueError, TypeError:
                        delay_val = None
                cov_val = None
                if item.get("coverage") is not None:
                    try:
                        cov_val = float(item["coverage"])
                    except ValueError, TypeError:
                        cov_val = None
                dcov_val = None
                raw_dcov = item.get("dateCoverage") or item.get("date_coverage")
                if raw_dcov is not None:
                    try:
                        dcov_val = float(raw_dcov)
                    except ValueError, TypeError:
                        dcov_val = None
                raw_licensed = item.get("isLicensed", item.get("is_licensed", True))
                licensed = (
                    raw_licensed
                    if isinstance(raw_licensed, bool)
                    else str(raw_licensed).lower() not in {"0", "false", "no"}
                )

                all_fields_dict[name] = CatalogField(
                    name=name,
                    field_name=name,
                    category=cat_name or "unknown",
                    description=desc,
                    data_type=data_type or "unknown",
                    recommended_operators=ops,
                    dataset_id=str(ds_id) if ds_id else None,
                    subcategory=str(sub_id) if sub_id else None,
                    region=str(region_val) if region_val else None,
                    universe=str(univ_val) if univ_val else None,
                    delay=delay_val,
                    coverage=cov_val,
                    date_coverage=dcov_val,
                    is_event=_is_event_like_metadata(
                        data_type,
                        category=cat_name,
                        dataset=dataset_name,
                    ),
                    metadata_status="authoritative",
                    is_licensed=licensed,
                )

            offset += len(results)
            if progress_callback:
                progress_callback(
                    len(all_fields_dict), total_count or len(all_fields_dict), page_num
                )

            # Polite pacing between pages
            if offset < (total_count or 0):
                time.sleep(delay_seconds)

        if not all_fields_dict:
            raise BrowserContractError("No fields were fetched from /data-fields")

        rich_fields = [all_fields_dict[k] for k in sorted(all_fields_dict)]
        catalog = BrainCatalog(
            catalog_version=f"live-rich-{datetime.now(timezone.utc).date().isoformat()}",
            fields=rich_fields,
            operators=operators,
            settings={"language": "FASTEXPR"},
        )

        # Atomic write to catalog snapshot
        cat_json = catalog.model_dump_json()
        cache_path = settings.artifact_root / "catalog_snapshot.json"
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(".json.tmp")
        tmp_path.write_text(cat_json, encoding="utf-8")
        tmp_path.replace(cache_path)
        fields_dir = settings.artifact_root / "fields"
        if fields_dir.is_dir():
            sub_cache = fields_dir / "catalog_snapshot.json"
            sub_tmp = sub_cache.with_suffix(".json.tmp")
            sub_tmp.write_text(cat_json, encoding="utf-8")
            sub_tmp.replace(sub_cache)

        logger.info(
            "Successfully synced rich catalog: %d fields, %d operators saved to %s",
            len(rich_fields),
            len(operators),
            cache_path,
        )
        return catalog
    finally:
        if should_close_client:
            client.close()
