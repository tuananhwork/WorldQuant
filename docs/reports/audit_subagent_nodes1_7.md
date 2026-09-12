# Audit Report: LangGraph Data-Flow, Linkage & Context Continuity (Nodes 1 to 7)

## Executive Summary

This audit evaluated Node-to-Node Data Flow, Linkage, and Context Continuity for **Nodes 1 through 7** in `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/state.py`, `src/brain_research/graph/workflow.py`, and associated agent/service modules.

### Scope of Nodes Audited:
1. `load_policy` (`src/brain_research/graph/workflow.py`)
2. `load_catalog` (`src/brain_research/graph/autonomous.py`)
3. `research_agent` (`src/brain_research/agents/research_agent.py`, `src/brain_research/application/research.py`)
4. `research_manager` (`src/brain_research/graph/autonomous.py`)
5. `hypothesis_agent` (`src/brain_research/application/hypothesis_planning.py`, `ResearchLab`, `autonomous.py`)
6. `planner_agent` (`src/brain_research/application/planner.py`, `autonomous.py`)
7. `expression_agent` (`src/brain_research/agents/alpha_agent.py`, `src/brain_research/application/generation.py`, `autonomous.py`)

### Summary of Audit Findings:
- **Total Issues Identified**: 7
- **Critical Severity**: 1 (`PENDING_GENERATION` string in direct_api mode causing `planner_agent` exception and run blockage)
- **High Severity**: 2 (Research findings context dropped in `hypothesis_agent`; Failure context omitted from `expression_agent` and LLM generation)
- **Medium Severity**: 3 (`load_policy` omitting `evaluation_policy` sync; Stale candidate/evaluation state retained during hypothesis pivot in non-direct_api mode; Generator fallback calls stripping v2 context)
- **Low Severity**: 1 (Tail bounding of hypotheses/findings in `state.py` dropping early history beyond 20 items)

---

## Node-by-Node Linkage & Data Flow Matrix

| Node | Input State Keys Read | Output State Keys Written | Downstream Linkage & Verification Status |
| :--- | :--- | :--- | :--- |
| **1. load_policy** | `policy`, `status` | `policy`, `policy_version`, `status`, `current_node`, `audit_events`, `simulation_count`, `trace_context` | **PARTIAL**: Loads `policy` (`PolicySnapshot`), but omits `evaluation_policy` (`EvaluationPolicy`), causing default fallback. |
| **2. load_catalog** | Catalog input param | `catalog`, `current_node`, `audit_events`, `simulation_count`, `trace_context` | **PASSED**: Properly dumps catalog schema into state for Nodes 5, 6, 7. |
| **3. research_agent** | `research_packet`, `research_topic`, `simulation_settings`, `research_goal` | `research_packet`, `source_manifest`, `research_goal`, `current_node`, `audit_events` | **PASSED**: Resolves packet & goal, passes envelope to Node 4. |
| **4. research_manager** | `research_goal`, `research_budget`, `research_memory`, `experiments`, `hypotheses`, `findings`, `robustness_report`, `portfolio_assessment` | `research_allocation`, `allocation_contract`, `research_budget`, `research_goal`, `research_memory` | **PASSED**: Allocates action contract (`formulate_hypothesis`, `continue_experiment`, etc.). |
| **5. hypothesis_agent** | `research_packet`, `research_memory`, `simulation_settings`, `research_goal`, `catalog`, `research_allocation`, `allocation_contract`, `evaluation_policy`, `hypotheses`, `current_hypothesis`, `research_decision` | `research_packet`, `current_hypothesis`, `hypothesis_card`, `pipeline_v2_mode`, `hypotheses`, `research_decision`, `research_memory` | **DEFECTIVE**: Ignores `current.findings` in LLM prompts; sets `candidate.expression="PENDING_GENERATION"` in direct_api mode causing Node 6 crash. |
| **6. planner_agent** | `current_hypothesis`, `catalog`, `hypothesis_card`, `findings`, `experiments`, `candidate`, `research_decision`, `simulation_settings`, `failure_context`, `allocation_contract`, `field_intent_map` | `experiment_plan`, `field_intent_map`, `experiment_directive`, `simulation_settings` | **DEFECTIVE**: Crashes with `ValueError` when `candidate.expression == "PENDING_GENERATION"` and prior experiments exist. |
| **7. expression_agent** | `field_intent_map`, `hypothesis_card`, `research_packet`, `current_hypothesis`, `experiment_plan`, `simulation_settings`, `research_goal`, `research_memory`, `dedup_consecutive_failures`, `dynamic_temperature`, `reflection_directives`, `diagnostic_culprits`, `evaluation_policy`, `diagnostic_report`, `findings`, `candidate_queue`, `excluded_expressions`, `excluded_field_names`, `allocation_contract` | `candidate`, `candidate_id`, `candidate_queue`, `candidate_batch`, `next_candidate_queued`, `prompt_model_version`, `prompt_hash`, `excluded_field_names`, `field_intent_map`, `expression_coverage`, `budget_usage`, `selected_prompt_fields` | **DEFECTIVE**: Ignores `failure_context`; fallback generator calls drop v2 card/intent context on `TypeError`. |

