#!/usr/bin/env python3
"""Create the Langfuse score configs used by research traces (ADR-222).

Score configs give the Langfuse UI a data type, range and category list per
score name, so score charts use a sensible scale and categorical scores filter
cleanly. The script is idempotent: configs that already exist (by name) are
left untouched. Without ``--apply`` it only prints the plan.

    uv run python scripts/langfuse_score_configs.py           # plan
    uv run python scripts/langfuse_score_configs.py --apply   # create missing
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

try:
    from scripts.observe_trace import _api_get, _load_langfuse_credentials
except ImportError:  # run as `python scripts/langfuse_score_configs.py`
    from observe_trace import (  # type: ignore[no-redef]
        _api_get,
        _load_langfuse_credentials,
    )

_VERDICTS = [{"label": "PASSED", "value": 1}, {"label": "REJECTED", "value": 0}]

# (name, data type, min, max, description); stage-prefixed names mirror
# ``tracing_names.stage_score_name`` for the optimizer stage.
_NUMERIC: tuple[tuple[str, float | None, float | None, str], ...] = (
    ("sharpe_ratio", None, None, "In-sample Sharpe of an evaluated candidate"),
    ("fitness", None, None, "In-sample fitness of an evaluated candidate"),
    ("turnover", 0.0, None, "Daily turnover (fraction) of an evaluated candidate"),
    ("margin", None, None, "Trade margin (fraction) of an evaluated candidate"),
    ("max_drawdown", 0.0, None, "Max drawdown (fraction) of an evaluated candidate"),
    ("returns", None, None, "Annualized returns (fraction) of an evaluated candidate"),
    ("composite_score", None, None, "Internal multi-objective ranking score"),
    ("self_correlation", -1.0, 1.0, "Max correlation with the submitted alpha pool"),
    ("cycle.is_passes", 0.0, None, "In-sample passes produced by one harvest cycle"),
    ("cycle.best_sharpe", None, None, "Best Sharpe produced by one harvest cycle"),
)
_OPTIMIZER_NUMERIC = (
    "sharpe_ratio",
    "fitness",
    "turnover",
    "margin",
    "max_drawdown",
    "returns",
    "composite_score",
)


def desired_score_configs() -> list[dict[str, Any]]:
    """Score config payloads for every score the tracer emits."""
    configs: list[dict[str, Any]] = [
        {
            "name": "evaluation_verdict",
            "dataType": "CATEGORICAL",
            "categories": _VERDICTS,
            "description": "Policy verdict of an evaluated candidate",
        },
        {
            "name": "optimizer.evaluation_verdict",
            "dataType": "CATEGORICAL",
            "categories": _VERDICTS,
            "description": "Policy verdict of an optimizer variant",
        },
        {
            "name": "optimizer.winner",
            "dataType": "NUMERIC",
            "minValue": 0,
            "maxValue": 1,
            "description": "1 for the optimizer variant adopted as the step winner",
        },
    ]
    descriptions = {name: (lo, hi, desc) for name, lo, hi, desc in _NUMERIC}
    for name, (lo, hi, desc) in descriptions.items():
        configs.append(_numeric(name, lo, hi, desc))
    for name in _OPTIMIZER_NUMERIC:
        lo, hi, desc = descriptions[name]
        configs.append(
            _numeric(
                f"optimizer.{name}",
                lo,
                hi,
                desc.replace("an evaluated candidate", "an optimizer variant"),
            )
        )
    return configs


def _numeric(
    name: str, lo: float | None, hi: float | None, description: str
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "name": name,
        "dataType": "NUMERIC",
        "description": description,
    }
    if lo is not None:
        config["minValue"] = lo
    if hi is not None:
        config["maxValue"] = hi
    return config


def missing_configs(existing_names: set[str]) -> list[dict[str, Any]]:
    """Desired configs whose name is not configured yet."""
    return [c for c in desired_score_configs() if c["name"] not in existing_names]


def _existing_names(host: str, auth: str) -> set[str]:
    names: set[str] = set()
    for page in range(1, 20):
        data = _api_get(f"{host}/api/public/score-configs?page={page}&limit=100", auth)
        rows = data.get("data") if data else None
        if not isinstance(rows, list) or not rows:
            break
        names.update(str(r.get("name")) for r in rows if isinstance(r, dict))
    return names


def _create(host: str, auth: str, config: dict[str, Any]) -> bool:
    req = urllib.request.Request(
        f"{host}/api/public/score-configs",
        data=json.dumps(config).encode(),
        headers={"Authorization": auth, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20):
            return True
    except urllib.error.HTTPError as exc:
        print(f"  ! {config['name']}: HTTP {exc.code} {exc.reason}", file=sys.stderr)
    except Exception as exc:
        print(f"  ! {config['name']}: {exc}", file=sys.stderr)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--apply", action="store_true", help="Create the missing score configs"
    )
    args = parser.parse_args()
    host, auth = _load_langfuse_credentials()
    todo = missing_configs(_existing_names(host, auth))
    print(f"{len(todo)} score configs missing on {host}")
    for config in todo:
        print(f"  - {config['name']} ({config['dataType']})")
    if not args.apply or not todo:
        return
    created = sum(_create(host, auth, config) for config in todo)
    print(f"created {created}/{len(todo)}")


if __name__ == "__main__":
    main()
