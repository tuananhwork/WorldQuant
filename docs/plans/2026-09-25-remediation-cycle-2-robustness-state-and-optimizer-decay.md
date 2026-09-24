# Kế hoạch Triển khai Chu kỳ 2: Khắc phục Lệch pha Trạng thái Robustness, Sửa Cắt cụt Decay và Chống Timeout Mạng

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-09-25  
**Mục tiêu:** Khắc phục triệt để 4 nhóm lỗi cốt lõi phát hiện trong Chu kỳ 2 (`audit-logic-flow-run-a6fd28bf.md` và `audit-llm-context-run-a6fd28bf.md`), mở khóa việc thăng cấp cho 2 Alpha đã đạt chuẩn WorldQuant Brain (Sharpe 1.30–1.38, Fitness 1.11–1.21), sửa thuật toán bóc tách decay, khơi thông bộ lọc intent cho optimizer và chống dừng loop do timeout mạng.  
**Nguồn tham chiếu:**
- `docs/reports/audit-logic-flow-run-a6fd28bf.md`
- `docs/reports/audit-llm-context-run-a6fd28bf.md`
- `docs/decisions/107-remediate-robustness-state-sync-and-ast-root-sanitizer.md`
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `docs/dev_rules/CLAUDE.md`  
**Assumptions:**
- Các alpha đã pass trong `robustness_agent` (`0mXj17J8`, `d5bKNO6J`) là authoritative và đã được xác thực 100% trên WorldQuant Brain API.  
**Tác giả / Agent:** Lead Orchestrator  
**Change log:** 2026-09-25 — Khởi tạo kế hoạch remediation Chu kỳ 2.

---

## 1. Phân Rã Nhiệm Vụ (Work Breakdown Structure)

### Subagent 1: Robustness State Synchronization & Optimizer Intent Binding
- **Phạm vi file:**
  - `src/brain_research/graph/nodes/decision_promotion.py`
  - `src/brain_research/graph/nodes/common.py`
  - `src/brain_research/application/pipeline_contracts.py`
  - `src/brain_research/graph/nodes/persistence_nodes.py`
- **Nhiệm vụ cụ thể:**
  1. **Đồng bộ biến thể pass tại `_robustness_agent` (`decision_promotion.py` dòng 374-390):** Khi `robustness_report.passed == True`, cập nhật ngay `output["candidate"]`, `output["simulation"]`, `output["evaluation"]` bằng thông tin của biến thể đã pass (`best_variant` hoặc `robust_candidate`), bảo đảm `promotion_agent` đọc đúng số liệu xuất sắc (Sharpe 1.30–1.38, Fitness 1.11–1.21) thay vì evaluation cũ của ứng viên trượt.
  2. **Khơi thông `_bind_candidate_to_current_contract` (`common.py` dòng 413-422):** Sửa điều kiện kiểm tra intent gate: bổ sung `or bool(candidate.field_intents) or gate.simulation_allowed` để không chặn 100% biến thể của optimizer.
  3. **Định tuyến có điều kiện tại `_route_after_optimize` (`persistence_nodes.py` dòng 375-393):** Chỉ chuyển vào `robustness_agent` nếu ứng viên thực sự đạt chuẩn Near-Pass hoặc cải thiện, tránh đẩy mù các ứng viên trượt vào làm ngập log `INCONCLUSIVE`.

### Subagent 2: AST Root Sanitizer, Timeout Resilience & State Hygiene
- **Phạm vi file:**
  - `src/brain_research/ast/transformations.py`
  - `src/brain_research/graph/nodes/expression_nodes.py`
  - `src/brain_research/config.py`
  - `src/brain_research/graph/nodes/decision_nodes.py`
- **Nhiệm vụ cụ thể:**
  1. **Sửa `sanitize_ast_root_wrappers` (`transformations.py` dòng 1208-1284):** Chỉ bóc tách các toán tử `ts_decay_linear` và `group_neutralize` ở gốc ngoài cùng (root spine); TUYỆT ĐỐI KHÔNG đệ quy vào các nhánh con bên trong biểu thức toán học, bảo toàn nguyên vẹn `ts_decay_linear(ts_zscore(...), 10)` nội tầng và giữ đúng tham số `decay` của nút gốc.
  2. **Chống dừng toàn bộ Loop khi gặp ReadTimeout (`expression_nodes.py` dòng 620-647):** Khi bắt lỗi timeout mạng của LLM, không gán `status = PAUSED` làm tắt cả vòng lặp 1000 iterations. Chỉ gán `status = FAILED` hoặc `GENERATION_FAILED` cho riêng candidate/iteration đó để vòng lặp tiếp tục iteration tiếp theo.
  3. **Điều chỉnh cấu hình Timeout (`config.py`):** Nâng `llm_timeout_seconds = 120.0` (từ 60.0) và giảm `llm_max_retries = 2` để mô hình `gemini-3.8-flash-high` có đủ thời gian suy luận sâu cho các prompt lớn mà không dội request liên tục lên proxy. Cập nhật `evaluation_min_fitness = 1.0`.
  4. **Dọn dẹp State khi chuyển `NEW_HYPOTHESIS` (`decision_nodes.py`):** Xóa sạch `reflection_directives`, `diagnostic_culprits`, `failure_context` khi đổi giả thuyết mới để tránh prompt bị phình to (Prompt Bloat).

### Subagent 3: Research Synthesis, Vector Search Bug & Price Field Filter
- **Phạm vi file:**
  - `src/brain_research/application/research_synthesis.py`
  - `src/brain_research/application/context_compiler.py`
  - `src/brain_research/agents/alpha_agent.py`
- **Nhiệm vụ cụ thể:**
  1. **Sửa lỗi TypeError tại `research_synthesis.py:512`:** Xóa tham số thừa `catalog=cat` khi gọi `search_vector_datafields`.
  2. **Bảo toàn từ khóa nghiên cứu mới (`research_synthesis.py` dòng 521-578):** Không ghi đè từ khóa của LLM bằng 6 trường alphabet đầu tiên khi vector search hoạt động bình thường.
  3. **Sửa lỗi nhận diện Price Volume trong `context_compiler.py:1199-1220`:** Cập nhật hàm `is_price` để chỉ nhận diện trường thuộc category Price Volume thực sự, không nhận nhầm `anl4_..._low/high` hay `return_assets`.
  4. **Không nuốt ngoại lệ Timeout thành rỗng trong `alpha_agent.py`:** Đảm bảo khi timeout xảy ra, lỗi được truyền rõ ràng lên decision nodes.

---

## 2. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. Khi `robustness_agent` tìm thấy biến thể pass, `state["candidate"]` và `state["evaluation"]` được cập nhật đúng; `promotion_agent` duyệt PASS và chuyển tiếp sang `submit_preflight` -> `browser_submit`.
2. `sanitize_ast_root_wrappers` giữ nguyên các hàm decay nội bộ và gán đúng tham số decay gốc vào `simulation_settings`.
3. Khi gặp `ReadTimeout` của LLM, vòng lặp không bị dừng ở `PAUSED`, mà bỏ qua hoặc retry an toàn để tiếp tục chạy tới 1000 iterations.
4. Lỗi `TypeError` tại `research_synthesis.py` biến mất 100%.
5. Toàn bộ unit tests liên quan vượt qua 100%.
