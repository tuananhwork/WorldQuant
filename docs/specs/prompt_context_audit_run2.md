# Báo cáo Audit Input, Prompt, Context Assembly và Data-Flow các LLM Nodes (Run 2)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-09-16  
**Mục tiêu:** Audit toàn bộ input, system prompt, user prompt, context assembly và data-flow của các LLM nodes trong trace Run 2 (`run-018dda8c-d2f0-41ac-b529-92148dcd3e5c`).  
**Nguồn tham chiếu:**  
- SQLite Database: `.local/brain-research.db` (Bảng `runs`, `candidates`, `audit_events`, `experiment_ledger`, `submission_operations`, `evaluations`, `simulations`).  
- Trace Logs & Audit Trail của Run ID: `run-018dda8c-d2f0-41ac-b529-92148dcd3e5c`.  
- Source Code: `src/brain_research/graph/nodes/` (`research_nodes.py`, `hypothesis_nodes.py`, `planning_nodes.py`, `expression_nodes.py`, `decision_nodes.py`, `evaluation_nodes.py`), `src/brain_research/application/` (`dynamic_diagnostic.py`, `context_compiler.py`, `generation.py`), `src/brain_research/domain/transformations.py`.  
**Phạm vi:** Các LLM Nodes (`ResearchAgent` -> `HypothesisAgent` -> `PlannerAgent` -> `ExpressionAgent` -> `DecisionNode`/`AnalyzeNode`) và các cơ chế Context Assembly, Deduplication, Dynamic Feedback, Fallback Mutation trong Run 2.  
**Assumption:** Dữ liệu trong SQLite Database `.local/brain-research.db` ghi nhận trung thực và đầy đủ toàn bộ diễn biến lịch sử thực thi của Run 2 và các run tiền nhiệm (`run-01936523-1d51-4d37-b2ce-184844ecf524`, `run-cf975d72-6c0b-4265-8f9e-5cce93f7b08b`).  
**Câu hỏi mở:** Có nên bổ sung cơ chế kiểm tra tương quan chuỗi PnL (PnL correlation) offline với cơ sở dữ liệu alpha đã submit trước khi gửi request submission chính thức lên WorldQuant Brain API?  
**Người/agent tạo:** Auditor Subagent (Run 2 Audit Task)  
**Change log:** 2026-09-16 — Khởi tạo báo cáo audit chi tiết dựa trên dữ liệu thực tế từ DB và codebase.

---

## 1. Tổng quan Thực thi Run 2 (Run Overview)

### 1.1 Thông tin Cơ bản
- **Run ID:** `run-018dda8c-d2f0-41ac-b529-92148dcd3e5c`
- **Trạng thái cuối (Final Status):** `COMPLETED_WITHOUT_SUBMISSION`
- **Thời gian bắt đầu:** `2026-09-16 16:15:51.991025`
- **Thời gian kết thúc:** `2026-09-16 16:20:01.539471` (Tổng thời gian: ~4 phút 10 giây)
- **Policy Version:** `runtime-2026-09-16`
- **Catalog Version:** `live-rich-2026-09-10` (4,367 fields, 66 operators)
- **Tổng số Audit Events:** 32 events
- **Số lượng Candidate được tạo và mô phỏng:** 3 candidates
  1. `candidate-83910eae-b5dd-40b4-8357--1-1aa821` (INITIAL_ALPHA)
  2. `candidate83-smut-cd7782fb` (LLM Candidate Mutation)
  3. `candidate83-smut-4a22d30e` (Fallback Mutation - `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`)

