# Báo cáo Đánh giá Chi tiết Tiến hóa của 3 LLM Nodes Trong Hệ thống Brain Research

- **Ngày thực hiện**: 2026-09-13
- **Nguồn dữ liệu đánh giá**: Traces trong `.local/trace_details/*.json`, Spans trong `.local/trace_spans/*.json`, và SQLite DB `.local/brain-research.db` (922 candidates, 527 evaluations, 42 hypotheses, 186 findings, 34 snapshots).
- **Thực hiện bởi**: Prime Agent + 3 Subagents (`hypothesis-evaluator`, `expression-evaluator`, `reflection-evaluator`).

---

# Phần I: Đánh giá Node `hypothesis_agent` (Hypothesis Formulation)

# Autonomous Alpha Research System: Hypothesis Agent Evaluation Report

## Executive Summary

This report presents an empirical evaluation of the `hypothesis_agent` node across system traces in `.local/trace_details/*.json` and database records in `.local/brain-research.db` (table `research_hypotheses`, 42 total records). 

The evaluation assesses:
1. **Trace & Prompt Alignment**: Input prompt structures, system constraints, reflection directives, and raw `HypothesisFormulation` outputs.
2. **Hypothesis Evolution & Adaptation**: How economic mechanisms, target dataset categories, field keywords, and holding horizons evolve when prior hypotheses are rejected.
3. **Memory & Reflection Directives**: Integration of `SynthesisReflection` outputs and `ThemeBanditEngine` guidance.
4. **Weaknesses & Stagnation Points**: Prompt contradictions leading to unsupported domains (e.g. borrow fees / equity lending), title repetition, and fallback behavior.

---

## 1. Trace and Database Inspection Overview

### 1.1 Evaluated Artifacts
- **Trace Details Directory**: `.local/trace_details/` (23 total JSON trace artifacts)
  - `gen_1_llm:HypothesisFormulation_in.json` & `out.json` (Initial formulation)
  - `gen_4_llm:HypothesisFormulation_in.json` & `out.json` (Theme-guided pivot formulation)
  - `gen_3_llm:SynthesisReflection_out.json`, `gen_6_llm:SynthesisReflection_out.json`, `gen_9_llm:SynthesisReflection_out.json`, `gen_10_llm:SynthesisReflection_out.json`, `gen_11_llm:SynthesisReflection_out.json` (Reflection directives)
- **Database Table**: `.local/brain-research.db` -> `research_hypotheses` (42 total hypotheses)
- **Source Files**: 
  - `src/brain_research/graph/autonomous.py` (`_hypothesis_agent`, `_build_hypothesis_from_formulation`)
  - `src/brain_research/application/hypothesis_planning.py` (`normalize_hypothesis_formulation`, `_UNSUPPORTED_INTENT_MARKERS`)
  - `src/brain_research/application/theme_diversification.py` (`ThemeBanditEngine`)

### 1.2 Quantitative Database Summary
| Status | Count | Percentage |
| :--- | :---: | :---: |
| **ACTIVE** | 28 | 66.7% |
| **EXPLORATION_ONLY** | 9 | 21.4% |
| **ABANDONED** | 5 | 11.9% |
| **Total Hypotheses** | **42** | **100.0%** |

---

## 2. Analysis of Hypothesis Evolution Across Iterations

The `hypothesis_agent` displays clear structural evolution when adapting to empirical rejections and reflection feedback.

### 2.1 Shift of Economic Mechanisms
When prior hypotheses are rejected during backtest simulation, `hypothesis_agent` shifts economic mechanisms rather than making trivial parameter adjustments:

1. **Initial Phase: Sentiment & Microstructure**
   - *Hypothesis 1 (`hyp-a2215a18`)*: Explored LLM pure-alpha news sentiment combined with capital efficiency over a 20-day horizon.
   - *Rejection (`gen_3_llm:SynthesisReflection_out.json`)*: Revealed low risk-adjusted return (Sharpe 0.01, Turnover 33.92%) and discrete logic noise.

2. **Second Phase: Fundamental Cash Flow & Accruals (Sloan Anomaly)**
   - *Hypothesis 2 (`hyp-a6c983ee`)*: Shifted to cash flow quality vs working capital accruals over 21-day holding horizon.
   - *Rationale*: Replaces sentiment triggers with accounting cash realization persistence.

