# Trace ce0b: semantic integrity regression evidence

Scope: findings from Langfuse trace `ce0b20414f0943ee7e9ba6733d60897f`.
Journeys were derived from the trace audit, not a separate plan file.

## Guarantees and evidence

| User-visible guarantee | Regression target | RED evidence | GREEN evidence |
| --- | --- | --- | --- |
| Filtering/quarantine cannot leave a partially implemented concept marked complete | `test_trace_ce0b_semantic_integrity.py`: quarantine and partial hallucination tests | Missing component accepted; expected exception not raised | Focused suite passes |
| Lower-tail floors and upper-tail caps are not rejected as variance collapse | Tail-clipping parametrization | Both valid expressions rejected by scalar clamp rule | Both pass; existing destructive-floor test still passes |
| Rank, zscore, neutralization and signed offsets are not nonzero guarantees | Denominator parametrization and `test_denominator_safety_inspector.py` | Eight unsafe expressions certified safe | Explicit guards pass; unsafe expressions fail safety inspection |
| Sub-universe failure is not rewritten as concentration failure | Compact feedback test | Feedback invented concentration failure and sparsity explanation | Distinct sub-universe feedback preserves holdings telemetry |
| Accounting economic cadence/nature and analyst signal roles remain distinct | Accounting metadata and sales-dispersion tests | COGS/receivables classified daily; payable classified flow; dispersion classified scale | Correct flow/stock classifications; estimate fields retained as signals |
| Synthetic rationale is labeled unverified | Synthetic packet test | Synthetic claim labeled empirical | Explicit non-empirical label |
| Synthesis retains complete expressions, valid JSON, actual metrics, settings and lineage | Reflection tests | Truncated expression, missing settings/lineage, model metrics rendered as zero | Whole-record compaction; complete expression and recorded settings |
| Experiment inherits known candidate hypothesis instead of default lineage | CandidateExperiment construction test | `default-hypothesis` despite known candidate lineage | Candidate hypothesis inherited |
| Historical field lists exclude function calls | Historical fields test | `reverse`, `if_else`, `group_zscore` leaked into fields | Calls excluded by syntax, not a closed operator list |
| Decision prompts require evidence and explicit horizon-change rationale | Prompt contract test | Requirements absent | Requirements present (prompt-level safeguard, not proof of model compliance) |
| Cartography explains measurement dependencies, proxy limits and explicit positive conditions | Cartography prompt contract test | Missing DSO dependencies and proxy disclosures | Prompt contract passes for DSO/DPO/margin/dispersion, EPS proxies, positivity and rolling VWAP |

Primary test: `tests/unit/test_trace_ce0b_semantic_integrity.py`.
Latest standalone regression run: **26 passed**. Focused coverage run including the final prompt-only addition: **53 passed**.
Final horizon-user-prompt regression was also observed RED (the hardcoded 15–30-day lookback instruction remained), then fixed; combined horizon and trace tests: **28 passed**.
All changed unit-test files together: **106 passed**, via a runner selecting `git diff --name-only -- tests/unit` plus the new trace regression file. No tests were skipped to obtain that result.
Existing tests were updated to use truly nonzero denominators where denominator safety was not their target. Assertions were retained for formula sovereignty, AST diagnostics, and tracing behavior.

## Commands run

Initial RED: `uv run pytest tests/unit/test_trace_ce0b_semantic_integrity.py -q --tb=short` — 18 intended failures after correcting two fixture-construction errors. Additional regressions were added and individually observed RED before their fixes.

Focused GREEN with coverage:

```text
uv run pytest tests/unit/test_trace_ce0b_semantic_integrity.py tests/unit/test_cartographer_field_hallucination_filter.py tests/unit/test_denominator_safety_inspector.py tests/unit/test_negative_drift_and_jump_guardrails.py tests/unit/test_lookback_validation_and_reflection.py tests/unit/test_motif_circuit_breaker_and_robustness_adr196.py -q --cov=brain_research --cov-report=json:/tmp/opencode/ce0b-coverage.json --cov-report=term:skip-covered
```

Validation also includes repository-wide mypy (159 source files), Ruff, compileall, and `git diff --check`, all passing. Full-suite results are reported in the task handoff; the first full run exposed 11 affected legacy tests, which were reconciled rather than skipped. A subsequent parallel run had 1,934 passes and one legacy assertion rejecting observed expressions in synthesis context. That assertion now requires the observed expression and lineage while retaining checks excluding prescriptive recipes; the targeted rerun passed (57 tests). Final full-suite confirmation is separate from those intermediate results.