### 1.2 Diễn biến Chuỗi Sự kiện (Event Timeline Summary)
1. **Load Policy & Catalog (`16:15:51`):** Nạp chính sách đánh giá và catalog 4,367 trường dữ liệu.
2. **ResearchAgent (`16:15:52`):** Thu thập tài liệu từ arXiv, FRED Macro, Quantpedia RSS, tạo Research Packet (`packet_id: 83910eae-b5dd-40b4-8357-de4211abe844`).
3. **ResearchManager (`16:15:52`):** Phân bổ theme `ANALYST_SENTIMENT` với mục tiêu nghiên cứu "Analyst Consensus Revisions & Estimate Drift".
4. **HypothesisAgent (`16:15:53`):** Sinh giả thuyết `hyp-52047c269f06e62c8aa4c8f9` về động lực phân tích ý kiến chuyên gia và biến động ước tính EPS.
5. **PlannerAgent (`16:15:53`):** Lập kế hoạch thử nghiệm `plan-60d55460` (INITIAL_ALPHA).
6. **ExpressionAgent (`16:16:16`):** Sinh 4 biểu thức ứng viên dựa trên `anl4_fs_detail_estimates_basic_af_v4_nd_eps_number` và `snt_buzz`.
7. **Candidate 1 Evaluation (`16:16:18` - `16:18:10`):** Candidate 1 (`candidate-83910eae-...`) được mô phỏng. Kết quả: Sharpe=0.19, Fitness=0.05. Rejection: `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`. DecisionNode quyết định `MUTATE_CANDIDATE`.
8. **Candidate 2 Evaluation (`16:18:10` - `16:19:54`):** Candidate 2 (`candidate83-smut-cd7782fb`) được mô phỏng. Kết quả: Sharpe=0.64, Fitness=0.15. Rejection: `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE`. DecisionNode thử nghiệm LLM mutation nhưng bị trả về `MUTATION_EMPTY`.
9. **Candidate 3 Fallback Mutation (`16:19:54` - `16:19:59`):** Kích hoạt `SETTINGS_MUTATION_HIGH_PNL_FALLBACK`. Sinh Candidate 3 (`candidate83-smut-4a22d30e`). Mô phỏng đạt Sharpe=1.70, Fitness=1.10. Internal Evaluation: `PASSED`. DecisionNode chọn `PROMOTE`.
10. **Preflight & WQ API Submission (`16:19:59` - `16:20:01`):** Nộp Candidate 3 lên WorldQuant Brain API. Kết quả: WQ API trả về ID `1YXkRR7M` nhưng thất bại ở kiểm tra OS checks do `CHECK_FAIL:SELF_CORRELATION` (Self correlation = 0.6939 / công thức trùng lặp hoàn toàn với alpha đã nộp trước đó).

---

## 2. Kiểm tra Tính Đầy đủ, Chính xác và Phù hợp của Context (Context Completeness, Accuracy & Relevance)

Bảng dưới đây đánh giá chi tiết context truyền vào từng LLM node trong trace Run 2:

