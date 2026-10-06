# Kế hoạch Triển khai: Cơ Chế Fail-Open Khi Gặp Rate Limit Đối Chiếu Alphas và Ưu Tiên Nguồn Dữ Liệu Cục Bộ (ADR-155)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Thực thi các quyết định kiến trúc tại ADR-155 nhằm loại bỏ sự cố nghẽn 55 giây khi khởi động loop:
1. Bổ sung tham số `retry_on_rate_limit: bool = True` vào `BrainDirectApiAdapter._api_get`. Khi `retry_on_rate_limit=False` và gặp HTTP 429, lập tức raise `QuotaExceededError` không sleep, không retry.
2. Cập nhật `BrainDirectApiAdapter.fetch_submitted_alphas` với chế độ fail-open (`fail_open_on_rate_limit=True`): bắt `QuotaExceededError` và trả về ngay các alpha đã lấy được mà không làm sập pipeline.
3. Chuyển đổi `sync_os_daily_pnl` sang chiến lược DB-First: ưu tiên đọc từ `submission_store` cục bộ trước, tránh gọi ra sàn khi DB đã có dữ liệu.
4. Cập nhật `fetch_alpha_daily_pnl` sử dụng `retry_on_rate_limit=False` để không bị block 55s khi tải PnL từng alpha.
5. Viết bộ kiểm thử unit test mới `tests/unit/test_fail_open_reconciliation_adr155.py` và kiểm chứng toàn diện.

**Nguồn tham chiếu:**
- `docs/decisions/155-fail-open-reconciliation-rate-limits-and-db-first-os-sync.md`
- `src/brain_research/adapters/direct_api/adapter.py`
- `docs/dev_rules/CLAUDE.md`

**Phạm vi tác động:**
- `src/brain_research/adapters/direct_api/adapter.py`
- `tests/unit/test_fail_open_reconciliation_adr155.py`

---

## 1. Các Giai đoạn Thực thi (Execution Phases)

### Giai đoạn 1: Viết Unit Tests (TDD Red)
- Tạo file test `tests/unit/test_fail_open_reconciliation_adr155.py`.
- Viết các test case kiểm chứng:
  1. `test_api_get_fail_open_on_429`: Gọi `_api_get(..., retry_on_rate_limit=False)` khi mock server trả về 429 kèm Retry-After 55s, xác nhận không sleep và raise `QuotaExceededError` tức thì (<0.1s).
  2. `test_fetch_submitted_alphas_fails_open`: Khi mock server trả về 429 trên trang phân trang, `fetch_submitted_alphas` bắt lỗi và trả về mảng alpha đã gom (hoặc rỗng) ngay lập tức.
  3. `test_sync_os_daily_pnl_db_first`: Khi `submission_store` đã có alpha, `sync_os_daily_pnl` sử dụng dữ liệu từ store mà không gọi `fetch_submitted_alphas()`.
  4. `test_fetch_alpha_daily_pnl_fail_open_on_429`: Khi tải PnL của alpha bị 429, trả về `{}` ngay mà không treo tiến trình.

### Giai đoạn 2: Cập nhật Mã Nguồn `BrainDirectApiAdapter`
- Chỉnh sửa `_api_get` trong `src/brain_research/adapters/direct_api/adapter.py`.
- Chỉnh sửa `fetch_submitted_alphas` trong `src/brain_research/adapters/direct_api/adapter.py`.
- Chỉnh sửa `sync_os_daily_pnl` trong `src/brain_research/adapters/direct_api/adapter.py`.
- Chỉnh sửa `fetch_alpha_daily_pnl` trong `src/brain_research/adapters/direct_api/adapter.py`.

### Giai đoạn 3: Kiểm chứng & Hồi quy
- Chạy `uv run pytest tests/unit/test_fail_open_reconciliation_adr155.py -v`.
- Chạy toàn bộ suite `uv run pytest tests/unit -m "not slow" -q`.
- Kiểm tra linting và typing `uv run ruff check src tests main.py`.
