# Quyết định Kiến trúc 89: Sửa Lỗi Cây Viễn Trắc Lồng Ghép Sub-Spans `evaluate_alpha` Vào Node Cha `evaluate` (Evaluate Subspan Hierarchy Fix)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Principal AI & Distributed Tracing Architecture Team  
**Mục tiêu:** Khắc phục lỗi cấu trúc cây viễn trắc trên Langfuse khi các sub-spans `evaluate_alpha:<candidate_id>` bị gán nhầm span cha về Root Run (`parent_span_id: root_span`) thay vì lồng ghép bên trong node cha `evaluate`, đảm bảo phân cấp cây trace chính xác và đối xứng với `browser_simulate`.  
**Nguồn tham chiếu:**
- `docs/decisions/88-pure-llm-batch-evaluation-parity-and-tracing-subspans.md`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `src/brain_research/application/tracing.py`
**Phạm vi tác động:** `src/brain_research/graph/nodes/evaluation_nodes.py`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong Quyết định Kiến trúc ADR-88, hệ thống đã bổ sung các sub-spans `evaluate_alpha:<candidate_id>` nhằm tạo sự đồng bộ 1-1 với các sub-spans `simulate_alpha:<candidate_id>` của `browser_simulate`.

Tuy nhiên, khi kiểm tra trace thực tế trên giao diện Langfuse (ví dụ: Trace ID `d6c50f2b5a556fb9f78f9c7a9035aeac`):
1. **Lệch cấp phân tầng (Hierarchy Flattening):**
   - Thay vì hiển thị lồng bên trong node `evaluate` (như các con của `browser_simulate` hoặc `expression_agent`), 4 sub-spans `evaluate_alpha:...` lại nằm ngang hàng ở ngoài cùng mức với các node đồ thị (`evaluate`, `analyze`, `research_decision`, `persist_memory`).
   - Node `evaluate` trên giao diện Langfuse trở thành một node rỗng, không chứa span con nào.
2. **Nguyên nhân kỹ thuật (Root Cause):**
   - Tại `_evaluate_impl` trong `src/brain_research/graph/nodes/evaluation_nodes.py`, khối gọi `trace_span` truyền cứng:
     ```python
     trace_context=state.get("trace_context")
     ```
   - Trong LangGraph State, `state["trace_context"]` lưu context của Root Run hoặc Iteration span (chứa `parent_span_id` trỏ về Root/Iteration), chứ không chứa ID của node `evaluate` hiện tại.
   - Do truyền tường minh tham số `trace_context`, nó ghi đè hoàn toàn lên `_ACTIVE_TRACE_CONTEXT.get()` (vốn đang lưu `parent_span_id` là ID của chính node `evaluate` do decorator `traced_graph_node` kích hoạt).
   - Hậu quả là Langfuse coi các sub-span này là con trực tiếp của Root Run thay vì là con của `evaluate`.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Kế thừa Span Cha Hoạt động Thông qua `get_active_trace_context()`**:
   - Trong `_evaluate_impl` (`src/brain_research/graph/nodes/evaluation_nodes.py`), xác định `eval_trace_ctx` theo thứ tự ưu tiên:
     ```python
     from brain_research.application.tracing import LangfuseTracer, get_active_trace_context

     eval_trace_ctx = get_active_trace_context() or state.get("trace_context")
     ```
   - Khi chạy trong đồ thị thông qua decorator `traced_graph_node("evaluate", "agent")`, `get_active_trace_context()` trả về context có `parent_span_id` trỏ đúng vào ID span của `evaluate`.
   - Nếu chạy độc lập ngoài đồ thị (ví dụ trong một số unit test cũ), hệ thống fallback an toàn về `state.get("trace_context")`.

2. **Truyền `eval_trace_ctx` Vào Các Sub-Spans `evaluate_alpha`**:
   - Truyền `trace_context=eval_trace_ctx` vào `LangfuseTracer.trace_span(...)` cho từng candidate trong `current.simulation_batch`.
   - Đảm bảo 100% các sub-spans `evaluate_alpha` đều được nhận diện là con trực tiếp của `evaluate`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Cây viễn trắc trên Langfuse hiển thị hoàn hảo, các sub-spans `evaluate_alpha` thụt lề chuẩn xác dưới `evaluate`.
  - Khôi phục cấu trúc phân tầng rõ ràng: Node cấp Agent/Node chứa đầy đủ các sub-operations của nó.
  - Loại bỏ hoàn toàn sự lộn xộn ở cấp Root Run.
- **Rủi ro & Biện pháp kiểm soát:**
  - Không thay đổi bất kỳ logic định lượng, tính toán Sharpe hay routing nào.
  - Zero risk đối với luồng nghiệp vụ cốt lõi.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** Khi node `evaluate` được bọc bởi `traced_graph_node`, tất cả các sub-spans `evaluate_alpha:<candidate_id>` sinh ra đều có `parent_span_id` bằng chính `id` của node `evaluate`.
2. **AC-2:** Unit test `test_evaluate_alpha_subspans_inherit_evaluate_parent_span_id` chuyển từ RED sang GREEN.
3. **AC-3:** Toàn bộ test suite vượt qua: `uv run pytest tests/unit -m "not slow" -q`.
4. **AC-4:** Ruff lint và Mypy type-check đạt 100% clean.