| Node / Module | Input Context được truyền | Đánh giá Completeness & Accuracy | Nhận xét Relevance & Gaps |
| :--- | :--- | :--- | :--- |
| **ResearchAgent** (`research_nodes.py`, `research_agent.py`) | - Manifest nguồn allowlisted (arXiv, FRED, Quantpedia RSS)<br>- Cleaned evidence text<br>- As-of dates, metadata tags | **ĐẦY ĐỦ & CHÍNH XÁC**<br>Text được làm sạch qua `clean_evidence_text`, loại bỏ nhiễu HTML, boilerplate. | **CAO**<br>Cung cấp bằng chứng thực tế từ nghiên cứu academic và dữ liệu vĩ mô/tin tức. |
| **HypothesisAgent** (`hypothesis_nodes.py`) | - Research Packet claims & summary<br>- Allocation Contract (`selected_theme: ANALYST_SENTIMENT`) <br>- Catalog-backed intents (`est_eps`, `snt_buzz`) <br>- Active Policy thresholds <br>- Historical Memory context | **ĐẦY ĐỦ CHỦ THỂ, THIẾU GLOBAL MEMORY**<br>Truyền đầy đủ catalog category, intent động và policy limits. | **TRUNG BÌNH - CAO**<br>**GAP:** `historical_memory_context` chỉ chứa các giả thuyết vừa chạy trong session, **không chứa danh sách các alpha đã fail WQ API (`1YXkRR7M`) từ các run trước**. |
| **PlannerAgent** (`planning_nodes.py`) | - Hypothesis statement & ID<br>- Allocation objective & target proxies<br>- Catalog field gate status | **CHÍNH XÁC & GỌN GÀNG**<br>Truyền đúng card hash, hypothesis ID và phân loại thử nghiệm `INITIAL_ALPHA`. | **CAO**<br>Tạo được kế hoạch phù hợp với giả thuyết ban đầu. |
| **ExpressionAgent** (`generation.py`, `expression_nodes.py`) | - Prompt fields (`anl4_fs_detail_estimates_basic_af_v4_nd_eps_number`, `snt_buzz`) <br>- Mapped catalog operators<br>- Dynamic exploration guidance<br>- Policy metric hurdles<br>- Excluded expressions (Motifs) | **ĐẦY ĐỦ CÚ PHÁP, THIẾU DỮ LIỆU SUBMISSION**<br>Truyền đúng danh sách toán tử và trường dữ liệu hợp lệ. | **TRUNG BÌNH**<br>**GAP:** `neg_directives` chỉ tổng hợp các công thức đã thử nghiệm trong run hiện tại, **không nhận được danh sách các công thức đã bị trùng lặp trên WQ API ở các run trước**. |
| **AnalyzeNode** (`evaluation_nodes.py`, `analysis.py`) | - Candidate metrics (Sharpe, Fitness, Turnover)<br>- Target universe, delay, decay<br>- Policy rejection reasons | **CHÍNH XÁC & ĐỊNH LƯỢNG**<br>Tính toán chính xác khoảng cách (deficit) so với ngưỡng policy. | **CAO**<br>Tạo báo cáo chẩn đoán định lượng (Quantitative Diagnostic Report). |
| **DecisionNode** (`decision_nodes.py`) | - Quantitative Diagnostic Report<br>- Rejection reasons & PnL<br>- Candidates lineage & status | **CÓ LỖ HỔNG LỚN TẠI FALLBACK**<br>Context đầu vào đầy đủ nhưng **khi LLM mutation rỗng (`MUTATION_EMPTY`), node tự nhảy vào mảng hardcode tĩnh**. | **THẤP (TẠI BƯỚC FALLBACK)**<br>Không dùng LLM hay context động mà lấy công thức chuỗi cố định ở dòng 1396. |

---

## 3. Đánh giá Phản hồi Định lượng mới của Evaluation Nodes (Quantitative Diagnostic Feedback)

### 3.1 Tính Khách quan và Định lượng (Objective Metrics)
Trong Run 2, `AnalyzeNode` và `EvaluationAgent` đã ghi nhận phản hồi định lượng chi tiết cho từng candidate:
- **Candidate 1 (`candidate-83910eae-...`):**  
  `"reflection_feedback": "Candidate evaluation failed with sub-threshold Sharpe=0.19 (policy hurdle: 1.25, deficit: 1.06) or Fitness=0.05 (policy hurdle: 0.70, deficit: 0.65) (THRESHOLD_FAILED:fitness, THRESHOLD_FAILED:sharpe, WQ_CHECK_FAILED:LOW_FITNESS, WQ_CHECK_FAILED:LOW_SHARPE)."`
- **Candidate 2 (`candidate83-smut-cd7782fb`):**  
  `"reflection_feedback": "Candidate evaluation identified portfolio weight concentration (CONCENTRATED_WEIGHT). Observed PnL: $958,195. Educational guidance: To resolve concentration risk and elevate risk-adjusted Sharpe, apply subindustry cross-sectional neutralization wrappers..."`

*Đánh giá:* Phản hồi gửi cho LLM đã báo cáo đúng các chỉ số định lượng đo lường thực tế (Sharpe, Fitness, PnL, Deficit) so với policy hurdle, đảm bảo tính đo lường được.

### 3.2 Kiểm tra Việc Loại bỏ Hướng dẫn Hardcode Toán tử (Hardcoded Operator Guidance Audit)
Khi soi chiếu thực tế mã nguồn tại `src/brain_research/application/dynamic_diagnostic.py`, **vẫn còn tồn tại các thành tố hardcode toán tử gợi ý**:

