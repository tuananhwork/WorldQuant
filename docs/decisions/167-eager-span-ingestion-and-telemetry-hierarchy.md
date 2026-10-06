# Quyết định Kiến trúc 167: Đồng Bộ Thứ Bậc Viễn Trắc Langfuse (Eager Span Ingestion) Và Tách Biệt Danh Pháp Hai Tầng Iteration

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** 
1. Khắc phục triệt để lỗi thứ bậc viễn trắc Langfuse (Telemetry Hierarchy Desynchronization) khiến các span con trỏ về parentObservationId không tồn tại trên server (HTTP 404) và hiển thị trôi nổi dạng phẳng bên dưới trước khi span cha kết thúc.
2. Tách biệt danh pháp hai tầng lặp: Chu kỳ thu hoạch bên ngoài (Outer Harvesting Cycles) và Các thế hệ tiến hóa đồ thị bên trong (Inner Graph Evolution Generations) nhằm bảo đảm tính minh bạch, nhất quán 1:1 giữa SQLite và giao diện trực quan Langfuse.
**Nguồn tham chiếu:** ADR-165, ADR-166; Kế hoạch [`docs/plans/2026-10-06-telemetry-hierarchy-and-iteration-semantics-adr167.md`](../plans/2026-10-06-telemetry-hierarchy-and-iteration-semantics-adr167.md); Trace thực tế `54604ac01b447a547f9cefb0fb6a031b`; `src/brain_research/application/tracing.py`; `src/brain_research/application/service.py`.  
**Phạm vi tác động:** `tracing.py`, `service.py`, `decision_nodes.py`, `tests/unit/`.

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Kiểm toán Trace thực tế `54604ac01b447a547f9cefb0fb6a031b` qua Langfuse REST API và SQLite phát hiện 2 điểm nghẽn kiến trúc:

1. **Span con xuất hiện trước, span cha bị đóng muộn (Eager Flushing Desync)**:
   - Trong `tracing.py`, khi bắt đầu `trace_iteration`, SDK gán ID cục bộ (ví dụ: `49ede1250b2b1393`) làm `parent_span_id`.
   - Các span con (`simulate_alpha`, `llm:GeneratedAlphaBatch`) gọi `client.flush()` ngay khi hoàn thành, trong khi span cha `worldquant:iteration-1` chỉ flush khi toàn bộ đồ thị kết thúc (`__exit__`).
   - Khi server nhận span con mà chưa có span cha, `GET /observations/{parentId}` trả về **HTTP 404**. Trên UI Langfuse, các span con trôi nổi bên dưới dạng phẳng. Chỉ khi đồ thị kết thúc, span cha mới được đẩy lên và bọc lại, tạo cảm giác đảo ngược quy trình.
2. **Xung đột danh pháp "Iteration" (Semantic Collision)**:
   - Vòng lặp ngoài (`service.py:run_loop`) dùng `iteration-1, iteration-2, iteration-3` tương ứng với cờ `--max-iterations 3`.
   - Đồ thị nội bộ (`decision_nodes.py`) khi tiến hóa (`MUTATE_CANDIDATE, REFINE, PIVOT`) cũng tự tăng tiến `iteration_id` từ `iteration-1` lên `iteration-5`.
   - Kết quả: Bảng SQLite ghi nhận `iteration-5`, nhưng UI Langfuse chỉ hiển thị duy nhất 1 span cha `worldquant:iteration-1` bọc ngoài, gây hiểu lầm và bất đồng bộ trạng thái.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### Trụ cột 1: Eager Span Ingestion trong LangfuseTracer
- Trong `tracing.py` tại `trace_run` và `trace_iteration`:
  - Ngay sau khi `obs = obs_cm.__enter__()` được khởi tạo, hệ thống lập tức gọi:
    ```python
    if hasattr(obs, "update"):
        obs.update(output={"status": "RUNNING"})
    client.flush()
    ```
  - Việc flush ngay lập tức bảo đảm rằng **span cha luôn được đăng ký chính thức trên Langfuse server trước khi bất kỳ span con nào được tạo ra**.
  - Triệt tiêu 100% lỗi HTTP 404 `parentObservationId` và bảo đảm UI render cây phân cấp lồng nhau chuẩn xác theo thời gian thực.

### Trụ cột 2: Chuẩn hóa Danh pháp Phân Tầng Iteration
- Tách biệt rõ ràng 2 tầng:
  - Tầng ngoài (`service.py`): Đại diện cho chu kỳ thu hoạch nghiên cứu, giữ nguyên định danh `iteration-{index}` hoặc gắn nhãn `worldquant:cycle-{index}` trên span bọc ngoài.
  - Tầng trong (`workflow.py`, `decision_nodes.py`): Khi tăng tiến vòng đời trong đồ thị LangGraph, phát sinh sub-span `graph_evolution:generation-{N}` tương ứng để theo dõi tiến trình tiến hóa trực quan.

---

## 3. Tiêu chí Nghiệm thu & Kiểm chứng (Acceptance Criteria & Verification)

1. `GET /api/public/observations/{parentId}` trên Langfuse luôn trả về HTTP 200 (không còn 404).
2. Khi iteration mới bắt đầu, span cha xuất hiện ngay lập tức trên UI và server.
3. Toàn bộ test suite unit test đạt 100% PASS (`exit code 0`).
