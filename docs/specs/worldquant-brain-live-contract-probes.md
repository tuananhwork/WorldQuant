# Đặc tả Bộ Probe & Live-Contract Test có kiểm soát — WorldQuant Brain Alpha Factory

**Trạng thái:** IMPLEMENTED
**Ngày cập nhật:** 2026-08-27
**Mục tiêu:** Cung cấp bộ probe và live-contract test suite có kiểm soát cho catalog, simulation, timeout/reconciliation, auth/rate-limit và submit preflight mà không gọi external thật mặc định.
**Tài liệu liên quan:** [`worldquant-brain-alpha-adapter-contracts.md`](worldquant-brain-alpha-adapter-contracts.md), [`worldquant-brain-alpha.md`](../plans/worldquant-brain-alpha.md)
**Assumption:** Live contract probe mặc định được skip hoặc chạy ở chế độ mock/preflight; chỉ kết nối external thật khi người dùng chủ động bật qua marker/cấu hình.
**Câu hỏi mở:** Quy trình xác minh Submit write contract thật khi có tài khoản production được cấp quyền write.
**Người/agent tạo:** AI Assistant
**Change log:** 2026-08-27 — Khởi tạo module `LiveContractProbe` (`src/brain_research/adapters/live_probe.py`), CLI subcommand `probe` (`main.py`), pytest marker `live` và `contract` (`pyproject.toml`), hook skip mặc định (`tests/conftest.py`) và bộ test suite (`tests/contract/test_live_contract_probes.py`).

---

## 1. Tổng quan & Scope

Bộ probe hợp đồng live-contract (`LiveContractProbe`) được thiết kế nhằm kiểm soát và xác minh các giao ước adapter (adapter contracts) của hệ thống WorldQuant BRAIN Alpha Factory.

### 5 thành phần chính được probe:
1. **Catalog Probe (`probe_catalog`):**
   - Đọc và kiểm tra cấu trúc danh mục dữ liệu (`/data-fields/summary`) và toán tử (`/operators`).
   - Kiểm tra các thuộc tính toán tử (`min_args`, `max_args`).
   - Kiểm tra cơ chế fallback cache khi kết nối live gặp sự cố.

2. **Simulation Probe (`probe_simulation`):**
   - Khởi tạo request mô phỏng (`POST /simulations`).
   - Polling trạng thái (`GET /simulations/{id}`) và reconcile thông tin chi tiết qua `/users/self/alphas`.
   - Báo cáo chỉ số Sharpe, Fitness, bộ metric sets (`train`, `test`), quality grade và kết quả kiểm tra an toàn (checks).

3. **Timeout & Reconciliation Probe (`probe_timeout_reconciliation`):**
   - Xử lý timeout khi quá thời gian polling (`BrowserOperationTimeoutError`).
   - Reconcile alpha ID có sẵn mà không gửi lại request trùng lặp.
   - Bảo đảm tính định danh duy nhất (idempotency key reservation).

4. **Auth & Rate-Limit Probe (`probe_auth`, `probe_rate_limit`):**
   - Kiểm tra resolution chuỗi cookie/credentials/CDP và kiểm tra tính hợp lệ của session (`validate_session`).
   - Tự động làm mới cookie (auto-renew) khi gặp HTTP 401/403 nếu cấu hình credentials.
   - Nhận diện lỗi giới hạn tần suất HTTP 429 (`QuotaExceededError`).

5. **Submit Preflight Probe (`probe_submit_preflight`):**
   - Kiểm tra các gate an toàn trước khi submit: yêu cầu có `alpha_id` đã reconcile, kiểm tra cờ `wqb_autonomous_submit_enabled` và `wqb_submit_contract_verified`.
   - Đảm bảo KHÔNG thực thi ghi (write) thật lên external service khi autonomous submit chưa được bật hoặc contract chưa được xác minh.

---

## 2. Quy tắc vận hành & Chế độ chạy (Execution Modes)

### Mặc định (Default Mode — No External Calls)
- Tất cả các unit test và contract test chạy mặc định qua HTTP mock transport (`httpx.MockTransport`).
- Test được gắn marker `@pytest.mark.live` tự động bị **SKIP** trừ khi bật cờ live.
- Lệnh `uv run pytest` chạy 100% độc lập, không phụ thuộc mạng ngoại vi.

### Chế độ Live Probe (Opt-in External Probing)
Chỉ kích hoạt khi một trong các điều kiện sau được đáp ứng:
1. Thêm cờ `--live` vào pytest: `uv run pytest tests/contract/test_live_contract_probes.py --live`
2. Thiết lập biến môi trường: `WQB_LIVE_TESTS_ENABLED=true` hoặc `RUN_LIVE_CONTRACT_TESTS=1`
3. Chạy qua CLI tool: `uv run python main.py probe --live`

---

## 3. Cấu trúc Code & Test Files

- `src/brain_research/adapters/live_probe.py`: Lớp `LiveContractProbe`, `ProbeResult`, `ProbeSuiteSummary`.
- `src/brain_research/adapters/__init__.py`: Export các interface probe.
- `main.py`: Bổ sung subcommand `probe` (hỗ trợ cờ `--live`).
- `pyproject.toml`: Đăng ký pytest markers `contract` và `live`.
- `tests/conftest.py`: Đăng ký option `--live` và hook `pytest_collection_modifyitems` để skip test live mặc định.
- `tests/contract/__init__.py`: Init package.
- `tests/contract/test_live_contract_probes.py`: Bộ test suite 7 test cases bao phủ 5 thành phần probe.