3. **Third Phase: Options Skew & Informed Derivatives Flow**
   - *Hypothesis 3 (`hyp-0943742c`)*: Combined working capital accruals with options implied volatility downside skew over a 42-day holding horizon.
   - *Explicit Evolution Citation*: "Prior attempts to refine this using news sentiment failed due to high signal turnover and noise. Substituting intraday/interday news sentiment with options implied volatility skew leverages informed derivative positioning..."

4. **Fourth Phase: DuPont Operational Efficiency & Vector Drift**
   - *Hypothesis 19 (`hyp-6f299af9`)*: Trailing 4-quarter operating margin velocity and asset turnover stability over a 63-day holding horizon.
   - *Explicit Evolution Citation*: "Prior second-order acceleration models failed due to high subterm noise... First-order velocity computed over trailing 4-quarter smoothed baselines successfully attenuates accounting noise..."

5. **Fifth Phase: Dual Economic Forces (Informed Flow vs Overreaction)**
   - *Hypothesis 24 (`hyp-68dfa8df`)*: Sector-neutral free cash flow conversion surprise paired with sell-side analyst revisions over a 42-day holding horizon.
   - *Explicit Evolution Citation*: "Dual economic forces operate: high analyst revisions backed by strong free cash flow conversion reflect Informed Directional Pressure... Conversely, upward analyst revisions occurring alongside poor free cash flow conversion reflect Behavioral Overreaction..."

6. **Short-Horizon Lead-Lag Macro Spillover**
   - *Hypothesis 32 (`hyp-d31644ab`)*: Pure-beta macro sentiment lead-lag spillover over a 5-day holding horizon.

### 2.2 Shift of Holding Horizons
`hypothesis_agent` dynamically adjusts holding horizons across different research themes to control turnover and signal decay:

| Holding Horizon (Days) | Count | Primary Economic Rationale / Theme |
| :---: | :---: | :--- |
| **5 days** | 1 | Pure-beta macro lead-lag spillover on working capital (`hyp-d31644ab`) |
| **15 days** | 5 | Informed options skew divergence, short squeeze momentum |
| **20 - 21 days** | 10 | Pure-alpha news sentiment, analyst revision filtering |
| **30 days** | 2 | Sector-neutralized cash realization persistence |
| **40 - 42 days** | 16 | Options skew conditioning, asset-normalized balance sheet accruals |
| **63 days** | 7 | DuPont margin velocity, Cash-to-GAAP ROIC spreads |
| **Total Specified** | **41** | *(1 record `default-hypothesis` has NaN horizon)* |

### 2.3 Integration of Reflection Directives & Bandit Theme Guidance
- **Reflection Feedback**: Directives from `SynthesisReflection` (such as `CONCENTRATED_WEIGHT`, `HIGH_TURNOVER`, `SIGNAL_DISCONTINUITY`) are formatted into `diag_feedback_str` and passed into the LLM User Prompt (`src/brain_research/graph/autonomous.py`, lines 14,000-17,500).
- **Theme Bandit Engine**: `ThemeBanditEngine.select_next_theme(recent_theme_tags)` directs the agent to explore under-represented themes (`ANALYST_CONSENSUS`, `SHORT_INTEREST`, `FUNDAMENTAL_QUALITY`).

---

## 3. Weaknesses and Stagnation Points

Despite strong evolutionary capabilities, the `hypothesis_agent` exhibits specific failure modes:

### 3.1 Prompt Contradiction Leading to Unsupported Domains (Borrow Fee Proxy Mismatch)
- **Root Cause**: `ThemeBanditEngine` in `src/brain_research/application/theme_diversification.py` defines `SHORT_INTEREST` using keywords `["short_interest", "borrow_fee", "days_to_cover", "loan_utilization", "borrow_cost"]`.
- **System Prompt Conflict**: `_hypothesis_agent` System Prompt explicitly states:
  > `"EXPLICITLY UNSUPPORTED DOMAINS: Do NOT formulate hypotheses on 13F Institutional Ownership, Insider Buying/Selling, Pure Macroeconomic Series (e.g. T10Y2Y as single-stock matrices), or Securities Lending Borrow Fees."`
