# Autonomous loop run `run-e05a294b-dd7e-4b53-ac22-7050999adfe0`

Status snapshot: `RUNNING` at `2026-09-13 13:52:57 UTC`.

## Contract verification

This is the first clean run after commits `ba6b475` and `51c086e`.
SQLite `CANDIDATES_GENERATED` evidence shows:

- `required_intents=["volume", "returns"]`;
- `field_gate_status=SUPPORTED`;
- four generated expressions use only the volume/returns market-data drivers;
- no expression contains `analyst_revision_rank_derivative`;
- one prior duplicate was recorded as `CANDIDATE_DUPLICATE` and was not
  simulated again.

This confirms the allocation keyword/intents fix is active in a real run and
the queue dedupe path is functioning.

## Current expressions

```text
group_neutralize(ts_decay_linear(add(group_rank(volume,subindustry),group_rank(returns,subindustry)),5),subindustry)
group_neutralize(ts_covariance(reverse(ts_av_diff(returns,10)),volume,20),industry)
group_neutralize(multiply(subtract(ts_mean(returns,20),returns),ts_rank(volume,20)),subindustry)
group_neutralize(multiply(reverse(ts_zscore(returns,10)),ts_scale(volume,10)),subindustry)
```

## Terminal snapshot

SQLite terminal evidence at `2026-09-13 14:26:21 UTC`:

- `runs.status=BLOCKED` with `simulation_count=20` and `current_node=persist_memory`;
- the terminal `FAIL_FAST` reason is `SIMULATION_INVOCATION_BOUND`;
- the outer loop did not overwrite the terminal row back to `RUNNING`;
- 2 candidates reached external reconciliation and 2 evaluation records were
  persisted; `submission_operations` contains 0 records for this run;
- candidate `candidate-ba3eec79-abd0-4ff3-98b5--3-16e567` reached
  `Sharpe=1.32`, `Fitness=0.82`, but evaluation rejected it for
  `LOW_FITNESS` and `LOW_SUB_UNIVERSE_SHARPE`.

This confirms the post-fix terminal-state contract and semantic field routing in
a real run. It does not constitute a submission claim: no candidate passed the
WQ gates and no submission operation was created.
