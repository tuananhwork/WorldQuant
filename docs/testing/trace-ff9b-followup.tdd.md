# ff9b follow-up implementation evidence

Source: user-approved implementation plan following `docs/reports/audit-trace-ff9bf319-72d27ff.md`.

## Implemented guarantees

| Journey | Public regression | RED → GREEN |
| --- | --- | --- |
| Invalid mapping gets one correction, or structured rejection | `test_trace_ff9b_followup.py` correction tests | No correction / generic error → verified correction or field/concept/catalog diagnostic |
| Correction cannot drop original verified dependencies or shrink a concept | dependency regression | Invalid replacement accepted → rejected |
| Synthesis includes best/recent and whole-population statistics | synthesis regression | Latest records absent and omissions missing → best/latest retained, counts/ranges explicit |
| Whole-alpha Sharpe does not establish a component cause | diagnostic regression | `rank(close)` marked culprit without intervention → no component culprit |
| LLM confidence cannot authorize economic quarantine | public decision-service regression | Valid inventory field quarantined → `NEEDS_REVIEW`, no new restriction |
| Fresh hypothesis does not reuse prior packet/attempt status | public decision-service regression | Packet/status not reset → reset at strategist transition |

RED checkpoints: `26afbc6`, `0448405`, `14aeb37`, `d551e37`, `fbe7116`. GREEN checkpoints: `53c6233`, `aba3c0a`, `406cbc6`, `27d689b`, `7f50f6f`. All on the active branch, not pushed by this task.

## Verification

- `uv run pytest tests/unit/test_trace_ff9b_followup.py -q`: **7 passed**.
- Focused coverage command covering follow-up, ce0b, cartographer and synthesis regressions: **45 passed**. Artifacts `/tmp/opencode/ff9b-coverage.log`, `/tmp/opencode/ff9b-coverage.json`.
- Changed executable-line coverage relative to `72d27ff`: **62/68 = 91.2%**. Whole-repository coverage in this focused run is **25%**, not 91.2%. Graph diagnostic projection additions are not exercised by that focused coverage run.
- Acceptance/integration combined: **17 passed, 3 PostgreSQL tests skipped** because no local PostgreSQL configured. No marker/threshold was weakened.
- Ruff, mypy (159 source files), compileall pass. Final full unit run: **1,944 passed, 16 deselected, 11 warnings** in 455.21s, using `uv run pytest tests/unit -m "not slow and not live" -q`. Log: `/tmp/opencode/ff9b-final-unit.log`.

## Incomplete plan items / limits

This is a partial delivery, not completion of A–D:

- Cartography correction applies to the production `chat_turn` path. Legacy native HTTP fallback paths have not been consolidated. No typed unsupported/provider/schema taxonomy yet. Verified field names do not establish semantic equivalence; cardinality and dependency retention are conservative structural checks only. Correction currently receives the full catalog-name allowlist.
- Synthesis selection/counts and population ranges are deterministic; arbitrary narrative numerical/causal claims are not validated or rejected. Rounded metric ranges are prompt representations, not independent statistical evidence.
- Quarantine approval currently permits only catalog-invalid names. Measured technical incompatibility and controlled-ablation evidence approval are not wired; valid-field economic requests stop for review. Mixed requests only retain catalog-invalid names. No historical finding backfill.
- Removed the low-Sharpe noisy-subterm assertion, not all heuristic diagnostic attribution or authoritative causal-memory pathways.
- Only strategist `NEW_HYPOTHESIS` transition resets packet/attempt state; other circuit-breaker transitions remain to reconcile. No deterministic novelty proof, horizon change contract or strict claim-ID validation yet.
- No full measurement/eligibility/proxy AST contract, root/iteration counter redesign, root output ownership, scoped terminal summaries or HTTP-429 context fix yet.
- No live research, simulation, submission, remote CI or push in this implementation step. Earlier green CI belongs to `72d27ff`, not these commits. CodeScene verification remains unavailable.

## Self-evaluation

Accuracy 4/5: public regressions and static checks support narrow guarantees; no live replay. Completeness 2/5: A partly delivered, B conservative containment, C/D largely outstanding. Clarity 4/5: outstanding work explicitly listed. Actionability 3/5: safe containment is usable but no measured-evidence approval workflow. Conciseness 4/5: one regression file and evidence index. Overall **3.4/5**. Next priority: complete structured evidence approval and mechanism/horizon contracts, then observability and final CI before claiming plan complete.