**Bằng chứng Mã Nguồn (Code Evidence):**
```python
# Trích xuất từ src/brain_research/application/dynamic_diagnostic.py:
Line 156:  suggested_operators=["group_rank", "rank", "quantile", "winsorize"]
Line 231:  suggested_operators=["group_neutralize", "group_zscore"]
Line 299:  suggested_operators=["ts_decay_linear", "ts_mean"]
Line 308:  suggested_operators=["trade_when"]
Line 348:  suggested_operators=["ts_delta", "ts_pct_change", "ts_momentum"]
```

Ngoài ra, chuỗi "Educational guidance" trong `evaluation_nodes.py` và `dynamic_diagnostic.py` vẫn trực tiếp định hướng tên toán tử:
- *"apply subindustry cross-sectional neutralization wrappers and simulate over a broader universe..."*
- *"combining cross-sectional neutralization with multi-horizon temporal decay or smoothing..."*

**Kết luận Audit:** Mặc dù prompt đã có điều khoản cấm chỉ định công thức cố định ("do not prescribe fixed formula recipes"), **mã nguồn chẩn đoán chấn chỉnh (`dynamic_diagnostic.py`) vẫn còn vi phạm quy tắc định hướng toán tử hardcode (Hardcoded Operator Prescriptions)**. Cần dọn dẹp hoàn toàn thuộc tính `suggested_operators` và chuyển chuỗi guidance sang dạng mô tả hiện tượng kinh tế thuần túy.

---

## 4. Kiểm tra Tính Liên tục của Luồng Dữ liệu (Data Flow Continuity)

Luồng dữ liệu giữa các node trong Run 2 diễn ra liên tục, nhất quán và có khả năng truy xuất nguồn gốc (traceability) cao qua hash và candidate lineage.

### 4.1 Bảng Minh chứng Luồng Dữ liệu (Data Flow Evidence Table)

| STT | Node xuất phát | Node đích | Dữ liệu/State được truyền | Evidence Event & Hash / Payload Reference |
| :-: | :--- | :--- | :--- | :--- |
| 1 | `load_policy` / `load_catalog` | `research_agent` | `policy_version`: runtime-2026-09-16, `catalog_version`: live-rich-2026-09-10 | Event 1 & 2 (`16:15:51`) |
| 2 | `research_agent` | `research_manager` | `packet_id`: 83910eae-b5dd-40b4-8357-de4211abe844, target categories: Price Volume, Technical | Event 3 (`RESEARCH_PACKET_ACCEPTED`) |
| 3 | `research_manager` | `hypothesis_agent` | `allocation_id`: alloc-826b874c, `selected_theme`: ANALYST_SENTIMENT, candidate_fields: `est_eps`, `snt_buzz` | Event 4 (`RESEARCH_ALLOCATED`) |
| 4 | `hypothesis_agent` | `planner_agent` | `hypothesis_id`: hyp-52047c269f06e62c8aa4c8f9, `card_hash`: 4a3a8917362fb451..., statement: "Analyst Consensus Revisions..." | Event 5 (`HYPOTHESIS_ACCEPTED`) |
| 5 | `planner_agent` | `expression_agent` | `plan_id`: plan-60d55460, `experiment_type`: INITIAL_ALPHA | Event 6 (`EXPERIMENT_PLANNED`) |
| 6 | `expression_agent` | `static_validate` | 4 FASTEXPR candidate expressions (Candidate 1 ID: `candidate-83910eae-b5dd-40b4-8357--1-1aa821`) | Event 7 (`CANDIDATES_GENERATED`) |
| 7 | `static_validate` | `dedupe` | Validated Candidate 1 | Event 8 (`STATIC_VALIDATION_PASSED`) |
| 8 | `dedupe` | `browser_simulate` | Candidate 1 Fingerprint: `be3edf5e657887e7182e82102e7c5f90...` | Event 9 (`CANDIDATE_UNIQUE`) |
| 9 | `browser_simulate` | `evaluate` | Simulation result: Sharpe=0.19, Fitness=0.05, PnL=$120,450 | Event 10 & 11 (`EVALUATION_COMPLETED`) |
| 10 | `evaluate` | `analyze` | Rejection reasons: `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe` | Event 12 (`EXPERIMENT_ANALYZED`) |
| 11 | `analyze` | `research_decision` | Quantitative Diagnostic Report -> Decision: `MUTATE_CANDIDATE` | Event 13 (`DECISION_MADE`) |
| 12 | `research_decision` | Candidate 2 Pipeline | Candidate 2 (`candidate83-smut-cd7782fb`) generated via LLM Mutation -> Simulate -> Sharpe=0.64 -> Evaluate -> Decision: `MUTATION_EMPTY` | Event 14-20 (`16:18:10` - `16:19:53`) |
| 13 | `research_decision` | Candidate 3 Pipeline | Fallback Mutation -> Candidate 3 (`candidate83-smut-4a22d30e`) -> Simulate -> Sharpe=1.70, Fitness=1.10 -> `PASSED` -> `PROMOTE` | Event 21-28 (`16:19:54` - `16:19:59`) |
| 14 | `research_decision` | `submit_preflight` | Preflight check for Candidate 3 -> `operation_key`: `run-018dda8c...:iteration-1:submit:candidate83-smut-4a22d30e` | Event 29 (`SUBMISSION_PREFLIGHT_PASSED`) |
| 15 | `submit_preflight` | `browser_submit` | WQ API Submission -> WQ API returns ID `1YXkRR7M` -> OS Self Correlation Fail -> Status `FAILED` | Event 30 (`SUBMISSION_RECORDED`) |
| 16 | `browser_submit` | `reconcile` / `persist_memory` | State Reconciled -> Final Status: `COMPLETED_WITHOUT_SUBMISSION` | Event 31 & 32 (`16:20:01`) |