---

## Detailed Findings & Evidence

### Finding 1: [CRITICAL] `PENDING_GENERATION` Stale Candidate Expression Crashes `planner_agent` in `direct_api` Mode

- **Severity**: CRITICAL
- **File & Line**: `src/brain_research/graph/autonomous.py`, lines 1978 & 2043
- **Code Evidence**:
  - `_hypothesis_agent` (line 1978):
    ```python
    if current.workflow_mode == "autonomous" and current.adapter_mode == "direct_api":
        pending_key = hashlib.sha256(
            f"{current.run_id}:{current.iteration_id}:{hyp.hypothesis_id}".encode()
        ).hexdigest()[:12]
        pending_candidate = AlphaCandidate(
            candidate_id=f"candidate-pending-{pending_key}",
            expression="PENDING_GENERATION",
            fingerprint=f"pending-{pending_key}",
            hypothesis_id=hyp.hypothesis_id,
            card_hash=card.card_hash,
            plan_id=None,
        )
        output.update({"candidate": pending_candidate.model_dump(mode="json"), ...})
    ```
  - `_planner_agent` (lines 2038-2044):
    ```python
    hyp_exps = [
        e
        for e in current.experiments
        if e.hypothesis_id == current.current_hypothesis.hypothesis_id
    ]
    try:
        plan = active_planner.plan_next_experiment(
            hypothesis=current.current_hypothesis,
            prior_experiments=current.experiments,
            findings=current.findings,
            decision=...,
            base_expression=(current.candidate.expression if hyp_exps else None),
            ...
        )
    ```
- **Root Cause**: In `direct_api` mode, `_hypothesis_agent` initializes `current.candidate.expression` to `"PENDING_GENERATION"`. When `_planner_agent` runs on a hypothesis that already has prior experiments (`hyp_exps` is non-empty), it passes `base_expression = current.candidate.expression` (i.e. `"PENDING_GENERATION"`) to `ExperimentPlanner.plan_next_experiment()`. `ExperimentPlanner` attempts to parse and mutate `"PENDING_GENERATION"`, fails AST validation, and throws `ValueError("no catalog-valid fallback expression is available")`. `_planner_agent` catches this exception and sets `status = RunStatus.BLOCKED.value`, permanently halting execution.
- **Python Execution Evidence**:
  Ran test script `.local/test_direct_api.py`:
  ```
  Status: BLOCKED
  Errors: ['no catalog-valid planner intervention available']
  ```
- **Fix Recommendation**:
  Update `_planner_agent` in `src/brain_research/graph/autonomous.py` (around line 2043) to check if `current.candidate.expression` is valid before passing it as `base_expression`:
  ```python
  base_expr = None
  if hyp_exps:
      cand_expr = current.candidate.expression if current.candidate and current.candidate.expression != "PENDING_GENERATION" else None
      last_exp_expr = hyp_exps[-1].candidate.expression if hyp_exps[-1].candidate else None
      base_expr = cand_expr or last_exp_expr
  ```

---

### Finding 2: [HIGH] Research Findings (`current.findings`) Dropped in `hypothesis_agent` Prompt Context

- **Severity**: HIGH
- **File & Line**: `src/brain_research/graph/autonomous.py`, lines 1229, 1370-1430, 1650-1730
- **Code Evidence**:
  - `_hypothesis_agent` (line 1229):
    ```python
    historical_memory_context = (
        "Historical research memory counts: "
        f"findings={len(memory_payload.get('findings', []))}, "
        f"hypotheses={len(memory_payload.get('hypotheses', []))}, "
        f"experiments={len(memory_payload.get('experiments', []))}. "
        "Avoid repeating mechanisms already represented in this memory.
"
    )
    ```
