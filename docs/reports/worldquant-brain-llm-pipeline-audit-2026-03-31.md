# Báo Cáo Kiểm Toán Toàn Diện LLM Pipeline: Bias, Data-Flow Linkage, Ngữ Cảnh Và Tính Liền Mạch (Comprehensive LLM Pipeline Audit Report)

**Trạng thái:** COMPLETED  
**Ngày thực hiện:** 2026-03-31  
**Phạm vi kiểm toán:** 
- Tất cả 22 nodes/spans trong LangGraph autonomous research graph (`src/brain_research/graph/autonomous.py`, `workflow.py`, `state.py`)
- Trình biên dịch ngữ cảnh prompt và LLM generators (`src/brain_research/application/generation.py`, `context_compiler.py`, `hypothesis_planning.py`, `dynamic_diagnostic.py`, `thematic_research.py`, `analysis.py`, `optimizer.py`)
- Runtime database & telemetry trace logs (`.local/brain-research.db`, `.local/checkpoints.sqlite`, `.local/trace_2900e53f.json`, `src/brain_research/application/tracing.py`)

---

## 1. Tổng Quan Mức Độ Liền Mạch Của Pipeline (Executive Pipeline Continuity Overview)

Đợt kiểm toán thực nghiệm và tĩnh toàn bộ LLM nodes/spans cho thấy:
1. **Kiến trúc cơ bản (Architecture & Schema):** State Schema (`GraphState`) được thiết kế giàu thông tin, phân định rõ ràng giữa các giai đoạn nghiên cứu, chẩn đoán, và đánh giá.
2. **Điểm gãy dữ liệu & Đứt đoạn ngữ cảnh (Data-Flow Breakages & Context Loss):** Tồn tại các "điểm gãy" nghiêm trọng khiến luồng thông tin bị đứt đoạn giữa các LLM node:
   - **Vòng lặp chẩn đoán bị mù (Blind Diagnostic Feedback):** Phản hồi chẩn đoán từ Node 14 (`analyze`) bị bỏ qua hoàn toàn khi hệ thống thực hiện Pivot (`NEW_HYPOTHESIS`), khiến LLM sinh giả thuyết mới mà không hề biết các nguyên nhân thất bại và các trường dữ liệu/toán tử bị cấm từ vòng lặp trước.
   - **Lỗi dừng đột ngột do AST Validation (Abrupt Termination):** Khi 1 candidate vi phạm AST validation ở Node 8, router rơi vào trường hợp không được xử lý và đẩy thẳng Graph về `__end__`, loại bỏ toàn bộ danh sách candidate còn lại trong hàng đợi.
   - **Placeholder 'PENDING_GENERATION' gây Crash (Fatal Crash):** Trong chế độ `direct_api`, candidate được khởi tạo với chuỗi tạm `PENDING_GENERATION`, khiến `planner_agent` ở Node 6 văng ngoại lệ `ValueError` và dừng pipeline.
   - **Bộ nhớ dài hạn chỉ ghi không đọc (Write-Only Memory Loop):** Node 22 (`persist_memory`) lưu thông tin vào SQLite, nhưng các lượt chạy Graph mới chỉ tải catalog/policy mà không hề đọc bộ nhớ lịch sử đưa vào prompt của LLM.
3. **Thiên kiến & Hardcoding (Bias & Preset Directives):** Đã phát hiện nhiều vi phạm quy tắc `LLM_PROMPT_RULES.md` bao gồm magic numbers viết cứng trong prompt/chẩn đoán, văn bản hướng dẫn sửa lỗi cưỡng bức (prescriptive remediation text), và ánh xạ từ khóa bài báo cố định.
4. **Cắt xén ngữ cảnh thực tế (Runtime Context Truncation):** Trong dữ liệu trace thực tế, hàm cắt xén câu `truncate_at_sentence_boundary(..., max_chars=350)` đã cắt cụt cơ chế kinh tế giữa chừng (mid-sentence/mid-word) do thiếu dấu chấm câu.

---

## 2. Danh Sách 22 LLM Nodes/Spans Được Kiểm Toán

