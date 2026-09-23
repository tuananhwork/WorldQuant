# Quyết định Kiến trúc 82: Chuẩn hóa Cây Phân cấp Tracing Langfuse (Trace Hierarchy Remediation) & Tối ưu hóa Hiệu năng Giám sát

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-23  
**Tác giả / Agent:** Distributed Systems & Observability Auditor  
**Mục tiêu:** Khắc phục triệt để lỗi 247 Spans mồ côi (Orphan Spans) làm vỡ giao diện cây phân cấp Langfuse, cắt giảm 379 Spans rác (`route:*`, micro AST/Dedupe spans) chiếm gần 50% khối lượng trace, cấu hình bảng giá token cho model `gemini-3.7-flash-high`, và bổ sung các thẻ định lượng tìm kiếm nhanh (`PASSED`, `sharpe:<val>`, `alpha:<id>`).  
**Nguồn tham chiếu:**
- Audit Report Trace `c11ec7ff418bca39b026bcbdea048d58` (`worldquant:autonomous_run`)
- `src/brain_research/application/tracing.py`
- `src/brain_research/application/service.py`
- `src/brain_research/graph/autonomous.py`
- `src/brain_research/graph/workflow.py`
**Phạm vi tác động:** `src/brain_research/application/tracing.py`, `src/brain_research/application/service.py`, `src/brain_research/graph/`, `tests/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong đợt kiểm toán thực tế trace `c11ec7ff418bca39b026bcbdea048d58` với 798 observations trên Langfuse, hệ thống gặp các sự cố kiến trúc nghiêm trọng:
1. **[CRITICAL] 247 Spans mồ côi (31.0% tổng trace):**  
   246 spans thuộc Iteration 2 đến 18 trỏ vào parent ID `01a6bd6d3cafb352` và 1 span trỏ vào `1dc8dbd2bbe11935`. Cả hai parent ID này không tồn tại trên Langfuse database. Nguyên nhân do `run_loop()` không làm mới `trace_context` sạch ở đầu mỗi iteration, khiến các node con kế thừa một context manager đã đóng hoặc không hợp lệ. Giao diện Web UI Langfuse bị gãy cây phân cấp hoàn toàn.
2. **379 Spans rác gây nghẽn timeline (47.5% tổng trace):**  
   - 192 spans `route:*` không mang giá trị chẩn đoán ngoài việc ghi nhận tên node tiếp theo.
   - 187 micro-spans (`fastexpr:ast_validation` 95 spans, `dedupe:check` 92 spans) sinh riêng cho từng candidate trong batch thay vì tổng hợp vào node cha.
3. **Chi phí hiển thị $0.00 (`calculatedTotalCost = 0`):**  
   548,621 tokens tiêu thụ nhưng không có cấu hình bảng giá cho model identifier `gemini-3.7-flash-high`.
4. **Thiếu thông tin Polling Simulation và Searchable Tags:**  
   Không ghi nhận thời gian polling mô phỏng API, không gắn thẻ trạng thái `PASSED` / `REJECTED` hay giá trị Sharpe trên các span để lọc nhanh.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

1. **Chuẩn hóa Khởi tạo & Lan truyền Ngữ cảnh Tracing (Trace Context Lifecycle)**:
   - Trong `src/brain_research/application/service.py`:  
     Đầu mỗi iteration trong `run_loop()` hoặc `run_once()`, bắt buộc tạo một span cha `worldquant:iteration-N` mới và cập nhật `state["trace_context"]` với span ID hợp lệ vừa tạo:
     ```python
     with LangfuseTracer.trace_iteration(run_id=run_identifier, iteration_id=f"iteration-{index}") as iter_obs:
         state["trace_context"] = trace_context_for_state(iter_obs)
     ```
   - Trong `src/brain_research/application/tracing.py`:  
     Nếu `effective_ctx.parent_span_id` không còn hoạt động hoặc không hợp lệ, hệ thống tự động fallback về root trace ID thay vì tạo quan hệ cha-con trôi nổi.
2. **Loại bỏ / Hạ cấp Spans điều hướng (`route:*`) & Gộp Micro-Spans**:
   - Gỡ bỏ wrapper `traced_graph_route` khỏi các cạnh rẽ nhánh thông thường trong `autonomous.py` và `workflow.py`. Chỉ trace route khi xảy ra ngoại lệ hoặc nhánh dừng khẩn cấp (emergency stop).
   - Gộp kết quả AST validation và Dedupe check trực tiếp vào payload output của `static_validate` và `dedupe`, loại bỏ 187 micro-spans độc lập.
3. **Cấu hình Bảng giá Model & Ghi nhận Chi phí (Cost Tracking)**:
   - Trong `tracing.py`, bổ sung bảng giá mặc định cho các mô hình proxy:
     - `gemini-3.7-flash-high`: `$0.15 / 1M prompt tokens`, `$0.60 / 1M completion tokens`.
     - Tự động tính toán và gắn trường `totalCost` và `usageDetails` vào metadata generation.
4. **Bổ sung Searchable Tags & Polling Telemetry**:
   - Khi node `evaluate` hoàn thành, tự động cập nhật tags vào span: `PASSED`, `REJECTED`, `sharpe:1.71`, `alpha:2rwpaOJZ`.
   - Node `browser_simulate` ghi nhận `poll_count`, `poll_duration_seconds` và mã HTTP response.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:** 
  - Khôi phục 100% tính toàn vẹn của cây phân cấp trên Web UI Langfuse.
  - Cắt giảm ~48% số lượng span không cần thiết, giảm thời gian trễ mạng khi gửi log telemetry.
  - Theo dõi chính xác chi phí LLM theo thời gian thực.
- **Rủi ro & Biện pháp kiểm soát:**
  - Đảm bảo khi loại bỏ `traced_graph_route`, logic điều hướng của LangGraph vẫn hoạt động nguyên vẹn (chỉ bỏ wrapper trace span).

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **AC-1:** 100% các spans trong một autonomous run đều có parent ID hợp lệ trỏ về iteration hoặc root trace (0 orphan spans).
2. **AC-2:** Không còn các span rác `route:*` và micro-spans `fastexpr:ast_validation` / `dedupe:check` riêng lẻ.
3. **AC-3:** Các lượt gọi LLM với `gemini-3.7-flash-high` được ghi nhận chi phí `totalCost > 0`.
4. **AC-4:** Bộ unit test tracing và workflow đạt 100% pass rate.
