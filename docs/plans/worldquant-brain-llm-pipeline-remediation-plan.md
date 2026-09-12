# Kế Hoạch & Thiết Kế Sửa Lỗi Toàn Diện LLM Pipeline: Data-Flow, Debiasing, Ngữ Cảnh Và Telemetry (Plan & Spec: Comprehensive LLM Pipeline Remediation)

**Trạng thái:** DRAFTING / APPROVED FOR IMPLEMENTATION  
**Ngày lập:** 2026-03-31  
**Tác giả:** Prime Agent (WorldQuant Brain Orchestrator)  
**Tài liệu tham chiếu audit:** `docs/reports/worldquant-brain-llm-pipeline-audit-2026-03-31.md`  

---

## 1. Mục Tiêu & Phạm Vi (Objective & Scope)

Tài liệu này xác định thiết kế kỹ thuật, phạm vi thay đổi, điều kiện nghiệm thu, và quy trình triển khai cho 12 vấn đề (Issues 01-12) đã được phát hiện trong đợt kiểm toán LLM Pipeline.

### Mục tiêu cốt lõi:
1. **Liên kết dữ liệu (Data-Flow Continuity):** Khôi phục tính liền mạch giữa 22 graph nodes, đảm bảo không có ngoại lệ làm ngắt đứt graph, loại bỏ candidate vô lý hoặc văng router.
2. **Ngữ cảnh chẩn đoán (Diagnostic Feedback Lineage):** Bảo toàn phản hồi chẩn đoán (`reflection_directives`, `diagnostic_culprits`, `failure_context`, `excluded_field_names`) khi chuyển đổi giả thuyết (Pivot) hoặc sinh biểu thức mới.
3. **Khử thiên kiến (Prompt Debiasing):** Xóa bỏ 100% magic numbers viết cứng và văn bản gợi ý công thức cưỡng bức (prescriptive text), tuân thủ nghiêm ngặt `docs/dev_rules/LLM_PROMPT_RULES.md`.
4. **Cắt xén câu an toàn (Resilient Sentence Truncation):** Không bao giờ làm cắt cụt từ/câu mid-word trong prompt.
5. **Toàn vẹn dữ liệu & Telemetry (Persistence & Observability):** Đảm bảo cột `experiments.decision` trong SQLite DB không bị NULL, truyền `trace_context` qua thread worker, và kết nối vòng lặp đọc bộ nhớ lịch sử.
6. **Xác nhận thực nghiệm (Real Run Verification):** Kiểm chứng bằng 1 lượt chạy tạo alpha thật (live/simulated alpha run) xác nhận pipeline chạy mượt mà từ đầu đến cuối không có lỗi.

---

## 2. Chi Tiết Các Thay Đổi Kỹ Thuật Theo Nhóm Vấn Đề (Technical Specification)

### Nhóm A: Data-Flow Continuity & Crash Fixes (Issues 01, 02, 03, 06)

#### A1. Fix ISSUE-01 (`planner_agent` crash với `'PENDING_GENERATION'`)
- **File:** `src/brain_research/graph/autonomous.py` (lines 1978, 2043)
- **Giải pháp:** Trong `_planner_agent`, kiểm tra xem `candidate.expression` có bằng `'PENDING_GENERATION'` hoặc chưa được sinh không. Nếu đúng, sử dụng `hypothesis_card.statement` hoặc `research_packet.summary` để lập kế hoạch thử nghiệm thay vì gọi AST parser parse chuỗi placeholder.
- **Tiêu chuẩn nghiệm thu:** Không văng `ValueError: Invalid syntax` khi chạy ở chế độ `direct_api` với candidate chưa sinh công thức.

#### A2. Fix ISSUE-02 (Router rơi vào `__end__` khi AST Validation vi phạm)
- **File:** `src/brain_research/graph/autonomous.py` (lines 2775, 6205)
- **Giải pháp:** Cập nhật `_route_after_static_validate` và `_route_after_persist`. Khi status candidate là `BLOCKED`, router kiểm tra xem còn candidate trong `candidate_queue` không. Nếu còn, chuyển sang candidate tiếp theo; nếu không còn, chuyển về `expression_agent` kèm `reflection_directives` báo lỗi AST thay vì trả về `__end__`.
- **Tiêu chuẩn nghiệm thu:** Khi 1 candidate lỗi AST, graph tiếp tục xử lý candidate sau hoặc sinh lại biểu thức mới, không dừng hẳn.