| STT | Node Name | Loại (LLM / Logic) | Module / File Chính | Chức năng trong Flow |
|---|---|---|---|---|
| 1 | `load_policy` | Deterministic Span | `workflow.py`, `state.py` | Khởi tạo snapshot policy và ngưỡng đánh giá |
| 2 | `load_catalog` | Deterministic Span | `autonomous.py` | Tải danh mục dữ liệu (fields & operators) |
| 3 | `research_agent` | Logic / RAG Span | `research_agent.py`, `research.py` | Thu thập tri thức, tạo `research_packet` |
| 4 | `research_manager` | Deterministic Span | `autonomous.py` | Lọc và quản lý tài nguyên nghiên cứu |
| 5 | `hypothesis_agent` | **LLM Node** | `hypothesis_planning.py`, `ResearchLab` | Sinh giả thuyết khoa học tài chính |
| 6 | `planner_agent` | Deterministic / Sub-LLM | `planner.py`, `autonomous.py` | Lập kế hoạch thử nghiệm (`experiment_plan`) |
| 7 | `expression_agent` | **LLM Node** | `alpha_agent.py`, `generation.py` | Sinh biểu thức Alpha FASTEXPR từ giả thuyết |
| 8 | `static_validate` | Deterministic Span | `ast_validator.py` | Kiểm tra cú pháp AST, kiểu dữ liệu, hàm cấm |
| 9 | `dedupe` | Deterministic Span | `autonomous.py` | Lọc trùng lặp ngữ nghĩa và vân tay công thức |
| 10 | `screening_simulate` | External API Span | `browser_agent.py` | Mô phỏng sàng lọc nhanh |
| 11 | `screening_evaluate` | Deterministic Span | `autonomous.py` | Đánh giá kết quả sàng lọc ban đầu |
| 12 | `browser_simulate` | External API Span | `browser_agent.py` | Mô phỏng chính thức trên WQ Brain |
| 13 | `evaluate` | Deterministic Span | `evaluation_agent.py`, `evaluation.py` | Đánh giá chỉ số (Sharpe, Turnover, Fitness) |
| 14 | `analyze` | **LLM Node** | `analysis.py` (`DiagnosticAnalyzer`) | Phân tích chẩn đoán thất bại & định hướng sửa |
| 15 | `research_decision` | Deterministic / Sub-LLM | `autonomous.py` | Quyết định chuyển hướng: RETRY / PIVOT / KEEP |
| 16 | `optimize_agent` | Deterministic AST Loop | `optimizer.py` | Tối ưu hóa Post-IS bằng hill-climbing |
| 17 | `robustness_agent` | Deterministic Span | `robustness.py` | Kiểm tra tính bền vững (decay, noise) |
| 18 | `promotion_agent` | Deterministic Span | `promotion.py` | Phân hạng và thăng cấp Alpha |
| 19 | `submit_preflight` | Safety Gate Span | `autonomous.py` | Kiểm tra điều kiện & quota trước khi nộp |
| 20 | `browser_submit` | External API Span | `submission.py` | Nộp Alpha lên WQ Brain API/Platform |
| 21 | `reconcile` | Deterministic Span | `autonomous.py` | Đối soát trạng thái nộp ngoài hệ thống |
| 22 | `persist_memory` | Storage Span | `memory_protocol.py`, `ledger.py` | Ghi thông tin nghiên cứu vào DB/Memory |

---

## 3. Phát Hiện Chi Tiết Theo 4 Khía Cạnh Kiểm Toán

### 3.1. Hardcode & Bias (Thiên kiến & Hướng dẫn Cố định)

- **Issue #1.1 (High): Magic Numbers Viết Cứng Trong Diagnostic & Prompt Builders**
  - **Vị trí:** `src/brain_research/application/generation.py` (lines 1509, 2011), `src/brain_research/application/dynamic_diagnostic.py` (lines 76-86, 100, 112, 196, 205).
  - **Mô tả:** Viết cứng các ngưỡng `parent_turnover > 0.70`, `sharpe <= -0.50`, `0.37`, `0.10`, `1.25`, `1.00`, `50` làm giá trị fallback hoặc định thức kiểm tra trực tiếp thay vì truy xuất động từ `EvaluationPolicy`.
  - **Đánh giá:** Gây bias cố định vào logic reasoning và làm lệch phản hồi chẩn đoán khi người dùng thay đổi policy.

- **Issue #1.2 (High): Prescriptive Remediation (Chỉ Thị Sửa Lỗi Cưỡng Bức)**
  - **Vị trí:** `src/brain_research/application/generation.py` (line 1484, line 2143), `src/brain_research/application/dynamic_diagnostic.py` (suggested operators).
  - **Mô tả:** Inject văn bản chỉ thị trực tiếp vào prompt như `"Consider applying temporal smoothing, regime conditioning, or state persistence to reduce churn"` hoặc mẫu tham số `"(e.g. 1 or 5)"` và danh sách toán tử gợi ý viết cứng (`group_rank`, `ts_decay_linear`, `group_neutralize`).
  - **Vi phạm:** Vi phạm nguyên tắc `LLM_PROMPT_RULES.md` (Objective Diagnostic Feedback - chỉ báo cáo chỉ số định lượng, không định hướng công thức cố định).