- **Root Cause**: `current.findings` stores structured `ResearchFinding` objects containing conclusions, failure patterns, root cause codes, and recommended next actions from completed backtests. When `_hypothesis_agent` prompts the LLM to formulate or pivot a hypothesis, `current.findings` is completely omitted from system and user prompts. The LLM only receives a scalar count (`findings=N`). Consequently, hypothesis formulation is blind to empirical findings and recommended next actions, breaking context continuity between completed experiments (Nodes 3-4) and hypothesis formulation (Node 5).
- **Fix Recommendation**: Format structured conclusions and recommended next actions from `current.findings` into prompt context:
  ```python
  recent_findings = current.findings[-5:] if current.findings else []
  findings_summary = "
".join([
      f"- Finding ({f.finding_id}): {f.conclusion} | Failure Patterns: {', '.join(f.failure_patterns)} | Next Actions: {', '.join(f.recommended_next_actions)}"
      for f in recent_findings
  ])
  ```

---

### Finding 3: [HIGH] `failure_context` Omitted from `expression_agent` (and LLM Generation Calls)

- **Severity**: HIGH
- **File & Line**: `src/brain_research/graph/autonomous.py`, lines 2122-2732 (`_expression_agent`); `src/brain_research/agents/alpha_agent.py`, line 460; `src/brain_research/application/generation.py`, line 1859
- **Code Evidence**:
  - `_expression_agent` reads `current.reflection_directives`, `current.diagnostic_culprits`, `current.findings`, `current.diagnostic_report`.
  - It NEVER inspects `current.failure_context` or passes `failure_context` into `alpha_agent.generate()` or `generator.generate()`.
- **Root Cause**: `failure_context` (a `FailureContext` object) contains exact quantitative diagnostic lineage (`observed_metrics`, `active_policy_thresholds`, `signed_deltas`, `quality_flags`, `failure_code`). While `_planner_agent` inspects `failure_context`, `_expression_agent` drops it completely. The LLM generator only receives qualitative directives, missing exact metric gaps (e.g., Sharpe deficit of -0.4, turnover overshoot of +15%).
- **Fix Recommendation**: Pass `failure_context=current.failure_context` from `_expression_agent` down to `alpha_agent.generate()` and `generator.generate()`, and inject quantitative signed deltas into prompt context.

---

### Finding 4: [MEDIUM] `load_policy` Omits `evaluation_policy` Synchronization in `GraphState`

- **Severity**: MEDIUM
- **File & Line**: `src/brain_research/graph/workflow.py`, lines 284-307 (`_load_policy`)
- **Code Evidence**:
  - `_load_policy` (lines 299-305):
    ```python
    result.update(
        {
            "policy": policy.model_dump(mode="json"),
            "policy_version": policy.version,
            "status": status,
        }
    )
    ```
- **Root Cause**: `_load_policy` loads `policy` (`PolicySnapshot`), but omits `evaluation_policy` (`EvaluationPolicy`) from its output dictionary. Downstream nodes (`_hypothesis_agent`, `_expression_agent`, `_evaluate`) depend on `current.evaluation_policy` for threshold checking. If `evaluation_policy` is absent in input state, `GraphStateModel` constructs a fallback `EvaluationPolicy(version="evaluation-fixture")`. `load_policy` fails to propagate or validate explicit evaluation policy configurations.
- **Fix Recommendation**: Update `_load_policy` to return `evaluation_policy`:
  ```python
  eval_policy = getattr(current, "evaluation_policy", None) or EvaluationPolicy()
  result.update({
      "policy": policy.model_dump(mode="json"),
      "policy_version": policy.version,
      "evaluation_policy": eval_policy.model_dump(mode="json"),
      "status": status,
  })
  ```

---

### Finding 5: [MEDIUM] Stale Candidate & Evaluation Data Remaining on Hypothesis Pivot (Non-direct_api Mode)

