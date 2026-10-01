# Database and Langfuse/Checkpoint Traces Audit Report

**Date**: 2026-09-12  
**Target Project**: Autonomous Alpha Research Platform (`WorldQuant`)  
**Target Persistence Layers**:
- SQLite Checkpoint DB: `.local/checkpoints.sqlite`
- Application Database: `.local/brain-research.db`
- Research Cache Database: `.local/artifacts/research_cache.sqlite`
- Observability Tracer: Langfuse API (`http://127.0.0.1:3000`) & `src/brain_research/application/tracing.py`

---

## 1. Executive Summary

This audit evaluates the persistence, tracing, and data flow mechanisms between the **Research Agent** and **Alpha/Hypothesis Agent** in the autonomous research workflow. 

### Key Findings Overview:
1. **Research Packet Diversity**: 83 research packets exist in `research_packets`. Although each row has a unique `packet_hash` (83/83 unique), only **17 unique source manifests** exist, and **top research titles repeat up to 15 times across runs** due to static source queries and synthetic fallback generation.
2. **Hypothesis-to-Research Linkage**: The `research_hypotheses` table **lacks an explicit `packet_id` column** in its database schema. Hypotheses are linked to research packets implicitly via `run_id` and JSON fields (`supporting_claim_ids`, `context_snapshot_hash`). When LLM hypothesis pivot formulation fails, fallback logic in `_hypothesis_agent` directly copies raw academic paper titles and abstracts into `hypothesis.statement`, generating verbatim duplicate hypothesis records.
3. **Deduplication Effectiveness**: Candidate deduplication in `candidates` table contains **707 candidate records with 561 unique fingerprints**. **20 candidate fingerprints appear across multiple runs (166 total cross-run duplicate records)**. The SQLite schema only enforces `UniqueConstraint("run_id", "fingerprint")`, allowing candidate re-generation across separate research runs.
4. **Langfuse Observability Alignment**: Langfuse trace collector (`http://127.0.0.1:3000`) actively logs graph node executions (`planner_agent`, `expression_agent`, `dedupe`, `browser_simulate`). However, domain database tables do not record `langfuse_trace_id`, preventing direct SQL-to-Trace foreign key queries.

---

## 2. Database & Checkpoint Inventory

### 2.1 Storage Files Summary
- **`.local/checkpoints.sqlite`**: 5,451 checkpoints, 63,609 state write entries across 113 graph execution threads.
- **`.local/brain-research.db`**: 17 relational domain tables containing 5,907 total records.
- **`.local/artifacts/research_cache.sqlite`**: 4 cached external HTTP artifacts (`source_cache`).

### 2.2 Table Breakdown in `.local/brain-research.db`

| Table Name | Row Count | Primary Key / Indexing | Key Purpose |
|---|---|---|---|
| `runs` | 79 | `run_id` | Top-level execution runs |
| `iterations` | 83 | `iteration_id` | Per-run graph loop iterations |
| `research_packets` | 83 | `packet_id` | Research packets from Research Agent |
| `research_hypotheses` | 95 | `hypothesis_id` | Formulated hypotheses from Alpha Agent |
| `candidates` | 707 | `candidate_id` | Alpha AST expressions generated |
| `simulations` | 504 | `simulation_id` | Platform / fixture simulation outputs |
| `evaluations` | 345 | `evaluation_id` | Evaluation scorecard & rejection reasons |
| `experiments` | 574 | `experiment_id` | Hypothesis-to-Candidate experiments |
| `experiment_ledger` | 4 | `entry_id` | Global audit ledger entries |
| `audit_events` | 3017 | `event_id` | Detailed graph state node transition events |
| `submission_operations` | 35 | `operation_key` | Real/Fixture WQ Brain API submission logs |
| `known_correlations` | 27 | `id` | Cross-alpha correlation tracking |
| `research_memory_snapshots` | 166 | `snapshot_id` | Portfolio & cartography memory snapshots |
| `research_findings` | 130 | `finding_id` | Empirical findings post-simulation |
| `quota_counters` | 10 | `counter_key`, `quota_day` | Daily simulation/submission quota guard |
| `run_leases` | 6 | `run_id` | Worker concurrency lease locks |
| `alembic_version` | 1 | `version_num` | Migration state |

---

## 3. Inspection of Recent Research & Hypothesis Records

### 3.1 5 Most Recent Research Packet Records (`research_packets`)