Final full run: `uv run pytest tests/unit -m "not slow and not live" -q -n 8` — **1,935 passed, 1 failed, 18 warnings** in 462.06s. The only failure was `test_retrieval_performance_under_50ms_for_1000_records`: 58.39ms versus a 50ms cap under concurrent workers. Its isolated rerun (`uv run pytest tests/unit/test_semantic_memory_retrieval.py::test_retrieval_performance_under_50ms_for_1000_records -q`) **passed**. The performance threshold was not relaxed. This is not an entirely green full-suite run. Full log: `/tmp/opencode/ce0b-unit-verified.log`. Changed-test coverage rerun: **106 passed**, with SQLite ResourceWarnings; these resource-lifetime warnings were not suppressed or addressed outside the audit scope.

Changed-line coverage: **37/41 executable added lines (90.2%)**, calculated by intersecting `git diff --unified=0 -- src` added-line ranges with coverage JSON executed/missing lines. This measures changed executable lines, not whole-module coverage or condition/branch coverage; multiline statements may be attributed to unchanged start lines. Raw focused output: `/tmp/opencode/ce0b-focused-tests.log`.

The initial implementation was left uncommitted. The subsequent user request explicitly authorizes commit/push, CI verification, interruption of the active run, and one new research loop with a 30-iteration maximum (submission remains disabled).

## Authorized push / live verification follow-up

- Found a second shared diagnostic path that still asserted unmeasured sparsity in strategist feedback. A new public-agent regression reproduced the failure before the diagnostic was corrected; concentration diagnostics now also avoid asserting a cause from the check alone.
- Replaced new private-helper tests with `AlphaGenerator.generate(GenerationRequest(...))` and `FindingSynthesizer.synthesize(...)` calls. Prompt tests check forbidden claims rather than exact positive wording.
- The Langfuse loop test was affected by the real operator emergency-stop file. Its stop/pause paths now use `tmp_path`; production stop policy and timing thresholds were not weakened.
- Latest changed-file suite: **107 passed**. Standalone trace regressions: **27 passed**. Acceptance: **7 passed**. Local integration: **10 passed, 3 skipped** (PostgreSQL unavailable locally; remote CI must verify these).
- Static checks: repository-wide Ruff, mypy (159 source files), compileall and diff whitespace checks pass.
- Interrupted active process for `run-3de058d8-e91e-478f-b1e2-e45558d15c8e`; verified no research process remained. Recorded operator interruption as `PAUSED` in that run/active iteration projection, retained checkpoint, and saved the original projection locally under `/tmp/opencode/ce0b-interrupted-run-state.json`. Older stale projections were not bulk-repaired.
- Runtime preflight: direct API adapter, usable 4,367-field / 66-operator catalog, Langfuse enabled, loop ceiling 100, autonomous submit disabled. New run will use CLI maximum 30 without bypassing safety gates or forcing continuation after terminal failures.

## Known limits / follow-up empirical work

- No live simulation, submission, historical database repair, or reproduction of the original run was performed.
- Causal sparsity still requires measured joint coverage, transformed NaN rates, and controlled ablations. Marginal catalog coverage is insufficient.
- Numeric denominator guards do not establish dimensional compatibility. The diagnostic requires unit-compatible guards; this patch does not introduce a full symbolic unit proof system.
- Source-horizon preservation, semantic formula fidelity (DSO versus receivables/COGS, positivity gates, rolling VWAP, pure EPS revisions), and causal synthesis restrictions are prompt safeguards, not deterministic guarantees of future LLM output.
- Name-derived accounting cadence remains heuristic; verified catalog metadata retains precedence. Unknown metadata is not empirically verified by these tests.
- Lineage inheritance fixes new experiments with known candidate provenance; unknown/mismatched existing records are not silently rebound or backfilled.
- CodeScene MCP / Code Health score-delta verification was unavailable.

## Self-evaluation

| Axis | Score | Evidence / improvement |
| --- | --- | --- |
| Accuracy | 4/5 | Deterministic regressions and static checks verify code paths; live model behavior remains unverified. |
| Completeness | 3/5 | Main code findings addressed; semantic economics and causal attribution still rely partly on prompts and require empirical validation. |
| Clarity | 4/5 | Guarantees and limits separated; coverage is changed-line rather than branch coverage. |
| Actionability | 4/5 | Runnable tests and commands provided; live ablation remains a separate authorized task. |
| Conciseness | 4/5 | One consolidated regression file and evidence index; broad legacy test reconciliation increases diff size. |

Overall: **3.8/5**. Highest-impact follow-ups: controlled coverage/ablation study; deterministic expression-to-required-concept validation; live replay under fixed simulation settings. The user should not interpret passing unit tests as proof of economic mechanism validity.
# Current test paths

Test files were subsequently renamed by behavior; see [migration index](behavior-based-test-migration.md). Commands below are historical execution evidence, not current paths.
