# Kế Hoạch Triển Khai: Thông Luồng Toàn Diện Pipeline (ADR-162)

**Trạng thái:** APPROVED / IN PROGRESS  
**Ngày cập nhật:** 2026-10-02  
**Tác giả:** Lead Quantitative Validation Engineer & System Architect  
**Mục tiêu:** Tháo gỡ triệt để các rào cản cổng kiểm soát đang làm tắc nghẽn mô phỏng trong Trace `0c318905d55a`, bảo đảm mọi biểu thức hợp lệ AST sinh ra bởi LLM đều được tiến thẳng vào mô phỏng trên sàn WorldQuant Brain; mở rộng frequency tiering lên <= 30 ngày và nối thông VFR.  
**Nguồn tham chiếu:** ADR-158, ADR-162, Báo cáo kiểm toán Trace `0c318905d55a0b27fb8bd3f8f577d521`.  
**Phạm vi tác động:** `src/brain_research/application/pipeline_contracts.py`, `src/brain_research/graph/nodes/planning_nodes.py`, `src/brain_research/graph/nodes/simulation_nodes.py`, `src/brain_research/application/context_compiler.py`, `src/brain_research/application/generation/formatting.py`, `src/brain_research/application/generation/generator.py`, `tests/unit/test_contract_first_pipeline_v2.py`.

---

## 1. Các Pha Triển Khai

### Pha 1: Chuyển đổi Cổng Độ Phủ Intent sang Advisory (`pipeline_contracts.py`)
- Trong `ExpressionFeasibilityGate.evaluate_expression`:
  - Chỉ chặn cứng `blocking_gate = "REQUIRED_INTENT_COVERAGE"` khi `not covered_intents` (biểu thức không chứa bất kỳ intent nào từ giả thuyết).
  - Khi `covered_intents` có ít nhất 1 intent, việc thiếu các intent còn lại (`missing_intents`) chỉ được ghi nhận vào `reasons` dưới dạng ADVISORY / WARNING, không thiết lập `blocking_gate`.
  - Cập nhật `simulation_nodes.py`: `_simulation_semantic_errors` chỉ thu thập các lỗi thật sự chặn cứng (`blocking_gate`), không chặn mô phỏng bởi các cảnh báo advisory.

### Pha 2: Bảo Toàn Kế Hoạch Nghiên Cứu Trong `planning_nodes.py`
- Không được phép để `planner_agent` sinh `plan_id = None` khi catalog hỗ trợ ít nhất 1 intent của giả thuyết.
- Luôn tạo `ExperimentPlan` và gán `plan_id` hợp lệ để `expression_agent` tiến hành sinh biểu thức bình thường.

### Pha 3: Mở Rộng Ngưỡng Phân Tầng Tần Số Dữ Liệu (`context_compiler.py`)
- Nâng ngưỡng ngắn/trung hạn của `is_short_horizon_context`:
  - Mọi đề tài có `target_horizon_days <= 30` hoặc thuộc các chủ đề `VOLATILITY_RISK`, `VOLUME_LIQUIDITY`, `PRICE_MOMENTUM_REVERSAL`, `INTRADAY` đều bị cấm tuyệt đối các trường quyền chọn kỳ hạn dài (`_1080`, `_720`, `_360`, `_270`, `_180`).

### Pha 4: Nối Thông VFR (Vector Field Retrieval) Tại `formatting.py`
- Trong `_select_prompt_fields`: Khi `packet` có chứa mô tả biến số (`target_field_descriptions` hoặc `target_data_descriptions`), gọi trực tiếp `retrieve_fields_by_vector_descriptions` để lấy 4-6 trường tinh hoa từ Qdrant.

### Pha 5: Kiểm Thử Toàn Diện TDD
- Viết test chứng minh biểu thức có partial intent coverage vẫn được phép mô phỏng (`is_valid = True`).
- Chạy `uv run pytest tests/unit -m "not slow" -q` và `uv run ruff check src tests main.py`.
