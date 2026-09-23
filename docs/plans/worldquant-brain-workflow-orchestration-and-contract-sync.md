# Kế hoạch Triển khai: Sửa Chữa Toàn diện Logic Điều phối Workflow, Đồng bộ Hợp đồng Cấp phát & Vòng đời Persistence (Master Remediation Plan)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-22  
**Tác giả / Agent:** Subagent 1 - Workflow Logic Auditor  
**Mục tiêu:** Khắc phục triệt để các phát hiện (Findings) trong Báo cáo Kiểm toán `docs/reports/audit-trace-b427fbba-workflow-logic.md` (Trace `b427fbba0a62cd53c272fd46ed39ac66`), bảo đảm pipeline LangGraph không bị dừng oan ở trạng thái `BLOCKED`, đồng bộ hoàn hảo hợp đồng cấp phát (Allocation Contract), hoàn thiện vòng đời Iteration và chuẩn hóa đánh giá Fitness theo tiêu chuẩn Live WorldQuant Brain.  
**Nguồn tham chiếu:**
- `docs/reports/audit-trace-b427fbba-workflow-logic.md`
- `docs/decisions/78-workflow-orchestration-recovery-and-contract-synchronization.md`
- `src/brain_research/graph/nodes/planning_nodes.py`
- `src/brain_research/graph/nodes/hypothesis_contract.py`
- `src/brain_research/persistence/runtime.py`
- `src/brain_research/application/dynamic_diagnostic.py`
- `src/brain_research/config.py`
- `src/brain_research/application/service.py`

---

## 1. Phạm vi & Giả định (Scope & Assumptions)

### 1.1. Phạm vi (Scope)
1. **Fix FINDING-CRIT-01 (Đồng bộ Allocation Contract trong Recovery Gate):**
   - Cập nhật `_pop_next_supported_hypothesis` và `_planner_agent` trong `src/brain_research/graph/nodes/planning_nodes.py` để đồng bộ lại `allocation_contract` với `_sync_allocation_contract_with_hypothesis` khi phục hồi hoặc chuyển đổi giả thuyết từ hàng đợi.
2. **Fix FINDING-CRIT-02 & Dynamic Diagnostic (Mâu thuẫn Ngưỡng Fitness & Phản hồi Chẩn đoán):**
   - Nâng cấp `DynamicDiagnosticEngine` trong `src/brain_research/application/dynamic_diagnostic.py` để nhận diện check limit từ WorldQuant Brain API khi gặp lỗi `WQ_CHECK_FAILED:LOW_FITNESS`, luôn tạo `DiagnosticFeedback` định lượng về giảm turnover / tăng fitness ngay cả khi metrics cục bộ đã vượt ngưỡng min_fitness thấp của policy.
   - Chuẩn hóa `evaluation_min_fitness` mặc định trong `config.py` và `service.py` lên `1.0` (phù hợp chuẩn USA / TOP3000 / delay 1 của WQ Brain).
3. **Fix FINDING-HIGH-02 (Vòng đời Iteration Record trong Database):**
   - Trong `src/brain_research/persistence/runtime.py` (`save_state`), khi tạo một `IterationRecord` mới cho `iteration_id` (ví dụ `iteration-2`), tự động cập nhật các bản ghi iteration trước đó của cùng `run_id` đang có `status == 'RUNNING'` sang `status = 'COMPLETED'` và gán `completed_at = now`.
4. **Fix FINDING-MED-02 (Bảo toàn Known Correlations):**
   - Đảm bảo khi lưu trữ state trong `service.py` / `runtime.py`, các tương quan đã phát hiện từ `checks` hoặc `research_memory` được lưu bền vững vào bảng `known_correlations`.
5. **Kiểm thử TDD Toàn diện:**
   - Viết test unit kiểm tra độc lập từng trường hợp (Red-Green-Refactor), bảo đảm độ phủ >= 80% và 100% test pass.