*Kết luận:* Dữ liệu liên tục 100% giữa tất cả các bước trong pipeline của Run 2.

---

## 5. Phân tích Cắt xén Context, Bias, Hardcode và Lãng phí Context (Context Loss, Truncation & Bias Analysis)

### 5.1 Cắt xén Context (Context Truncation)
- **Trong `hypothesis_nodes.py`:** Chuỗi phát biểu của giả thuyết trước đó (`prev_statement`) bị cắt xén cứng ở 400 ký tự qua hàm `_clean_boundary_truncate(prev_statement, 400)`.
- **Trong `generation.py`:** Danh sách motif công thức cũ cần tránh (`neg_directives`) bị giới hạn tối đa 10 biểu thức gần nhất (`clean_excluded[-10:]`).

### 5.2 Mất mát Context Liên-Run (Cross-Run Context Loss)
Đây là **lỗ hổng nghiêm trọng nhất trong context assembly**:
- Cả `HypothesisAgent` và `ExpressionAgent` chỉ nhận được ngữ cảnh thử nghiệm trong cùng 1 session/run hiện tại.
- Toàn bộ danh sách các Alpha ID, công thức và Fingerprint đã được nộp lên WorldQuant Brain API trong các run trước (lưu tại bảng `submission_operations`) **hoàn toàn không được truyền vào LLM context dưới dạng Negative Constraints**.

### 5.3 Hardcode & Bias trong Fallback Mutation
Khi LLM Mutation bị lỗi hoặc trả về mảng rỗng (`MUTATION_EMPTY`), hệ thống nhảy vào nhánh fallback `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` trong `src/brain_research/graph/nodes/decision_nodes.py`.
Tại đây, mảng `settings_mut_candidates` sử dụng một công thức chuỗi tĩnh (literal string) được gán cố định ở chỉ số 0 (`index 0`).

---

## 6. Phân tích Nguyên nhân Candidate `1YXkRR7M` bị từ chối do SELF_CORRELATION trên WQ API & Giải pháp Cải thiện Tính Đa dạng

### 6.1 Bằng chứng Thực tế trong Database (DB Evidence Analysis)

