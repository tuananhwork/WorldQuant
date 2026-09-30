# Quyết định Kiến trúc 136: Khắc Phục Lỗi Định Tuyến, Tối Ưu Hóa Ghi Log và Gia Cố Kiểm Định AST Sau Audit Trace c3eadcbab9a649b42ca2f1391ac381aa

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-29  
**Tác giả / Agent:** Principal Quantitative Architect & Research Engineer  
**Mục tiêu:** Giải quyết dứt điểm các lỗi phát hiện qua audit thực nghiệm trên trace `c3eadcbab9a649b42ca2f1391ac381aa`:
1. **Sửa lỗi định tuyến tiền kiểm (Preflight Routing Integrity):** Sửa điều kiện định tuyến `_route_after_preflight` từ `"submission_request" in state` thành `state.get("submission_request") is not None` để ngăn việc kích hoạt nhầm node `browser_submit` khi việc nộp bị hoãn lại bởi chính sách (`POLICY_DISABLED`).
2. **Ngăn chặn bùng nổ log và phình bộ nhớ (Log & Memory Sanitization):** Loại bỏ việc serialize toàn bộ `catalog` và `research_memory` ở mỗi node transition trong `run_logging.py` và `tracing.py`, giúp giảm kích thước file log từ hàng Gigabyte xuống mức Megabyte an toàn.
3. **Đồng bộ hóa lưu trữ ứng viên tối ưu (Optimized Candidate Persistence):** Đảm bảo ứng viên được thăng cấp từ `optimize_agent` được ghi nhận đầy đủ vào danh sách thí nghiệm (`experiments`) với trạng thái `EVALUATED` và bảng `evaluations` trong cơ sở dữ liệu.
4. **Kiểm định AST tương thích kiểu trường sự kiện (Event Field AST Validation):** Mở rộng `StrictAstPreflightValidator` để từ chối các toán tử chuỗi thời gian liên tục (`ts_backfill`, v.v.) áp dụng lên trường dữ liệu sự kiện (`is_event=True` hoặc vector sự kiện) ngay từ bước kiểm tra tĩnh.
5. **Chống lặp giả thuyết (Hypothesis Deduplication):** Ngăn chặn việc tái tạo giả thuyết có nội dung statement trùng lặp trong cùng một chu kỳ nghiên cứu.
6. **Tăng cường khả năng phục hồi mạng (Network Resilience):** Cải thiện cơ chế exponential backoff cho API client khi gặp lỗi mạng tạm thời hoặc DNS resolution.

**Bối cảnh:**
Qua audit thực tế trên trace `c3eadcbab9a649b42ca2f1391ac381aa` (Run `run-05ead6e5-b55f-4694-bb54-78262730ffb9`), phát hiện hệ thống tiêu tốn hơn 2 GB đĩa chỉ cho 2 iterations do dump toàn bộ catalog (4,367 fields) ở từng node. Đồng thời, lỗi logic tại `_route_after_preflight` khiến node `browser_submit` luôn bị gọi dù không có `submission_request`, dẫn tới việc node `reconcile` ghi đè trạng thái thành `BLOCKED`. Ngoài ra, 2 mô phỏng thất bại do `ts_backfill` áp dụng lên trường sự kiện vì thiếu kiểm tra kiểu dữ liệu tĩnh.

**Quyết định Kiến trúc:**
1. **Định tuyến:** Trong `src/brain_research/graph/nodes/persistence_nodes.py` và `workflow.py`, `_route_after_preflight` phải kiểm tra `state.get("submission_request") is not None`.
2. **Ghi Log:** Trong `src/brain_research/application/run_logging.py`, triển khai hàm `prune_state_for_logging(state)` để lược bỏ các đối tượng cồng kềnh như `catalog` và `research_memory`, chỉ giữ lại metadata tóm tắt (`catalog_version`, `catalog_field_count`, v.v.).
3. **AST Validator:** Bổ sung hàm `check_event_operator_compatibility` vào `StrictAstPreflightValidator` để kiểm tra các toán tử chuỗi thời gian như `ts_backfill` với metadata trường từ `catalog`.
4. **Lưu trữ ứng viên:** Cập nhật `_optimize_agent` để thêm bản ghi thí nghiệm hoàn chỉnh (`CandidateExperiment`) vào `output["experiments"]` và cập nhật `status = EVALUATED`.
5. **Giả thuyết:** Trong `_hypothesis_agent`, kiểm tra tính duy nhất của statement giả thuyết so với các giả thuyết đã có trong `current.hypotheses`.

**Hậu quả & Lợi ích:**
- Tiết kiệm 99.9% dung lượng đĩa ghi log runtime và giảm đáng kể mức chiếm dụng RAM của tiến trình worker.
- Đồ thị LangGraph chuyển tiếp chính xác và sạch sẽ giữa các node, không còn lỗi rác `SUBMISSION_BLOCKED: NO_SUBMISSION_REQUEST`.
- Tránh lãng phí lượt mô phỏng API WorldQuant cho các công thức lỗi kiểu dữ liệu.
- Dữ liệu Alpha đạt chuẩn và được tối ưu được lưu trữ đầy đủ, minh bạch trong cơ sở dữ liệu để phục vụ kiểm tra và phê duyệt nộp thủ công.
