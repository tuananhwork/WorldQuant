# Kế Hoạch Thực Hiện: Vô Hiệu Hóa Mặc Định Luồng Log Ra File Cục Bộ (ADR-157)

**Mục tiêu:** Tắt hoàn toàn luồng ghi file log JSONL (`logs/*.log`), giải phóng 1.5 GB đĩa cứng và triệt tiêu chi phí tuần tự hóa I/O/CPU thừa thãi trên từng node LangGraph và cuộc gọi LLM.

---

## 1. Các Bước Thực Hiện

### Bước 1: Bổ sung cấu hình `enable_file_logging` vào `Settings` (`src/brain_research/config.py`)
- Mặc định: `enable_file_logging: bool = False`.
- Hỗ trợ biến môi trường `ENABLE_FILE_LOGGING` hoặc `RUN_FILE_LOGGING_ENABLED` để bật lại khi cần debug cô lập.

### Bước 2: Cập nhật `src/brain_research/application/run_logging.py`
- Kiểm tra trạng thái kích hoạt qua `is_file_logging_enabled()`.
- Khi tắt (mặc định):
  - `RunLog.__init__`: Không tạo thư mục `logs/`, không `touch` file `.log`, gán `self.path = None`.
  - `get_run_log(state)`: Trả về `None` ngay lập tức để caller không tốn chi phí gọi `.write()`.
  - `active_run_log()`: Trả về `None`.
  - Giữ nguyên `prune_state_for_logging` và `safe_value` cho tương thích ngược.

### Bước 3: Cập nhật & Bổ sung Unit Tests (`tests/unit/test_run_logging.py`)
- Test 1: Mặc định không tạo file và `get_run_log` trả về `None`.
- Test 2: Khi bật `RUN_FILE_LOGGING_ENABLED=true`, `RunLog` ghi file đúng định dạng và khử thông tin nhạy cảm.

### Bước 4: Dọn dẹp dữ liệu rác trong `logs/`
- Xóa toàn bộ file `.log` cũ để giải phóng 1.5 GB đĩa cứng.

### Bước 5: Chạy toàn bộ kiểm thử xác minh
- Chạy `uv run pytest tests/unit/test_run_logging.py -q`.
- Chạy `uv run ruff check src tests main.py`.
- Chạy `uv run mypy src/brain_research/application/run_logging.py src/brain_research/config.py`.