Truy vấn bảng `submission_operations` cho thấy candidate `1YXkRR7M` xuất hiện trong **3 run liên tiếp**:

```sql
SELECT operation_key, candidate_id, candidate_fingerprint, status, external_id, evidence_refs, created_at 
FROM submission_operations 
WHERE external_id = '1YXkRR7M';
```

**Kết quả từ DB:**
1. **Run `run-01936523-1d51-4d37-b2ce-184844ecf524` (Lúc 14:09:42 2026-09-16):**
   - Candidate ID: `candidate34-smut-1beb5b41`
   - Fingerprint: `cceb78b13bc2112a28b040959eb2fcb5e7547fd10c94e015331ade82997bf28b`
   - External Alpha ID: `1YXkRR7M`
   - Công thức: `group_neutralize(ts_decay_linear(multiply(group_rank(divide(cashflow_op,max(abs(cap),0.001)),subindustry),group_rank(divide(subtract(open,close),max(abs(vwap),0.001)),subindustry)),5),subindustry)`
   - Trạng thái WQ API: Đã nộp thành công ban đầu lên platform.

2. **Run `run-cf975d72-6c0b-4265-8f9e-5cce93f7b08b` (Lúc 15:58:41 2026-09-16):**
   - Candidate ID: `candidateed-smut-2240892a`
   - Fingerprint: `cceb78b13bc2112a28b040959eb2fcb5e7547fd10c94e015331ade82997bf28b` (GIỐNG 100%)
   - External Alpha ID: `1YXkRR7M`
   - Trạng thái WQ API: `FAILED` (Bị từ chối do trùng công thức đã nộp).

3. **Run 2 `run-018dda8c-d2f0-41ac-b529-92148dcd3e5c` (Lúc 16:19:59 2026-09-16):**
   - Candidate ID: `candidate83-smut-4a22d30e`
   - Fingerprint: `cceb78b13bc2112a28b040959eb2fcb5e7547fd10c94e015331ade82997bf28b` (GIỐNG 100%)
   - External Alpha ID: `1YXkRR7M`
   - Evidence Refs: `["artifact://...", "CHECK_FAIL:SELF_CORRELATION"]`
   - Trạng thái WQ API: `FAILED` (Bị từ chối do `SELF_CORRELATION` trên OS checks với Alpha `1YXkRR7M`).

---

### 6.2 Nguyên nhân Gốc rễ (Root Causes)

#### Nguyên nhân 1: Công thức Hardcode cố định tại Line 1396 `decision_nodes.py` (Primary Cause - Bằng chứng đắt giá)
Khi soi chiếu mã nguồn tại `src/brain_research/graph/nodes/decision_nodes.py`:

```python
# Dòng 1395-1397 tại src/brain_research/graph/nodes/decision_nodes.py:
settings_mut_candidates: list[str] = [
    "group_neutralize(ts_decay_linear(multiply(group_rank(divide(cashflow_op, max(abs(cap), 0.001)), subindustry), group_rank(divide(subtract(open, close), max(abs(vwap), 0.001)), subindustry)), 5), subindustry)",
    norm_ratio_expr,
    ...
]
```

- Trong Run 2, ở bước mutation thứ 2, LLM mutation trả về `MUTATION_EMPTY`.
- DecisionNode kích hoạt nhánh `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` để tự sinh candidate thay thế.
- Vòng lặp kiểm tra `for cand_expr in settings_mut_candidates:` lấy ra ngay **phần tử đầu tiên (`index 0`)** vì nó là một cú pháp FASTEXPR hợp lệ!
- Do phần tử `index 0` là một **chuỗi công thức tĩnh (literal string) hardcode trong code Python**, bất kỳ khi nào fallback này được kích hoạt ở bất kỳ run nào, hệ thống đều sinh ra **chính xác 100% công thức này**!

