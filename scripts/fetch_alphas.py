#!/usr/bin/env python3
"""CLI script to fetch submitted (OS) or unsubmitted (IS) alphas from WorldQuant BRAIN platform."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Ensure src is on Python path
repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

import httpx  # noqa: E402

from brain_research.adapters.direct_api import BrainAuthSession  # noqa: E402
from brain_research.config import load_settings  # noqa: E402


def fetch_alphas(count: int, alpha_type: str) -> list[dict[str, Any]]:
    """Fetch alphas from WorldQuant BRAIN API.

    Args:
        count: Number of alphas to retrieve.
        alpha_type: 'submitted' (stage=OS) or 'unsubmitted' (stage=IS).

    Returns:
        List of alpha payload dicts.
    """
    settings = load_settings()
    auth = BrainAuthSession(settings=settings)
    auth.validate_session()
    cookie_header = auth.get_cookie_header()
    headers = {"Cookie": cookie_header}

    normalized_type = alpha_type.strip().lower()
    if normalized_type in ("submitted", "os"):
        stage = "OS"
        order = "-dateSubmitted"
    elif normalized_type in ("unsubmitted", "is"):
        stage = "IS"
        order = "-dateCreated"
    else:
        raise ValueError(f"Invalid type: '{alpha_type}'. Expected 'submitted' or 'unsubmitted'.")

    base_url = "https://api.worldquantbrain.com/users/self/alphas"
    results: list[dict[str, Any]] = []
    offset = 0
    page_limit = 50

    with httpx.Client(timeout=30.0) as client:
        while len(results) < count:
            batch_size = min(page_limit, count - len(results))
            params = {
                "stage": stage,
                "limit": batch_size,
                "offset": offset,
                "order": order,
            }
            resp = client.get(base_url, params=params, headers=headers)
            if resp.status_code == 401:
                # Re-validate cookie and retry once
                auth.validate_session(force_refresh=True)
                headers = {"Cookie": auth.get_cookie_header()}
                resp = client.get(base_url, params=params, headers=headers)

            if not resp.is_success:
                raise RuntimeError(
                    f"WQB API request failed (HTTP {resp.status_code}): {resp.text[:200]}"
                )

            data = resp.json()
            batch = data.get("results", [])
            if not batch:
                break

            results.extend(batch)
            offset += len(batch)

            # If fewer items returned than requested, we reached the end
            if len(batch) < batch_size:
                break

    return results[:count]


def print_alpha_details(alphas: list[dict[str, Any]], alpha_type: str) -> None:
    """Print readable summary and detailed view for fetched alphas."""
    if not alphas:
        print(f"No {alpha_type} alphas found.")
        return

    print("=" * 80)
    print(f"WORLDQUANT BRAIN — {alpha_type.upper()} ALPHAS (Total: {len(alphas)})")
    print("=" * 80)

    for i, a in enumerate(alphas, 1):
        alpha_id = a.get("id", "N/A")
        stage = a.get("stage", "N/A")
        grade = a.get("grade", "N/A")
        date_submitted = a.get("dateSubmitted")
        date_created = a.get("dateCreated", "N/A")
        is_metrics = a.get("is", {}) or {}

        sharpe = is_metrics.get("sharpe")
        fitness = is_metrics.get("fitness")
        turnover = is_metrics.get("turnover")
        returns = is_metrics.get("returns")
        drawdown = is_metrics.get("drawdown")
        margin = is_metrics.get("margin")
        self_corr = is_metrics.get("selfCorrelation")
        pnl = is_metrics.get("pnl")

        code = a.get("regular", {}).get("code") if isinstance(a.get("regular"), dict) else a.get("code", "N/A")
        settings_dict = a.get("settings", {}) or {}

        print(f"[{i}] Alpha ID: {alpha_id} | Stage: {stage} | Grade: {grade}")
        if date_submitted:
            print(f"    Date Submitted: {date_submitted}")
        print(f"    Date Created:   {date_created}")

        sharpe_str = f"{sharpe:.2f}" if isinstance(sharpe, (int, float)) else "N/A"
        fit_str = f"{fitness:.2f}" if isinstance(fitness, (int, float)) else "N/A"
        to_str = f"{turnover * 100:.2f}%" if isinstance(turnover, (int, float)) else "N/A"
        ret_str = f"{returns * 100:.2f}%" if isinstance(returns, (int, float)) else "N/A"
        dd_str = f"{drawdown * 100:.2f}%" if isinstance(drawdown, (int, float)) else "N/A"
        margin_bps = f"{margin * 10000:.2f} bps" if isinstance(margin, (int, float)) else "N/A"
        pnl_str = f"${pnl:,.0f}" if isinstance(pnl, (int, float)) else "N/A"
        corr_str = f"{self_corr:.4f}" if isinstance(self_corr, (int, float)) else "N/A"

        print(
            f"    Metrics: Sharpe={sharpe_str} | Fitness={fit_str} | Turnover={to_str} | "
            f"Return={ret_str} | Drawdown={dd_str} | Margin={margin_bps}"
        )
        print(f"    PnL: {pnl_str} | Self-Correlation: {corr_str}")
        print(
            f"    Settings: Region={settings_dict.get('region', 'USA')} | "
            f"Universe={settings_dict.get('universe', 'TOP3000')} | "
            f"Decay={settings_dict.get('decay', 'N/A')} | "
            f"Neut={settings_dict.get('neutralization', 'N/A')}"
        )
        print(f"    Expression:\n      {code}")
        print("-" * 80)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch submitted (OS) or unsubmitted (IS) alphas from WorldQuant BRAIN."
    )
    parser.add_argument(
        "count",
        type=int,
        help="Number of alphas to fetch (positive integer).",
    )
    parser.add_argument(
        "type",
        type=str,
        choices=["submitted", "unsubmitted", "os", "is"],
        help="Type of alphas: 'submitted' (stage=OS) or 'unsubmitted' (stage=IS).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON array instead of human-readable text.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default=None,
        help="Optional file path to save output (JSON or text).",
    )

    args = parser.parse_args()

    if args.count <= 0:
        print(f"Error: count must be a positive integer, got {args.count}", file=sys.stderr)
        return 1

    try:
        alphas = fetch_alphas(count=args.count, alpha_type=args.type)
    except Exception as exc:
        print(f"Error fetching alphas: {exc}", file=sys.stderr)
        return 1

    if args.json:
        out_text = json.dumps(alphas, indent=2, default=str)
        print(out_text)
        if args.output:
            Path(args.output).write_text(out_text, encoding="utf-8")
            print(f"Saved {len(alphas)} alphas to {args.output}", file=sys.stderr)
    else:
        print_alpha_details(alphas, args.type)
        if args.output:
            Path(args.output).write_text(
                json.dumps(alphas, indent=2, default=str), encoding="utf-8"
            )
            print(f"Saved raw JSON of {len(alphas)} alphas to {args.output}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
