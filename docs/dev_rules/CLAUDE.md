# CLAUDE.md

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

## 5. Docs-First, Delegated Implementation, and Evidence

For any change that is not a trivial single-file change with no contract,
architectural, security, or operational impact (for example: a feature,
cross-module change, data/schema change, behavior change affecting existing
contracts, refactor across files, security/safety change, or an
architectural/operational decision), the agent MUST follow this order. If the
change is substantial documentation-only work, delegation may target independent
content review, convention compliance, or source verification instead of code
implementation.

1. **Write the document first.** Create or update the appropriate Vietnamese
   document under `docs/` before changing implementation code. Use a plan/spec/PRD
   for implementation scope and acceptance criteria; use a decision record under
   `docs/decisions/<id>-<kebab-case-slug>.md` for an architectural or operational decision, including the
   required `docs/decisions/README.md` timeline table row. The document MUST state
   scope, assumptions, dependencies, acceptance criteria, risks, and rollback or
   stop conditions. The prerequisite document MUST exist and satisfy
   `docs/dev_rules/AI_DOCUMENT_RULES.md` before implementation or delegation
   begins. Do not proceed to the next gate when this prerequisite is missing.
2. **Delegate implementation.** After the document exists, create one or more
   focused subagents to implement the work. Match the number of subagents to the
   feature size: one for a bounded change, multiple for independent vertical
   slices or parallel research/review. Give each subagent an explicit scope,
   contract, files or modules, tests, and handoff evidence. Do not delegate
   overlapping write scopes without coordination.
3. **Audit before concluding.** After implementation, run an independent audit
   against the document, diff, tests, security boundaries, and acceptance
   criteria. The audit MUST be performed by a different agent/person or an
   explicitly fresh review context; self-review by the implementation author
   alone does not satisfy this gate. Resolve or explicitly report every finding
   before declaring completion. Do not conclude while this audit or its finding
   disposition is missing.
4. **Conclude with concrete evidence.** Final conclusions MUST cite observable
   evidence: exact file paths and relevant lines or diff summary, commands run,
   exit codes, test counts/results, lint/type-check output, and any known
   limitations. Do not use unsupported qualitative claims such as “works”,
   “safe”, “complete”, or “high quality” without the corresponding evidence.
   Distinguish verified facts, assumptions, and unresolved issues.

For trivial single-file changes with no contract, architectural, security, or
operational impact, the agent may skip the separate planning document and
subagent delegation, but MUST still define a check and report concrete evidence.

### Scripts Management (Reusable vs Ad-hoc)

- **Reusable CLI scripts**: When writing scripts or utilities intended for repeated use (maintenance, data fetching, audits, batch operations), place them inside `scripts/` and register them in `scripts/index.md` with their arguments, usage, and a short description.
- **Ad-hoc / temporary scripts**: When writing quick throwaway scripts (probes, inspection helpers, single-use migration/eval thunks), place them inside `.local/`.
- Once execution finishes in that chat turn and an ad-hoc script is confirmed no longer needed, delete/clean it up immediately so it does not clutter the repository.

### Required handoff record

For every non-trivial change, the final response MUST identify (and the
relevant plan/report SHOULD preserve as a reviewable repository artifact):

- the document path created or updated before implementation;
- each subagent's scope and resulting files/tests;
- the audit performed and findings disposition; and
- the evidence bundle: commands, exit codes, and concrete outputs.

## 6. LLM Prompt Architecture: English Standard, Zero Sample Bias, and Generic Creative Freedom

All LLM prompts across the system must strictly adhere to `docs/dev_rules/LLM_PROMPT_RULES.md`:

- **100% Pure Standard English**: All system prompts, user prompts, context compiler assemblies, hypothesis generation contexts, diagnostic cues, and reflection/remediation directives must be written strictly in standard technical English. Vietnamese is strictly reserved for human-facing surfaces (`docs/`, UI dashboard, CLI developer logs).
- **Zero Sample Alpha Hardcoding / No Prompt Priming**: Never hardcode sample alpha expressions, formula examples (e.g. `rank(...)`, `add(abs(x), 0.001)`, `rank(volume)`), or prescriptive formula templates into prompts. Never inject raw paper formula patterns into prompts or prioritize them over LLM generation.
- **Generic & Creative Exploration**: Keep prompts generic. Supply foundational primitives (FASTEXPR grammar, catalog operators and signatures, dynamically retrieved fields with metadata, economic intuition, policy constraints) without dictating structural archetypes or formula recipes. Allow the LLM full freedom to innovate and explore novel alpha spaces.
- **Dynamic Policy & Dynamic Catalog**: Never hardcode magic threshold numbers (Sharpe, turnover, fitness) or static field lists (`CORE_PROMPT_FIELDS`). All thresholds and fields must be dynamically resolved from the active `EvaluationPolicy` and `BrainCatalog`.
- **Objective Diagnostic Feedback**: When simulation fails, report objective quantitative metrics and trade-offs; never prescribe specific operators or formula fixes.

## 7. Definition of Successful Submitted Alpha (Live WQ Brain Submission Standard)

When the user requests to successfully create/submit an alpha ("tạo thành công submitted alpha", "nộp alpha thành công"):
- **Real Platform Submission & API Confirmation Required**: A local mock, unit test simulation, or fixture test pass is NEVER considered a completed submission. The alpha MUST be submitted successfully through the WorldQuant Brain Direct API / platform.
- **Authoritative Status on WQ Brain**: Success is ONLY established after confirming that the alpha has been received by WorldQuant Brain and is officially listed in the Out-of-Sample (OS) tracking state on `https://platform.worldquantbrain.com/alphas/submitted` (or verified via live API probe with a valid external WorldQuant alpha ID).
- **Strict Distinction between Simulation vs Real Submission**: Explicitly distinguish between local unit/integration simulation (`SIMULATED`) and live production submission (`REAL`). Never state or imply that an alpha has been submitted to WorldQuant unless real platform API evidence exists.

## 8. Objective, Full-Spectrum Metrics Reporting (Anti-Hyperbole & No Cherry-Picking Standard)

When discussing, reporting, or auditing research runs, iterations, and simulated alpha candidates:
- **Full Spectrum Metrics Required**: The agent MUST report the complete, unvarnished quantitative truth across ALL relevant metrics and checks (`Sharpe`, `Fitness`, `Turnover`, `Returns`, `Drawdown`, `Margin`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `UNITS`, `SELF_CORRELATION`). Never cherry-pick 1 or 2 high numbers (e.g. citing only a high Sharpe) while glossing over failing checks.
- **Anti-Hyperbole & Strict Honesty**: Never praise or describe an alpha as "successful", "ready", "elite", or "top-tier" if it fails any platform checks (such as `CONCENTRATED_WEIGHT`, `LOW_FITNESS`, or `HIGH_TURNOVER`). Clearly label candidates that fail checks as non-submittable / needing remediation.
- **Population-Level Failure Transparency**: Explicitly report aggregate failure distributions across the simulation population (e.g., % of simulations failing `LOW_FITNESS`, % failing `CONCENTRATED_WEIGHT`, % with `UNITS` warnings) to give an accurate diagnosis of pipeline health.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