### 1.2. Giả định & Ràng buộc (Assumptions & Constraints)
- Tuân thủ nguyên tắc Immutability: Tạo mới hoặc sao chép immutable Pydantic models / dicts, không đột biến tham số tại chỗ.
- Tuân thủ nguyên tắc 100% Pure English Prompting & Dynamic Policy.
- Không làm ảnh hưởng đến các rào chắn bảo vệ an toàn sẵn có (fail-closed, activity preflight, quota guard).

---

## 2. Kế hoạch Thực hiện Từng Bước (Step-by-Step Action Plan)

### Bước 1: Viết Tests Unit Mới (TDD - Phase Red)
Tạo tập tin kiểm thử `tests/unit/test_workflow_recovery_contract_sync.py`:
- Test 1: `test_planner_recovery_syncs_allocation_contract`: Kiểm tra khi `_planner_agent` gặp giả thuyết unsupported và pop giả thuyết mới từ queue, `allocation_contract` được cập nhật đồng bộ với keyword và category của giả thuyết mới, không còn giữ keyword cũ.
- Test 2: `test_simulation_contract_validation_passes_after_planner_recovery`: Kiểm tra chuỗi node `planner_agent -> expression_agent -> static_validate -> dedupe -> browser_simulate` chạy thông suốt và không bị chặn bởi `ALLOCATION_CONTRACT_BLOCKED`.
- Test 3: `test_iteration_record_lifecycle_transitions_completed`: Kiểm tra `save_state` chuyển trạng thái iteration cũ sang `COMPLETED` khi có iteration mới.
- Test 4: `test_dynamic_diagnostic_fitness_check_failure_feedback`: Kiểm tra khi `WQ_CHECK_FAILED:LOW_FITNESS` xuất hiện, chẩn đoán `LOW_FITNESS` luôn được sinh với threshold của platform.

### Bước 2: Cập nhật Mã Nguồn (Phase Green)
1. Chỉnh sửa `src/brain_research/graph/nodes/planning_nodes.py`:
   - Import `_sync_allocation_contract_with_hypothesis` từ `hypothesis_contract.py`.
   - Trong `_planner_agent`, khi `_pop_next_supported_hypothesis` trả về `popped_hyp`, gọi `synced_contract = _sync_allocation_contract_with_hypothesis(current.allocation_contract, popped_hyp, new_packet or current.research_packet)`.
   - Cập nhật `current` và `popped_hypothesis_update` với `allocation_contract: synced_contract`.
2. Chỉnh sửa `src/brain_research/persistence/runtime.py`:
   - Trong `save_state`, truy vấn và cập nhật các `IterationRecord` trước đó của `run_id` sang `COMPLETED` và `completed_at = now`.
3. Chỉnh sửa `src/brain_research/application/dynamic_diagnostic.py`:
   - Kiểm tra thêm điều kiện `rejection_reasons` hoặc `external_checks` chứa `LOW_FITNESS` / `WQ_CHECK_FAILED:LOW_FITNESS`, trích xuất `limit` thực tế từ check để sinh `DiagnosticCue` chính xác.
4. Chỉnh sửa `src/brain_research/config.py`:
   - Cập nhật `evaluation_min_fitness: float | None = Field(default=1.0, ge=0.0, le=10.0)`.

### Bước 3: Kiểm chứng, Linting & Type-Checking (Phase Refactor)
- Chạy `uv run pytest tests/unit/test_workflow_recovery_contract_sync.py -q`.
- Chạy toàn bộ test suite: `uv run pytest tests/unit -m "not slow" -q`.
- Chạy Ruff: `uv run ruff check src tests main.py`.
- Chạy Mypy: `uv run mypy src/brain_research main.py`.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)
1. `_planner_agent` đồng bộ 100% `allocation_contract` khi recovery từ `hypothesis_queue`, triệt tiêu hoàn toàn lỗi `ALLOCATION_CONTRACT_BLOCKED`.
2. Bảng `iterations` phản ánh đúng trạng thái `COMPLETED` cho các chu kỳ lặp đã hoàn thành.
3. Diagnostic Feedback sinh đầy đủ chỉ thị định lượng cho `LOW_FITNESS` khi WQ Brain API trả về failed check.
4. Toàn bộ test suite unit pass, linting ruff và type checking mypy sạch 100%.