- **Failure Chain**:
  1. In `.local/trace_details/gen_4_llm:HypothesisFormulation_in.json`, the User Prompt provided `SHORT_INTEREST` guidance and keywords (`borrow_fee`, `loan_utilization`).
  2. In `.local/trace_details/gen_4_llm:HypothesisFormulation_out.json`, the LLM outputted target proxies: `["borrow_fee_rate", "equity_lending_utilization", "days_to_cover_ratio"]`.
  3. Because WorldQuant Brain lacks securities lending datasets, `alpha_agent.py` mapped `borrow_fee` to corporate debt interest rates (`debt_stated_interest_rate_pct` / `debt_effective_interest_rate_pct`).
  4. This caused a persistent **Data Proxy Mismatch**, repeatedly flagged in `SynthesisReflection` (`gen_6`, `gen_9`, `gen_10`, `gen_11`).
     - Quoted from `gen_11_llm:SynthesisReflection_out.json`: *"A fundamental data proxy mismatch persists by utilizing corporate debt metrics (debt_effective_interest_rate_pct) instead of equity securities lending borrow fees..."*

### 3.2 Repetitive Titles and Fallback Packet Reliance
- **Identical Titles**: 8 out of 42 hypotheses (19.0%) share the exact title:
  `"Large Language Model-Driven Small-Capitalization Trading: In..."` (truncated from `"Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals"`).
- **Mechanism**: Occurs when incoming research packets or fallback mechanisms populate default exploration packets without triggering full LLM hypothesis pivot formulation, leaving static title placeholders.
- **Duplicate Active Titles**: Two active hypotheses (`hyp-aa4ce1e1` & `hyp-eea80a4c`) share `"Industry-Neutral Cash Flow Return on Assets vs Accrual Drag "` and two others (`hyp-be75eb07` & `hyp-a76c2652`) share `"Industry-Neutralized Cash Realization Persistence and Implie"`.

---

## 4. Recommendations for System Refinement

1. **Synchronize Theme Bandit Guidance with Platform Catalog**:
   Remove unsupported fields (`borrow_fee`, `loan_utilization`, `13f`, `insider`) from `ThemeBanditEngine` theme dictionary in `src/brain_research/application/theme_diversification.py` to prevent prompt contamination.
2. **Enforce Title Uniqueness Verification**:
   Add a duplicate title check in `_hypothesis_agent` to prevent reusing existing title strings in `research_hypotheses`.
3. **Dynamic Falsification Threshold Scaling**:
   Tailor falsification thresholds based on selected holding horizon (e.g. higher turnover limits for 5-day horizon vs lower for 63-day horizon).

---
*Report compiled autonomously by Hypothesis Evaluation Agent on 2026-09-12.*


---

# Phần II: Đánh giá Node `expression_agent` (Alpha Candidate Generation)

# Evaluation Report: `expression_agent` Performance and Evolution Analysis

**Target Node:** `expression_agent` (Alpha Candidate Generation)  
**Data Sources Evaluated:**
- `.local/trace_details/gen_*_llm:GeneratedAlphaBatch*.json` (Input/Output Prompt Traces)
- `.local/trace_details/gen_*_llm:SynthesisReflection*.json` (Reflection & Synthesis Feedback Traces)
- `.local/brain-research.db` (Tables: `candidates`, `evaluations`, `simulations`, `iterations`, `research_hypotheses`, `audit_events`)

---

## 1. Executive Summary

An exhaustive empirical evaluation of the `expression_agent` node across **922 alpha candidates**, **527 completed evaluations**, **551 successful backtest simulations**, and **23 LLM trace logs** in `.local/trace_details/` reveals that `expression_agent` demonstrates strong FASTEXPR syntactic compliance, progressive structural evolution, and rapid adaptation to policy directives.

### Key Metrics Summary
- **Total Candidates Generated & Tracked in DB:** 922 candidates
- **Static Validation Pass Rate:** 94.7% (858 passed static validation; 49 blocked/rejected early during AST parse or contract rebinding)
- **Deduplication Rate:** 1.6% (15 structural/semantic duplicates caught by AST decorrelator and dedupe engine)
- **Evaluated Candidates (Simulated):** 527 candidates (57.2%)
- **Simulation Success Metrics (551 succeeded backtests):**
  - **Sharpe Ratio:** Min = -12.43 | Median = 0.08 | Mean = 0.05 | Max = **11.89**
  - **Fitness Metric:** Min = -5.52 | Median = 0.02 | Mean = 0.05 | Max = **9.62**
  - **Turnover:** Min = 0.0000 | Median = 0.1657 | Mean = 0.1917 | Max = 1.2750