1. **Packet ID**: `71f62c1b-0e9b-4656-8738-a8cb5d23c581`
   - **Run ID**: `run-9a8d955c-b33e-4247-9add-10da7502ae0c`
   - **As of**: `2026-09-12 15:31:01`
   - **Packet Hash**: `4f21a20d64ece07e4f7adbe371a4575c438a7a3d8666aa9273fc40417bcac658`
   - **Source Manifest**: `["9c4b77bf...", "923b61ee..."]` (arXiv & FRED)
   - **Packet Title/Hypothesis**: *"Cross-sectional equities in the TOP3000 index with high fundamental capital efficiency (measured via high ROIC and asset turnover expansion) combined with strong LLM-derived pure-alpha news sentiment signals..."*
   - **Fallback Reason**: `None`

2. **Packet ID**: `c1851f2d-bca6-4b71-982e-ae2426349873`
   - **Run ID**: `run-eb5bea32-5938-4d9c-adf5-23e35742e135`
   - **As of**: `2026-09-12 14:20:46`
   - **Packet Hash**: `5270ff8d8e6ce53187a02ff0e4563f7284cd201eea0f99d9665723f3b4c09535`
   - **Source Manifest**: `["9c4b77bf...", "923b61ee..."]` (arXiv & FRED)
   - **Packet Title/Hypothesis**: *"Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals..."*
   - **Fallback Reason**: `None`

3. **Packet ID**: `98d91f65-314a-4c69-8ed3-6f9d2325417b`
   - **Run ID**: `loop-20260911-64`
   - **As of**: `2026-09-11 09:10:36`
   - **Packet Hash**: `0c45b40832d549ae4b92b1ca94bfc6180058c29c0a18386191184c7f6c3d29c8`
   - **Source Manifest**: `["13269752...", "f413567a..."]`
   - **Packet Title/Hypothesis**: *"Signal Correlation, IC, and PnL Dependence: Signal correlation and PnL correlation are correlations over different index sets..."*
   - **Fallback Reason**: `None`

4. **Packet ID**: `25d6b467-071d-4d4c-b4fa-5568d9c15f53`
   - **Run ID**: `loop-20260911-63`
   - **As of**: `2026-09-11 08:53:14`
   - **Packet Hash**: `d133fe9c150e49ae854152db419849d286d548195daafffc8bfa6c0cc6211cb9`
   - **Source Manifest**: `["13269752...", "f413567a..."]`
   - **Packet Title/Hypothesis**: *"[Academic Quantitative Research via arXiv] - Paper 1: 'Signal Correlation, IC, and PnL Dependence'..."*
   - **Fallback Reason**: `None`

5. **Packet ID**: `0086e783-b9df-4f74-ba8b-ac833e4ed176`
   - **Run ID**: `loop-20260911-62`
   - **As of**: `2026-09-11 08:48:27`
   - **Packet Hash**: `3c60dbc02ab2b16ba2e8463b2d0919c58f53bc4e70a2bf3875a12fdfe59235b9`
   - **Source Manifest**: `["13269752...", "f413567a..."]`
   - **Packet Title/Hypothesis**: *"Signal Correlation, IC, and PnL Dependence: Signal correlation and PnL correlation are correlations..."*
   - **Fallback Reason**: `None`

---

### 3.2 5 Most Recent Hypothesis Records (`research_hypotheses`)

1. **Hypothesis ID**: `hyp-a2215a18606433084381e295`
   - **Run ID**: `run-9a8d955c-b33e-4247-9add-10da7502ae0c`
   - **Created At**: `2026-09-12 15:32:58`
   - **Title**: `Pure-Alpha News Sentiment Discrepancy Filtered by Capital Ef`
   - **Statement**: *"Cross-sectional equities in the TOP3000 index with high fundamental capital efficiency (measured via high ROIC and asset turnover expansion) combined with strong LLM-derived pure-alpha news sentiment signals (decoupled from macro indicators) generate persistent positive excess returns..."*
   - **Rationale**: *"Claim-1 indicates that pure-alpha LLM news sentiment signals (isolating stock-specific moves from macro indicators) dominate macro-intersected signals in portfolio performance..."*
   - **Tags**: `["fundamental_quality", "llm_formulated_hypothesis", "initial_hypothesis"]`

2. **Hypothesis ID**: `hyp-b5b3efe6bd168c7a12388623`
   - **Run ID**: `run-eb5bea32-5938-4d9c-adf5-23e35742e135`
   - **Created At**: `2026-09-12 14:20:57`
   - **Title**: `Large Language Model-Driven Small-Capitalization Trading: In`
   - **Statement**: *"Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals: Large language models can extract richer signals from financial news..."*
   - **Rationale**: Abstract text excerpt from academic paper.
   - **Tags**: `["fundamental_quality", "initial_hypothesis"]`

