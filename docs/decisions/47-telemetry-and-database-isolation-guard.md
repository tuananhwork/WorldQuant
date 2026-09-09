# Quyết định 47: Cơ Chế Cách Ly Triệt Để Telemetry Langfuse và Cơ Sở Dữ Liệu Giữa Môi Trường Test và Thực Thi Thật (Strict Telemetry & Database Isolation Guard)

- **Trạng thái**: APPROVED
- **Ngày cập nhật**: 2026-09-09
- **Tác giả / Agent**: Lead Architecture Agent
- **Mục tiêu**: Loại bỏ triệt để hiện tượng ô nhiễm dữ liệu (cross-contamination) giữa môi trường kiểm thử (pytest / test scripts) và môi trường nghiên cứu alpha thực tế trên cả hai hạ tầng: Langfuse Observability và Cơ sở dữ liệu trạng thái (SQLite/PostgreSQL).
- **Tài liệu tham chiếu**:
  - docs/specs/telemetry-and-database-isolation-guard-spec.md
  - src/brain_research/application/tracing.py
  - src/brain_research/persistence/runtime.py
  - tests/conftest.py
  - docs/decisions/README.md

---

## 1. Bối cảnh & Phân tích Hiện trạng (Root Cause Analysis)

### 1.1 Hiện tượng Nhiễu Loạn trên Langfuse
- Trong file cấu hình .env cục bộ, các khóa kết nối Langfuse (LANGFUSE_ENABLED=true, LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY) được bật phục vụ theo dõi vận hành.
- Khi chạy bộ kiểm thử (uv run pytest), các unit test kích hoạt các hàm xử lý LLM (OpenAICompatibleClient), adapter (FixtureBrowserAdapter), thu thập dữ liệu (SourceCollector) hoặc các graph node có decorator @traced_graph_node.
- Các hàm này gọi LangfuseTracer.get_client(). Vì không truyền settings, hệ thống mặc định gọi load_settings() đọc trực tiếp file .env.
- Do tests/conftest.py chưa thiết lập cơ chế chặn telemetry, hàng trăm traces, spans, và LLM generations từ quá trình test tự động đã bị đẩy trực tiếp lên server Langfuse, làm ngập lụt bảng điều khiển và gây nhiễu loạn dữ liệu phân tích chi phí/độ trễ thật.

### 1.2 Hiện tượng Lai Tạp Dữ Liệu Nghiêm Trọng trong SQLite
- Kiểm tra thực tế cơ sở dữ liệu nội bộ .local/brain-research.db phát hiện:
  - **runs**: 7/9 runs (77.8%) là các run thử nghiệm rác (test-step-run, test-inspect-..., test-improved-run-...).
  - **experiments**: 25/35 experiments (71.4%) thuộc về các đợt test.
  - **candidates**: 26/75 candidates (34.7%) là ứng viên giả lập từ test.
  - **audit_events**: 206/298 sự kiện audit (69.1%) là log từ test.
- File lưu vết checkpoint .local/checkpoints.sqlite đã phình to lên tới **1.08 GB**, chứa hơn 20 thread checkpoints phục vụ test CLI và test inspect.
- **Hậu quả**: Khi vòng lặp nghiên cứu thật (AutonomousRunService) khởi động, nó nạp load_global_ledger() và load_research_memory(). Dữ liệu thử nghiệm rác với các công thức dummy hoặc metric giả mạo làm sai lệch cơ sở tri thức phản tư (SynthesisReflection), gây nhiễu ma trận tương quan và làm sai lệch gợi ý của PlannerAgent.

## 2. Quyết định Kiến trúc (Technical Decisions)

### 2.1 Cách ly Tuyệt đối Telemetry cho Test Suite (Test Telemetry Shield)
1. **Autouse Fixture trong tests/conftest.py**:
   - Khai báo một session-scoped autouse fixture isolate_test_telemetry tự động tắt cờ LANGFUSE_ENABLED="false", xóa thông tin key trong os.environ và gọi LangfuseTracer.reset().
   - Mọi unit test chạy ngầm định sẽ không phát sinh kết nối mạng ra server Langfuse.
2. **Multi-Environment Tagging**:
   - Bổ sung tham số environment (mặc định lấy từ Settings.environment) vào khởi tạo Langfuse client và metadata của root trace trong LangfuseTracer.
   - Cho phép phân định rành mạch giữa production, local, và test nếu có các bài kiểm thử tích hợp chuyên biệt cần kích hoạt telemetry có kiểm soát.

### 2.2 Cơ Chế Phòng Vệ Cơ Sở Dữ Liệu (Database Isolation & Safety Guard)
1. **Automatic Test Database Sandbox trong tests/conftest.py**:
   - Thêm autouse fixture isolate_test_database trỏ DATABASE_URL sang SQLite in-memory (sqlite:///:memory:) hoặc file SQLite tạm trong thư mục tmp_path, tuyệt đối không dùng đường dẫn mặc định .local/brain-research.db.
2. **Chốt Chặn An Toàn Cứng (Safety Guard) trong create_runtime_engine**:
   - Trong src/brain_research/persistence/runtime.py:
     Kiểm tra nếu hệ thống đang chạy dưới ngữ cảnh pytest ("PYTEST_CURRENT_TEST" in os.environ) và đường dẫn database_url trỏ thẳng tới .local/brain-research.db mà không có cờ cho phép rõ ràng, hàm sẽ lập tức ném lỗi RuntimeError để ngăn chặn hành vi ghi đè/nhiễm bẩn ngoài ý muốn.
3. **Thanh Trừng & Thu Gọn Dữ Liệu Tồn Đọng (Database Purge & Vacuum)**:
   - Viết migration/script dọn dẹp sạch sẽ toàn bộ các bản ghi run_id LIKE 'test%' khỏi .local/brain-research.db.
   - Prune các checkpoints cũ và thực hiện lệnh VACUUM trên .local/checkpoints.sqlite để giải phóng dung lượng 1.08 GB.

## 3. Tiêu chí Đánh giá & Bằng chứng Thành công (Acceptance Criteria)

1. **Kiểm tra Tĩnh & Unit Test**:
   - 100% các bài test trong bộ unit test tiếp tục vượt qua (uv run pytest tests/unit -m "not slow" -q).
   - Linter (ruff) và Type Checker (mypy) đạt trạng thái sạch hoàn toàn.
2. **Kiểm chứng Cách ly Thực tế**:
   - Chạy toàn bộ test suite: số lượng bản ghi trong .local/brain-research.db không được tăng thêm dù chỉ 1 dòng; không phát sinh trace mới trên Langfuse.
   - Dung lượng .local/checkpoints.sqlite giảm mạnh sau khi purge và vacuum.
3. **Kiểm chứng Vận hành Thật (Live Proof)**:
   - Khởi chạy một phiên nghiên cứu thật với main.py run:
     - Ghi nhận đầy đủ dữ liệu sạch vào .local/brain-research.db (chỉ chứa run_id thật).
     - Xuất trace sạch lên Langfuse với đầy đủ telemetry và tag environment="local" / release.