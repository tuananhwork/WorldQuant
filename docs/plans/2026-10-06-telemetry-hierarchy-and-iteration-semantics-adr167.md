# Kế hoạch Triển khai: Đồng Bộ Thứ Bậc Viễn Trắc Langfuse Và Tái Cấu Trúc Khái Niệm Iteration - ADR-167

**Trạng thái:** PROPOSED  
**Ngày cập nhật:** 2026-10-06  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** 
1. Khắc phục triệt để lỗi thứ bậc viễn trắc Langfuse (Telemetry Span Hierarchy Desynchronization) khiến các span con trỏ về parentObservationId không tồn tại trên server và các span con xuất hiện trước khi span cha kết thúc/hiển thị.
2. Đồng bộ hóa và chuẩn hóa dứt khoát ranh giới giữa Khái niệm Iteration tầng Bọc ngoài (Outer Loop Harvesting Iteration trong `service.py`) và Iteration tầng Đồ thị trạng thái nội bộ (Inner Graph Evolution Iteration trong `workflow.py` / `decision_nodes.py`).

**Nguồn tham chiếu:**
- Probe thực tế Langfuse Trace: `54604ac01b447a547f9cefb0fb6a031b`
- Database SQLite: `data/brain-research.db` (bảng `runs` và `iterations`)
- Codebase: `src/brain_research/application/tracing.py`, `src/brain_research/application/service.py`, `src/brain_research/graph/workflow.py`, `src/brain_research/graph/nodes/decision_nodes.py`

---

## 1. Kết Quả Probe & Giải Phẫu Bản Chất Vấn Đề (Root Cause Anatomy)

### Vấn đề 1: Hiện tượng Span con trỏ vào Parent ID "ma" và Span con xuất hiện rời rạc
- **Phát hiện thực chứng**:
  - Trong Trace `54604ac01b447a547f9cefb0fb6a031b`, hơn 107 spans (như `research_agent`, `hypothesis_agent`, `browser_simulate`) mang trường `parentObservationId = "49ede1250b2b1393"`.
  - Khi query endpoint `GET /api/public/observations/49ede1250b2b1393`, Langfuse Server trả về **HTTP 404 Not Found**.
  - Tương tự, span `worldquant:iteration-1` mang `parentObservationId = "4f8814378f94917b"`, cũng bị **HTTP 404 Not Found** (chính là root trace span `worldquant:autonomous_run`).
- **Nguyên nhân kỹ thuật**:
  - Trong `tracing.py:366-372`, khi bắt đầu `trace_run` và `trace_iteration`, SDK Langfuse Python tạo một local observation context: `obs_cm = client.start_as_current_observation(...)`.
  - SDK sinh ra ngay một `obs.id` (ví dụ: `49ede1250b2b1393`) và đưa vào `_ACTIVE_TRACE_CONTEXT.parent_span_id`.
  - Tất cả các node bên trong đồ thị LangGraph khi gọi `client.start_as_current_observation` đều gán `parent_observation_id = 49ede1250b2b1393`.
  - **TUY NHIÊN**: Khối `with LangfuseTracer.trace_iteration` chỉ thực hiện flush/đóng span khi toàn bộ đồ thị LangGraph kết thúc (`__exit__`). 
  - Trong khi đó, các node con bên trong đồ thị (`llm:GeneratedAlphaBatch`, `simulate_alpha`) liên tục gọi `client.flush()` ngay khi hoàn thành request!
  - **Hậu quả**: Langfuse Server nhận được các spans con trước, nhưng **chưa nhận được span cha**. Trên giao diện Web Langfuse, các span con bị trôi ra ngoài dạng "mồ côi" (orphan) hoặc hiển thị phẳng (flat list) bên dưới. Chỉ sau khi span cha kết thúc và flush lên, UI mới gom nhóm lại, tạo cảm giác *"chạy xong hết rồi span cha mới được bọc lại và chèn vào bên trên"*.
  - Hơn nữa, nếu tiến trình đang chạy ở Iteration 2 (chưa gọi `__exit__`), span cha `worldquant:iteration-2` chưa được flush hoàn chỉnh, khiến người quan sát trên UI hoặc API chỉ nhìn thấy `worldquant:iteration-1`.

