# Kế hoạch Tái cấu trúc (Refactor) Modul hóa `src/brain_research/graph/autonomous.py`

- **Trạng thái:** APPROVED / IN_PROGRESS
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Tách file `src/brain_research/graph/autonomous.py` (~9,050 dòng) thành các module node nhỏ gọn, độc lập theo bounded vertical slice dưới `src/brain_research/graph/nodes/`, giữ nguyên 100% tương thích ngược (backward compatibility) cho graph StateGraph và các test suite.
- **Nguồn tham chiếu:** `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/workflow.py`, `src/brain_research/graph/state.py`, `docs/dev_rules/CLAUDE.md`.
- **Giả định:**
  - Không thay đổi bất kỳ contract hay chữ ký hàm public nào của `build_autonomous_workflow()` hoặc `GraphStateModel`.
  - `src/brain_research/graph/autonomous.py` sẽ re-export hoặc ủy quyền sạch sẽ cho các module node trong `src/brain_research/graph/nodes/`.
  - Toàn bộ 1,424 unit tests hiện tại phải tiếp tục trôi qua 100% sau refactor.
- **Tác giả/Agent:** Prime Agent
- **Lịch sử thay đổi:**
  - 2026-09-15: Khởi tạo tài liệu kế hoạch refactor modul hóa `autonomous.py`.

---

## 1. Phạm vi & Động lực Refactor

`src/brain_research/graph/autonomous.py` hiện đã phình to vượt quá 9,000 dòng mã nguồn, gây khó khăn cho việc bảo trì, audit và phát triển tính năng mới.

Kế hoạch tái cấu trúc phân chia `autonomous.py` thành các thành phần module đơn trách nhiệm under `src/brain_research/graph/nodes/`:

1. `src/brain_research/graph/nodes/research_nodes.py`: Chứa `_research_agent`, `_research_manager`, `_load_policy`, `_load_catalog`.
2. `src/brain_research/graph/nodes/hypothesis_nodes.py`: Chứa `_hypothesis_agent`, `_build_hypothesis_from_formulation`, `_handle_hypothesis_queue_fallback`.
3. `src/brain_research/graph/nodes/planning_nodes.py`: Chứa `_planner_agent`, `_pop_next_supported_hypothesis`.
4. `src/brain_research/graph/nodes/expression_nodes.py`: Chứa `_expression_agent`, `_static_validate`, `_dedupe`.
5. `src/brain_research/graph/nodes/simulation_nodes.py`: Chứa `_screening_simulate`, `_browser_simulate`.
6. `src/brain_research/graph/nodes/evaluation_nodes.py`: Chứa `_evaluate`, `_evaluate_impl`, `_analyze`, `_analyze_node`.
7. `src/brain_research/graph/nodes/decision_nodes.py`: Chứa `_research_decision`, `_research_decision_impl`, `_improve_or_queue`.
8. `src/brain_research/graph/nodes/persistence_nodes.py`: Chứa `_persist_memory`, `_route_after_*`.

File `src/brain_research/graph/autonomous.py` sẽ đóng vai trò re-exporter chính và giữ hàm `build_autonomous_workflow()` gọn gàng.

## 2. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. `uv run pytest tests/unit -m "not slow" -q`: Passed 100% (>= 1,424 tests).
2. `uv run ruff check src tests main.py`: Passed 100% không có lỗi lint.
3. Không có sự thay đổi nào về hành vi runtime hoặc data state flow của autonomous graph.
4. Git commit rõ ràng theo chuẩn Angular: `refactor(graph): modularize autonomous.py into single-responsibility node packages`.