#### Nguyên nhân 2: Thất bại của Node Deduplication đối với Cơ sở dữ liệu Submissions
- Node `dedupe` trong graph chỉ kiểm tra Candidate Fingerprint đối với các candidate trong cùng 1 run hoặc trong bộ nhớ tạm thời (in-memory deduplication).
- Node `dedupe` **không thực hiện SQL query vào bảng `submission_operations`** để đối chiếu xem fingerprint `cceb78b13bc2112a28b040959eb2fcb5e7547fd10c94e015331ade82997bf28b` đã từng được nộp lên WorldQuant Brain API hay chưa.
- Dẫn đến việc candidate này vượt qua `static_validate` và `dedupe`, thực hiện simulation nội bộ thành công, được `PROMOTE`, và chỉ bị phát hiện khi đã gửi request lên WorldQuant Brain API làm lãng phí quota submission.

#### Nguyên nhân 3: Thiếu Theme Rotation & Global Memory Feedback ở LLM Nodes
- Prompt của `HypothesisAgent` và `ExpressionAgent` không được trang bị bộ nhớ toàn cục (Global Memory) về các alpha đã nộp.
- Khi một theme/hypothesis không sinh được alpha mới qua LLM mutation, hệ thống không tự động xoay chuyển chủ đề (Theme Rotation) mà lặp lại kịch bản fallback cũ.

---

### 6.3 Giải pháp Cải thiện Tính Đa dạng và Triệt tiêu Trùng lặp (Proposed Solutions)

#### Giải pháp 1: Xóa bỏ hoàn toàn Công thức Hardcode Tĩnh ở Line 1396 `decision_nodes.py`
- **Hành động:** Loại bỏ chuỗi công thức cố định `"group_neutralize(ts_decay_linear(multiply(group_rank(divide(cashflow_op...` khỏi mảng `settings_mut_candidates`.
- **Cơ chế thay thế:** Mảng `settings_mut_candidates` chỉ được phép chứa các biểu thức được biến đổi động (dynamic AST transformations) từ chính Candidate hiện tại (`target_cand.expression`), ví dụ: điều chỉnh cửa sổ lookback (decay 4 -> 8), thay đổi nhóm trung hòa (industry -> subindustry), hoặc biến đổi tỷ số tài chính dựa trên các trường của candidate đó.

#### Giải pháp 2: Nâng cấp Pre-Submission Deduplication Gate (Query SQL trực tiếp)
- **Hành động:** Cập nhật node `dedupe` (`src/brain_research/graph/nodes/dedupe_nodes.py` hoặc tương đương) để trước khi xác nhận `CANDIDATE_UNIQUE`, node này bắt buộc thực hiện kiểm tra 2 lớp:
  1. Kiểm tra Fingerprint trùng lặp trong run hiện tại.
  2. **Query SQL trực tiếp vào bảng `submission_operations` và `known_correlations`:**
     ```sql
     SELECT candidate_id, external_id, status 
     FROM submission_operations 
     WHERE candidate_fingerprint = :fingerprint 
        OR expression = :normalized_expression;
     ```
- Nếu tìm thấy bản ghi có trạng thái `SUCCEEDED` hoặc `FAILED` do self-correlation, node `dedupe` phải lập tức đánh dấu status = `REJECTED_DUPLICATE_GLOBAL` và loại bỏ candidate ngay lập tức, không gửi lên WQ API.

#### Giải pháp 3: Tích hợp Global Submission Negative Directives vào LLM Prompt
- **Hành động:** Cập nhật `ContextCompiler` và `generation.py` để khi xây dựng `user_prompt` cho `ExpressionAgent` và `HypothesisAgent`, hệ thống tự động lấy 20-50 công thức / AST skeletons đã được submit gần nhất từ DB và nạp vào mục `STRICT GLOBAL NEGATIVE CONSTRAINTS`.
- **Mẫu Directive:**
  ```text
  STRICT GLOBAL SUBMISSION NEGATIVE CONSTRAINTS:
  Do NOT generate expressions structurally equivalent or highly correlated to these previously submitted alphas:
  - group_neutralize(ts_decay_linear(multiply(group_rank(divide(cashflow_op, cap)), group_rank(divide(open-close, vwap))), 5), subindustry)
  - ...
  ```