#### A3. Fix ISSUE-03 (Bảo toàn phản hồi chẩn đoán khi Pivot giả thuyết)
- **File:** `src/brain_research/graph/autonomous.py` (lines 1127-1420)
- **Giải pháp:** Trong `_hypothesis_agent`, khi `research_decision` là `NEW_HYPOTHESIS` hoặc `PIVOT`, không reset sạch state chẩn đoán. Truyền `reflection_directives`, `diagnostic_culprits`, `failure_context`, và `excluded_field_names` từ state cũ vào prompt của `hypothesis_agent` và `ResearchLab`.
- **Tiêu chuẩn nghiệm thu:** LLM sinh giả thuyết mới biết rõ nguyên nhân thất bại và các trường bị cấm của vòng lặp trước.

#### A4. Fix ISSUE-06 (SQLite `experiments.decision` bị 100% NULL)
- **File:** `src/brain_research/graph/autonomous.py` (line 3932), `src/brain_research/application/service.py` (line 1026)
- **Giải pháp:** Trong `_evaluate`, khi khởi tạo `CandidateExperiment`, gán chính xác `decision=decision` thay vì chỉ gán `evaluation=decision`.
- **Tiêu chuẩn nghiệm thu:** Mọi hàng mới ghi vào bảng `experiments` trong SQLite DB đều chứa giá trị `decision` hợp lệ (`ACCEPT`, `REJECT`, v.v.).

---

### Nhóm B: Debiasing & Context Completeness (Issues 04, 05, 08, 09, 10, 12)

#### B1. Fix ISSUE-04 (Xóa bỏ Magic Numbers & Prescriptive Remediation Text)
- **Files:** `src/brain_research/application/generation.py`, `src/brain_research/application/dynamic_diagnostic.py`
- **Giải pháp:** 
  1. Loại bỏ các chuỗi viết cứng như `"Consider applying temporal smoothing..."`, `"(e.g. 1 or 5)"`.
  2. Thay thế các con số hardcoded (`0.70`, `-0.50`, `0.37`, `1.25`, v.v.) bằng các tham số trích xuất động từ `EvaluationPolicy` truyền từ `GraphState`.
  3. Cung cấp phản hồi chẩn đoán thuần định lượng (observed metrics vs policy threshold) mà không gợi ý công thức cố định.
- **Tiêu chuẩn nghiệm thu:** Tuân thủ 100% `LLM_PROMPT_RULES.md`, kiểm tra unit test prompt không chứa magic numbers hay prescriptive text.

#### B2. Fix ISSUE-05 (Cắt câu an toàn - Resilient Truncation)
- **File:** `src/brain_research/application/context_compiler.py` (line 238)
- **Giải pháp:** Cập nhật `truncate_at_sentence_boundary(text, max_chars)`. Nếu không tìm thấy dấu chấm câu (`.`, `!`, `?`) trong `max_chars`, fallback tìm khoảng trắng gần nhất `<= max_chars` để cắt theo từ thay vì cắt thô `text[:max_chars]`.
- **Tiêu chuẩn nghiệm thu:** Chuỗi sau khi cắt không bao giờ bị dở dang giữa chừng một từ.

#### B3. Fix ISSUE-08 & ISSUE-09 (Đưa `research_packet.findings` & `failure_context` vào Prompts)
- **Files:** `src/brain_research/graph/autonomous.py`, `src/brain_research/application/generation.py`
- **Giải pháp:** 
  1. Trong `_hypothesis_agent`, bổ sung danh sách `research_packet.findings` vào `historical_memory_context` và prompt sinh giả thuyết.
  2. Trong `expression_agent` và `LLMAlphaGenerator`, đọc `GraphState.failure_context` và inject thông tin metric sai lệch vào prompt sinh Alpha.
- **Tiêu chuẩn nghiệm thu:** Prompt thực tế gửi tới LLM chứa nội dung findings thực tế và thông số delta metric thất bại.