- **Issue #1.3 (Medium): Static Paper Keyword Mapping (Ánh Xạ Bài Báo Cố Định)**
  - **Vị trí:** `src/brain_research/application/thematic_research.py` (lines 540-637).
  - **Mô tả:** Sử dụng bảng từ khóa viết cứng để ánh xạ hướng tác động, chân trời thời gian và proxy dữ liệu từ bài báo nghiên cứu, hạn chế khả năng trích xuất linh hoạt của LLM.

---

### 3.2. Node-to-Node Linkage (Liên Kết Dữ Liệu Giữa Các Node)

- **Issue #2.1 (Critical): Crash Đột Ngột Tại `planner_agent` Do Chuỗi Placeholder 'PENDING_GENERATION'**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (lines 1978, 2043).
  - **Root Cause:** Trong chế độ `direct_api`, candidate được khởi tạo với biểu thức giả `'PENDING_GENERATION'`. Khi chảy đến Node 6 (`planner_agent`), hàm phân tích AST cố gắng parse chuỗi này và văng ngoại lệ `ValueError: Invalid syntax`, dừng toàn bộ quá trình nghiên cứu.

- **Issue #2.2 (High): Router Rơi Vào Dừng Graph (`__end__`) Khi Vi Phạm AST Validation (Node 8)**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (lines 2775, 6205).
  - **Root Cause:** Node 8 (`static_validate`) đánh dấu candidate trạng thái `BLOCKED` khi vi phạm AST. Router `_route_after_persist` không xử lý trạng thái `BLOCKED`, đẩy Graph thẳng về `__end__` thay vì quay lại `expression_agent` hoặc chuyển sang candidate tiếp theo trong hàng đợi.

- **Issue #2.3 (High): Đứt Đoạn Ngữ Cảnh Chẩn Đoán Khi Pivot Giả Thuyết (Nodes 14 -> 15 -> 4)**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (lines 1127-1420).
  - **Root Cause:** Khi Node 15 (`research_decision`) đưa ra quyết định `NEW_HYPOTHESIS` hoặc `PIVOT`, Node 5 (`_hypothesis_agent`) khởi tạo lại mà bỏ qua hoàn toàn các trường `reflection_directives`, `diagnostic_culprits`, `failure_context`, và `excluded_field_names` từ Node 14 (`analyze`). Giả thuyết mới được sinh ra một cách "mù" đối với các thất bại trước đó.

- **Issue #2.4 (Medium): Bỏ Qua Ngữ Cảnh Thất Bại Trong Lọc Sàng Lọc (Node 11)**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (lines 3441-3505).
  - **Root Cause:** `_screening_evaluate` đánh dấu candidate bị `REJECTED_EARLY` nhưng không tạo `failure_context` hay `reflection_directives`, khiến downstream không ghi nhận lý do thất bại sàng lọc.

---

### 3.3. Context Completeness Around LLM Nodes (Đầy Đủ Ngữ Cảnh Tại LLM Nodes)

- **Issue #3.1 (High): Cắt Cụt Cơ Chế Kinh Tế Giữa Chừng Do Cắt Xén Chuỗi (`max_chars=350`)**
  - **Vị trí:** `src/brain_research/application/context_compiler.py` (line 238).
  - **Bằng chứng Thực tế:** Trong file trace runtime `.local/gen_prompts_and_outputs.txt` và `trace_spans`, prompt cho `gen_2`, `gen_5`, `gen_7` bị cắt cụt giữa từ (ví dụ: `refl...`) hoặc giữa câu.
  - **Root Cause:** Hàm `truncate_at_sentence_boundary(mechanism, max_chars=350)` khi không tìm thấy dấu chấm câu trong 350 ký tự đầu tiên sẽ tự động slice cứng `mechanism[:350]`, làm hỏng tính toàn vẹn ngữ nghĩa của prompt gửi cho LLM.

- **Issue #3.2 (High): Loại Bỏ Kết Quả Nghiên Cứu (`research_packet.findings`) Khỏi Hypothesis Prompt**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (line 1229).
  - **Root Cause:** Node `_hypothesis_agent` chỉ trích xuất phần `summary` hoặc `topic` của research packet, bỏ qua danh sách chi tiết `findings` (kết quả trích xuất từ bài báo/SEC filings), làm giảm tính căn cứ tài chính của giả thuyết.