### Vấn đề 2: Sự xung đột định nghĩa giữa "Outer Iteration" và "Inner Graph Iteration"
- Trong hệ thống hiện tại đang tồn tại **2 khái niệm trùng tên "iteration"**:
  1. **Outer Harvester Iteration (Chu kỳ thu hoạch bên ngoài)**: Do vòng lặp `for index in range(1, iteration_limit + 1)` trong `service.py:907` quản lý (`iteration_id = f"iteration-{index}"`). Mỗi lần chạy `main.py --max-iterations 3` là yêu cầu 3 chu kỳ thu hoạch độc lập này.
  2. **Inner Graph Evolution Iteration (Vòng tiến hóa trạng thái bên trong LangGraph)**: Bên trong 1 chu kỳ thu hoạch, khi alpha bị trượt policy và kích hoạt `research_decision (MUTATE_CANDIDATE, REFINE, PIVOT)`, hàm `next_iteration_id(current.iteration_id)` trong `decision_nodes.py:1021, 1652` tự động tăng tiến `iteration_id` từ `iteration-1` lên `iteration-2`, `iteration-3`, `iteration-4`, `iteration-5`!
- **Hậu quả**:
  - Đồ thị nội bộ chạy qua 5 thế hệ tiến hóa (`iteration-1` đến `iteration-5`), mỗi thế hệ ghi 1 bản ghi vào bảng SQLite `iterations` (`run-id:iteration-1`, `run-id:iteration-2`, ...).
  - Nhưng trên Langfuse Trace, nó vẫn chỉ là 1 lần gọi duy nhất của vòng lặp ngoài (`service.py:run_loop`), khiến viễn trắc chỉ có 1 span cha `worldquant:iteration-1`, còn bên trong chứa 5 vòng lặp tiến hóa của đồ thị!
  - Điều này dẫn đến sự hiểu lầm lớn: Người dùng nhìn thấy UI chỉ có 1 iteration ngoài, trong khi báo cáo kiểm toán từ DB lại nói "đang ở iteration 5".

---

## 2. Kế hoạch Tái Cấu Trúc & Chuẩn Hóa Kiến Trúc (Architectural Solution)

### Trụ cột 1: Flush Eager Span Cha Ngay Khi Khởi Tạo (Eager Span Ingestion)
- Trong `tracing.py`:
  - Ngay sau khi `client.start_as_current_observation(name="worldquant:iteration-X", as_type="chain")` được gọi, lập tức kích hoạt:
    ```python
    if hasattr(obs, "update"):
        obs.update(output={"status": "RUNNING"})
    client.flush()
    ```
  - Việc flush ngay lập tức đảm bảo rằng **span cha luôn được đăng ký chính thức trên Langfuse server trước khi bất kỳ span con nào được tạo ra**.
  - Triệt tiêu 100% lỗi HTTP 404 `parentObservationId` và bảo đảm UI hiển thị cây phân cấp lồng nhau chuẩn xác theo thời gian thực (real-time nesting).

### Trụ cột 2: Tách Biệt Rõ Ràng Danh Pháp 2 Tầng Iteration
- Chuẩn hóa phân cấp định danh:
  1. Tầng ngoài (`service.py`): Đổi tên thành **`cycle-{index}`** (hoặc **`run_cycle-{index}`**) để biểu thị các chu kỳ thu hoạch (Harvesting Cycles).
  2. Tầng trong (`workflow.py` / `decision_nodes.py`): Giữ tên **`generation-{N}`** hoặc **`step-{N}`** (hoặc `cycle-1:iter-1`, `cycle-1:iter-2`) để phản ánh các thế hệ tiến hóa của LangGraph.
  3. Cập nhật viễn trắc: Mỗi khi LangGraph tự tăng tiến `iteration_id`, tạo một sub-span tương ứng trên Langfuse để phản ánh chính xác từng thế hệ tiến hóa.

---

## 3. Tiêu chí Nghiệm thu (Acceptance Criteria)

1. `GET /api/public/observations/{parentObservationId}` trên Langfuse luôn trả về HTTP 200 (không còn 404).
2. Khi iteration mới bắt đầu trong đồ thị, span cha hiển thị ngay trên UI mà không cần chờ kết thúc vòng lặp.
3. Phân biệt rành mạch giữa số vòng lặp CLI (`--max-iterations`) và số thế hệ tiến hóa nội bộ của LangGraph trong báo cáo và DB.
4. Toàn bộ test suite unit test đạt 100% PASS.
