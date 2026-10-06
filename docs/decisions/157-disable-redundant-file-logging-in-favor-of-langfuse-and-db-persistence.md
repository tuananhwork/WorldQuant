# ADR-157: Vô Hiệu Hóa Mặc Định Luồng Log Ra File Cục Bộ (Redundant JSONL Run Logging)

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-10-02  
**Tác giả:** Lead Architect & Quantitative Research Automation Engineer  
**Phạm vi tác động:** `src/brain_research/application/run_logging.py`, `src/brain_research/config.py`, `src/brain_research/application/tracing.py`, `tests/unit/test_run_logging.py`, `logs/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Trong quá trình vận hành hệ thống nghiên cứu tự hành `brain_research`, module `src/brain_research/application/run_logging.py` được thiết kế để tuần tự hóa toàn bộ trạng thái thực thi của từng iteration, từng node đồ thị LangGraph và các lượt gọi LLM thành các file log JSONL trong thư mục `logs/`.

Qua khảo sát thực tế:
1. **Lãng phí tài nguyên đĩa khổng lồ**: Thư mục `logs/` đã phình to lên tới **1.5 GB** chỉ sau một vài lượt chạy, với nhiều file log đơn lẻ có dung lượng từ **30 MB đến 156 MB**.
2. **Nghẽn I/O và CPU tuần tự hóa**: Trên mỗi node của LangGraph và mỗi lượt gọi LLM (request, response raw, response parsed), hệ thống phải thực hiện cắt tỉa trạng thái (`prune_state_for_logging`), khử thông tin nhạy cảm (`safe_value`), serialize JSON và mở file append + flush. Điều này gây suy giảm hiệu năng không cần thiết.
3. **Dư thừa và vô nghĩa**:
   - **Langfuse REST API** đã ghi nhận 100% telemetry, tracing, spans, generations, token usage, latency và error status với khả năng tra cứu có chỉ mục thời gian thực.
   - **SQLite Database (`data/brain-research.db`)** đã lưu trữ đầy đủ các thực thể nghiệp vụ bền vững (`runs`, `candidates`, `simulations`, `evaluations`, `audit_events`).
   - Các file log cục bộ trong `logs/` không có cơ chế tìm kiếm, không có index theo Trace ID, không được developer hay agent sử dụng để audit và bị người dùng đánh giá là hoàn toàn vô nghĩa ("nó vô nghĩa quá").

---

## 2. Quyết định Kiến trúc & Vận hành (Architectural & Operational Decision)

1. **Vô hiệu hóa mặc định luồng log file (Disabled by Default)**:
   - Thêm cờ cấu hình `enable_file_logging: bool = False` vào `Settings` (`src/brain_research/config.py`), hỗ trợ kích hoạt lại qua biến môi trường `ENABLE_FILE_LOGGING` hoặc `RUN_FILE_LOGGING_ENABLED` khi thực sự cần debug cục bộ.
   - Trong `src/brain_research/application/run_logging.py`:
     - Khi `enable_file_logging` là `False` (mặc định), `RunLog.__init__` không tạo thư mục `logs/`, không tạo file `.log` trên đĩa và đặt `self.path = None`.
     - Hàm `get_run_log(state)` kiểm tra cờ này; nếu tắt, trả về `None` ngay lập tức.
     - Hàm `active_run_log()` trả về `None` khi file logging bị tắt.
2. **Bỏ qua toàn bộ chi phí tuần tự hóa (Zero-Overhead Short-Circuit)**:
   - Khi `get_run_log(state)` và `active_run_log()` trả về `None`, các module `tracing.py` (tại `trace_iteration`, `traced_graph_node`) và `llm.py` (tại `llm_request`, `llm_response`) hoàn toàn bỏ qua việc gọi `run_log.write()`, loại bỏ 100% chi phí CPU/Memory tuần tự hóa JSON và Disk I/O.
3. **Dọn dẹp triệt để thư mục `logs/`**:
   - Xóa bỏ toàn bộ các file `.log` cũ trong thư mục `logs/` để giải phóng 1.5 GB dung lượng đĩa cho máy chủ.
4. **Bảo toàn tương thích ngược trong Unit Test**:
   - Giữ nguyên các hàm tiện ích `safe_value` và `prune_state_for_logging`.
   - Cập nhật `tests/unit/test_run_logging.py` để test cả hai kịch bản: mặc định tắt (không tạo file) và bật khi có cấu hình `RUN_FILE_LOGGING_ENABLED=true`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực**:
  - Tiết kiệm ngay lập tức 1.5 GB đĩa cứng và ngăn ngừa đĩa bị đầy (disk full) trong các vòng lặp chạy nền dài ngày.
  - Tăng tốc độ thực thi của vòng lặp LangGraph và các lượt gọi LLM nhờ triệt tiêu hoàn toàn Disk I/O và JSON serialization không cần thiết.
- **Rủi ro & Biện pháp kiểm soát**:
  - *Rủi ro*: Có công cụ bên ngoài dựa vào file trong `logs/`?
  - *Kiểm soát*: Toàn bộ quan sát trace và kiểm toán đã được chuyển dịch hoàn toàn sang **Langfuse REST API** (đã chuẩn hóa trong ADR-149, ADR-156 và quy tắc `docs/dev_rules/CLAUDE.md`). Nếu cần file log cục bộ phục vụ debug cục bộ cô lập, chỉ cần bật `RUN_FILE_LOGGING_ENABLED=true`.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria)

1. Khi chạy ứng dụng với cấu hình mặc định, không có file `.log` mới nào được tạo trong `logs/`.
2. Toàn bộ 1.5 GB file log rác cũ trong `logs/` được dọn dẹp sạch sẽ.
3. Khi `RUN_FILE_LOGGING_ENABLED=true`, cơ chế `RunLog` vẫn hoạt động bình thường phục vụ mục đích kiểm thử.
4. Toàn bộ unit tests trong `tests/unit/test_run_logging.py` và toàn bộ test suite chạy thành công (`exit code 0`).