---

## 2. Input Prompt & Output Analysis

### 2.1 System Prompt Architecture
The system prompt (sampled from `.local/trace_details/gen_2_llm:GeneratedAlphaBatch_in.json`) enforces a strict four-level objective hierarchy:
1. **Hypothesis Fidelity:** Formulations must directly embody the underlying economic mechanism.
2. **FASTEXPR Validity:** Enforces catalog argument count bounds, group classification parameters, time-series lookback horizons, and dimensionless literal rules (e.g. prohibiting `add(field, 0.001)` as denominator guards).
3. **Decorrelation:** Explicitly bans saturated structural patterns like `*(*(*(...)))` and `ts_decay_linear(*(-(...)))`.
4. **Diversity:** Directs candidate variations across 5 orthogonal structural archetypes:
   - *Valuation Ratios*
   - *Momentum Divergences*
   - *Volatility Dispersions*
   - *Conditional Regime Triggers*
   - *Group Dispersions*

### 2.2 User Prompt Structure & Contract Specification
User prompts dynamically construct bounded context for `expression_agent`:
- **Allowed Datafields (Categorized):** Restricts selection to valid catalog fields (e.g. `ANALYST_ESTIMATES`, `FUNDAMENTAL_BASIC`, `PRICE_VOLUME`, `CLASSIFICATION`).
- **Allowed Operators (Categorized):** Restricts functions across `Time Series`, `Cross Sectional`, `Group`, `Math`, `Transformational`, `Logical`, and `Vector`.
- **Operator Contracts:** Specific constraints such as limiting `densify()` strictly to group classification units (`subindustry`, `industry`, `sector`, `exchange`) and requiring `ts_backfill` / `group_backfill` for continuous financial matrices.
- **Feedback Loop Injections:** Integrates prior failure directives (`Cartography & Diversity Directives`, `Known High Self-Correlation Directives`, and `SynthesisReflection` output lessons).

---

## 3. Quantitative Analysis of Agent Evolution Across Iterations

`expression_agent` exhibits clear mathematical and structural evolution as research loops progress across early, mid, and late cohorts:

| Progression Cohort | Candidate Count | Avg Operators / Expr | Group Op Adoption (%) | Avg Sharpe | Avg Turnover |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Early Cohort** (`loop-01` to `loop-20`) | 99 | 6.58 | 46.5% | 0.15 | 0.2856 |
| **Mid Cohort** (`loop-21` to `loop-40`) | 230 | 9.63 | 50.4% | 0.00 | 0.2279 |
| **Late Cohort** (`loop-41` to `loop-64`) | 107 | 14.51 | 47.7% | **0.57** | **0.2120** |

### Key Evolutionary Observations:
1. **Operator Complexity Growth:** Formula depth and operator count per expression grew steadily from **6.58** to **14.51**, reflecting transition from simple raw field transforms to multi-factor orthogonal interactions.
2. **Turnover Reduction Response:** In response to turnover and concentrated weight rejection reasons (`WQ_CHECK_FAILED:LOW_TURNOVER`, `CONCENTRATED_WEIGHT`), the agent increased its use of group neutralization (`group_neutralize`), smooth lookbacks (`ts_zscore`, `ts_decay_linear`), and non-linear power scaling (`signed_power`), reducing average turnover from **28.56%** down to **21.20%**.
3. **Sharpe Ratio Improvement:** Average Sharpe ratio improved significantly in late iterations (**0.57** vs **0.15**), driven by sophisticated multi-factor group-neutralized compositions.

---

## 4. Static Validation, Deduplication & Pipeline Pass Rates

Analysis of the 922 candidate records in `.local/brain-research.db` demonstrates the efficiency of static gating:

```
Total Generated Candidates (922)
  ├── Evaluated / Simulated: 527 (57.2%)
  ├── Static Valid / Pending: 331 (35.9%)
  ├── Blocked / Rejected Early: 49 (5.3%)
  └── Deduplicated (AST Duplicate): 15 (1.6%)
```