#### B4. Fix ISSUE-10 & ISSUE-12 (Screening Failure Context & Dynamic Paper Mapping)
- **Files:** `src/brain_research/graph/autonomous.py`, `src/brain_research/application/thematic_research.py`
- **Giải pháp:**
  1. Trong `_screening_evaluate`, ghi nhận `failure_context` khi candidate bị `REJECTED_EARLY`.
  2. Cho phép `thematic_research.py` linh hoạt trích xuất thông tin bài báo thay vì chỉ dùng bảng từ khóa cố định.

---

### Nhóm C: Observability & Memory Feedback Loop (Issues 07, 11)

#### C1. Fix ISSUE-07 (Bảo toàn Telemetry Context qua Threads)
- **Files:** `src/brain_research/graph/autonomous.py`, `src/brain_research/application/tracing.py`
- **Giải pháp:** Đảm bảo mọi node handler trong `autonomous.py` bảo toàn và trả về `trace_context` trong dict cập nhật của `GraphState`.
- **Tiêu chuẩn nghiệm thu:** Các sub-spans và điểm số telemetry được kết nối đúng cha-con trong Langfuse/tracing log.

#### C2. Fix ISSUE-11 (Vòng lặp đọc bộ nhớ lịch sử Memory Retrieval Loop)
- **Files:** `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/workflow.py`
- **Giải pháp:** Trong `load_catalog` hoặc `research_agent`, gọi hàm đọc bộ nhớ lịch sử từ SQLite DB (`ResearchMemory` / ledger) và nạp danh sách các bài học Alpha đã từng chạy vào state/prompt.
- **Tiêu chuẩn nghiệm thu:** Một phiên nghiên cứu mới biết được các bài học và công thức độc hại từ các lượt chạy trước.

---

## 3. Phân Công Subagents & Phạm Vi Nhiệm Vụ (Subagent Task Allocation)

Chúng ta sẽ phân chia công việc cho 4 subagents thực thi song song:

1. **`fix-subagent-group-a` (Data-Flow Continuity & Crash Fixes)**:
   - Đảm nhận: ISSUE-01, ISSUE-02, ISSUE-03, ISSUE-06
   - Scope: `src/brain_research/graph/autonomous.py`, `src/brain_research/application/service.py`

2. **`fix-subagent-group-b1` (Prompt Debiasing & Prescriptive Removal)**:
   - Đảm nhận: ISSUE-04, ISSUE-12
   - Scope: `src/brain_research/application/generation.py`, `dynamic_diagnostic.py`, `thematic_research.py`

3. **`fix-subagent-group-b2` (Context Completeness & Truncation)**:
   - Đảm nhận: ISSUE-05, ISSUE-08, ISSUE-09, ISSUE-10
   - Scope: `src/brain_research/application/context_compiler.py`, `autonomous.py`, `generation.py`

4. **`fix-subagent-group-c` (Telemetry Context & Memory Retrieval Loop)**:
   - Đảm nhận: ISSUE-07, ISSUE-11
   - Scope: `src/brain_research/application/tracing.py`, `autonomous.py`, `workflow.py`

---

## 4. Quy Trình Nghiệm Thu & Audit Sau Khi Fix (Verification Protocol)

1. **Unit & Integration Test Check**: Chạy `uv run pytest tests/unit -m "not slow" -q` đảm bảo toàn bộ bộ unit test vượt qua 100%.
2. **Static Check & Type Check**: Chạy `uv run ruff check src tests main.py` và `uv run python -m compileall -q src tests main.py`.
3. **Evidence Tạo Alpha Thật (Real Alpha Generation Run)**:
   - Chạy 1 lượt nghiên cứu tạo Alpha với `uv run python main.py run --max-iterations 1`.
   - Kiểm tra log, SQLite DB (`.local/brain-research.db`), và trace log xác nhận:
     - 0 ngoại lệ/crash
     - Cột `experiments.decision` có dữ liệu hợp lệ (không NULL)
     - Giả thuyết và prompt không bị cắt cụt từ giữa chừng
     - Phản hồi chẩn đoán truyền đúng qua các vòng lặp