- **Severity**: MEDIUM
- **File & Line**: `src/brain_research/graph/autonomous.py`, lines 1974-2005 (`_hypothesis_agent`)
- **Code Evidence**:
  - In `direct_api` mode, lines 1974-1996 explicitly clear `candidate_queue`, `candidate_batch`, `simulation`, `simulation_batch`, `evaluation`, `submission_request`, `current_experiment` to `None`/`[]`.
  - In standard fixture/browser mode (`adapter_mode != "direct_api"`), `_hypothesis_agent` does NOT reset or clear `simulation`, `evaluation`, `candidate_queue`, or `current_experiment`.
- **Root Cause**: When `_hypothesis_agent` pivots to a new hypothesis in non-direct_api mode, prior `simulation` and `evaluation` records linger in `GraphState`. Downstream nodes between `hypothesis_agent` and `expression_agent` read stale backtest results that do not correspond to the newly created hypothesis.
- **Fix Recommendation**: Apply unified state resetting across all adapter modes when `current_hypothesis` is replaced, resetting `simulation=None`, `evaluation=None`, `submission_request=None`, `current_experiment=None`.

---

### Finding 6: [MEDIUM] Generator Kwargs Fallback Drops v2 Context (Card, Intent Map, Region, Delay, Universe) in `expression_agent`

- **Severity**: MEDIUM
- **File & Line**: `src/brain_research/graph/autonomous.py`, lines 2315-2365 (`_expression_agent`)
- **Code Evidence**:
  - Primary generator call (lines 2280-2310): passes `canonical_hypothesis_card`, `field_intent_map`, `pipeline_v2_mode`, `region`, `delay`, `universe`, `target_keywords`, `target_categories`, `allocation_contract`.
  - Secondary fallback call (lines 2330-2350) and tertiary calls (lines 2355-2365): catch `TypeError` and retry with reduced keyword arguments.
- **Root Cause**: The fallback `generate()` calls strip `canonical_hypothesis_card`, `field_intent_map`, `region`, `delay`, `universe`, `target_keywords`, `target_categories`, and `allocation_contract`. If a custom/mock generator raises `TypeError` due to an unsupported keyword argument, the fallback calls retry without ANY v2 contract context, silently degrading generation to unconstrained legacy mode.
- **Fix Recommendation**: Dynamically inspect generator signature using `inspect.signature` or filter kwargs safely instead of stripping all v2 parameters in fallback calls.

---

### Finding 7: [LOW] Tail Bounding in `state.py` Drops Early Hypotheses and Findings in Long Runs

- **Severity**: LOW
- **File & Line**: `src/brain_research/graph/state.py`, lines 340-365 (`bound_state_dict`), lines 130-135 (`MAX_STATE_HYPOTHESES = 20`, `MAX_STATE_FINDINGS = 20`)
- **Code Evidence**:
  - `bound_state_dict(state)` applies `bound_list(bounded["hypotheses"], MAX_STATE_HYPOTHESES)` and `bound_list(bounded["findings"], MAX_STATE_FINDINGS)`.
  - `bound_list(items, max_items)` returns `items[-max_items:]`.
- **Root Cause**: In long autonomous research runs exceeding 20 hypotheses or 20 findings, `bound_state_dict` truncates the head of `hypotheses` and `findings` lists to prevent checkpoint bloat. Early findings and hypothesis statements are purged from `GraphState`.
- **Fix Recommendation**: Ensure `_persist_memory` flushes all findings and hypotheses into durable `ResearchMemory` before tail bounding occurs.

---

## Verification & Execution Log

All findings were verified via Python execution scripts using the project's native environment (`.venv/bin/python`):

1. **Node 1-7 Pipeline Data Flow Tracing**: `.local/audit_nodes_1_7.py`
2. **State Bounding & Truncation Verification**: `.local/test_bounding.py`
3. **Direct API Candidate & Planner Crash Verification**: `.local/test_direct_api.py` and `.local/test_planner_expr2.py`

---

## Action Plan & Remediation Roadmap

1. **Patch `_planner_agent`** to filter out `"PENDING_GENERATION"` when setting `base_expression`.
2. **Inject `current.findings`** into LLM prompt construction within `_hypothesis_agent`.
3. **Pass `current.failure_context`** from `_expression_agent` down to `alpha_agent.generate()` and prompt builder.
4. **Include `evaluation_policy`** in `_load_policy` state output.
5. **Unify state clearing** on hypothesis formulation in `_hypothesis_agent` for all adapter modes.
6. **Refactor `_expression_agent` kwargs handling** to preserve v2 contract context during generator retries.
