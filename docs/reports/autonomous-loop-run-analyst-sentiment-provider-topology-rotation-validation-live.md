# Live report: provider topology rotation validation

- **Run:** `run-analyst-sentiment-provider-topology-rotation-validation-live`
- **Date:** 2026-09-14
- **Execution:** `WQB_ADAPTER_MODE=direct_api`, `validation_only=true`
- **Evidence:** local SQLite `.local/brain-research.db` and CLI stdout
- **Result:** `COMPLETED_WITHOUT_SUBMISSION`

## Outcome

The new provider-batch structural-novelty path was exercised end-to-end. The
run completed with seven candidate simulations, six `REAL/SUCCEEDED` results
and one `REAL/FAILED` result. The best authoritative metrics were Sharpe
`0.52` and Fitness `0.27`; evaluation still failed and no submission was
attempted.

The terminal summary was:

```text
terminal_gate=persist_memory
terminal_reason=COMPLETED_WITHOUT_SUBMISSION
field_gate_status=SUPPORTED
candidate_disposition=EVALUATED
history_count=6
decision=ABANDON
simulation_status=SUCCEEDED
evaluation_status=FAILED
submission_attempted=false
submission_status=NOT_SUBMITTED
queue_remaining=0
resumable=false
```

SQLite verification:

| Evidence | Result |
|---|---:|
| `CANDIDATES_GENERATED` events | 7 |
| candidate IDs in generated batches | 20 |
| simulation rows | 7 |
| REAL/SUCCEEDED simulations | 6 |
| REAL/FAILED simulations | 1 |
| run-scoped submission operations | 0 |

## Topology and telemetry evidence

The first, third, fourth, fifth and sixth batches used catalog fallback
candidates with `-fb-` IDs. Their expressions included `ts_rank`, `group_rank`,
`winsorize`, `group_zscore`, `ts_zscore`, `ts_decay_linear`, `signed_power`
and `ts_delta`; the previous repeated
`group_neutralize(ts_decay_linear(group_rank(field,group),5),group)` skeleton
was not the selected fallback topology.

Each generated event carried bounded fallback telemetry:

```json
{
  "pool_size": 128,
  "pool_capacity": 128,
  "selected_count": 4,
  "seed_fingerprint": "<deterministic per batch>",
  "required_field_preservation": true
}
```

The events also recorded `structural_repeat` for provider survivors that
matched historical structural fingerprints. Two batches retained a provider
survivor as last-resort because no novel fallback survived the active semantic
contract; those candidate IDs had no `-fb-` suffix but still retained the
fallback telemetry showing the attempted bounded search.

## Gate conclusion

- The remediation is runtime-effective: provider structural repeats now cause
  a seeded, catalog-grounded fallback search instead of automatically exposing
  the LLM survivor.
- Required-field preservation remained `true`; the active scope and semantic
  gate were still applied.
- Static validation and direct API simulation ran normally.
- Evaluation remains the blocking quality gate; the highest Sharpe/Fitness are
  far below the active policy and must not be promoted or submitted.
- The next loop must investigate why the newly diversified analyst-estimate
  structures have weak metrics, not loosen thresholds or submit near-pass
  candidates.
