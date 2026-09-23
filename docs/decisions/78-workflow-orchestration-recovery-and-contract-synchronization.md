# Quyết định Kiến trúc 78: Đồng bộ Hợp đồng Cấp phát trong Recovery Gate, Chuẩn hóa Vòng đời Iteration & Tương thích Đánh giá Fitness WQ Brain

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Subagent 1 - Workflow Logic Auditor  
**Mục tiêu:** Khắc phục triệt để lỗi bất đồng bộ hợp đồng cấp phát (`allocation_contract`) khi phục hồi giả thuyết từ hàng đợi trong `planner_agent`, đồng bộ vòng đời bản ghi `iterations` trong cơ sở dữ liệu SQLite/PostgreSQL, và nâng cao độ chính xác của phản hồi chẩn đoán `LOW_FITNESS` theo chuẩn WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/reports/audit-trace-b427fbba-workflow-logic.md`
- `docs/plans/worldquant-brain-workflow-orchestration-and-contract-sync.md`
- `src/brain_research/graph/nodes/planning_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `src/brain_research/persistence/runtime.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/config.py`
**Phạm vi tác động:** `src/brain_research/graph/nodes/`, `src/brain_research/persistence/`, `src/brain_research/application/`, `src/brain_research/config.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán chuyên sâu Trace `b427fbba0a62cd53c272fd46ed39ac66` (Run ID: `run-92fa725b-9783-489b-b2a2-d16e714e282e`), hệ thống đã sản sinh thành công 12 Alpha đạt Sharpe >= 1.20 (đỉnh cao: Sharpe 1.32, Fitness 0.86, PnL $2.59M), nhưng bị dừng oan ở trạng thái `BLOCKED` tại Iteration 16.

Kiểm toán phát hiện các vấn đề kiến trúc cốt lõi:
1. **Lệch Hợp đồng Cấp phát (Contract Desynchronization):** Khi `planner_agent` phát hiện giả thuyết hiện tại không khả thi trên catalog hiện hành và gọi `_pop_next_supported_hypothesis` để chuyển sang giả thuyết tiếp theo trong hàng đợi, state `allocation_contract` không được đồng bộ hóa lại. Khi đến node `browser_simulate`, hàm kiểm tra hợp đồng `_allocation_contract_mismatches` phát hiện danh sách từ khóa không khớp và kích hoạt rào chắn fail-closed khóa run thành `BLOCKED`.
2. **Mâu thuẫn Ngưỡng & Mù Phản hồi Chẩn đoán Fitness:** Ngưỡng policy nội bộ `min_fitness = 0.70` trong khi WorldQuant Brain API kiểm tra `LOW_FITNESS` với `limit = 1.0`. Khi alpha đạt Fitness 0.86 bị fail check platform, `DynamicDiagnosticEngine` so sánh `fitness (0.86) >= min_fit (0.70)` nên bỏ qua không sinh phản hồi chẩn đoán và chỉ dẫn tối ưu giảm turnover cho LLM.
3. **Treo Trạng thái Iteration trong Persistence:** Bảng `iterations` không cập nhật trạng thái `COMPLETED` cho các vòng lặp trung gian trước đó khi vòng lặp mới được khởi tạo.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bắt buộc Đồng bộ Allocation Contract tại Tầng Planner Recovery
- Khi `_planner_agent` kích hoạt `_pop_next_supported_hypothesis`, bắt buộc phải gọi `_sync_allocation_contract_with_hypothesis` với giả thuyết mới được pop và cập nhật đồng bộ vào `state["allocation_contract"]`.
- Bảo đảm `allocation_contract` phản ánh chính xác 100% `target_categories`, `target_keywords`, `candidate_fields` của giả thuyết mới trước khi chuyển sang các node sinh biểu thức (`expression_agent`) và mô phỏng (`browser_simulate`).

### 2.2. Nhận biết Ngưỡng Platform Thực tế trong Dynamic Diagnostic
- Nâng cấp `DynamicDiagnosticEngine` để nhận biết lỗi `WQ_CHECK_FAILED:LOW_FITNESS` và check limit từ WQ Brain API (1.0). Khi gặp lỗi này, luôn sinh ra `DiagnosticFeedback` loại `LOW_FITNESS` kèm các toán tử giảm churn (`ts_decay_linear`, `trade_when`, `group_rank`) để định hướng LLM tối ưu hóa fitness vượt mốc 1.0.
- Cập nhật giá trị mặc định `evaluation_min_fitness` trong `config.py` lên `1.0`.

### 2.3. Quản lý Vòng đời Iteration Record Chuẩn mực
- Trong hàm `save_state` của `Repository`, khi một bản ghi `IterationRecord` mới được tạo (e.g. `iteration-2`), tự động tìm kiếm các bản ghi `IterationRecord` trước đó của cùng `run_id` đang ở trạng thái `RUNNING` và cập nhật thành `COMPLETED` kèm mốc thời gian `completed_at = now`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tính liên tục của Workflow:** Loại bỏ hoàn toàn sự cố dừng đột ngột ở trạng thái `BLOCKED` khi chuyển đổi giả thuyết hợp lệ trong hàng đợi.
- **Khả năng quan sát & Khôi phục (Observability & Replayability):** Bảng `iterations` trong DB phản ánh chính xác tiến trình thời gian thực thi của từng chu kỳ.
- **Rủi ro hồi quy:** Không có; các rào chắn fail-closed vẫn được duy trì nguyên vẹn đối với các vi phạm contract thực sự.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

- **Test Coverage:** Bổ sung test suite `tests/unit/test_workflow_recovery_contract_sync.py` bao phủ:
  1. Đồng bộ `allocation_contract` trong `_pop_next_supported_hypothesis`.
  2. Chuỗi pipeline qua `browser_simulate` an toàn sau recovery.
  3. Cập nhật `COMPLETED` cho iteration cũ trong `save_state`.
  4. Sinh chẩn đoán `LOW_FITNESS` khi gặp `WQ_CHECK_FAILED:LOW_FITNESS`.
- Toàn bộ 100% test suite unit pass, linting ruff và mypy không phát sinh cảnh báo.