3. **Hypothesis ID**: `hyp-aaa253b2a33b`
   - **Run ID**: `loop-20260911-45`
   - **Created At**: `2026-09-11 05:05:54.698259`
   - **Title**: `[Academic Quantitative Research via arXiv] - Paper 1: 'Signa`
   - **Statement**: *"[Academic Quantitative Research via arXiv] - Paper 1: 'Signal Correlation, IC, and PnL Dependence'..."*
   - **Rationale**: Empty / raw abstract excerpt.
   - **Tags**: `["pivoted_hypothesis"]`

4. **Hypothesis ID**: `hyp-5d6f2614c022`
   - **Run ID**: `loop-20260911-45`
   - **Created At**: `2026-09-11 05:05:54.696620`
   - **Title**: `[Academic Quantitative Research via arXiv] - Paper 1: 'Signa`
   - **Statement**: *"[Academic Quantitative Research via arXiv] - Paper 1: 'Signal Correlation, IC, and PnL Dependence'..."*
   - **Rationale**: Empty / raw abstract excerpt.
   - **Tags**: `["pivoted_hypothesis"]`

5. **Hypothesis ID**: `hyp-2334729f7c5b`
   - **Run ID**: `loop-20260911-45`
   - **Created At**: `2026-09-11 05:05:54.694877`
   - **Title**: `[Academic Quantitative Research via arXiv] - Paper 1: 'Signa`
   - **Statement**: *"[Academic Quantitative Research via arXiv] - Paper 1: 'Signal Correlation, IC, and PnL Dependence'..."*
   - **Rationale**: Empty / raw abstract excerpt.
   - **Tags**: `["pivoted_hypothesis"]`

---

## 4. Behavior in Traces vs Code Analysis

### 4.1 Diversity Analysis of Research Packets

- **Quantitative Findings**:
  - Total `research_packets` rows: **83**
  - Unique `packet_hash` values: **83** (Every packet record has a unique payload hash).
  - Unique `source_manifest` values: **17** (Source URL combinations repeat heavily across runs).
  - Unique titles in `packet_json`: **42** out of 83 packets.

- **Top Repeated Titles**:
  1. *[15 times]* `"Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment..."`
  2. *[13 times]* `"Signal Correlation, IC, and PnL Dependence..."`
  3. *[8 times]* `"[Academic Quantitative Research via arXiv] - Paper 1: 'Large Language Model-Driven..."`
  4. *[7 times]* `"[Academic Quantitative Research via arXiv] - Paper 1: 'Signal Correlation, IC..."`

- **Code Root Cause Analysis**:
  In `AutonomousRunService._resolve_sources()` and `build_thematic_sources()`, when external research fetches return identical cached academic search URIs (or default query parameters against arXiv/FRED), `SourceCollector` fetches identical source documents. `ResearchPacketBuilder` then formats identical abstracts into `packet.hypothesis` and `packet.claims`, causing repeated research outputs across loop iterations.

---

### 4.2 Research-to-Hypothesis Linkage

- **Database Schema Inspection**:
  The `ResearchHypothesisRecord` model in `src/brain_research/persistence/models.py` defines:
  ```python
  class ResearchHypothesisRecord(Base):
      __tablename__ = "research_hypotheses"
      hypothesis_id: Mapped[str] = mapped_column(String(128), primary_key=True)
      run_id: Mapped[str] = mapped_column(ForeignKey("runs.run_id"), nullable=False, index=True)
      goal_id: Mapped[str | None] = mapped_column(String(128))
      title: Mapped[str] = mapped_column(String(256), default="")
      statement: Mapped[str] = mapped_column(Text, nullable=False)
      status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
      rationale: Mapped[str] = mapped_column(Text, default="")
      tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
  ```
  **Notice**: There is **no `packet_id` column** in `research_hypotheses`.

- **Linkage Mechanism in Code**:
  Linkage is maintained in-memory and in graph state via `run_id`, `ResearchPacket.supporting_claim_ids`, `context_snapshot_hash`, and `lineage_id`.
  When `AutonomousRunService._persist` executes, it extracts `state.research_packet.hypothesis_id` and saves hypotheses to `ResearchHypothesisRecord`.