- **Issue #3.3 (Medium): Trường `failure_context` Chỉ Ghi Không Đọc (Write-Only)**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (line 2122), `src/brain_research/application/generation.py`.
  - **Root Cause:** `GraphState.failure_context` được tính toán và lưu trữ chính xác (bao gồm observed metrics, active policy thresholds, signed deltas), nhưng `expression_agent` và `LLMAlphaGenerator` không hề đọc trường này khi dựng prompt sinh công thức mới.

- **Issue #3.4 (Medium): Giới Hạn Cắt Xén Ngữ Cảnh Prompt Quá Mức**
  - **Vị trí:** `src/brain_research/application/generation.py` (lines 1097, 1119, 1555, 1911).
  - **Root Cause:** Mô tả trường dữ liệu bị nén còn 256 ký tự; danh sách trường đưa vào prompt bị giới hạn cứng `max_fields=20`; lịch sử thử nghiệm trước đó chỉ lấy 2 mục gần nhất.

---

### 3.4. Pipeline Continuity & Persistence (Tính Liền Mạch Và Lưu Trữ)

- **Issue #4.1 (High): Cột `experiments.decision` Trong SQLite DB Trực Tiếp Bị NULL 100%**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (line 3932), `src/brain_research/application/service.py` (line 1026).
  - **Bằng chứng Thực tế:** Truy vấn `.local/brain-research.db` cho thấy 576 / 576 hàng trong bảng `experiments` có cột `decision` bị `NULL`.
  - **Root Cause:** Khởi tạo `CandidateExperiment` gán `evaluation=decision` nhưng để nguyên `decision=None`, khiến dịch vụ ghi cơ sở dữ liệu luôn lưu giá trị `NULL`.

- **Issue #4.2 (High): Mất Dấu Vết Telemetry Context Khi Chuyển Thread (`_ACTIVE_TRACE_CONTEXT`)**
  - **Vị trí:** `src/brain_research/application/tracing.py`, `src/brain_research/graph/autonomous.py`.
  - **Bằng chứng Thực tế:** Không có node nào trong 22 nodes của `autonomous.py` trả về `trace_context` trong dict cập nhật state. Khi chạy qua thread worker, `require_active_trace=True` thất bại và lặng lẽ loại bỏ các sub-spans, LLM metadata và điểm số telemetry.

- **Issue #4.3 (Medium): Vòng Lặp Phản Hồi Bộ Nhớ Dài Hạn Không Được Khai Thác (`persist_memory`)**
  - **Vị trí:** `src/brain_research/graph/autonomous.py` (lines 5800+), `src/brain_research/graph/workflow.py`.
  - **Root Cause:** Node 22 (`persist_memory`) ghi nhận tri thức nghiên cứu vào SQLite DB. Tuy nhiên, khi một phiên nghiên cứu mới khởi tạo (`load_policy` -> `load_catalog`), hệ thống không truy xuất lại các tri thức đã lưu để nạp vào prompt cho `hypothesis_agent` hay `expression_agent`.

---

## 4. Root Cause & Severity Matrix (Bảng Nguyên Nhân Gốc & Mức Độ Nghiêm Trọng)

| ID | Tên Vấn Đề | Vị trí File & Line | Root Cause chính | Severity |
|---|---|---|---|---|
| **ISSUE-01** | Candidate 'PENDING_GENERATION' gây Crash tại `planner_agent` | `autonomous.py`:1978, 2043 | Parse AST trên chuỗi tạm khi chưa sinh công thức thực tế | **CRITICAL** |
| **ISSUE-02** | AST Validation failure rơi vào `__end__` dừng Graph | `autonomous.py`:2775, 6205 | Router `_route_after_persist` thiếu nhánh xử lý status `BLOCKED` | **HIGH** |
| **ISSUE-03** | Mất phản hồi chẩn đoán khi Pivot giả thuyết | `autonomous.py`:1127-1420 | `_hypothesis_agent` không kế thừa directives/culprits/failures | **HIGH** |
| **ISSUE-04** | Magic numbers & Prescriptive text trong Prompts | `generation.py`:1484, 1509, 2011 | Hardcode chuỗi hướng dẫn & ngưỡng cố định thay vì truy xuất policy | **HIGH** |
| **ISSUE-05** | Cắt cụt cơ chế kinh tế mid-sentence (`max_chars=350`) | `context_compiler.py`:238 | `truncate_at_sentence_boundary` slice cứng khi thiếu dấu chấm | **HIGH** |
| **ISSUE-06** | 100% NULL `experiments.decision` trong SQLite DB | `autonomous.py`:3932, `service.py`:1026 | Khởi tạo `CandidateExperiment` để `decision=None` | **HIGH** |
| **ISSUE-07** | Mất Telemetry Context qua Thread Worker | `tracing.py`, `autonomous.py` | Node state updates không trả về `trace_context` | **HIGH** |
| **ISSUE-08** | Bỏ qua `research_packet.findings` trong Giả thuyết | `autonomous.py`:1229 | Chỉ trích xuất summary/topic, bỏ qua danh sách findings thực tế | **MEDIUM** |
| **ISSUE-09** | `failure_context` bị cô lập (Write-Only) | `autonomous.py`:2122 | State lưu `failure_context` nhưng prompt builder không đọc | **MEDIUM** |
| **ISSUE-10** | Mất thông tin thất bại tại Screening Evaluation | `autonomous.py`:3441 | `_screening_evaluate` không populate failure_context | **MEDIUM** |
| **ISSUE-11** | Vòng lặp bộ nhớ dài hạn chỉ ghi không đọc | `autonomous.py`:5800+, `workflow.py` | Thiếu bước RAG Memory Query khi khởi tạo phiên mới | **MEDIUM** |
| **ISSUE-12** | Ánh xạ từ khóa bài báo cố định (`thematic_research`) | `thematic_research.py`:540-637 | Bảng từ khóa hardcoded thay vì LLM extraction | **LOW** |

