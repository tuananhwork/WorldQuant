"""The local run inspector summarizes runs from the database without Langfuse."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from brain_research.config import Settings
from brain_research.persistence.models import (
    AuditEventRecord,
    CandidateRecord,
    EvaluationRecord,
    LedgerRecord,
    ResearchHypothesisRecord,
    RunRecord,
    SimulationRecord,
)
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)
from scripts.observe_run import (
    candidate_detail,
    connect,
    hypothesis_chain,
    list_runs,
    main,
    run_summary,
    scan_log,
)

NOW = datetime(2026, 10, 28, tzinfo=UTC)
BASE = "run-abc123"
HYP = "hyp-1"


def _seed(tmp_path: Path) -> Path:
    db = tmp_path / "observe.db"
    engine = create_runtime_engine(Settings(database_url=f"sqlite:///{db}"))
    initialize_database(engine)
    with Session(engine) as s:
        for lane in (0, 1):
            s.add(
                RunRecord(
                    run_id=f"{BASE}-lane{lane}",
                    status="RUNNING",
                    policy_version="p",
                    state_json={},
                    created_at=NOW,
                    updated_at=NOW + timedelta(minutes=lane),
                )
            )
        s.add(
            RunRecord(
                run_id="run-older",
                status="COMPLETED",
                policy_version="p",
                state_json={},
                created_at=NOW - timedelta(days=1),
                updated_at=NOW - timedelta(days=1),
            )
        )
        s.add(
            ResearchHypothesisRecord(
                hypothesis_id=HYP,
                run_id=f"{BASE}-lane0",
                title="Overhead absorption",
                statement="Margins expand when fixed costs are absorbed.",
                status="ACTIVE",
                created_at=NOW,
                updated_at=NOW,
            )
        )
        rows = (
            ("cand-a", 0, 1.6, True, []),
            ("cand-b", 1, 0.4, False, ["THRESHOLD_FAILED:sharpe"]),
            (
                "cand-c",
                1,
                -0.3,
                False,
                ["THRESHOLD_FAILED:sharpe", "WQ_CHECK_FAILED:LOW_FITNESS"],
            ),
        )
        for i, (cid, lane, sharpe, passed, reasons) in enumerate(rows):
            at = NOW + timedelta(minutes=i)
            s.add(
                CandidateRecord(
                    candidate_id=cid,
                    run_id=f"{BASE}-lane{lane}",
                    iteration_id="it-1",
                    expression=f"rank({cid})",
                    fingerprint=f"fp-{cid}",
                    status="EVALUATED",
                    lineage=["pkt-1", HYP, "alpha-generation-v2"],
                    created_at=at,
                )
            )
            s.add(
                SimulationRecord(
                    simulation_id=f"sim-{cid}",
                    candidate_id=cid,
                    operation_key=f"op-{cid}",
                    execution_mode="REAL",
                    status="SUCCEEDED",
                    settings={"universe": "TOP3000", "decay": "10"},
                    metrics={"sharpe": sharpe, "fitness": sharpe / 2, "turnover": 0.1},
                    evidence_refs=[],
                    result_json={"alpha_id": f"alpha-{cid}", "cookie": "do-not-print"},
                    observed_at=at,
                )
            )
            s.add(
                EvaluationRecord(
                    evaluation_id=f"ev-{cid}",
                    candidate_id=cid,
                    policy_version="p",
                    passed=passed,
                    scorecard={
                        "sharpe": sharpe,
                        **({"self_correlation": 0.42} if passed else {}),
                    },
                    rejection_reasons=reasons,
                    created_at=at,
                )
            )
            # The ledger records cand-a twice; views must count it once.
            for repeat in range(2 if cid == "cand-a" else 1):
                s.add(
                    LedgerRecord(
                        entry_id=f"led-{cid}-{repeat}",
                        run_id=f"{BASE}-lane{lane}",
                        event_type="SIMULATION_COMPLETED",
                        timestamp=at + timedelta(seconds=repeat),
                        hypothesis_id=HYP,
                        candidate_id=cid,
                        expression=f"rank({cid})",
                        metrics={"sharpe": sharpe},
                        rejection_reasons=reasons,
                    )
                )
        s.add(
            AuditEventRecord(
                event_id="evt-1",
                run_id=f"{BASE}-lane1",
                node="research_decision",
                event_type="DECISION_MADE",
                payload={
                    "decision": "NEW_HYPOTHESIS",
                    "reason": "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED",
                },
                occurred_at=NOW,
            )
        )
        s.commit()
    return db


def test_runs_group_parallel_lanes_under_their_base_run(tmp_path: Path) -> None:
    runs = list_runs(connect(_seed(tmp_path)))

    assert runs[0]["run_id"] == BASE
    assert runs[0]["lane_count"] == 2
    assert runs[0]["candidates"] == 3
    assert runs[0]["passed"] == 1
    assert runs[1]["run_id"] == "run-older"


def test_summary_by_base_id_covers_every_lane(tmp_path: Path) -> None:
    summary = run_summary(connect(_seed(tmp_path)), BASE)

    assert len(summary["run_ids"]) == 2
    assert summary["simulated"] == 3
    assert [p["candidate_id"] for p in summary["passed"]] == ["cand-a"]
    assert summary["passed"][0]["self_correlation"] == 0.42
    assert summary["rejection_reasons"]["THRESHOLD_FAILED:sharpe"] == 2
    assert summary["decisions"] == {
        "NEW_HYPOTHESIS:HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED": 1
    }
    assert [t["candidate_id"] for t in summary["top_candidates"]] == [
        "cand-a",
        "cand-b",
        "cand-c",
    ]
    assert summary["sharpe_distribution"]["max"] == 1.6


def test_unknown_or_ambiguous_run_reference_is_an_error(tmp_path: Path) -> None:
    conn = connect(_seed(tmp_path))

    with pytest.raises(LookupError):
        run_summary(conn, "run-missing")
    with pytest.raises(ValueError):
        run_summary(conn, "run-")


def test_candidate_detail_reports_simulation_and_verdict_without_raw_payloads(
    tmp_path: Path,
) -> None:
    detail = candidate_detail(connect(_seed(tmp_path)), "cand-c")

    assert detail["hypothesis_id"] == HYP
    assert detail["simulations"][0]["alpha_id"] == "alpha-cand-c"
    assert detail["evaluation"]["rejection_reasons"][1] == "WQ_CHECK_FAILED:LOW_FITNESS"
    assert "do-not-print" not in json.dumps(detail, default=str)


def test_hypothesis_chain_counts_each_candidate_once(tmp_path: Path) -> None:
    chain = hypothesis_chain(connect(_seed(tmp_path)), HYP)

    assert [e["candidate_id"] for e in chain["experiments"]] == [
        "cand-a",
        "cand-b",
        "cand-c",
    ]
    assert chain["duplicate_ledger_rows"] == 1
    assert chain["best_sharpe"] == 1.6
    assert chain["median_consecutive_delta"] == pytest.approx(-0.95)


def test_log_scan_counts_operational_signals(tmp_path: Path) -> None:
    log = tmp_path / "run.log"
    log.write_text(
        "12:00:00 [run-abc123] browser_simulate EXTERNAL_RESULT_RECONCILED +5s status=SUCCEEDED\n"
        "WorldQuant Brain concurrent simulation slot limit reached (CONCURRENT_SIMULATION_LIMIT_EXCEEDED)\n"
        "Rate limited (429) on POST /simulations; sleeping 15.0s\n"
        "12:01:00 [run-abc123] evaluate EVALUATION_COMPLETED +0s passed=True sibling_support=0\n"
        "12:01:01 LLM request for AlphaRefinementResponse completed in 80s (attempt 1, 9 in / 9 out tokens)\n"
        "12:01:02 LLM request for AlphaRefinementResponse completed in 120s (attempt 1, 9 in / 9 out tokens)\n"
        "LLM request for AlphaRefinementResponse failed (RemoteProtocolError: x) after 300s; retry 1/5\n",
        encoding="utf-8",
    )

    scan = scan_log(log, tail=1)

    assert scan["signals"]["slot_limit"] == 1
    assert scan["signals"]["rate_limited_429"] == 1
    assert scan["signals"]["is_pass"] == 1
    assert scan["signals"]["simulation_succeeded"] == 1
    assert scan["last_event"] == "12:01:00"
    assert len(scan["last_lines"]) == 1
    assert scan["llm_latency"]["AlphaRefinementResponse"]["median"] == 100
    assert scan["llm_failures"] == {"AlphaRefinementResponse:RemoteProtocolError": 1}


def test_cli_returns_error_code_for_missing_candidate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _seed(tmp_path)

    assert main(["--db", str(db), "candidate", "cand-missing"]) == 1
    assert main(["--db", str(db), "--json", "summary", BASE]) == 0
    assert json.loads(capsys.readouterr().out)["simulated"] == 3


def test_log_scan_totals_refinement_funnel_and_optimizer_steps(tmp_path: Path) -> None:
    log = tmp_path / "run.log"
    log.write_text(
        "12:00:00 Refinement funnel: 4 proposed, 1 accepted, 2 repaired, 2 invalid, 1 duplicate, 0 off-lineage; first invalid: unknown field x\n"
        "12:01:00 Refinement funnel: 3 proposed, 3 accepted, 0 repaired, 0 invalid, 0 duplicate, 0 off-lineage\n"
        "12:01:30 Refinement funnel: 2 proposed, 0 accepted, 0 repaired, 0 invalid, 0 duplicate, 2 off-lineage; first off-lineage: parent [close] child [volume] parent fields excluded: yes\n"
        "12:02:00 Optimizer step 1/3: 4 variants proposed, 3 rejected by the contract gate, 1 simulated\n",
        encoding="utf-8",
    )

    scan = scan_log(log)

    assert scan["refinement_funnel"] == {
        "refinements": 3,
        "proposed": 9,
        "accepted": 4,
        "repaired": 2,
        "invalid": 2,
        "duplicate": 1,
        "off_lineage": 2,
    }
    assert scan["first_invalid_errors"] == {"unknown field x": 1}
    assert scan["off_lineage_parent_excluded"] == {"yes": 1, "no": 0}
    assert scan["optimizer_steps"] == {
        "steps": 1,
        "proposed": 4,
        "gate_rejected": 3,
        "simulated": 1,
    }


def test_robustness_pass_is_not_counted_as_an_is_pass(tmp_path: Path) -> None:
    log = tmp_path / "run.log"
    log.write_text(
        "08:39:50 [run-x] evaluate EVALUATION_COMPLETED +0s passed=True alpha_id=A sharpe=1.49\n"
        "08:54:30 [run-x] robustness_agent ROBUSTNESS_EVALUATED +690s passed=True status=ROBUST\n",
        encoding="utf-8",
    )

    assert scan_log(log)["signals"]["is_pass"] == 1