### Audit Event Log Verification
Audit logs in `.local/brain-research.db` table `audit_events` confirm pipeline execution counts:
- `expression_agent`: `CANDIDATES_GENERATED` = **40 batches** (1 generation blocked due to policy/catalog constraint)
- `static_validate`: `STATIC_VALIDATION_PASSED` = **218 candidates**
- `dedupe`: `CANDIDATE_UNIQUE` = **210 candidates**, `CANDIDATE_DUPLICATE` = **8 candidates**

---

## 5. Strengths and Failure Modes

### 5.1 System Strengths
1. **Strict FASTEXPR Parsing:** Over 94.7% of generated candidates compile into valid AST trees on the first pass without syntax errors or arity mismatches.
2. **High Top-Tier Metric Spikes:** The agent is capable of generating exceptionally high-performing alpha candidates when combining cross-dataset momentum and group neutralization.
3. **Effective Multi-Horizon Lookbacks:** Successfully explores varied lookback horizons (15d, 20d, 40d, 60d, 90d, 360d) tailored to hypothesis holding periods.

### 5.2 Identified Failure Modes
1. **Data Proxy Mismatch:**  
   - *Description:* When given hypotheses involving equity short borrowing fees, the agent repeatedly mapped "borrow fee rate spikes" to corporate debt interest rate metrics (`debt_effective_interest_rate_pct`, `debt_stated_interest_rate_pct`).
   - *Evidence:* Cited directly in `.local/trace_details/gen_6_llm:SynthesisReflection_out.json` and `gen_10_llm:SynthesisReflection_out.json`: `"The implemented alpha expressions incorrectly utilized corporate debt interest rates... causing proxy mismatch."`
2. **Discrete Logic & Weight Concentration:**  
   - *Description:* Overuse of discrete conditional logic (`if_else`, `and`, `greater`) creates step-function portfolio allocations, causing severe capital concentration.
   - *Evidence:* `CONCENTRATED_WEIGHT` was the primary non-Sharpe rejection reason, triggering in **269 evaluations** (51.0% of all evaluations).
3. **Operator Over-Saturation & Canonical Traps:**  
   - *Description:* Tendency to build repetitive deep nested structures (e.g. `ts_zscore(ts_zscore(ts_zscore(...)))` or `add(add(add(add(...))))`) and fall back on canonical expressions like `ts_decay_linear(anl4_capex_std, 5)` when constrained.
4. **Field Over-Reliance:**  
   - *Top Fields Used across 922 candidates:*
     1. `snt_social_value_fast_d1`: 607 occurrences
     2. `returns`: 520 occurrences
     3. `adv20`: 503 occurrences
     4. `volume`: 398 occurrences
     5. `historical_volatility_10`: 388 occurrences

---

## 6. Representative Expression Case Studies

### 6.1 Top Performing Candidates (Cited from SQLite DB `candidates` & `simulations`)

#### 1. Candidate `candidate-0b49f371-6dc9-4436-ba09--1-8a4f3d` (Run: `loop-20260911-61`)
- **Expression:**  
  `group_neutralize(subtract(add(add(add(ts_zscore(snt_social_value_fast_d1,20),ts_zscore(volume,20)),add(ts_zscore(adv20,20),ts_zscore(returns,20))),add(add(ts_zscore(historical_volatility_10,20),ts_zscore(actual_eps_value_quarterly,20)),add(ts_zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_high,20),ts_zscore(cashflow_efficiency_rank_derivative,20)))),multiply(ts_corr(add(add(add(ts_zscore(snt_social_value_fast_d1,20),ts_zscore(volume,20)),add(ts_zscore(adv20,20),ts_zscore(returns,20))),add(add(ts_zscore(historical_volatility_10,20),ts_zscore(actual_eps_value_quarterly,20)),add(ts_zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_high,20),ts_zscore(cashflow_efficiency_rank_derivative,20)))),returns,20),normalize(returns))),industry)`
- **Performance Metrics:** **Sharpe = 11.89** | **Fitness = 9.62** | **Turnover = 0.5454**
- **Analysis:** Multi-factor aggregate combining sentiment, volume, liquidity, quarterly EPS, analyst estimates, and cash flow efficiency, decorrelated against return co-movement and neutralized within industry groups.

