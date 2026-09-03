"""WorldQuant BRAIN rich catalog synchronization and delta inspection."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Literal

import httpx

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api import _operator_specs
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
)
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog, CatalogField

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CatalogDelta:
    """Represents the difference between local snapshot and live WorldQuant catalog."""

    status: Literal["UP_TO_DATE", "NEW_FIELDS_AVAILABLE", "LOCAL_ONLY"]
    local_count: int
    live_count: int
    new_fields: list[str]
    removed_fields: list[str]
    observed_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "local_count": self.local_count,
            "live_count": self.live_count,
            "new_fields_count": len(self.new_fields),
            "new_fields": self.new_fields[:50],
            "removed_fields_count": len(self.removed_fields),
            "removed_fields": self.removed_fields[:50],
            "observed_at": self.observed_at,
        }


def _map_recommended_operators(data_type: str, category: str) -> list[str]:
    """Map sensible mathematical/FASTEXPR operators by verified field metadata."""
    dt = (data_type or "").lower().strip()
    cat = (category or "").lower().strip()

    if dt in {"matrix", "vector"}:
        if "analyst" in cat:
            return ["group_neutralize", "group_rank", "ts_zscore", "ts_decay_linear"]
        if "fundamental" in cat:
            return ["group_rank", "group_neutralize", "divide", "subtract"]
        if "sentiment" in cat or "social" in cat:
            return ["ts_decay_linear", "group_rank", "ts_mean"]
        return ["group_rank", "ts_decay_linear", "ts_zscore", "ts_rank"]

    if dt == "group":
        return ["group_rank", "group_neutralize"]

    return ["group_rank", "ts_decay_linear", "ts_zscore"]


def check_catalog_delta(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    auth_session: BrainAuthSession | None = None,
) -> CatalogDelta:
    """Inspect whether the live WorldQuant platform exposes new fields without paging."""
    catalog_path = settings.artifact_root / "catalog_snapshot.json"
    local_ids: set[str] = set()

    if catalog_path.is_file():
        try:
            local_cat = BrainCatalog.model_validate_json(
                catalog_path.read_text(encoding="utf-8")
            )
            local_ids = {f.name for f in local_cat.fields}
        except Exception as exc:
            logger.warning("Failed to parse local catalog snapshot for delta check: %s", exc)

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
        url = settings.wqb_api_base_url.rstrip("/") + "/data-fields/summary"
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
                    headers["Cookie"] = auth.get_cookie_header(force_refresh=True, client=client)
                    continue
            if resp.status_code == 429 and attempt < 2:
                time.sleep(3.0 * (attempt + 1))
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
                if isinstance(item, dict) and "id" in item and isinstance(item["id"], str):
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

        status: Literal["UP_TO_DATE", "NEW_FIELDS_AVAILABLE", "LOCAL_ONLY"]
        if not live_ids and local_ids:
            status = "LOCAL_ONLY"
        elif new_fields:
            status = "NEW_FIELDS_AVAILABLE"
        else:
            status = "UP_TO_DATE"

        return CatalogDelta(
            status=status,
            local_count=len(local_ids),
            live_count=len(live_ids),
            new_fields=new_fields,
            removed_fields=removed_fields,
            observed_at=now_iso,
        )
    finally:
        if should_close_client:
            client.close()


def sync_rich_catalog(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    auth_session: BrainAuthSession | None = None,
    delay_seconds: float = 0.6,
    max_retries: int = 3,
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

        # 1. Fetch operators
        resp_ops = client.get(f"{base}/operators", headers=headers)
        if resp_ops.status_code in {401, 403}:
            has_creds = bool(
                settings.wqb_email
                and settings.wqb_password
                and settings.wqb_email.get_secret_value().strip()
                and settings.wqb_password.get_secret_value().strip()
            )
            if has_creds:
                headers["Cookie"] = auth.get_cookie_header(force_refresh=True, client=client)
                resp_ops = client.get(f"{base}/operators", headers=headers)

        if resp_ops.status_code in {401, 403}:
            raise BrowserAuthenticationRequiredError(
                f"WorldQuant BRAIN authentication failed (HTTP {resp_ops.status_code})"
            )
        if resp_ops.status_code != 200:
            raise BrowserContractError(
                f"Failed to fetch /operators (HTTP {resp_ops.status_code})"
            )
        operators = _operator_specs(resp_ops.json())
        if not operators:
            raise BrowserContractError("No operators returned from /operators")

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
                    backoff = 5.0 * (attempt + 1)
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

                all_fields_dict[name] = CatalogField(
                    name=name,
                    field_name=name,
                    category=cat_name or "unknown",
                    description=desc,
                    data_type=data_type or "unknown",
                    recommended_operators=ops,
                )

            offset += len(results)
            if progress_callback:
                progress_callback(len(all_fields_dict), total_count or len(all_fields_dict), page_num)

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
        cache_path = settings.artifact_root / "catalog_snapshot.json"
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(".json.tmp")
        tmp_path.write_text(catalog.model_dump_json(), encoding="utf-8")
        tmp_path.replace(cache_path)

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
