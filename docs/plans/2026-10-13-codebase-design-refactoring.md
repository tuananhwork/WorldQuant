# Kế hoạch Thực thi: Tái Cấu Trúc Kiến Trúc Theo Phương Pháp Luận Codebase Design

**Ngày lập:** 2026-10-13  
**Mục tiêu:** Hiện thực hóa ADR-210 (`docs/decisions/210-codebase-design-deep-modules-ast-facade-and-refinement-seam.md`) theo chuẩn Deep Modules, Clean Seams, Leverage và Locality.

---

## 1. Hạng mục Cần Triển khai (Action Items)

### Task 1: Thiết lập Deep Module `ExpressionStabilizer` (Phase 1)
- **Tập tin:** `src/brain_research/domain/ast/stabilizers.py`, `src/brain_research/domain/ast/__init__.py`
- **Mô tả:**
  - Định nghĩa data class bất biến `StabilizationResult`.
  - Định nghĩa class `ExpressionStabilizer` tích hợp tuần tự:
    1. Vá lỗi mẫu số không an toàn (`auto_patch_safe_denominators`).
    2. Căn chỉnh phân vị không đồng nhất (`auto_align_heterogeneous_quantiles`).
    3. Giới hạn độ sâu group operator lồng nhau $\le 2$ (`auto_prune_ast_depth` theo ADR-203).
    4. Đảm bảo cận chống tập trung tỷ trọng (`ensure_anti_concentration_bounds`).
    5. Khử wrapper thừa ở root (`sanitize_ast_root_wrappers`).
  - Viết test TDD trước: `tests/unit/test_expression_stabilizer_deep_module.py`.

### Task 2: Chuẩn hóa Seam Refinement với `RefinementService` (Phase 2)
- **Tập tin:** `src/brain_research/agents/alpha/modeler.py`, `src/brain_research/llm_contracts/refinement/`
- **Mô tả:**
  - Tạo `RefinementService` kế thừa hoặc tái cấu trúc `AlphaModeler`.
  - Nhận `RefinementInput` kiểu tĩnh (loại bỏ 16 tham số rời rạc và kiểu dữ liệu `dict`).
  - Tự động áp dụng `ExpressionStabilizer.stabilize()` cho toàn bộ các candidate sau khi LLM sinh ra.
  - Viết test TDD: `tests/unit/test_refinement_service_deep_seam.py`.

### Task 3: Cung cấp Transition Helper `typed_node` Cho Graph Nodes (Phase 3)
- **Tập tin:** `src/brain_research/graph/nodes/common.py`
- **Mô tả:**
  - Xây dựng decorator / helper `typed_node` để đóng gói việc chuyển đổi giữa `GraphState` (TypedDict) và `GraphStateModel`.
  - Tinh gọn `_expression_agent` trong `expression_nodes.py` để sử dụng `ExpressionStabilizer` và `typed_node`.

### Task 4: Kiểm chứng Toàn diện & Regression (Phase 4)
- **Tập tin:** Toàn bộ test suite liên quan.
- **Lệnh chạy:**
  - `uv run pytest tests/unit/test_expression_stabilizer_deep_module.py tests/unit/test_refinement_service_deep_seam.py -q`
  - `uv run pytest tests/unit/test_ast_depth_pruning_and_repair_reduction.py tests/unit/test_concentrated_weight_mitigation.py tests/unit/test_generation_task_contract_binding.py tests/unit/test_refinement_operator_signatures.py -q`
  - `uv run ruff check src tests main.py`
  - `uv run python -m compileall -q src tests main.py`
