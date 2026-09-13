# Live validation report 2: catalog scope generation after remediation

- **Run ID:** `run-analyst-sentiment-generation-scope-validation-live-2`
- **Ngày:** 2026-09-14
- **Adapter:** Direct API; không dùng browser
- **Mode:** `validation_only=true`
- **Code commits:** `d266698`, `9864529`, `38e28bd`
- **Plan:** `docs/plans/generation-catalog-scope-compatibility.md`

## Kết quả end to end

Run đã đi qua research → hypothesis → planner → expression → static validation
→ dedupe → Direct API simulation → evaluation → analyze → decision. Không còn
rejection do event input hoặc fallback ngoài context:

- các `CANDIDATES_GENERATED` đều giữ `regular_inputs_only=true`;
- `incompatible_required_intent_fields=[]` trên các map được dùng;
- `allocation_diagnostics` và unresolved allocation fields được forward;
- rejection batch là `semantic_rejection` với field ngoài hypothesis scope, không
  phải `invalid_syntax`/`out_of_context` do fallback;
- field rotation dùng các authoritative fields mới sau exclusion, không lặp lại
  field đã loại.

SQLite terminal summary:

```text
status                              COMPLETED_WITHOUT_SUBMISSION
terminal_reason                     COMPLETED_WITHOUT_SUBMISSION
field_gate_status                   SUPPORTED
candidate_disposition               EVALUATED
simulation_status                   SUCCEEDED
evaluation_status                   FAILED
metrics_completeness               AUTHORITATIVE_HOLDOUT_DERIVED
submission_attempted                false
submission_status                   NOT_SUBMITTED
queue_remaining                     0
resumable                           false
policy.autonomous_submit_enabled    0
```

## REAL simulation evidence

SQLite có 6 rows `execution_mode=REAL` và `status=SUCCEEDED`:

| Variant | Sharpe | Fitness | Turnover | Result |
|---|---:|---:|---:|---|
| eps_high / country | 0.47 | 0.29 | 0.0115 | fail |
| eps_number / industry | 0.65 | 0.24 | 0.0232 | fail |
| eps_low / exchange | 0.33 | 0.17 | 0.0117 | fail |
| eps_median / pv13_di_6l | 0.00 | 0.00 | unknown | fail |
| sales_mean / market | 0.60 | 0.41 | 0.0099 | fail |
| eps_mean / sector | 0.45 | 0.28 | 0.0117 | fail |

Highest observed metrics were still below active Sharpe/Fitness thresholds.
Evaluation events record `THRESHOLD_FAILED:fitness`,
`THRESHOLD_FAILED:sharpe` and corresponding WQ low-metric checks; the final
decision was `ABANDON` with reason `NO_VIABLE_EXPERIMENT_OR_HYPOTHESIS_REMAINING`.

`submission_operations` count for this run is `0`. Simulation IDs and REAL
simulation status are not submission evidence.

## Conclusion

The generation catalog-scope remediation is validated by live DB evidence and
is no longer the dominant failure mode. The system now produces catalog-valid,
static-valid candidates and rotates authoritative fields, but this analyst-
sentiment opportunity still produces weak alphas. The remaining remediation
target is research/hypothesis/expression economic quality and feedback selection,
not scope forwarding. No submit-enabled run is authorized from this evidence.
