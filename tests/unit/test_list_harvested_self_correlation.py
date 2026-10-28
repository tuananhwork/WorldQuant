"""`list-harvested` shows each passing alpha with its platform self-correlation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from brain_research.cli.report_commands import _list_harvested
from tests.unit.test_research_snapshot import _engine, _seed


def test_listed_alphas_carry_self_correlation_or_flag_it_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = _engine(tmp_path)
    _seed(engine)
    engine.dispose()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'snap.db'}")

    code = _list_harvested(argparse.Namespace(min_sharpe=0.0, limit=10))

    listed = json.loads(capsys.readouterr().out)["harvested_alphas"]
    assert code == 0
    assert len(listed) == 1
    assert listed[0]["candidate_id"] == "cand-a"
    assert listed[0]["self_correlation"] == 0.45
    assert listed[0]["self_correlation_status"] == "KNOWN"
