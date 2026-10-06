# Quyết định Kiến trúc 155: Cơ Chế Fail-Open Khi Gặp Rate Limit Đối Chiếu Alphas và Ưu Tiên Nguồn Dữ Liệu Cục Bộ (DB-First OS Sync)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-02  
**Tác giả / Agent:** Lead Quantitative Systems Architect  
**Mục tiêu:** Loại bỏ sự cố nghẽn 55 giây ngay khi khởi động mỗi iteration (`Rate limited GET /users/self/alphas?stage=OS&limit=50&offset=0; retrying after 55.0s`):
1. **Chuyển đổi sang chiến lược Fail-Open không Retry:** Khi gọi endpoint đối chiếu danh sách alphas đã nộp (`/users/self/alphas?stage=OS`), nếu gặp mã HTTP 429 từ sàn WorldQuant BRAIN, hệ thống lập tức chuyển sang chế độ Fail-Open (không sleep, không retry chờ 55s), trả về các bản ghi đã thu thập được hoặc danh sách rỗng để không làm đình trệ toàn bộ pipeline nghiên cứu.
2. **Chiến lược DB-First khi đồng bộ OS Alphas (`sync_os_daily_pnl`):** Thay vì luôn gọi API bên ngoài trước, hệ thống ưu tiên đọc danh sách submitted alphas có sẵn từ cơ sở dữ liệu cục bộ (`self.submission_store.list_submitted()` / bảng `submissions`), chỉ truy vấn API sàn khi DB cục bộ hoàn toàn trống hoặc khi được chỉ định rõ ràng qua cờ `force_refresh=True`.
3. **Bảo toàn tính liên tục của Loop:** Việc bỏ lỡ một vài submitted alphas mới nhất trên sàn không ảnh hưởng đến độ an toàn của hệ thống vì toàn bộ các alpha do bot nộp đều đã được ghi nhận cục bộ bền vững trong database.

**Nguồn tham chiếu:**
- Log lỗi thực tế: `Rate limited GET /users/self/alphas?stage=OS&limit=50&offset=0; retrying after 55.0s`
- Quy tắc phát triển: `CLAUDE.md`, `docs/dev_rules/AI_DOCUMENT_RULES.md`
- Quyết định kiến trúc liên quan: ADR-124, ADR-144, ADR-149, ADR-154

**Phạm vi tác động:**
- `src/brain_research/adapters/direct_api/adapter.py`
- `tests/unit/test_fail_open_reconciliation_adr155.py`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

1. Khi người dùng chạy lệnh nghiên cứu lặp:
   ```bash
   uv run python main.py run --loop --max-iterations 5
   ```
   Tại đầu mỗi iteration trong `AutonomousRunService._run_once_impl` (dòng 441-445):
   ```python
   browser = self._create_browser_adapter(quota, lease_renewer=lease_renewer)
   if hasattr(browser, "sync_os_daily_pnl"):
       browser.sync_os_daily_pnl(engine=self.engine)
   ```
2. Hàm `sync_os_daily_pnl` gọi trực tiếp `known_alphas = self.fetch_submitted_alphas()`.
3. Trong `fetch_submitted_alphas()`, hệ thống gửi request HTTP GET tới `/users/self/alphas?stage=OS&limit=50&offset=0`.
4. Sàn WorldQuant áp dụng quota/rate limit nghiêm ngặt trên endpoint này và trả về HTTP 429 kèm `Retry-After: 55.0s`.
5. Hàm `_api_get` trong `BrainDirectApiAdapter` khi nhận mã 429 tự động sleep:
   ```python
   logger.warning("Rate limited GET %s; retrying after %.1fs", path, retry_after)
   self._sleep_with_deadline(retry_after, ...)
   ```
   dẫn đến việc toàn bộ tiến trình bị **treo cứng 55 giây** ở mỗi iteration chỉ để chờ lấy danh sách alpha đã nộp.