- **Fallback Anomaly in `_hypothesis_agent`**:
  When `is_pivot` is triggered and LLM formulation fails or is bypassed, `_hypothesis_agent` invokes `_fallback_packet_claim(current_packet)`:
  ```python
  fallback_claim = _fallback_packet_claim(current_packet)
  claim_text = fallback_claim.text
  hyp_id = f"hyp-{hashlib.sha256(f'{claim_text}-{len(current.hypotheses)}'.encode()).hexdigest()[:12]}"
  next_hyp = ResearchHypothesis(
      hypothesis_id=hyp_id,
      statement=claim_text, # <--- Copies raw arXiv paper abstract directly
      ...
  )
  ```
  This creates multiple hypothesis records (`hyp-aaa253b2a33b`, `hyp-5d6f2614c022`, `hyp-2334729f7c5b`) within the exact same microsecond, copying raw paper text as hypothesis statements.

---

### 4.3 Deduplication & Memory Tables Inspection

- **Candidates Deduplication Analysis**:
  - Total `candidates` records: **707**
  - Unique AST fingerprints: **561**
  - **Cross-Run Duplicate Fingerprints**: **20 candidate fingerprints appear in 2 to 16 different runs!** (Totaling 166 cross-run duplicate records).
  - *Example*: Fingerprint `039207ccf34a1e3f41d3a4e999c3916819158fb27d01dc908ad31ef4745ffa40` (`add(add(add(add(add(add(add(ts_rank(snt_social_value_fast_d1,5)...`) appears in **16 separate runs** (`loop-20260911-45` through `loop-20260911-64`).

- **Code Root Cause Analysis**:
  1. The database table schema `CandidateRecord` defines:
     ```python
     __table_args__ = (
         UniqueConstraint("run_id", "fingerprint", name="uq_candidate_run_fingerprint"),
     )
     ```
     This constraint only enforces uniqueness **per run (`run_id`)**, allowing SQL inserts for identical expressions across different run IDs.
  2. In `AutonomousRunService._persist`, candidates attached to `experiments` or `state.candidate` are saved via `repository.save_candidate(...)` which executes SQL `INSERT` directly without invoking `candidate_fingerprint_exists(cross_run=True)`.

- **Other Memory Tables Summary**:
  - `known_correlations`: 27 entries tracking high-correlation alpha expressions.
  - `research_memory_snapshots`: 166 snapshots storing cartography and pattern JSON payloads.
  - `research_findings`: 130 empirical finding records summarizing simulation outcomes.
  - `source_cache` (`research_cache.sqlite`): 4 cached source HTTP responses.

---

### 4.4 Langfuse Observability Integration

- **API Liveness & Connectivity**:
  - Langfuse API endpoint `http://127.0.0.1:3000/api/public/traces` is live and operational.
  - Standard Basic Auth credentials (`pk-lf-worldquant-public-key-2026:sk-lf-worldquant-secret-key-2026`) successfully authenticate.
- **Trace Spans Captured**:
  - Langfuse records full graph traces (`worldquant:autonomous_run`) containing spans for:
    `llm:HypothesisFormulation`, `llm:GeneratedAlphaBatch`, `planner_agent`, `expression_agent`, `static_validate`, `dedupe`, `browser_simulate`, `persist_memory`.
- **Database & Trace Disconnection**:
  - In-flight execution passes trace context via `_ACTIVE_TRACE_CONTEXT` and `trace_context_for_state()`.
  - However, domain database tables (`research_packets`, `research_hypotheses`, `candidates`, `simulations`) do not persist `trace_id` or `span_id` columns, requiring audit correlation through `run_id` or timestamp lookup rather than direct relational joins.

---

## 5. Audit Conclusions & Recommendations

1. **Schema Enhancements**:
   - Add explicit `packet_id` column to `ResearchHypothesisRecord` to establish direct FK linkage from Hypothesis to Research Packet.
   - Add optional `trace_id` column to `RunRecord` / `AuditEventRecord` for direct Langfuse trace joins.

2. **Deduplication Hardening**:
   - Change `save_candidate` or pre-generation deduplication check to enforce global cross-run candidate fingerprint deduplication, preventing identical AST expressions from being evaluated across 16+ sequential loop runs.

3. **Hypothesis Formulation Fallback Cleanup**:
   - Refactor `_hypothesis_agent` fallback logic so that when LLM hypothesis formulation is unavailable, it distills a structured hypothesis rather than pasting raw arXiv paper titles and abstracts into `ResearchHypothesis.statement`.

4. **Dynamic Research Source Queries**:
   - Enhance `ResearchAgent` / `SourceCollector` source resolution to parameterize search terms dynamically based on iteration index and active theme, avoiding static repetitive paper fetches.
