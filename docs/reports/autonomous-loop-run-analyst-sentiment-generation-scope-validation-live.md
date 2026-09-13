# Live validation report: generation catalog scope remediation

- **Run ID:** `run-analyst-sentiment-generation-scope-validation-live`
- **Ngày:** 2026-09-14
- **Adapter:** Direct API; không dùng browser
- **Mode:** `validation_only=true`
- **Code commits:** `d266698`, `9864529`, `38e28bd`
- **Plan:** `docs/plans/generation-catalog-scope-compatibility.md`

## Kết quả

Run đi qua research, hypothesis, planning, expression generation và static
validation. Expression generation không còn tạo lỗi do event input hoặc
fallback ngoài active scope:

- `CANDIDATES_GENERATED`: `candidate_count=1`, `rejected_count=3`;
- cả 3 rejection là `semantic_rejection`, không có `invalid_syntax` hoặc
  `out_of_context`;
- candidate giữ required intent field
  `anl4_fs_detail_estimates_basic_af_v4_nd_eps_median` và expression là
  catalog-valid/static-valid;
- `regular_inputs_only=true`;
- `incompatible_required_intent_fields=[]`;
- allocation diagnostics được forward, gồm các field unresolved với reason
  `unresolved_catalog_field`;
- audit payload giữ `selected_prompt_fields`, `required_intent_fields`,
  `authoritative_scope_fields`, `excluded_field_names` và bounded diagnostics.

Focused verification trước live:

- re-audit độc lập: `PASS`;
- focused generation/graph: `68 passed`;
- agent follow-up focused generation+graph: `24 passed`;
- Ruff, compileall và `git diff --check`: pass.

## SQLite evidence

```text
runs.status                         NEEDS_REVIEW
runs.graph_status                   NEEDS_REVIEW
terminal_gate                       reconcile
terminal_reason                     SIMULATION_EXTERNAL_RESULT_UNKNOWN
candidate_disposition               STATIC_VALID
simulation_attempted                true
simulation_status                   UNKNOWN_EXTERNAL_RESULT
evaluation_status                   SKIPPED
submission_attempted                false
submission_status                   NOT_SUBMITTED
queue_remaining                     1
resumable                           true
policy.autonomous_submit_enabled    0
simulation rows                     1 UNKNOWN_EXTERNAL_RESULT
submission_operations               0
audit events                        12
```

Simulation candidate:

```text
candidate_id  candidate-6bfa68d4-4dfa-43e3-8ada--1-9864bf
expression    group_neutralize(ts_decay_linear(group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_median,currency),5),currency)
status        STATIC_VALID
```

The Direct API simulation request exceeded the external request deadline and
was reconciled as `UNKNOWN_EXTERNAL_RESULT`. No retry or submission was made.
The CLI wrapper then attempted `.get()` on the returned `GraphStateModel`; that
probe error does not change the persisted DB state, which is authoritative for
the run outcome.

## Conclusion and next action

The catalog-scope remediation is validated at generation/static-validation
level. The remaining live blocker is external simulation uncertainty, so this
run is not evidence of evaluation pass or submission. Reconcile the unknown
external result using the existing idempotency/lease-safe path before any
submit-enabled run; do not treat the simulation ID as an alpha submission ID.