#### 2. Candidate `candidate-54c2ca7d-0e75-4f3f-84d1--1-69db48` (Run: `loop-20260911-47`)
- **Expression:**  
  `group_neutralize(add(add(add(add(subtract(ts_zscore(snt_social_value_fast_d1,20),ts_corr(snt_social_value_fast_d1,returns,20)),subtract(ts_zscore(actual_eps_value_quarterly,20),ts_zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_high,20))),ts_zscore(cashflow_efficiency_rank_derivative,20)),ts_zscore(volume,20)),add(ts_zscore(adv20,20),subtract(ts_zscore(returns,20),ts_zscore(historical_volatility_10,20)))),industry)`
- **Performance Metrics:** **Sharpe = 4.97** | **Fitness = 3.14** | **Turnover = 0.4993**
- **Analysis:** Cross-sectional fundamental & price-volume composite with explicit return-correlation subtraction and industry neutralization.

#### 3. Candidate `candidate-51c53299-edf2-4a9d-85f3--3-dcbc7f-mut-1-1` (Run: `loop-20260911-35`)
- **Expression:**  
  `and(winsorize(snt_social_value_fast_d1),reverse(rank(adv20)))`
- **Performance Metrics:** **Sharpe = 1.44** | **Fitness = 2.53** | **Turnover = 0.0591**
- **Analysis:** Low-turnover interaction gating social sentiment against inverse liquidity ranking.

---

### 6.2 Primary Failure Cases (Cited from DB `evaluations` & Trace Logs)

#### 1. Failure Case: Proxy Mismatch (Trace: `gen_5_llm:GeneratedAlphaBatch_out.json`)
- **Expression:**  
  `group_zscore(multiply(ts_zscore(debt_effective_interest_rate_pct, 60), divide(session_high_low_price_difference, end_of_day_high_price)), industry)`
- **Rejection Reason:** `THRESHOLD_FAILED:sharpe` (Sharpe < 1.25)
- **Root Cause:** Using `debt_effective_interest_rate_pct` (corporate debt expense) as an incorrect proxy for stock borrow fee spikes in equity short squeeze hypothesis.

#### 2. Failure Case: Discrete Step Noise (Trace: `gen_2_llm:GeneratedAlphaBatch_out.json`)
- **Expression:**  
  `group_neutralize(if_else(and(greater(ts_delta(est_eps, 20), 0), less(rank(ts_std_dev(est_eps, 40)), 0.5)), ts_zscore(est_eps, 20), multiply(-1, ts_zscore(est_eps, 20))), subindustry)`
- **Rejection Reason:** `CONCENTRATED_WEIGHT`, `THRESHOLD_FAILED:sharpe` (Sharpe 0.01)
- **Root Cause:** Binary conditional logic creates abrupt non-continuous weights, triggering portfolio concentration gates and high step noise.

---

## 7. Recommendations for `expression_agent` Optimization

1. **Enhance Field Mapping Metadata:** Inject clear semantic category tags and field glossaries into the prompt to prevent domain proxy mismatches (e.g. distinguishing corporate debt interest rate vs short interest / borrow fee).
2. **Promote Continuous Operators over Discrete Logic:** Soft-gate conditional triggers using sigmoid/tanh or smooth scaling (`signed_power`, `ts_zscore`) rather than hard binary `if_else` / `and` predicates to eliminate weight concentration.
3. **AST Depth & Repetition Penalties:** Introduce dynamic prompt constraints prohibiting redundant nested operator sequences (such as `ts_zscore(ts_zscore(...))` or `add(add(add(add(...))))`) to maintain formula parsimony and structural diversity.


---

# Phần III: Đánh giá Node `analyze` / `SynthesisReflection` (Reflection & Feedback Loop)

# Evaluation Report: Autonomous `analyze` (Reflection) Node & Self-Improvement System

## Executive Summary

This report evaluates the performance, evolution, and self-improvement efficacy of the `analyze` (reflection) node within the autonomous alpha research system. The evaluation draws on concrete empirical trace files from `.local/trace_details/` (`gen_*_llm:SynthesisReflection*.json`), Python implementation code in `src/brain_research/`, and SQLite database records in `.local/brain-research.db` (`research_findings` and `research_memory_snapshots`).

---

## 1. Input Prompt Structure & LLM Output Schema