## Continuation: outcome scope and source provenance

User requested continued implementation. Changes below supersede the corresponding earlier gap descriptions; other gaps remain open.

| Guarantee | RED checkpoint | GREEN checkpoint | Public tests |
| --- | --- | --- | --- |
| New hypothesis/candidate cannot inherit unrelated experiment outcomes; empty successful-simulation set is not complete metrics | `3f2b3f9` (4 failing) | `009f359` | `test_trace_ff9b_outcome_scope.py` |
| Dossier retains source claim IDs; unknown/mixed citations rejected, missing citations not fabricated | `8bd7e74` (7 failing) | `9675f21` | hypothesis planning and pivot-claims tests |
| Every decision-service NEW_HYPOTHESIS clears operational attempt context, retains durable history | `8a5d8be` | `efcc9ab` | public strategist and motif circuit-breaker tests |
| Source horizon changes require a reason, persisted in assumptions; source units are not silently converted | `8147869` | `8707883` | `test_source_horizon_drift_requires_explicit_justification` |
| Builder cannot remap citations by shared source/hash or supplement unrelated stock evidence | `70e0efc` | `97ed362` | research catalog feasibility test |
| Lab rejects invented citations even with exactly one source | `67d29bd` | `b1dafa5` | public `ResearchLab.run` regression |

Compatibility fixtures now cite the actual packet IDs and justify deliberately changed horizons. No production safety policy or test marker was weakened. The first full run exposed six compatibility failures, the next exposed one unqualified queue horizon change; both are superseded by final GREEN below. A test insertion briefly displaced existing assertions; they were restored to the original test before GREEN.

### Final verification for continuation

- Full unit suite: **1,953 passed, 16 deselected, 11 warnings**, 242.27s. `uv run pytest tests/unit -m "not slow and not live" -q`; `/tmp/opencode/ff9b-continuation-green-unit.log`.
- Focused coverage suite: **57 passed**, **52/54 changed executable lines = 96.3%** relative to `c783fdc`; whole-repository coverage in this focused run **28%**, not 96.3%. `/tmp/opencode/ff9b-continuation-coverage.{log,json}`.
- Acceptance/integration: **17 passed, 3 PostgreSQL tests skipped**, `/tmp/opencode/ff9b-continuation-integration.log`.
- Ruff, mypy (159 source files), compileall and whitespace checks pass.

### Remaining limitations

- Evidence-typed measurement/ablation approval and deterministic economic mechanism/eligibility AST validation remain unimplemented. Existing heuristic technical quarantine and diagnostic paths still require review; this continuation does not claim causal validity.
- Horizon checking is at the LLM normalization boundary and requires a source payload. It records justification, not economic validity; manual/queued legacy paths and packet-level horizon metadata are not yet fully reconciled.
- Active hypothesis/candidate filters protect terminal evidence, but repeated attempts of the same candidate have no distinct attempt ID. With no active identity, legacy latest-history fallback remains. Fresh decision-service transitions clear state, not every possible external state writer.
- Source artifacts and claim identity are preserved, but the mutable derived research packet still carries active hypothesis metadata; immutable source-packet projection is not fully separated. Other hypothesis-node fallback support supplementation remains to audit.
- Root trace ownership/counters, fetched-history unavailability, narrative claim verification and measured-evidence approval remain open. No remote CI/push/live run performed. CodeScene remains unavailable.

Continuation self-evaluation: accuracy **4/5** (offline GREEN, no live replay); completeness **2/5** (evidence/AST and root tracing still open); clarity **4/5** (boundaries documented, broad plan still requires follow-up); actionability **3/5** (safe local fixes, not deployment-verified); conciseness **4/5** (single evidence index, repeated transition reset still could be consolidated). Overall **3.4/5**. Highest-impact next steps: trusted measurement/ablation approval, expression mechanism contracts, root/history observability. User should regard this as further verified partial delivery, not plan completion.
# Current test paths

Test files were subsequently renamed by behavior; see [migration index](behavior-based-test-migration.md). Commands below are historical execution evidence, not current paths.
