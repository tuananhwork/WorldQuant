from datetime import datetime, timedelta, timezone

from brain_research.domain.predictive import score_candidate


def record(i, expression, passed, when):
    return {
        "experiment_id": i,
        "expression": expression,
        "passed": passed,
        "created_at": when,
    }


def test_cold_start_is_neutral_and_uncertain():
    evidence = score_candidate("rank(close)")
    assert evidence.probability == 0.5
    assert evidence.successes == evidence.failures == 0
    assert evidence.uncertainty > 0.25
    assert evidence.provenance["history_count"] == 0


def test_positive_history_increases_probability():
    t = datetime(2024, 1, 1, tzinfo=timezone.utc)
    evidence = score_candidate(
        "ts_decay_linear(rank(close), 10)",
        [
            record("p1", "ts_decay_linear(rank(close), 5)", True, t),
            record(
                "p2", "ts_decay_linear(rank(close), 10)", True, t + timedelta(days=1)
            ),
        ],
    )
    assert evidence.probability > 0.5
    assert evidence.successes == 2
    assert evidence.failures == 0
    assert "p1" in evidence.provenance["source_experiment_ids"]


def test_negative_history_decreases_probability():
    t = datetime(2024, 1, 1, tzinfo=timezone.utc)
    evidence = score_candidate(
        "rank(close)",
        [
            record("n1", "rank(close)", False, t),
            record("n2", "rank(close)", False, t + timedelta(days=1)),
        ],
    )
    assert evidence.probability < 0.5
    assert evidence.failures == 2


def test_no_lookahead_excludes_current_and_future_history():
    cutoff = datetime(2024, 2, 1, tzinfo=timezone.utc)
    evidence = score_candidate(
        "rank(close)",
        [
            record("past", "rank(close)", True, cutoff - timedelta(days=1)),
            record("same", "rank(close)", False, cutoff),
            record("future", "rank(close)", False, cutoff + timedelta(days=1)),
            record("current", "rank(close)", False, cutoff - timedelta(days=2)),
        ],
        as_of=cutoff,
        current_experiment_id="current",
    )
    assert evidence.successes == 1
    assert evidence.failures == 0
    assert evidence.provenance["source_experiment_ids"] == ["past"]
    assert set(evidence.provenance["excluded_history_ids"]) == {
        "same",
        "future",
        "current",
    }


def test_feature_snapshot_is_deterministic():
    t = datetime(2024, 1, 1, tzinfo=timezone.utc)
    a = score_candidate("rank(close)", [record("x", "rank(close)", True, t)])
    b = score_candidate("rank(close)", [record("x", "rank(close)", True, t)])
    assert a == b
    assert a.provenance["method"] == "beta-jaccard-v1"


def test_mixed_naive_and_aware_datetimes_and_iso_strings():
    # Naive datetime in history, aware cutoff
    cutoff = datetime(2024, 2, 1, tzinfo=timezone.utc)
    naive_past = datetime(2024, 1, 15)  # naive
    iso_future = "2024-02-15T00:00:00Z"  # string
    evidence = score_candidate(
        "rank(close)",
        [
            record("p1", "rank(close)", True, naive_past),
            record("p2", "rank(close)", False, iso_future),
        ],
        as_of=cutoff,
    )
    assert evidence.successes == 1
    assert evidence.failures == 0
    assert "p1" in evidence.provenance["source_experiment_ids"]
    assert "p2" in evidence.provenance["excluded_history_ids"]