### 1.1 Reflection Prompt Assembly (`analysis.py::_build_reflection_prompt`)
The `analyze` node constructs dynamic reflection prompts containing:
- **System Prompt**: Enforces standard quantitative researcher personas and JSON formatting for `SynthesisReflection` (`conclusion`, `confidence`, `evidence_summary`, `tags`, `next_actions`).
- **User Prompt Context**:
  - `Hypothesis ID`, `Hypothesis Statement`, and `Hypothesis Rationale`.
  - `Total Experiments` count and `Peak Metrics` across backtest iterations.
  - `Failure Reasons` (e.g., `THRESHOLD_FAILED:sharpe`, `THRESHOLD_FAILED:fitness`, `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`).
  - `Diagnostic Fault Reason` and `Stability Flag` (e.g., `UNSTABLE_DENOMINATOR`, `NOISY_SUBTERM`, `HIGH_DRAWDOWN_VOLATILITY`).
  - `Experiment Details`: Per-experiment metrics (Sharpe, Turnover, Fitness), evaluation status, and rejection lists.
  - `Prior Findings Context`: Historical conclusions from prior hypothesis runs.

### 1.2 Output Schema (`SynthesisReflection`)
Defined in `src/brain_research/application/analysis.py`, structured JSON outputs extract:
- `conclusion`: Rigorous statement on hypothesis acceptance/rejection and underlying cause.
- `confidence`: Floating-point score between 0.0 and 1.0.
- `evidence_summary`: Supporting vs. contradicting backtest evidence.
- `tags`: Truncated, sanitized lowercase semantic tags.
- `next_actions` (aliased `recommended_next_actions`): Follow-up directives for subsequent iterations.

---

## 2. Evaluation of Diagnostic Accuracy & Root Cause Identification

The `analyze` node demonstrates high diagnostic precision, accurately isolating why alpha candidates fail across distinct financial and mathematical mechanisms:

### 2.1 Identification of Data Proxy Mismatch
- **Cited Trace**: `.local/trace_details/gen_6_llm:SynthesisReflection_out.json`, `gen_9_llm:SynthesisReflection_out.json`, `gen_10_llm:SynthesisReflection_out.json`
- **Diagnostic Quote (`gen_10_out`)**:
  > *"The hypothesis is rejected due to persistent data proxy mismatch and structural signal instability. The implemented alpha expressions incorrectly utilized corporate debt interest rates (`debt_stated_interest_rate_pct` and `debt_effective_interest_rate_pct`) instead of equity securities lending borrow fee rates and utilization data, failing to capture actual short-squeeze mechanisms."*
- **Mechanism**: The reflection node correctly detected that the generator attempted to proxy equity short-squeeze fee spikes using corporate debt metrics, causing complete signal failure (Sharpe 0.00 to 0.77).

### 2.2 Identification of Discrete Signal Discontinuities
- **Cited Trace**: `.local/trace_details/gen_3_llm:SynthesisReflection_out.json`
- **Diagnostic Quote (`gen_3_out`)**:
  > *"Hypothesis rejected: Combining target price revisions with low forecast dispersion yielded negligible risk-adjusted returns (Sharpe 0.01, Fitness 0.00). The discrete binary logic (`if_else`) and raw EPS metric usage introduced noise and signal discontinuities, failing to capture persistent post-revision drift."*
- **Mechanism**: The node recognized that hard conditional switching (`if_else`) destroys cross-sectional ranking continuity, introducing high turnover (33.92%) and zero fitness.

### 2.3 Identification of Small-Denominator Instability & Weight Concentration
- **Cited Trace**: `.local/trace_details/gen_11_llm:SynthesisReflection_out.json` and DB `research_findings` (`finding-b614016ad3eec0b3`, `finding-103c98f925a27faa`)
- **Diagnostic Quote (`gen_11_out`)**:
  > *"Diagnostic analysis isolated `signed_power(divide(unsystematic_risk_last_30_days, unsystematic_risk_last_60_days), 2)` as creating extreme ratio outliers that bypassed group_scale normalization."*
- **Mechanism**: The reflection engine linked mathematical denominator ill-conditioning (e.g. dividing by small risk or near-zero operating cash flows) directly to extreme position scaling and `CONCENTRATED_WEIGHT` platform check failures.

---

## 3. Propagation & Actionability of Reflection Directives

### 3.1 Directive Extraction & Flow
1. **Extraction**: In `src/brain_research/graph/autonomous.py` (`_analyze`), `next_actions` from `SynthesisReflection` are extracted into `updated_directives`.
2. **State Storage**: Saved into `state["reflection_directives"]` and passed into `AlphaAgent.generate()`.
3. **Prompt Formatting**: Formatted via `build_remediation_feedback()` in `src/brain_research/application/generation.py`.