---

## 5. Đề Xuất Ưu Tiên Sửa Lỗi (Prioritized Fix Roadmap)

> **Lưu ý:** Báo cáo này CHỈ KIỂM TOÁN. Không thực thi sửa đổi mã nguồn trong lượt này.

### Ưu tiên 1: Sửa các lỗi Critical & High gãy luồng dữ liệu (Immediate Data-Flow Continuity Fixes)
1. **Fix ISSUE-01 (Planner Crash):** Sửa `planner_agent` để kiểm tra nếu candidate expression là `'PENDING_GENERATION'` hoặc chưa sẵn sàng thì tạm thời sử dụng mô tả giả thuyết để lập kế hoạch thay vì văng exception AST parser.
2. **Fix ISSUE-02 (AST Router Drop):** Cập nhật router `_route_after_persist` và `_route_after_static_validate` trong `autonomous.py` để khi candidate bị `BLOCKED` do vi phạm AST, Graph sẽ quay lại `expression_agent` với `reflection_directives` tương ứng hoặc chuyển sang candidate kế tiếp trong `candidate_queue`.
3. **Fix ISSUE-03 (Diagnostic Continuity on Pivot):** Cập nhật `_hypothesis_agent` để khi khởi tạo giả thuyết mới từ quyết định `PIVOT` / `REMEDIATE`, luôn kế thừa và đưa `reflection_directives`, `diagnostic_culprits`, và `excluded_field_names` từ state cũ vào prompt của LLM.
4. **Fix ISSUE-06 (SQLite Decision NULL Fix):** Trong `autonomous.py:3932`, gán chính xác `decision=decision` khi tạo `CandidateExperiment`.

### Ưu tiên 2: Khử thiên kiến & Đảm bảo tính đầy đủ ngữ cảnh (Debiasing & Context Completeness)
5. **Fix ISSUE-04 (Prompt Debiasing):** Thay thế toàn bộ magic numbers (`0.70`, `-0.50`, v.v.) và văn bản gợi ý công thức cưỡng bức (`Consider applying...`, `(e.g. 1 or 5)`) bằng các chỉ số định lượng khách quan trích xuất trực tiếp từ `EvaluationPolicy`.
6. **Fix ISSUE-05 (Sentence Truncation Resilience):** Cập nhật `truncate_at_sentence_boundary` trong `context_compiler.py` để fallback về ngắt từ gần nhất thay vì cắt ngang từ khi không tìm thấy dấu chấm câu.
7. **Fix ISSUE-08 & ISSUE-09 (Findings & Failure Context Inclusion):** Truyền trực tiếp `research_packet.findings` vào prompt khởi tạo giả thuyết và nạp `failure_context` vào `LLMAlphaGenerator` để phản ánh đúng sai lệch metric.

### Ưu tiên 3: Hoàn thiện Observability & Memory Feedback Loop
8. **Fix ISSUE-07 (Telemetry Context Propagation):** Đảm bảo mọi node handler trong `autonomous.py` bảo toàn và trả về `trace_context` trong dict cập nhật của `GraphState`.
9. **Fix ISSUE-11 (Memory Retrieval Loop):** Bổ sung bước đọc bộ nhớ lịch sử từ SQLite/Vector store trong `load_catalog` / `research_agent` để tái sử dụng các bài học alpha thất bại/thành công từ các đợt nghiên cứu trước.

---
*Báo cáo được tổng hợp tự động từ 5 đợt kiểm toán chuyên sâu độc lập trên codebase và dữ liệu runtime.*
