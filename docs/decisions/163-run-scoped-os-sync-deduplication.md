# Quyết định Kiến trúc 163: Giới hạn OS Sync một lần mỗi Loop khi Rate Limit

**Trạng thái:** ACCEPTED  
**Ngày cập nhật:** 2026-10-03  
**Tác giả / Agent:** Claude Code  
**Mục tiêu:** Giảm request trùng tới endpoint danh sách Out-of-Sample trong một bounded research loop, giữ nguyên DB-first và fail-open/no-retry khi gặp HTTP 429.  
**Nguồn tham chiếu:** ADR-155; `docs/reports/audit-trace-61b1fa3541fbb7d6de54f2044b8df740.md`; `docs/plans/2026-10-03-fix-trace-61b1fa3541fbb7d6de54f2044b8df740.md`; `src/brain_research/application/service.py`; `src/brain_research/adapters/direct_api/adapter.py`.  
**Phạm vi tác động:** `AutonomousRunService.run_loop` / `_run_once_impl`; `BrainDirectApiAdapter.get_known_submitted_alphas` / `sync_os_daily_pnl`; `tests/unit/test_service_loop.py`; `tests/unit/test_fail_open_reconciliation_adr155.py`.  
**Assumptions:** OS daily-PnL synchronization là reconciliation phụ trợ; dữ liệu submitted alpha đã biết được lưu bền vững trong submission store/local DB. Các request mô phỏng, evaluation, quota và submission gates không bị thay đổi.  
**Câu hỏi mở:** Nếu có alpha được submit trong cùng loop khi autonomous submission bật, cần xác định có bắt buộc đồng bộ OS-PnL cho alpha mới ngay ở iteration tiếp theo hay chấp nhận đồng bộ ở lần run/explicit refresh kế tiếp.  
**Change log:** 2026-10-03 — đề xuất và triển khai addendum vận hành từ rate-limit observations; xác minh bằng regression tests offline.

## 1. Bối cảnh và vấn đề thực tế

Trong follow-up run `run-b4a3037e-e0eb-4309-ba19-7c2157c8e0eb`, CLI output ghi nhận 10 lần HTTP 429 cho cùng endpoint `/users/self/alphas?stage=OS&limit=50&offset=0`; các request đều fail-open/no-retry, loop vẫn hoàn tất. ADR-155 đã cấm sleep/retry trong request HTTP 429 và ưu tiên dữ liệu local, nhưng chưa chặn caller-level duplicate fetch hoặc lặp sync giữa các iterations. Vì adapter/pacer là instance-local, mỗi iteration tạo request sequence mới.

Code hiện tại có hai nguồn lặp độc lập:

1. `AutonomousRunService.run_loop` gọi `run_once` mỗi iteration; `_run_once_impl` tạo adapter mới và gọi `sync_os_daily_pnl` mỗi lần.
2. Khi submission store rỗng, `get_known_submitted_alphas` đã gọi `fetch_submitted_alphas`; nếu kết quả rỗng (bao gồm fail-open khi rate-limited), `sync_os_daily_pnl` lại gọi `fetch_submitted_alphas` lần nữa.

Đây không phải retry bên trong `_api_get`, mà là các caller-level request trùng nhau. Hệ quả là quota bị sử dụng dù mỗi lần riêng lẻ đã fail-open đúng.

## 2. Quyết định

1. **Run-scoped OS sync:** Trong một invocation của `run_loop`, chỉ thử OS daily-PnL reconciliation tối đa một lần, kể cả khi attempt đó trả về rỗng/fail-open. Các iterations tiếp theo vẫn tiếp tục research/generation/simulation theo cấu hình; không yêu cầu sync lại endpoint này.
2. **Không duplicate fetch khi store rỗng:** `sync_os_daily_pnl` dùng kết quả của `get_known_submitted_alphas` làm nguồn dữ liệu chính; nếu caller yêu cầu `force_refresh`, thực hiện tối đa một fetch rõ ràng và fallback về local submission records khi fetch không có dữ liệu. Không thực hiện lần fetch thứ hai chỉ vì kết quả vừa fetch rỗng.
3. **Giữ nguyên fail-open/no-retry:** HTTP 429 vẫn không sleep, không retry và không bypass. Không sửa authentication/token renewal, không thay `WQB_AUTONOMOUS_SUBMIT_ENABLED`, không thay daily quota hoặc simulation path.
4. **Giữ nguyên invocation riêng lẻ:** `run_once` khi được gọi độc lập và CLI `sync-os-pnl` vẫn có thể thực hiện một lần sync cho mỗi invocation; `--force` vẫn có đúng một request list tối đa.

## 3. Tác động và rủi ro

- **Lợi ích:** Với loop có N iterations, giảm tối đa N lần sync xuống một lần; nếu local store rỗng và lần fetch fail-open, tránh request thứ hai trong cùng sync.
- **Trade-off:** Nếu một alpha mới được submit trong cùng run khi autonomous submission bật, OS PnL của alpha đó có thể được đồng bộ ở lần run/explicit refresh kế tiếp thay vì iteration kế tiếp. Điều này không bỏ qua submission/evaluation policy và không đổi simulation behavior.
- **Giới hạn:** Quyết định này không làm HTTP 429 biến mất và không đảm bảo OS catalog refresh thành công; nó chỉ ngăn application tạo request lặp không cần thiết. Khi 401 yêu cầu human auth/MFA/CAPTCHA/consent, các safety gates hiện có vẫn phải dừng.
- **Ngoài phạm vi:** Không thay vector retrieval, alpha generation, policy thresholds, submission flow, schema DB hoặc stored run history.

## 4. Tiêu chí nghiệm thu và kiểm chứng

1. Adapter test với store rỗng và MockTransport trả 429: một sync chỉ gửi tối đa một request OS-list; không sleep/retry; trả kết quả fail-open.
2. Test `force_refresh` với store có/không có records: tối đa một remote list request và fallback dùng local records khi phù hợp.
3. Service loop test hai iterations: OS sync một lần trong cùng loop, còn `run_once`/research/simulation path chạy đủ hai lần và nhận simulation settings mỗi iteration.
4. Test standalone `run_once` và explicit `sync-os-pnl` xác nhận không mất sync khi invocation mới bắt đầu.
5. TDD RED→GREEN; targeted pytest, full fast unit suite, Ruff, Mypy (ghi nguyên trạng lỗi workspace nếu còn), compileall và review độc lập pass. Không gọi external API trong tests.
6. Live validation chỉ sau normal authentication/rate-limit cooldown; autonomous submit luôn bị vô hiệu hóa cho smoke run, và candidate metrics được báo đầy đủ.

**Kiểm chứng triển khai (2026-10-03):** `uv run pytest tests/unit/test_service_loop.py tests/unit/test_fail_open_reconciliation_adr155.py -q` → **23 passed**. Không gọi external API hoặc ứng dụng. Live validation chưa thực hiện; fail-open/no-sleep/no-retry 429 vẫn được kiểm tra bởi regression tests ADR-155.

## 5. Rollback và stop conditions

- Rollback chỉ revert run-scoped sync flag và single-fetch selection; giữ nguyên fail-open/no-retry của ADR-155.
- Dừng trước external action nếu emergency-stop/pause bật, submission không thể bị ép disabled, auth trả 401/403 sau normal renewal, hoặc xuất hiện CAPTCHA/MFA/consent prompt. Không tự bypass và không lặp request sau rate limit.
