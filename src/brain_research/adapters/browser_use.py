"""Browser Use subprocess adapter for an already-authenticated local Chrome."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
    LeaseRenewer,
    SimulationStore,
)
from brain_research.application.submission import request_hash
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
    SubmissionStatus,
    normalize_metric_sets,
)
from brain_research.persistence.runtime import (
    EmergencyStop,
    PauseControl,
    QuotaGuard,
)


class BrowserUseSubprocessAdapter(BrowserAdapter):
    """Drive the local browser-use daemon while keeping cookies out of Python state."""

    def __init__(
        self,
        settings: Settings,
        *,
        artifact_store: FileArtifactStore | None = None,
        quota_guard: QuotaGuard | None = None,
        simulation_store: SimulationStore | None = None,
        emergency_stop: EmergencyStop | None = None,
        pause_control: PauseControl | None = None,
        executable: str = "browser-use",
        lease_renewer: LeaseRenewer | None = None,
    ) -> None:
        self.settings = settings
        self.artifact_store = artifact_store
        self.quota_guard = quota_guard
        self.simulation_store = simulation_store
        self.emergency_stop = emergency_stop or EmergencyStop(
            settings.emergency_stop_path
        )
        self.pause_control = pause_control or PauseControl(settings.pause_path)
        self.executable = executable
        self.lease_renewer = lease_renewer
        self.catalog_cache_path = settings.artifact_root / "catalog_snapshot.json"

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        if self.simulation_store is not None:
            existing = self.simulation_store.get_simulation(request.operation_key)
            if existing is not None:
                if existing.candidate_id != request.candidate_id:
                    raise BrowserContractError(
                        "simulation operation key belongs to another candidate"
                    )
                if existing.status.value == "SUCCEEDED":
                    if existing.alpha_id and (
                        existing.metrics_source != "worldquant_api"
                        or not {"train", "test"}.issubset(existing.metric_sets)
                    ):
                        reconciled = self._reconcile_existing_simulation(
                            existing, settings=request.settings
                        )
                        if reconciled is not None:
                            self.simulation_store.complete_simulation(reconciled)
                            return reconciled
                    if not existing.settings:
                        updated = existing.model_copy(
                            update={"settings": request.settings}
                        )
                        self.simulation_store.complete_simulation(updated)
                        return updated
                    return existing
                return existing.model_copy(
                    update={
                        "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                        "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                        "settings": request.settings,
                        "error_code": "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
                    }
                )
        self._before_external("simulation", self.settings.wqb_daily_simulation_limit)
        reservation_created = False
        if self.simulation_store is not None:
            reserved, reservation_created = self.simulation_store.reserve_simulation(
                operation_key=request.operation_key,
                candidate_id=request.candidate_id,
                settings=request.settings,
            )
            if not reservation_created:
                if reserved.candidate_id != request.candidate_id:
                    raise BrowserContractError(
                        "simulation operation key belongs to another candidate"
                    )
                if reserved.status.value == "SUCCEEDED":
                    return reserved
                return reserved.model_copy(
                    update={
                        "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                        "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                        "error_code": "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
                    }
                )
        result = self._run_script(
            operation_key=request.operation_key,
            script=_simulation_script(
                self.settings.wqb_platform_url,
                request.expression,
                self.settings.wqb_api_base_url,
            ),
        )
        if result.get("kind") == "timeout":
            if self.simulation_store is not None and reservation_created:
                self.simulation_store.complete_simulation(
                    SimulationResult(
                        operation_key=request.operation_key,
                        candidate_id=request.candidate_id,
                        status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                        execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                        settings=request.settings,
                        error_code="BROWSER_TIMEOUT",
                    )
                )
            raise BrowserOperationTimeoutError(request.operation_key)
        if result.get("kind") == "auth_required":
            raise BrowserAuthenticationRequiredError(
                "browser session is unauthenticated"
            )
        if result.get("kind") != "simulation":
            raise BrowserContractError(_safe_error(result))
        metrics = _finite_metrics(result.get("metrics"))
        metrics_source = _optional_text(result.get("metrics_source")) or "unknown"
        alpha_id = _optional_text(result.get("alpha_id"))
        simulation_id = _optional_text(result.get("simulation_id"))
        evidence = self._evidence(
            {"operation": "simulate", "request_key": request.operation_key, **result}
        )
        simulation = SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            external_id=simulation_id or alpha_id,
            alpha_id=alpha_id,
            settings=request.settings,
            metrics=metrics,
            metric_sets=_metric_sets(result.get("metric_sets")),
            metrics_source=metrics_source,
            quality_grade=_optional_text(result.get("quality_grade")),
            checks=_safe_checks(result.get("checks")),
            evidence_refs=evidence,
            observed_at=datetime.now(timezone.utc),
        )
        if self.simulation_store is not None and reservation_created:
            self.simulation_store.complete_simulation(simulation)
        return simulation

    def _reconcile_existing_simulation(
        self, existing: SimulationResult, *, settings: dict[str, str]
    ) -> SimulationResult | None:
        """Enrich a known alpha with authoritative holdout metrics via GET only."""

        try:
            result = self._run_script(
                operation_key=f"{existing.operation_key}:reconcile",
                script=_reconciliation_script(
                    existing.alpha_id or "", self.settings.wqb_api_base_url
                ),
            )
        except BrowserContractError, BrowserOperationTimeoutError:
            return None
        if result.get("kind") != "alpha_reconciled":
            return None
        metric_sets = _metric_sets(result.get("metric_sets"))
        if not metric_sets:
            return None
        evidence = self._evidence(
            {
                "operation": "reconcile_simulation",
                "request_key": existing.operation_key,
                "alpha_id": existing.alpha_id,
                "metric_sets": metric_sets,
                "metrics_source": "worldquant_api",
            }
        )
        return existing.model_copy(
            update={
                "metrics": _finite_metrics(result.get("metrics")),
                "metric_sets": metric_sets,
                "settings": settings,
                "metrics_source": "worldquant_api",
                "quality_grade": _optional_text(result.get("quality_grade")),
                "checks": _safe_checks(result.get("checks")),
                "evidence_refs": [*existing.evidence_refs, *evidence],
                "observed_at": datetime.now(timezone.utc),
            }
        )

    def simulate_batch(
        self, requests: Sequence[SimulationRequest]
    ) -> list[SimulationResult]:
        return [self.simulate(req) for req in requests]

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        if not request.alpha_id:
            raise BrowserContractError("submission requires a reconciled alpha id")
        self._before_external("submission", self.settings.wqb_daily_submission_limit)
        result = self._run_script(
            operation_key=request.operation_key,
            script=_submission_script(
                self.settings.wqb_platform_url,
                request.alpha_id,
                self.settings.wqb_api_base_url,
            ),
        )
        if result.get("kind") == "timeout":
            raise BrowserOperationTimeoutError(request.operation_key)
        if result.get("kind") == "auth_required":
            raise BrowserAuthenticationRequiredError(
                "browser session is unauthenticated"
            )
        if result.get("kind") != "submission":
            raise BrowserContractError(_safe_error(result))
        evidence = self._evidence(
            {"operation": "submit", "request_key": request.operation_key, **result}
        )
        status = (
            SubmissionStatus.SUCCEEDED
            if result.get("submitted") is True
            else SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
        )
        return SubmissionRecord(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            candidate_fingerprint=request.candidate_fingerprint,
            request_hash=request_hash(request),
            status=status,
            external_id=request.alpha_id,
            evidence_refs=evidence,
        )

    def read_catalog(self) -> BrainCatalog:
        """Read account-scoped operators and fields through the authenticated page."""

        try:
            result = self._run_script(
                operation_key="catalog-read",
                script=_catalog_script(self.settings.wqb_api_base_url),
            )
        except BrowserContractError:
            return self._read_catalog_cache()
        if result.get("kind") != "catalog":
            raise BrowserContractError(_safe_error(result))
        fields = _field_specs(result.get("fields"))
        operators = _operator_specs(result.get("operators"))
        if not operators:
            operators = [
                CatalogOperator(name=name, min_args=0, max_args=16)
                for name in _names(result.get("operators"))
            ]
        if not fields or not operators:
            raise BrowserContractError(
                "live catalog response did not contain fields/operators"
            )
        catalog = BrainCatalog(
            catalog_version=f"live-{result.get('observed_at', 'unknown')}",
            fields=fields,
            operators=operators,
            settings={"language": "FASTEXPR"},
        )
        self.catalog_cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.catalog_cache_path.write_text(catalog.model_dump_json(), encoding="utf-8")
        return catalog

    def _read_catalog_cache(self) -> BrainCatalog:
        if not self.catalog_cache_path.is_file():
            raise BrowserContractError(
                "live catalog unavailable and no safe cache exists"
            )
        try:
            return BrainCatalog.model_validate_json(
                self.catalog_cache_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError) as exc:
            raise BrowserContractError("catalog cache is invalid") from exc

    def _before_external(self, counter_key: str, limit: int) -> None:
        if not self.settings.wqb_browser_automation_enabled:
            raise BrowserContractError("browser automation is disabled by policy")
        self.emergency_stop.assert_clear()
        self.pause_control.assert_clear()
        if self.quota_guard is not None:
            self.quota_guard.reserve(counter_key=counter_key, limit=limit)

    def _run_script(self, *, operation_key: str, script: str) -> dict[str, Any]:
        environment = os.environ.copy()
        if self.settings.wqb_cdp_url:
            environment["WQB_CDP_URL"] = self.settings.wqb_cdp_url
            environment["BROWSER_USE_CDP_URL"] = self.settings.wqb_cdp_url
        try:
            command = [self.executable]
            if (
                self.executable == "browser-use"
                and shutil.which(self.executable) is None
            ):
                command = [
                    sys.executable,
                    "-m",
                    "brain_research.adapters.cdp_runner",
                ]
            completed = subprocess.run(
                command,
                input=script,
                text=True,
                capture_output=True,
                timeout=self.settings.wqb_request_timeout_seconds,
                check=False,
                env=environment,
            )
        except FileNotFoundError as exc:
            raise BrowserContractError(
                f"browser executable is not installed: {self.executable}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise BrowserOperationTimeoutError(operation_key) from exc
        if completed.returncode != 0:
            raise BrowserContractError(
                "browser-use process failed before reconciliation"
            )
        for line in reversed(completed.stdout.splitlines()):
            if line.startswith("WQB_RESULT:"):
                try:
                    payload = json.loads(line.removeprefix("WQB_RESULT:"))
                except json.JSONDecodeError as exc:
                    raise BrowserContractError(
                        "browser-use returned malformed result"
                    ) from exc
                if not isinstance(payload, dict):
                    raise BrowserContractError("browser-use result must be an object")
                return payload
        raise BrowserContractError("browser-use produced no reconciliation marker")

    def _evidence(self, payload: dict[str, Any]) -> list[str]:
        if self.artifact_store is None:
            return [f"browser-use://{payload.get('operation', 'external')}"]
        safe_payload = {
            key: value
            for key, value in payload.items()
            if key not in {"body", "cookies", "headers"}
        }
        return [self.artifact_store.put_json(safe_payload)]


def _runner_request(operation: str, **payload: str) -> str:
    """Add a valid Python comment understood by the built-in CDP runner."""

    return (
        "# WQB_REQUEST: "
        + json.dumps({"operation": operation, **payload}, separators=(",", ":"))
        + "\n"
    )


def _simulation_script(
    platform_url: str,
    expression: str,
    api_base_url: str = "https://api.worldquantbrain.com",
) -> str:
    return (
        _runner_request(
            "simulate",
            platform_url=platform_url,
            expression=expression,
            api_base_url=api_base_url,
        )
        + f"""