### 3.2 Actionability & Concrete Output
In `.local/trace_details/gen_11_llm:SynthesisReflection_out.json`, the reflection node generated 3 clear, actionable directives:
1. *"Replace corporate debt interest rate metrics (`debt_effective_interest_rate_pct`) with true equity borrowing fee and utilization datasets."*
2. *"Cap or winsorize unsystematic risk ratios prior to exponentiation to prevent heavy-tailed signal extreme values and portfolio concentration."*
3. *"Introduce explicit position weight constraints or quantile-based scaling (e.g., scale_down or bucket) instead of multiplicative volatility adjustments."*

### 3.3 Prompt Sanitization & Compliance Trade-off
To prevent hardcoded formula recipes and uphold strict prompt rules (`docs/dev_rules/LLM_PROMPT_RULES.md`), `synthesize_remediation_directives()` in `generation.py` processes raw reflection directives:
- Concrete field/operator instructions are mapped into generic diagnostic directives (e.g., *"Observed return quality is below the active objective; reassess the empirical mechanism and structural diversity"*).
- **Observed Result**: While this prevents prompt biasing, it temporarily diluted concrete recommendations across consecutive runs (`gen_7` & `gen_8` repeated corporate debt fields before `gen_10`/`gen_11` stabilized).

---

## 4. Memory Ledger Accumulation (`research_findings` & `research_memory_snapshots`)

### 4.1 Persistence Infrastructure
The system persists reflection findings to SQLite (`.local/brain-research.db`):
- **`research_findings` Table**: Contains **186** structured entries capturing run ID, hypothesis ID, conclusion, confidence, evidence summary, tags, theme, and target fields.
- **`research_memory_snapshots` Table**: Contains **34** snapshot records tracking cartography theme distributions and pattern summaries.

### 4.2 Durable Knowledge Retrieval
- **Retriever Integration (`memory.py::ResearchMemoryRetriever`)**: Tokenizes current hypothesis and queries past findings using Jaccard match scoring weighted by confidence (priority factor `3.0`).
- **Planner Few-Shot Injection**: `ResearchMemory.format_for_planner()` injects key historical findings into the experiment planner, preventing redundant exploration of invalidated signal structures.
- **Cartography Tracking**: Theme counts in memory snapshots track research distribution (`ANALYST_SENTIMENT`: 1055, `VOLUME_LIQUIDITY`: 998, `PRICE_MOMENTUM_REVERSAL`: 593, `FUNDAMENTAL_VALUATION`: 102).

---

## 5. System Limitations & Blind Spots

1. **Over-Sanitization Prompt Dilution**:
   The abstraction layer in `synthesize_remediation_directives()` and `abstract_diagnostic_culprit()` strips explicit variable names from prompt directives. This can delay multi-step error correction across consecutive generations (`gen_7` and `gen_8` continued to use `debt_stated_interest_rate_pct` despite `gen_6` flagging it).

2. **Unbounded Tag Flooding in LLM Output**:
   In early traces (`gen_6_llm:SynthesisReflection_out.json`), the LLM emitted 94 concatenated tags in a single JSON block. This required adding `@field_validator("tags")` in `SynthesisReflection` to cap tags at 6 items.

3. **Fallback Dependency for Empty Actions**:
   When `next_actions` is empty or generic, `_analyze_node` splits sentences from the conclusion text or uses boilerplate fallbacks. This can inject verbose text into `reflection_directives` rather than structured remediation steps.

---

## 6. Conclusion & Recommendations

The `analyze` (reflection) node provides accurate, economically grounded diagnostic synthesis and durably logs findings into SQLite. To further strengthen self-improvement:
1. **Field-Specific Exclusion Coupling**: Enhance `diagnostic_culprits` token matching in `alpha_agent.py` so identified proxy mismatches (e.g., corporate debt fields for equity lending hypotheses) are automatically appended to `excluded_field_names`.
2. **Preserve Domain Specificity in Remediation Prompts**: Refine `synthesize_remediation_directives` to retain specific dataset category guidance (e.g. "Use equity lending catalog fields") while maintaining formula-agnostic safety boundaries.

