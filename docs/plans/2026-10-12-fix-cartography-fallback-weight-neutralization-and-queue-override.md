# Kế Hoạch Triển Khai: Khắc Phục Lỗi Cartography Rỗng, Bảo Toàn Trung Hòa Trọng Số và Tôn Trọng Quyết Định Chiến Lược (ADR-209)

**Trạng thái:** IN_PROGRESS  
**Ngày tạo:** 2026-10-12  
**Mục tiêu:** Thực thi dứt điểm 5 hạng mục sửa lỗi logic được chỉ ra từ trace `5d12758d92389912e6d87d632444fe19` và `96874d07ab1eb33af1eec7d10d38910a`:
1. Chặn toán tử độc hại gây timeout 300s `days_from_last_change(ts_backfill(...))` trong AST preflight.
2. Triệt tiêu chuỗi giả `"PENDING_GENERATION"`, bổ sung fallback tất định khi Cartographer trả về rỗng.
3. Bắt buộc bảo toàn `group_neutralize` trong mọi biểu thức nhân tương tác rank nhằm triệt tiêu lỗi `CONCENTRATED_WEIGHT`.
4. Flush sạch `candidate_queue` cũ khi Strategist ra quyết định đổi hướng (`ORTHOGONAL_PIVOT`, `REMAP_FIELDS`, `NEW_HYPOTHESIS`).
5. Thêm retry cho HTTP 404 trong 3 lần thăm dò đầu tiên của simulation polling chống bẫy trễ phân tán.

---

## 1. Chi Tiết Các Tác Vụ Triển Khai

### Tác vụ 1: Hoàn tất chốt chặn AST cho `days_from_last_change(ts_backfill(...))`
- **File:** `src/brain_research/application/ast_validator.py`
- **Hành động:**
  - Thêm hàm `check_days_from_last_change_composition(expression: str) -> tuple[bool, str | None]`.
  - Tích hợp kiểm tra vào `StrictAstPreflightValidator.validate_expression()`.
- **Kiểm chứng:** Chạy `pytest tests/unit/test_days_from_last_change_backfill_ast_guard.py` đạt 100% PASS.

### Tác vụ 2: Xử lý Cartography rỗng & Fail-Closed Expression Agent
- **Files:**
  - `src/brain_research/agents/data_cartographer/agent.py`
  - `src/brain_research/graph/nodes/expression_nodes.py`
- **Hành động:**
  - Trong `data_cartographer/agent.py`: Nếu `final_selected_fields` rỗng sau bước LLM finalize, tự động kích hoạt deterministic fallback chọn 5 trường có độ bao phủ cao nhất từ catalog khớp với `target_categories`.
  - Trong `expression_nodes.py`: Khi không có candidate hợp lệ nào được sinh, fail-closed đặt `status = REJECTED_EARLY` và `candidate_batch = []`, cấm gán chuỗi giả `"PENDING_GENERATION"`.

### Tác vụ 3: Bảo toàn `group_neutralize` chống `CONCENTRATED_WEIGHT`
- **Files:**
  - `src/brain_research/llm_contracts/refinement/prompts.py`
  - `src/brain_research/llm_contracts/generation/prompts.py`
  - `src/brain_research/domain/ast/stabilizers.py`
- **Hành động:**
  - Bổ sung chỉ thị 100% tiếng Anh kỹ thuật: Mọi phép tương tác nhân/lũy thừa phân vị bắt buộc bọc `group_neutralize(..., subindustry/industry)` ngoài cùng.
  - Cập nhật AST auto-repair: Tự động bọc `group_neutralize` nếu công thức nhân rank thiếu neutralization.

### Tác vụ 4: Thanh lý hàng đợi (Queue Flush) khi Strategist đổi hướng
- **File:** `src/brain_research/graph/nodes/decision_nodes.py`
- **Hành động:**
  - Khi `reflection_decision.chosen_decision` thuộc `{"ORTHOGONAL_PIVOT", "REMAP_FIELDS", "NEW_HYPOTHESIS"}`:
    Xóa sạch `current.candidate_queue = []`, không để nhánh `EXPLORE_REMAINING_QUEUE_CANDIDATE` bốc lại các biến thể hỏng cũ.

### Tác vụ 5: Retry HTTP 404 Eventual Consistency trong Simulation Polling
- **File:** `src/brain_research/adapters/direct_api/adapter.py`
- **Hành động:**
  - Trong `_api_get`: Nếu `resp.status_code == 404`, đường dẫn là `/simulations/{sim_id}` và `attempt < 3`: sleep 1.5s và retry.

---

## 2. Tiêu Chí Nghiệm Thu Toàn Diện
- [ ] Tất cả unit tests mới và cũ pass.
- [ ] Không có lỗi linting (`ruff check`) và syntax (`compileall`).