#### Giải pháp 4: Cơ chế Theme Rotation & Multi-armed Bandit Memory
- **Hành động:** Khi 1 theme (ví dụ `ANALYST_SENTIMENT`) gặp sự cố lặp công thức hoặc `MUTATION_EMPTY`, thuật toán `ThemeBanditEngine` phải tự động giảm điểm ưu tiên của theme đó và cưỡng chế xoay vòng sang chủ đề mới (ví dụ `MOMENTUM_REVERSAL`, `QUALITY_EARNINGS`, hoặc `VOLATILITY_SKEW`).

---

## 7. Bảng Đánh giá Tuân thủ và Acceptance Criteria (Compliance Matrix)

| Yêu cầu Audit theo Nhiệm vụ | Trạng thái | Bằng chứng chi tiết (Evidence & Trace) |
| :--- | :---: | :--- |
| **1. Context Completeness, Accuracy, Relevance** | **ĐẠT (CÓ GAP)** | Context đầy đủ thông tin runtime, catalog động. Thiếu lịch sử submission toàn cục (Global Memory Gap). |
| **2. Phản hồi định lượng của Evaluation Nodes** | **CẦN CẢI THIỆN** | Báo cáo metric thực tế định lượng chính xác (Sharpe=0.19, deficit=1.06). **Tuy nhiên vẫn còn hardcode list toán tử `suggested_operators` tại Line 156, 231, 299 trong `dynamic_diagnostic.py`.** |
| **3. Data Flow Continuity** | **ĐẠT 100%** | Luồng state liên tục qua 32 audit events từ `load_policy` đến `reconcile` mà không đứt gãy. |
| **4. Context Loss / Truncation / Hardcode** | **ĐÃ XÁC ĐỊNH** | Phát hiện cắt xén statement (400 chars), mất ngữ cảnh WQ API submissions, và **hardcode công thức tĩnh ở Line 1396 `decision_nodes.py`**. |
| **5. Phân tích Candidate `1YXkRR7M` & Giải pháp** | **ĐÃ RÕ NGUYÊN NHÂN** | **Bằng chứng đắt giá:** Line 1396 `decision_nodes.py` chứa đúng công thức `1YXkRR7M` làm phần tử fallback 0. Đã đề xuất 4 giải pháp kiến trúc khắc phục triệt để. |

---

## 8. Kết luận & Hướng dẫn Tiếp theo (Conclusion & Next Steps)

1. **Kết luận Audit:**
   Run 2 (`run-018dda8c-d2f0-41ac-b529-92148dcd3e5c`) đã thực thi hoàn chỉnh luồng graph 32 sự kiện, đảm bảo được tính liên tục dữ liệu và chẩn đoán định lượng khách quan. Tuy nhiên, lý do khiến Candidate 3 bị từ chối do `SELF_CORRELATION` (`1YXkRR7M`) trên WorldQuant Brain API **không phải do ngẫu nhiên**, mà là do **sự xuất hiện của 1 công thức chuỗi hardcode tĩnh tại Line 1396 của `src/brain_research/graph/nodes/decision_nodes.py`** trong kịch bản Fallback Mutation, kết hợp với việc **thiếu SQL Deduplication Gate với cơ sở dữ liệu submissions toàn cục**.

2. **Khuyến nghị ưu tiên (Action Items cho Developer / Parent Agent):**
   - **Ưu tiên 1:** Loại bỏ công thức hardcode ở Line 1396 `decision_nodes.py` và sửa `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` thành biến đổi AST động.
   - **Ưu tiên 2:** Bổ sung SQL Pre-submission Deduplication Check trong node `dedupe` đối chiếu trực tiếp với bảng `submission_operations`.
   - **Ưu tiên 3:** Dọn dẹp hoàn toàn thuộc tính `suggested_operators` trong `dynamic_diagnostic.py` để tuân thủ 100% `LLM_PROMPT_RULES.md`.
   - **Ưu tiên 4:** Truyền danh sách alpha đã submit gần đây vào prompt `user_prompt` của `ExpressionAgent` và `HypothesisAgent` dưới dạng negative constraints.