6. Trong khi đó, database cục bộ (`submission_store` và bảng `submissions`, `known_os_daily_pnl`) đã lưu trữ đầy đủ các submitted alphas từ các lần chạy trước đó.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Bổ sung Tham số `retry_on_rate_limit` cho `_api_get`
Trong `BrainDirectApiAdapter._api_get`:
- Thêm tham số `retry_on_rate_limit: bool = True`.
- Nếu `retry_on_rate_limit=False` và phản hồi trả về là HTTP 429:
  - Ghi nhận log cảnh báo: `Rate limited GET %s (retry_after=%.1fs); failing open without retry.`
  - Lập tức raise `QuotaExceededError(f"Rate limit exceeded on GET {path} (fail-open)")` mà **không gọi `self._sleep_with_deadline` và không retry**.

### 2.2. Fail-Open Trong `fetch_submitted_alphas`
Trong `BrainDirectApiAdapter.fetch_submitted_alphas`:
- Thêm tham số `fail_open_on_rate_limit: bool = True` (mặc định là `True`).
- Khi gọi `_api_get` cho endpoint `/users/self/alphas`, truyền `retry_on_rate_limit=not fail_open_on_rate_limit`.
- Bọc khối lặp phân trang trong `try ... except QuotaExceededError`:
  - Nếu gặp lỗi 429, log cảnh báo và dừng vòng lặp phân trang (`break`), ngay lập tức trả về các bản ghi đã thu thập được (hoặc mảng rỗng nếu bị chặn ở trang 0).

### 2.3. Chuyển sang DB-First Trong `sync_os_daily_pnl`
Trong `BrainDirectApiAdapter.sync_os_daily_pnl`:
- Thay đổi thứ tự ưu tiên:
  ```python
  known_alphas = self.get_known_submitted_alphas()
  if (not known_alphas or force_refresh):
      fetched = self.fetch_submitted_alphas(fail_open_on_rate_limit=True)
      if fetched:
          known_alphas = fetched
  ```
- Nếu trong cơ sở dữ liệu (`submission_store`) đã có sẵn danh sách submitted alphas, sử dụng ngay danh sách này mà không cần gửi request ra sàn WorldQuant, tránh hoàn toàn nguy cơ bị dính rate-limit 429.
- Chỉ gọi API sàn khi DB cục bộ hoàn toàn chưa có dữ liệu hoặc khi có yêu cầu làm mới bắt buộc (`force_refresh=True`), và kể cả khi gọi API sàn thì cũng fail-open không retry nếu gặp 429.

### 2.4. Fail-Open Trong `fetch_alpha_daily_pnl` Khi Tải PnL Từng Alpha
Khi tải chi tiết PnL của từng alpha qua `/alphas/{alpha_id}/recordsets/daily-pnl`:
- Truyền `retry_on_rate_limit=False` để nếu một alpha bất kỳ bị rate limit, hệ thống bỏ qua alpha đó ngay lập tức thay vì sleep 55 giây cho mỗi alpha.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

- **Tác động tích cực:**
  - Vòng lặp `run --loop` khởi động và chuyển iteration tức thì trong 0 giây, không còn bị khựng 55s ở đầu mỗi iteration.
  - Tiết kiệm đáng kể quota API đối với sàn WorldQuant Brain.
  - Tận dụng tối đa bộ nhớ và database cục bộ bền vững.
- **Rủi ro & Biện pháp giảm thiểu:**
  - *Rủi ro:* Có thể bỏ sót một vài alpha nộp thủ công trên web UI ngoài luồng bot trong 24h gần nhất.
  - *Giảm thiểu:* Khi cần đồng bộ toàn diện, người dùng có thể chủ động chạy lệnh CLI chuyên biệt:
    `uv run python main.py sync-os-pnl --force` trong thời điểm API rảnh rỗi.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Tests (`tests/unit/test_fail_open_reconciliation_adr155.py`):**
   - Giả lập HTTP 429 với `Retry-After: 55`: `fetch_submitted_alphas(fail_open_on_rate_limit=True)` hoàn thành ngay lập tức (<0.1 giây), không sleep 55s và trả về danh sách fail-open.
   - `get_known_submitted_alphas()` ưu tiên đọc từ `submission_store` và không kích hoạt request mạng khi DB đã có dữ liệu.
   - `sync_os_daily_pnl()` đồng bộ thành công từ DB cục bộ khi API bị rate limit 429.
2. **Bộ Kiểm thử Toàn diện:**
   - 100% fast unit tests đạt PASS.
   - Linting `ruff` và syntax check `compileall` sạch lỗi.