import json, re, time, urllib.request

def result(payload):
    print('WQB_RESULT:' + json.dumps(payload, separators=(',', ':')))

def api_get(path):
    cookies = cdp('Network.getAllCookies').get('cookies', [])
    cookie_jar = '; '.join(
        f"{{item['name']}}={{item['value']}}"
        for item in cookies
        if item.get('domain', '').endswith('worldquantbrain.com')
    )
    request = urllib.request.Request(
        {json.dumps(api_base_url.rstrip("/"))} + path,
        headers={{
            'Cookie': cookie_jar,
            'Accept': 'application/json',
            'User-Agent': 'WorldQuantBrainResearch/0.1',
        }},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)

def records_from(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ('results', 'alphas', 'data', 'items'):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []

def reconcile_alpha(alpha_id):
    payload = api_get('/users/self/alphas?limit=50&offset=0')
    for item in records_from(payload):
        if not isinstance(item, dict):
            continue
        item_id = item.get('id') or item.get('alpha_id') or item.get('alphaId')
        if item_id != alpha_id:
            continue
        def numeric_metrics(block):
            if not isinstance(block, dict):
                return {{}}
            metrics = {{}}
            for name in ('sharpe', 'fitness', 'turnover', 'drawdown', 'margin',
                         'returns', 'selfCorrelation'):
                value = block.get(name)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    metrics[name] = float(value)
            return metrics
        metric_sets = {{
            name: numeric_metrics(item.get(name))
            for name in ('train', 'is', 'test')
            if numeric_metrics(item.get(name))
        }}
        metrics = metric_sets.get('train') or metric_sets.get('is') or {{}}
        checks = []
        is_block = item.get('is')
        if isinstance(is_block, dict) and isinstance(is_block.get('checks'), list):
            for check in is_block['checks']:
                if not isinstance(check, dict):
                    continue
                safe = {{}}
                for key in ('name', 'result', 'value', 'limit'):
                    value = check.get(key)
                    if isinstance(value, (str, int, float, bool)) or value is None:
                        safe[key] = value
                checks.append(safe)
        grade = item.get('grade') or item.get('quality')
        if not isinstance(grade, str) and isinstance(is_block, dict):
            grade = is_block.get('grade') or is_block.get('quality')
        return {{
            'metrics': metrics,
            'metric_sets': metric_sets,
            'quality_grade': grade if isinstance(grade, str) else None,
            'checks': checks,
        }}
    return None

try:
    # The simulator is a SPA and keeps the previous result in its component
    # state.  Always use a fresh real tab so every candidate gets its own
    # editor/result lifecycle instead of accidentally reconciling the prior
    # candidate's alpha.
    new_tab({json.dumps(platform_url.rstrip("/") + "/simulate")})
    wait_for_load()
    initial_body = str(js("document.body.innerText || ''")).lower()
    if any(
        token in initial_body
        for token in ('sign in', 'log in', 'authentication required')
    ):
        result({{"kind":"auth_required"}})
    elif (
        'cookie' in initial_body
        and any(
            token in initial_body for token in ('accept', 'reject', 'preferences')
        )
    ):
        result({{"kind":"blocked","reason":"interactive_consent_gate"}})
    else:
        wait_for_element('textarea.inputarea')
        js('''(() => {{
          const editor = document.querySelector('textarea.inputarea');
          if (!editor) return false;
          const setter = Object.getOwnPropertyDescriptor(
            HTMLTextAreaElement.prototype, 'value'
          ).set;
          setter.call(editor, {json.dumps(expression)});
          editor.dispatchEvent(new Event('input', {{bubbles: true}}));
          editor.dispatchEvent(new Event('change', {{bubbles: true}}));
          return true;
        }})()''')
        value = js("document.querySelector('textarea.inputarea')?.value || ''")
        if str(value).strip() != {json.dumps(expression)}:
            result({{"kind":"error","reason":"expression_not_present"}})
        else:
            cdp('Network.enable')
            js("document.querySelector('button.editor-simulate-button-text')?.click()")
            simulation_id = None
            body = ''
            for _ in range(180):
                for event in drain_events():
                    response = event.get('params', {{}}).get('response', {{}})
                    url = str(response.get('url', ''))
                    match = re.search(r'/simulations/([A-Za-z0-9_-]+)$', url)
                    if match:
                        simulation_id = match.group(1)
                body = str(js("document.body.innerText || ''"))
                alpha = re.search(
                    r'Alpha\\s*ID\\s*:\\s*([A-Za-z0-9_-]+)', body
                )
                if alpha and 'Sharpe' in body and 'Fitness' in body:
                    metrics = {{}}
                    patterns = {{
                        'sharpe': r'Sharpe\\s*(?:[: ]+)?(-?\\d+(?:\\.\\d+)?)',
                        'fitness': r'Fitness\\s*(?:[: ]+)?(-?\\d+(?:\\.\\d+)?)',
                        'turnover': r'Turnover\\s*(?:[: ]+)?(-?\\d+(?:\\.\\d+)?)',
                        'drawdown': r'Drawdown\\s*(?:[: ]+)?(-?\\d+(?:\\.\\d+)?)',
                        'margin': r'Margin\\s*(?:[: ]+)?(-?\\d+(?:\\.\\d+)?)',
                    }}
                    for name, pattern in patterns.items():
                        found = re.search(pattern, body, flags=re.I)
                        if found:
                            metrics[name] = float(found.group(1))
                    alpha_id = alpha.group(1)
                    try:
                        authoritative = reconcile_alpha(alpha_id)
                    except Exception:
                        authoritative = None
                    if authoritative is not None and authoritative['metrics']:
                        result({{"kind":"simulation",
                                "simulation_id":simulation_id,
                                "alpha_id":alpha_id,
                                "metrics":authoritative['metrics'],
                                "metric_sets":authoritative['metric_sets'],
                                "metrics_source":"worldquant_api",
                                "quality_grade":authoritative['quality_grade'],
                                "checks":authoritative['checks']}})
                    else:
                        result({{"kind":"simulation",
                                "simulation_id":simulation_id,
                                "alpha_id":alpha_id,
                                "metrics":metrics,
                                "metrics_source":"ui"}})
                    break
                time.sleep(1)
            else:
                result({{"kind":"timeout"}})
except Exception as exc:
    result({{"kind":"error","reason":type(exc).__name__}})
"""
    )


def _reconciliation_script(
    alpha_id: str,
    api_base_url: str = "https://api.worldquantbrain.com",
) -> str:
    """Build a read-only browser script for an already-created alpha."""

    return (
        _runner_request(
            "reconcile",
            alpha_id=alpha_id,
            api_base_url=api_base_url,
        )
        + f"""
import json, urllib.request

def result(payload):
    print('WQB_RESULT:' + json.dumps(payload, separators=(',', ':')))

def api_get(path):
    cookies = cdp('Network.getAllCookies').get('cookies', [])
    cookie_jar = '; '.join(
        f"{{item['name']}}={{item['value']}}"
        for item in cookies
        if item.get('domain', '').endswith('worldquantbrain.com')
    )
    request = urllib.request.Request(
        {json.dumps(api_base_url.rstrip("/"))} + path,
        headers={{
            'Cookie': cookie_jar,
            'Accept': 'application/json',
            'User-Agent': 'WorldQuantBrainResearch/0.1',
        }},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)

def records_from(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ('results', 'alphas', 'data', 'items'):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []

def numeric_metrics(block):
    if not isinstance(block, dict):
        return {{}}
    return {{
        name: float(value)
        for name, value in block.items()
        if name in ('sharpe', 'fitness', 'turnover', 'drawdown', 'margin',
                    'returns', 'selfCorrelation')
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
    }}

try:
    payload = api_get('/users/self/alphas?limit=50&offset=0')
    for item in records_from(payload):
        if not isinstance(item, dict):
            continue
        item_id = item.get('id') or item.get('alpha_id') or item.get('alphaId')
        if item_id != {json.dumps(alpha_id)}:
            continue
        metric_sets = {{
            name: numeric_metrics(item.get(name))
            for name in ('train', 'is', 'test', 'os')
            if numeric_metrics(item.get(name))
        }}
        metrics = metric_sets.get('train') or metric_sets.get('is') or {{}}
        grade = item.get('grade') or item.get('quality')
        result({{
            'kind': 'alpha_reconciled',
            'alpha_id': item_id,
            'metrics': metrics,
            'metric_sets': metric_sets,
            'quality_grade': grade if isinstance(grade, str) else None,
            'checks': [],
        }})
        break
    else:
        result({{'kind': 'not_found'}})
except Exception as exc:
    result({{'kind': 'error', 'reason': type(exc).__name__}})
"""
    )


def _submission_script(
    platform_url: str,
    alpha_id: str,
    api_base_url: str = "https://api.worldquantbrain.com",
) -> str:
    return (
        _runner_request(
            "submit",
            platform_url=platform_url,
            alpha_id=alpha_id,
            api_base_url=api_base_url,
        )
        + f"""
import json, re, time, urllib.request

def result(payload):
    print('WQB_RESULT:' + json.dumps(payload, separators=(',', ':')))

def reconciled_status(alpha_id):
    cookies = cdp('Network.getAllCookies').get('cookies', [])
    cookie_jar = '; '.join(
        f"{{item['name']}}={{item['value']}}"
        for item in cookies
        if item.get('domain', '').endswith('worldquantbrain.com')
    )
    request = urllib.request.Request(
        {json.dumps(api_base_url.rstrip("/"))} + '/users/self/alphas?limit=50&offset=0',
        headers={{
            'Cookie': cookie_jar,
            'Accept': 'application/json',
            'User-Agent': 'WorldQuantBrainResearch/0.1',
        }},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.load(response)
    records = payload if isinstance(payload, list) else []
    if isinstance(payload, dict):
        for key in ('results', 'alphas', 'data', 'items'):
            if isinstance(payload.get(key), list):
                records = payload[key]
                break
    for item in records:
        if not isinstance(item, dict):
            continue
        item_id = item.get('id') or item.get('alpha_id') or item.get('alphaId')
        if item_id == alpha_id:
            for key in ('status', 'state', 'submissionStatus'):
                value = item.get(key)
                if isinstance(value, str):
                    return value.upper()
    return None

try:
    info = page_info()
    if 'worldquantbrain.com' not in str(info):
        goto_url({json.dumps(platform_url.rstrip("/") + "/simulate")})
        wait_for_load()
    body = str(js("document.body.innerText || ''"))
    lower = body.lower()
    if any(word in lower for word in ('sign in', 'log in', 'authentication required')):
        result({{"kind":"auth_required"}})
    elif ('cookie' in lower and
          any(token in lower for token in ('accept', 'reject', 'preferences'))):
        result({{"kind":"blocked","reason":"interactive_consent_gate"}})
    elif any(
        word in lower
        for word in ('captcha', 'multi-factor', 'mfa', 'consent required')
    ):
        result({{"kind":"blocked","reason":"interactive_security_gate"}})
    else:
        cdp('Network.enable')
        clicked = js('''(() => {{
          const button = [...document.querySelectorAll('button')]
            .find(item => item.textContent?.trim() === 'Submit Alpha');
          if (!button || button.disabled) return false;
          button.click(); return true;
        }})()''')
        if not clicked:
            result({{"kind":"blocked","reason":"submit_button_not_ready"}})
        else:
            time.sleep(1)
            confirmation = js('''(() => {{
              const labels = new Set(['Confirm', 'Confirm Submit']);
              const button = [...document.querySelectorAll('button')]
                .find(item => labels.has(item.textContent?.trim()));
              if (!button || button.disabled) return false;
              button.click(); return true;
            }})()''')
            for _ in range(30):
                time.sleep(1)
                body = str(js("document.body.innerText || ''"))
                lower = body.lower()
                write_confirmed = False
                for event in drain_events():
                    response = event.get('params', {{}}).get('response', {{}})
                    response_url = str(response.get('url', '')).lower()
                    if response.get('status') in (200, 201, 204) and any(
                        token in response_url for token in ('alpha', 'submission')
                    ):
                        write_confirmed = True
                if any(word in lower for word in ('captcha', 'multi-factor', 'mfa')):
                    result({{"kind":"timeout"}})
                    break
                ui_confirmed = (
                    write_confirmed
                    or 'submitted successfully' in lower
                    or 'submission successful' in lower
                )
                if ui_confirmed:
                    try:
                        status = reconciled_status({json.dumps(alpha_id)})
                    except Exception:
                        status = None
                    if status in ('SUBMITTED', 'ACCEPTED', 'ACTIVE'):
                        result({{"kind":"submission","submitted":True,
                                "alpha_id":{json.dumps(alpha_id)},
                                "external_status":status,
                                "confirmation_clicked":confirmation}})
                        break
                    if status == 'UNSUBMITTED':
                        result({{"kind":"submission","submitted":False,
                                "alpha_id":{json.dumps(alpha_id)},
                                "reason":"alpha_still_unsubmitted",
                                "external_status":status,
                                "confirmation_clicked":confirmation}})
                        break
            else:
                result({{"kind":"timeout"}})
except Exception as exc:
    result({{"kind":"error","reason":type(exc).__name__}})
"""
    )


def _catalog_script(api_base_url: str) -> str:
    return (
        _runner_request("catalog", api_base_url=api_base_url)
        + f"""
import json, urllib.request

try:
    cookies = cdp('Network.getAllCookies').get('cookies', [])
    cookie_jar = '; '.join(
        f"{{item['name']}}={{item['value']}}"
        for item in cookies
        if item.get('domain', '').endswith('worldquantbrain.com')
    )
    base = {json.dumps(api_base_url.rstrip("/"))}
    def get_json(path):
        request = urllib.request.Request(
            base + path,
            headers={{
                'Cookie': cookie_jar,
                'Accept': 'application/json',
                'User-Agent': 'WorldQuantBrainResearch/0.1',
            }},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    payload = {{
        'operators': get_json('/operators'),
        'fields': get_json('/data-fields/summary'),
        'observed_at': 'browser-session',
    }}
    print('WQB_RESULT:' + json.dumps(
        {{'kind':'catalog', **payload}}, separators=(',', ':')
    ))
except Exception as exc:
    print('WQB_RESULT:' + json.dumps({{'kind':'error','reason':type(exc).__name__}}))
"""
    )


def _finite_metrics(value: object) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, float] = {}
    for key, item in value.items():
        if isinstance(key, str) and isinstance(item, (int, float)):
            result[key] = float(item)
    return result


def _metric_sets(value: object) -> dict[str, dict[str, float]]:
    if not isinstance(value, dict):
        return {}
    _, clean_sets = normalize_metric_sets(metric_sets=value)
    return clean_sets


def _safe_checks(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _optional_text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _names(value: object) -> list[str]:
    names: list[str] = []
    if isinstance(value, str) and value.strip():
        names.append(value.strip())
    elif isinstance(value, list):
        for item in value:
            names.extend(_names(item))
    elif isinstance(value, dict):
        for key in ("name", "id", "field_name", "field"):
            if isinstance(value.get(key), str) and value[key].strip():
                names.append(value[key].strip())
                break
        else:
            for child in value.values():
                names.extend(_names(child))
    return sorted(set(names))


def _field_specs(value: object) -> list[CatalogField]:
    """Keep only bounded scalar/list metadata from observed field records."""
    records: list[dict[str, Any]] = []
    def visit(item: object) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child)
        elif isinstance(item, dict):
            name = next((item.get(k) for k in ("name", "field_name", "field", "id") if isinstance(item.get(k), str) and item[k].strip()), None)
            if name is not None:
                records.append(item)
            else:
                for child in item.values():
                    visit(child)
    visit(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        records = [{"name": item} for item in value]
    result: dict[str, CatalogField] = {}
    for item in records:
        name = next(item[k].strip() for k in ("name", "field_name", "field", "id") if isinstance(item.get(k), str) and item[k].strip())
        def text(*keys: str) -> str:
            return next((item[k].strip()[:256] for k in keys if isinstance(item.get(k), str) and item[k].strip()), "")
        operators = item.get("recommended_operators", item.get("recommendedOperators", item.get("operators", [])))
        ops = sorted({op.strip()[:64] for op in operators if isinstance(op, str) and op.strip()}) if isinstance(operators, list) else []
        result[name] = CatalogField(name=name, category=text("category") or "unknown", description=text("description"), data_type=text("data_type", "dataType", "type") or "unknown", recommended_operators=ops, field_name=name)
    return [result[name] for name in sorted(result)]


def _operator_specs(value: object) -> list[CatalogOperator]:
    """Extract arity metadata without trusting an incomplete catalog schema."""

    specs: dict[str, CatalogOperator] = {}

    def visit(item: object) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child)
            return
        if not isinstance(item, dict):
            return
        name = next(
            (
                item[key]
                for key in ("name", "id", "operator")
                if isinstance(item.get(key), str) and item[key]
            ),
            None,
        )
        if isinstance(name, str):
            minimum = _operator_int(item, ("min_args", "minArgs", "minArguments"))
            maximum = _operator_int(item, ("max_args", "maxArgs", "maxArguments"))
            if minimum is None or maximum is None:
                definition = item.get("definition")
                if isinstance(definition, str):
                    arity = _definition_arity(definition)
                    if arity is not None:
                        minimum, maximum = arity
            candidate = CatalogOperator(
                name=name,
                min_args=minimum if minimum is not None else 0,
                max_args=maximum if maximum is not None else 16,
            )
            current = specs.get(name)
            if current is None or (candidate.min_args != 0 or candidate.max_args != 16):
                specs[name] = candidate
        for child in item.values():
            if isinstance(child, (dict, list)):
                visit(child)

    visit(value)
    return sorted(specs.values(), key=lambda operator: operator.name)


def _operator_int(item: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return max(0, min(value, 16))
        if isinstance(value, str) and value.isdigit():
            return max(0, min(int(value), 16))
    return None


def _definition_arity(definition: str) -> tuple[int, int] | None:
    match = re.search(r"\(([^()]*)\)", definition)
    if match is None:
        return None
    arguments = [item.strip() for item in match.group(1).split(",")]
    if not arguments or arguments == [""]:
        return (0, 0)
    required = 0
    optional = 0
    variadic = False
    for argument in arguments:
        if argument == "...":
            variadic = True
        elif "=" in argument:
            optional += 1
        else:
            required += 1
    maximum = 16 if variadic else required + optional
    return required, maximum


def _safe_error(result: dict[str, Any]) -> str:
    reason = result.get("reason")
    safe_reason = reason if isinstance(reason, str) else "unknown"
    return f"browser-use reconciliation failed: {safe_reason}"
