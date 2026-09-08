from __future__ import annotations

import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))
if str(repo_root / "scripts") not in sys.path:
    sys.path.insert(0, str(repo_root / "scripts"))

from scripts.alpha_diagnostics import analyze_alpha_diagnostics  # noqa: E402
from scripts.alpha_status import fetch_alpha_statuses  # noqa: E402
from scripts.system_health import get_system_health  # noqa: E402


def test_fetch_alpha_statuses():
    records = fetch_alpha_statuses(limit=5)
    assert isinstance(records, list)


def test_analyze_alpha_diagnostics():
    data = analyze_alpha_diagnostics(top_reasons_count=5)
    assert "summary" in data
    assert "top_rejection_reasons" in data
    assert "metric_stats" in data


def test_get_system_health():
    health = get_system_health()
    assert "overall_status" in health
    assert "switches" in health
    assert "safety_gates" in health
    assert "quotas_today" in health
    assert "run_leases" in health
