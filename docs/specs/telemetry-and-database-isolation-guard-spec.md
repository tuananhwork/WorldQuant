# Đặc tả Kỹ thuật: Cơ Chế Cách Ly Triệt Để Telemetry Langfuse và Cơ Sở Dữ Liệu Giữa Môi Trường Test và Thực Thi Thật (Strict Telemetry & Database Isolation Guard)

- **Trạng thái**: APPROVED / SẴN SÀNG TRIỂN KHAI
- **Ngày cập nhật**: 2026-09-09
- **Tác giả / Agent**: Lead Architecture Agent
- **Mục tiêu**:
  1. Triệt tiêu hoàn toàn hiện tượng nhiễu telemetry trên Langfuse khi chạy pytest thông qua autouse fixture cách ly mạng.
  2. Thiết lập chốt chặn an toàn (Hard Safety Guard) trong runtime persistence, ngăn ngừa tuyệt đối mọi thao tác kết nối và ghi đè vào .local/brain-research.db từ môi trường kiểm thử.
  3. Cung cấp script/hàm dọn dẹp (Purge & Vacuum) thanh trừng sạch sẽ 100% dữ liệu test rác khỏi .local/brain-research.db và thu gọn .local/checkpoints.sqlite từ 1.08 GB về dung lượng tối ưu.
  4. Bổ sung gắn nhãn environment cho LangfuseTracer để phân định tường minh dữ liệu giám sát.
- **Tài liệu tham chiếu**:
  - docs/decisions/47-telemetry-and-database-isolation-guard.md
  - src/brain_research/application/tracing.py
  - src/brain_research/persistence/runtime.py
  - tests/conftest.py

---

## 1. Yêu cầu Kiến trúc & Thiết kế Chi tiết

### 1.1 Tầng 1: Ngắt Telemetry Test Suite trong tests/conftest.py
- Khởi tạo fixture autouse scope session isolate_test_telemetry:
  - os.environ['LANGFUSE_ENABLED'] = 'false'
  - os.environ.pop('LANGFUSE_PUBLIC_KEY', None)
  - os.environ.pop('LANGFUSE_SECRET_KEY', None)
  - Gọi LangfuseTracer.reset() để đảm bảo client hiện tại là None.
- Các bài test unit kiểm thử tracing được duy trì kiểm tra qua unittest.mock.patch hoặc fixture độc lập mà không gửi request mạng thật.

### 1.2 Tầng 2: Multi-Environment Telemetry trong LangfuseTracer
- Cập nhật LangfuseTracer.get_client():
  - Lấy environment = getattr(cfg, 'environment', 'local') hoặc os.getenv('LANGFUSE_ENVIRONMENT', 'local').
  - Truyền environment vào Langfuse(..., environment=environment).
- Cập nhật LangfuseTracer.trace_run():
  - Ghi nhận environment vào root trace metadata/tags.

### 1.3 Tầng 3: Tự động Cách ly Database trong Test Suite (tests/conftest.py)
- Khởi tạo fixture autouse scope session isolate_test_database_env:
  - Nếu biến DATABASE_URL chưa được thiết lập hoặc đang trỏ tới .local/brain-research.db, tự động gán DATABASE_URL='sqlite:///:memory:' hoặc file tạm.
  - Đảm bảo bất kỳ lời gọi Settings() mặc định nào trong test suite cũng không vô tình kết nối tới file database sản xuất.

### 1.4 Tầng 4: Safety Guard Chặn Kết Nối DB Thật trong src/brain_research/persistence/runtime.py
- Trong hàm create_runtime_engine(settings: Settings, ...):
  - Kiểm tra điều kiện:
    is_pytest = 'PYTEST_CURRENT_TEST' in os.environ
    is_prod_local_db = '.local/brain-research.db' in settings.database_url or settings.database_url.endswith('brain-research.db')
    allow_override = os.environ.get('ALLOW_PROD_DB_IN_TEST', 'false').lower() in ('true', '1')
  - Nếu is_pytest and is_prod_local_db and not allow_override:
    Ném ngay ngoại lệ RuntimeError('Safety Guard: Pytest is attempting to connect to production/local database (.local/brain-research.db)! Use an in-memory or temporary database fixture instead.')

### 1.5 Tầng 5: Dọn dẹp Dữ liệu Lai tạp (Purge & Vacuum Script)
- Viết script tiện ích scripts/purge_test_data.py:
  - Kết nối .local/brain-research.db.
  - Tìm các run_id có tiền tố test% hoặc study-run-01-price_momentum_reversal nếu đã hết hạn.
  - Xóa theo thứ tự ràng buộc khóa ngoại: audit_events -> candidates -> simulations -> evaluations -> submission_operations -> experiments -> research_findings -> research_hypotheses -> research_packets -> iterations -> runs.
  - Xóa các thread test trong checkpoints.sqlite và thực hiện VACUUM.

---

## 2. Tiêu chí Chấp nhận (Acceptance Criteria)

- **AC-01**: Chạy uv run pytest tests/unit -m 'not slow' -q: 100% tests pass (>= 955 passed), không có ngoại lệ Safety Guard ngoài ý muốn.
- **AC-02**: Khi chạy pytest, trace không được đẩy lên Langfuse.
- **AC-03**: Không có bản ghi test nào được thêm vào .local/brain-research.db sau khi chạy toàn bộ test suite.
- **AC-04**: Dọn sạch 25 experiments và 7 runs rác trong .local/brain-research.db.
- **AC-05**: Thu hẹp .local/checkpoints.sqlite từ 1.08 GB xuống kích thước tối ưu.
- **AC-06**: Chạy một phiên nghiên cứu thật ngắn hạn (uv run python main.py run) thành công để chứng minh pipeline vận hành thật vẫn ghi DB và trace Langfuse hoàn hảo.