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


def test_a_cache_replayed_simulation_does_not_list_the_alpha_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # run55/run58: the optimizer re-proposed a variant in a later iteration; the
    # simulation cache replayed it as a second SUCCEEDED row with the same alpha id.
    from datetime import timedelta

    from sqlalchemy.orm import Session

    from brain_research.persistence.models import SimulationRecord
    from tests.unit.test_research_snapshot import NOW

    engine = _engine(tmp_path)
    _seed(engine)
    with Session(engine) as s:
        for sim_id, hours in (("sim-a-1", 0), ("sim-a-2", 1)):
            s.add(
                SimulationRecord(
                    simulation_id=sim_id,
                    candidate_id="cand-a",
                    operation_key=sim_id,
                    execution_mode="REAL",
                    status="SUCCEEDED",
                    settings={"decay": "10"},
                    metrics={"sharpe": 1.75, "fitness": 0.875},
                    evidence_refs=[],
                    result_json={"alpha_id": "alpha-a", "replay": hours},
                    observed_at=NOW + timedelta(hours=hours),
                )
            )
        s.commit()
    engine.dispose()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'snap.db'}")

    _list_harvested(argparse.Namespace(min_sharpe=0.0, limit=10))

    listed = json.loads(capsys.readouterr().out)["harvested_alphas"]
    assert [a["alpha_id"] for a in listed].count("alpha-a") == 1
