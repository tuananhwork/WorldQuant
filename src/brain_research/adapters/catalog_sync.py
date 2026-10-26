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
from brain_research.domain.alpha import OperatorsSnapshot
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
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


class _CatalogDeltaCheck:
    """Method-object form of `check_catalog_delta`: locals become attributes, phases become methods."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None,
        auth_session: BrainAuthSession | None,
        check_operators: bool,
    ) -> None:
        self.settings = settings
        self.http_client = http_client
        self.auth_session = auth_session
        self.check_operators = check_operators

    def run(self) -> CatalogDelta:
        self.catalog_path = self.settings.artifact_root / "catalog_snapshot.json"
        if not self.catalog_path.is_file():
            self.alt_cat = (
                self.settings.artifact_root / "fields" / "catalog_snapshot.json"
            )
            if self.alt_cat.is_file():
                self.catalog_path = self.alt_cat
        self._load_local_snapshot()

        self.auth = self.auth_session or BrainAuthSession(self.settings)
        self.client = self.http_client or httpx.Client(
            timeout=self.settings.wqb_request_timeout_seconds
        )
        self.should_close_client = self.http_client is None

        try:
            self._fetch_summary()
            self._collect_live_ids()

            self.new_fields = sorted(self.live_ids - self.local_ids)
            self.removed_fields = sorted(self.local_ids - self.live_ids)
            self.now_iso = datetime.now(timezone.utc).isoformat()

            # Optional operator delta check
            self._diff_operators()

            self._classify_delta()

            return CatalogDelta(
                status=self.status,
                local_count=len(self.local_ids),
                live_count=len(self.live_ids),
                new_fields=self.new_fields,
                removed_fields=self.removed_fields,
                observed_at=self.now_iso,
                local_operators_count=len(self.local_op_names),
                live_operators_count=len(self.live_op_names)
                if self.check_operators
                else 0,
                new_operators=self.new_operators,
                removed_operators=self.removed_operators,
            )
        finally:
            if self.should_close_client:
                self.client.close()

    def _load_local_snapshot(self) -> None:
        """Load field and operator names from the local catalog snapshot."""
        self.local_ids: set[str] = set()
        self.local_op_names: set[str] = set()

        if self.catalog_path.is_file():
            try:
                self.local_cat = BrainCatalog.model_validate_json(
                    self.catalog_path.read_text(encoding="utf-8")
                )
                self.local_ids = {f.name for f in self.local_cat.fields}
                self.local_op_names = {op.name for op in self.local_cat.operators}
            except Exception as exc:
                logger.warning(
                    "Failed to parse local catalog snapshot for delta check: %s", exc
                )

        # Also inspect operators snapshot if present
        self.cached_ops = load_operators_snapshot(self.settings, ttl_seconds=None)
        if self.cached_ops is not None:
            self.local_op_names.update(op.name for op in self.cached_ops[0])

    def _fetch_summary(self) -> None:
        """Fetch the live data-fields summary with auth renewal and rate-limit retries."""
        self.cookie_header = self.auth.get_cookie_header(client=self.client)
        self.headers = {
            "Cookie": self.cookie_header,
            "Accept": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.2",
        }
        self.base = self.settings.wqb_api_base_url.rstrip("/")
        self.url = self.base + "/data-fields/summary"
        self.resp = None
        for self.attempt in range(3):
            self.resp = self.client.get(self.url, headers=self.headers)
            if self.resp.status_code in {401, 403} and self.attempt == 0:
                self.has_creds = bool(
                    self.settings.wqb_email
                    and self.settings.wqb_password
                    and self.settings.wqb_email.get_secret_value().strip()
                    and self.settings.wqb_password.get_secret_value().strip()
                )
                if self.has_creds:
                    self.headers["Cookie"] = self.auth.get_cookie_header(
                        force_refresh=True, client=self.client
                    )
                    continue
            if self.resp.status_code == 429 and self.attempt < 2:
                time.sleep(_rate_limit_delay(self.resp, 3.0 * (self.attempt + 1)))
                continue
            break

        if self.resp is None:
            raise BrowserContractError("No response received from /data-fields/summary")
        if self.resp.status_code in {401, 403}:
            raise BrowserAuthenticationRequiredError(
                f"WorldQuant BRAIN authentication failed (HTTP {self.resp.status_code})"
            )
        if self.resp.status_code != 200:
            raise BrowserContractError(
                f"Failed to fetch /data-fields/summary (HTTP {self.resp.status_code}): {self.resp.text[:200]}"
            )

        self.summary_data = self.resp.json()

    def _collect_live_ids(self) -> None:
        """Collect live field ids from the summary payload."""
        self.live_ids: set[str] = set()
        if isinstance(self.summary_data, list):
            for self.item in self.summary_data:
                if (
                    isinstance(self.item, dict)
                    and "id" in self.item
                    and isinstance(self.item["id"], str)
                ):
                    self.live_ids.add(self.item["id"].strip())
                elif isinstance(self.item, str):
                    self.live_ids.add(self.item.strip())
        elif isinstance(self.summary_data, dict):
            self.dict_items = (
                self.summary_data.get("results") or self.summary_data.get("data") or []
            )
            if isinstance(self.dict_items, list):
                for self.item in self.dict_items:
                    if isinstance(self.item, dict) and "id" in self.item:
                        self.live_ids.add(str(self.item["id"]).strip())

    def _diff_operators(self) -> None:
        """Diff the live operator names against the local ones."""
        self.live_op_names: set[str] = set()
        self.new_operators: list[str] = []
        self.removed_operators: list[str] = []

        if self.check_operators:
            try:
                self.resp_ops = self.client.get(
                    f"{self.base}/operators", headers=self.headers
                )
                if self.resp_ops.status_code == 200:
                    self.ops_raw = self.resp_ops.json()
                    if isinstance(self.ops_raw, list):
                        for self.item in self.ops_raw:
                            if isinstance(self.item, dict) and "name" in self.item:
                                self.live_op_names.add(str(self.item["name"]).strip())
                            elif isinstance(self.item, str):
                                self.live_op_names.add(self.item.strip())
                    self.new_operators = sorted(
                        self.live_op_names - self.local_op_names
                    )
                    self.removed_operators = sorted(
                        self.local_op_names - self.live_op_names
                    )
            except Exception as exc:
                logger.warning("Failed to check operators delta: %s", exc)

    def _classify_delta(self) -> None:
        """Classify the catalog delta status."""
        self.status: Literal[
            "UP_TO_DATE",
            "NEW_FIELDS_AVAILABLE",
            "LOCAL_ONLY",
            "NEW_OPERATORS_AVAILABLE",
        ]
        if not self.live_ids and self.local_ids:
            self.status = "LOCAL_ONLY"
        elif self.new_fields:
            self.status = "NEW_FIELDS_AVAILABLE"
        elif self.new_operators:
            self.status = "NEW_OPERATORS_AVAILABLE"
        else:
            self.status = "UP_TO_DATE"


def check_catalog_delta(
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    auth_session: BrainAuthSession | None = None,
    check_operators: bool = False,
) -> CatalogDelta:
    """Inspect whether the live WorldQuant platform exposes new fields without paging."""
    return _CatalogDeltaCheck(
        settings=settings,
        http_client=http_client,
        auth_session=auth_session,
        check_operators=check_operators,
    ).run()


class _RichCatalogSync:
    """Method-object form of `sync_rich_catalog`: locals become attributes, phases become methods."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None,
        auth_session: BrainAuthSession | None,
        delay_seconds: float,
        max_retries: int,
        force_refresh_operators: bool,
        progress_callback: Callable[[int, int, int], None] | None,
    ) -> None:
        self.settings = settings
        self.http_client = http_client
        self.auth_session = auth_session
        self.delay_seconds = delay_seconds
        self.max_retries = max_retries
        self.force_refresh_operators = force_refresh_operators
        self.progress_callback = progress_callback

    def run(self) -> BrainCatalog:
        self.auth = self.auth_session or BrainAuthSession(self.settings)
        self.client = self.http_client or httpx.Client(
            timeout=self.settings.wqb_request_timeout_seconds
        )
        self.should_close_client = self.http_client is None

        try:
            self.cookie_header = self.auth.get_cookie_header(client=self.client)
            self.headers = {
                "Cookie": self.cookie_header,
                "Accept": "application/json",
                "User-Agent": "WorldQuantBrainResearch/0.2",
            }
            self.base = self.settings.wqb_api_base_url.rstrip("/")

            # 1. Fetch operators (local-first via sync_operators with TTL/force refresh)
            self.operators = sync_operators(
                self.settings,
                http_client=self.client,
                auth_session=self.auth,
                force_refresh=self.force_refresh_operators,
            )

            # 2. Paged fetch of rich data fields
            self.page_limit = 50
            self.offset = 0
            self.total_count = None
            self.all_fields_dict: dict[str, CatalogField] = {}
            self.page_num = 0

            while self.total_count is None or self.offset < self.total_count:
                self.page_num += 1
                self.url: str = (
                    f"{self.base}/data-fields?"
                    f"delay=1&instrumentType=EQUITY&limit={self.page_limit}&offset={self.offset}"
                    f"&region=USA&universe=TOP3000"
                )

                # Retry loop for rate limits
                self._request_page()

                if self.total_count is None:
                    self.total_count = self.data.get("count", 0)

                self.results = self.data.get("results", [])
                if not self.results:
                    break

                for self.item in self.results:
                    if self._ingest_item():
                        break

                self.offset += len(self.results)
                if self.progress_callback:
                    self.progress_callback(
                        len(self.all_fields_dict),
                        self.total_count or len(self.all_fields_dict),
                        self.page_num,
                    )

                # Polite pacing between pages
                if self.offset < (self.total_count or 0):
                    time.sleep(self.delay_seconds)

            if not self.all_fields_dict:
                raise BrowserContractError("No fields were fetched from /data-fields")

            self.rich_fields = [
                self.all_fields_dict[k] for k in sorted(self.all_fields_dict)
            ]
            self.catalog = BrainCatalog(
                catalog_version=f"live-rich-{datetime.now(timezone.utc).date().isoformat()}",
                fields=self.rich_fields,
                operators=self.operators,
                settings={"language": "FASTEXPR"},
            )

            # Atomic write to catalog snapshot
            self._persist_catalog()

            logger.info(
                "Successfully synced rich catalog: %d fields, %d operators saved to %s",
                len(self.rich_fields),
                len(self.operators),
                self.cache_path,
            )
            return self.catalog
        finally:
            if self.should_close_client:
                self.client.close()

    def _ingest_item(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        self.name = str(self.item.get("id", "")).strip()
        if not self.name:
            return False

        self.desc = str(self.item.get("description", "")).strip()[:256]
        self.cat_raw = self.item.get("category")
        if isinstance(self.cat_raw, dict):
            self.cat_name = str(self.cat_raw.get("name", "unknown")).strip()
        elif isinstance(self.cat_raw, str):
            self.cat_name = self.cat_raw.strip()
        else:
            self.cat_name = "unknown"

        self.dtype_raw = str(self.item.get("type", "unknown")).strip()
        self.data_type = self.dtype_raw.lower() if self.dtype_raw else "unknown"
        self.ops = _map_recommended_operators(self.data_type, self.cat_name)

        self.raw_ds = self.item.get("dataset")
        self.dataset_name = (
            str(self.raw_ds.get("name", "")).strip()
            if isinstance(self.raw_ds, dict)
            else str(self.item.get("dataset_name", "")).strip()
        )
        self.ds_id = (
            self.raw_ds.get("id")
            if isinstance(self.raw_ds, dict)
            else self.item.get("dataset_id")
        )
        self.raw_sub = self.item.get("subcategory")
        self.sub_id = (
            (self.raw_sub.get("name") or self.raw_sub.get("id"))
            if isinstance(self.raw_sub, dict)
            else self.item.get("subcategory")
        )
        self.region_val = self.item.get("region")
        self.univ_val = self.item.get("universe")
        self.delay_val = None
        if self.item.get("delay") is not None:
            try:
                self.delay_val = int(self.item["delay"])
            except ValueError, TypeError:
                self.delay_val = None
        self.cov_val = None
        if self.item.get("coverage") is not None:
            try:
                self.cov_val = float(self.item["coverage"])
            except ValueError, TypeError:
                self.cov_val = None
        self.dcov_val = None
        self.raw_dcov = self.item.get("dateCoverage") or self.item.get("date_coverage")
        if self.raw_dcov is not None:
            try:
                self.dcov_val = float(self.raw_dcov)
            except ValueError, TypeError:
                self.dcov_val = None
        self.raw_licensed = self.item.get(
            "isLicensed", self.item.get("is_licensed", True)
        )
        self.licensed = (
            self.raw_licensed
            if isinstance(self.raw_licensed, bool)
            else str(self.raw_licensed).lower() not in {"0", "false", "no"}
        )

        self.all_fields_dict[self.name] = CatalogField(
            name=self.name,
            field_name=self.name,
            category=self.cat_name or "unknown",
            description=self.desc,
            data_type=self.data_type or "unknown",
            recommended_operators=self.ops,
            dataset_id=str(self.ds_id) if self.ds_id else None,
            subcategory=str(self.sub_id) if self.sub_id else None,
            region=str(self.region_val) if self.region_val else None,
            universe=str(self.univ_val) if self.univ_val else None,
            delay=self.delay_val,
            coverage=self.cov_val,
            date_coverage=self.dcov_val,
            is_event=_is_event_like_metadata(
                self.data_type,
                category=self.cat_name,
                dataset=self.dataset_name,
            ),
            metadata_status="authoritative",
            is_licensed=self.licensed,
        )
        return False

    def _request_page(self) -> None:
        """Request one data-fields page with rate-limit and 5xx retries."""
        self.resp = None
        for self.attempt in range(self.max_retries):
            try:
                self.resp = self.client.get(self.url, headers=self.headers)
            except httpx.RequestError as exc:
                if self.attempt == self.max_retries - 1:
                    raise BrowserContractError(
                        f"Network error fetching data-fields offset {self.offset}: {exc}"
                    ) from exc
                time.sleep(2.0 * (self.attempt + 1))
                continue

            if self.resp.status_code == 429:
                self.backoff = _rate_limit_delay(self.resp, 5.0 * (self.attempt + 1))
                logger.warning(
                    "Rate limit (429) hit on page %d (offset %d). Sleeping %.1fs...",
                    self.page_num,
                    self.offset,
                    self.backoff,
                )
                time.sleep(self.backoff)
                continue

            if self.resp.status_code in {500, 502, 503, 504}:
                time.sleep(2.0 * (self.attempt + 1))
                continue

            break

        if self.resp is None or self.resp.status_code != 200:
            self.code = self.resp.status_code if self.resp else "NO_RESPONSE"
            raise BrowserContractError(
                f"Failed to fetch data fields page {self.page_num} (HTTP {self.code})"
            )
        self.data = self.resp.json()

    def _persist_catalog(self) -> None:
        """Atomically persist the catalog snapshot and prune stale field dumps."""
        self.cat_json = self.catalog.model_dump_json()
        self.cache_path = self.settings.artifact_root / "catalog_snapshot.json"
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.tmp_path = self.cache_path.with_suffix(".json.tmp")
        self.tmp_path.write_text(self.cat_json, encoding="utf-8")
        self.tmp_path.replace(self.cache_path)
        self.fields_dir = self.settings.artifact_root / "fields"
        if self.fields_dir.is_dir():
            self.sub_cache = self.fields_dir / "catalog_snapshot.json"
            self.sub_tmp = self.sub_cache.with_suffix(".json.tmp")
            self.sub_tmp.write_text(self.cat_json, encoding="utf-8")
            self.sub_tmp.replace(self.sub_cache)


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
    return _RichCatalogSync(
        settings=settings,
        http_client=http_client,
        auth_session=auth_session,
        delay_seconds=delay_seconds,
        max_retries=max_retries,
        force_refresh_operators=force_refresh_operators,
        progress_callback=progress_callback,
    ).run()
