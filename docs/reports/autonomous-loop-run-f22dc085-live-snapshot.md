# Autonomous loop run `run-f22dc085-d7b4-4bce-972a-e8e5ba74dcc6`

Status snapshot: `RUNNING` at `2026-09-13 13:16:53 UTC`.

## Evidence from SQLite

- `simulation_count=18`; the run is still inside its bounded live loop.
- The run has persisted 8 `DECISION_MADE` and 8 `EVALUATION_COMPLETED` events.
- There are 4 initial candidates from the first hypothesis, followed by mutation/
  exploration candidates; no `submission_operations` record is attached to this
  run so far.
- The first hypothesis used `required_intents=[momentum, volume, returns]`.
  Live `CANDIDATES_GENERATED` expressions therefore used
  `analyst_revision_rank_derivative` together with `volume` and `returns`, even
  though the allocation contract was `PRICE_MOMENTUM_REVERSAL` with
  `Price Volume`/`Technical` categories.
- Candidate 3 reached real external alpha `mLglxE9X` with Sharpe `0.77` and
  Fitness `0.27`, but failed the `0.80` Sharpe / `1.0` Fitness gates. Its
  optimizer variants were lower (`Sharpe 0.52–0.59`).
- A later exploration jump using the same analyst-revision subtree reached
  Sharpe `-0.63`; this confirms that the semantic mismatch is materially
  affecting quality, not only a logging or submission issue.

## Root cause and implementation

The allocation resolver was treating search keywords such as `momentum`,
`reversal`, and `exhaustion` as catalog economic intents. The live catalog
resolved `momentum` to the Model field `analyst_revision_rank_derivative`.

Commit `ba6b475` changes `_allocation_contract_targets()` so target keywords
remain retrieval/prompt vocabulary and required intents come only from explicit
theme seeds. For `PRICE_VOLUME_REVERSION`, the expected intent set is now
`[volume, returns]`. It includes a regression test; focused suite was `26 passed`
and Ruff passed.

The current process was started before `ba6b475`, so its expressions are
expected to retain the old intent mapping. The next real run must verify that
`CANDIDATES_GENERATED.required_intents` is `[volume, returns]` and that no
candidate expression contains `analyst_revision_rank_derivative` unless it is
explicitly present in the allocation contract.

## Next terminal checks

1. Wait for this run's terminal `RUNNING -> COMPLETED/BLOCKED/FAILED` state.
2. Append final candidate/evaluation/mutation/submission counts here.
3. Start a new real run after `ba6b475` and inspect the DB trace before deciding
   the next fix.

This snapshot is not a submission claim.
