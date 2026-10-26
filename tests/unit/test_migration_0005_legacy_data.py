"""Migration 0005 normalises legacy rows so stored data matches the current domain contracts."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

REPO_ROOT = Path(__file__).resolve().parents[2]
PRE_REVISION = "0004_rename_theme_to_category"


@pytest.fixture
def legacy_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Config, Path]:
    db_path = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    cfg = Config()
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    command.upgrade(cfg, PRE_REVISION)
    return cfg, db_path


def _seed(conn: sqlite3.Connection) -> None:
    now = "2026-09-10 00:00:00.000000"
    packet = {"packet_id": "p1", "theme": "analyst_consensus", "hypothesis": "h"}
    conn.execute(
        "insert into research_packets values ('p1','r1',?,?,'hash',?)",
        (json.dumps(["s"]), json.dumps(packet), now),
    )
    finding = {"finding_id": "f1", "theme": "QUALITY_PROFITABILITY"}
    conn.execute(
        "insert into research_findings (finding_id, run_id, hypothesis_id, conclusion, confidence,"
        " evidence_summary, finding_json, created_at, target_fields) values"
        " ('f1','r1','h','c',0.5,'e',?,?,'[]')",
        (json.dumps(finding), now),
    )
    pattern = [{"pattern_id": "m1", "pattern_text": "t", "theme": "VOLUME_LIQUIDITY"}]
    conn.execute(
        "insert into research_memory_snapshots values ('s1','r1','{}',?,?)",
        (json.dumps(pattern), now),
    )
    for exp_id, dec in (
        ("e1", "{'candidate_id': 'c', 'passed': False, 'status': 'EVALUATED'}"),
        ("e2", "{'candidate_id': 'c', 'passed': True, 'status': 'EVALUATED'}"),
        ("e3", "PROMOTE"),
        ("e4", None),
    ):
        conn.execute(
            "insert into experiments (experiment_id, run_id, hypothesis_id, candidate_id,"
            " experiment_type, decision, metrics, rejection_reasons, analysis, created_at)"
            " values (?,'r1','h','c','INITIAL_ALPHA',?,'{}','[]','',?)",
            (exp_id, dec, now),
        )
    for key, status, stage, ds in (
        ("ok", "SUCCEEDED", "OS", "2026-09-17T13:59:00-04:00"),
        ("bogus", "FAILED", "IS", "2026-09-15T01:05:02.844923+00:00"),
        ("plain", "FAILED", None, None),
    ):
        conn.execute(
            "insert into submission_operations (operation_key, candidate_id, candidate_fingerprint,"
            " request_hash, status, evidence_refs, alpha_id, stage, date_submitted, checks_json,"
            " settings_json, raw_payload, pnl_series, created_at, updated_at) values"
            " (?,?,'fp','h',?,'[]',?,?,?,'[]','{}','{}','[]',?,?)",
            (key, f"cand-{key}", status, key, stage, ds, now, now),
        )


def _upgrade_with_seed(cfg: Config, db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    _seed(conn)
    conn.commit()
    conn.close()
    command.upgrade(cfg, "head")
    return sqlite3.connect(db_path)


def test_theme_keys_become_category(legacy_db: tuple[Config, Path]) -> None:
    conn = _upgrade_with_seed(*legacy_db)
    packet = json.loads(
        conn.execute("select packet_json from research_packets").fetchone()[0]
    )
    finding = json.loads(
        conn.execute("select finding_json from research_findings").fetchone()[0]
    )
    pattern = json.loads(
        conn.execute("select patterns_json from research_memory_snapshots").fetchone()[
            0
        ]
    )
    assert "theme" not in packet and packet["category"] == "analyst_consensus"
    assert "theme" not in finding and finding["category"] == "QUALITY_PROFITABILITY"
    assert "theme" not in pattern[0] and pattern[0]["category"] == "VOLUME_LIQUIDITY"


def test_experiment_decision_dict_repr_becomes_accept_reject(
    legacy_db: tuple[Config, Path],
) -> None:
    conn = _upgrade_with_seed(*legacy_db)
    got = dict(
        conn.execute("select experiment_id, decision from experiments").fetchall()
    )
    assert got == {"e1": "REJECT", "e2": "ACCEPT", "e3": "PROMOTE", "e4": None}


def test_non_submitted_rows_lose_submission_date(
    legacy_db: tuple[Config, Path],
) -> None:
    conn = _upgrade_with_seed(*legacy_db)
    got = {
        k: d
        for k, d in conn.execute(
            "select operation_key, date_submitted from submission_operations"
        )
    }
    assert got["bogus"] is None and got["plain"] is None
    assert got["ok"] == "2026-09-17 17:59:00.000000"


def test_submission_schema_matches_model_and_pnl_table_exists(
    legacy_db: tuple[Config, Path],
) -> None:
    conn = _upgrade_with_seed(*legacy_db)
    cols = {
        r[1]: r[3] for r in conn.execute("pragma table_info(submission_operations)")
    }
    assert cols["candidate_id"] == 0
    assert cols["checks_json"] == cols["settings_json"] == cols["raw_payload"] == 1
    assert conn.execute("select count(*) from submission_operations").fetchone()[0] == 3
    names = {
        r[0] for r in conn.execute("select name from sqlite_master where type='table'")
    }
    assert "known_os_daily_pnl" in names


def test_upgrade_is_idempotent_on_clean_data(legacy_db: tuple[Config, Path]) -> None:
    cfg, db_path = legacy_db
    conn = _upgrade_with_seed(cfg, db_path)
    before = conn.execute("select decision from experiments order by 1").fetchall()
    conn.close()
    command.downgrade(cfg, PRE_REVISION)
    command.upgrade(cfg, "head")
    after = (
        sqlite3.connect(db_path)
        .execute("select decision from experiments order by 1")
        .fetchall()
    )
    assert before == after
