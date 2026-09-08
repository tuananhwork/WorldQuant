# Quyết định Kiến trúc 42: Cơ Chế Tiền Kiểm Tra Nộp Bài Tránh Lỗi 403 (Submission Pre-Check via /alphas/{id}/check Before Submit)

**Trạng thái:** APPROVED  
**Ngày quyết định:** 2026-09-08  
**Mục tiêu:** Thay thế cơ chế nộp bài trực tiếp (`POST /alphas/{id}/submit` rồi thụ động đợi lỗi 403) bằng quy trình thông minh: "Kiểm tra trước (`GET /alphas/{id}/check') -> Chỉ nộp khi đạt 100% tiêu chí sàn", loại bỏ triệt để lỗi HTTP 403 Forbidden, tiết kiệm quota nộp bài và chủ động hấp thụ phản hồi tự tương quan (`selfCorrelated`).  
**Tác giả:** AI Quant Architecture Lead & Autonomous Quant Agent  

---

## 1. Bối cảnh Thực tế & Điểm Nghẽn (Context & Problem Statement)

1. **Quy trình Submit cũ (Blind Submit)**:
   - Sau khi simulation In-Sample (IS) thành công và vượt qua kiểm tra cục bộ, hệ thống lập tức gọi `POST /alphas/{alpha_id}/submit`.
   - Nếu alpha vi phạm tiêu chuẩn của WorldQuant Brain (đặc biệt là `SELF_CORRELATION > 0.70` so với danh mục OS cá nhân, hoặc `LOW_SUB_UNIVERSE_SHARPE`), máy chủ WQB phản hồi HTTP 403 Forbidden.
   - Hệ thống cũ phải chờ request bị từ chối với lỗi 403 thì mới biết alpha không đủ điều kiện.

2. **Hệ quả tiêu cực của Blind Submit**:
   - **Lãng phí hạn ngạch (Submission Quota)**: Nộp một alpha thất bại vẫn kích hoạt các tiến trình giao dịch nộp trên sàn và tiêu tốn hạn ngạch submit quý giá trong ngày (`wqb_daily_submission_limit`).
   - **Rủi ro tài khoản & cảnh báo 403**: Việc liên tục phát sinh HTTP 403 trong audit trail làm tăng nguy cơ kích hoạt cơ chế chống lạm dụng hoặc cảnh báo từ phía nền tảng.
   - **Thời gian chờ vô ích (30s delay)**: Cơ chế cũ chờ 30 giây giữa 2 bước submit ngay cả khi alpha đã nắm chắc phần thất bại.

3. **Bằng chứng kỹ thuật trên nền tảng WorldQuant Brain**:
   - Khảo sát trực tiếp trên Web UI và API WQB (`https://api.worldquantbrain.com/alphas/{alpha_id}/check`) cho thấy nền tảng cung cấp tính năng "Check submission" qua giao thức `GET`:
   - Endpoint: `GET /alphas/{alpha_id}/check` (phản hồi HTTP 200 JSON, cấm POST với 405 Method Not Allowed).
   - Nội dung trả về gồm danh sách toàn diện các tiêu chí kiểm tra:
     - `LOW_SHARPE`, `LOW_FITNESS`, `LOW_TURNOVER`, `HIGH_TURNOVER`, `CONCENTRATED_WEIGHT`, `LOW_SUB_UNIVERSE_SHARPE`, `SELF_CORRELATION`, `MATCHES_COMPETITION`, `UNITS`.
     - Kèm theo cấu trúc `selfCorrelated.records` chứa chi tiết ID các alpha OS bị đụng độ tương quan và hệ số tương quan cụ thể.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

Thiết lập cơ chế **Tiền Kiểm Tra Nộp Bài (Submission Pre-Check)** trong `BrainDirectApiAdapter` và toàn bộ luồng quản lý nộp bài:

### 2.1. Hợp đồng API Tiền Kiểm Tra (`check_submission`)
- Bổ sung phương thức `check_submission(alpha_id, client, poll_pending, timeout, poll_interval)` vào `BrainDirectApiAdapter` (và mock trên `BrainBrowserAdapter`).
- Gọi `GET /alphas/{alpha_id}/check` sử dụng session cookie hợp lệ.
- **Xử lý trạng thái `PENDING`**:
  - Nếu các kiểm tra IS đã `FAIL`, lập tức trả về kết quả kiểm tra mà không cần đợi (vì WQB không tính tương quan cho alpha trượt IS).
  - Nếu các kiểm tra IS đạt `PASS` nhưng `SELF_CORRELATION` đang ở trạng thái `PENDING`, hệ thống tự động thăm dò (poll) định kỳ mỗi 3 giây (hoặc không delay trong unit test) cho đến khi chuyển thành `PASS` hoặc `FAIL` (hoặc hết `timeout`).

### 2.2. Quy trình Submit Nâng Cấp (Check-Then-Submit Pipeline)
Trong `BrainDirectApiAdapter.submit(request)`:
1. **Pha 1: Tiền Kiểm Tra (`GET /alphas/{alpha_id}/check`)**:
   - Kiểm tra kết quả các tiêu chí trong `is.checks`.
   - Nếu phát hiện bất kỳ tiêu chí nào bị `FAIL` (hoặc vẫn còn `PENDING` sau timeout):
     - **TUYỆT ĐỐI KHÔNG GỬI LỆNH `POST /submit`**.
     - Bóc tách phản hồi tương quan qua `CorrelationFeedbackParser.parse_submit_response`.
     - Tự động nạp dữ liệu độc hại (`detected_toxic_denominators`, `correlated_alpha_ids`) vào `ResearchMemory` để hỗ trợ thuật toán Décorrelation và Sweeping.
     - Trả về `SubmissionRecord(status=FAILED)` với `evidence_refs` chứa mã lỗi cụ thể (ví dụ: `CHECK_FAIL:SELF_CORRELATION`, `CHECK_FAIL:LOW_SUB_UNIVERSE_SHARPE`).
2. **Pha 2: Thực Thi Submit (`POST /alphas/{alpha_id}/submit`)**:
   - Chỉ khi 100% các tiêu chí bắt buộc đạt `PASS` (các cảnh báo như `UNITS: WARNING` được cho phép):
     - Gửi lệnh `POST /alphas/{alpha_id}/submit` chính thức.
     - Đối soát chi tiết trạng thái qua `_fetch_alpha_details` để xác nhận chuyển sang giai đoạn `OS`.
     - Trả về `SubmissionRecord(status=SUCCEEDED)`.

### 2.3. Cấu hình & Khả Năng Tương Thích Ngược
- Thêm cờ `wqb_check_submission_before_submit: bool = True` vào `Settings` (mặc định bật).
- Nếu endpoint `GET /check` không khả dụng (môi trường test cũ hoặc offline fixture trả về 404), adapter tự động fallback về luồng submit tiêu chuẩn mà không làm gián đoạn hệ thống.
- Bổ sung lệnh CLI `main.py check-submit <alpha-id>` để người dùng hoặc agent có thể kiểm tra trạng thái sàn bất kỳ lúc nào mà không cần submit.

---

## 3. Tiêu Chí Nghiệm Thu (Acceptance Criteria)

1. **Ngăn Chặn Triệt Để Submit Thất Bại (Zero Waste Submissions)**:
   - Khi alpha có `SELF_CORRELATION: FAIL` trên WQB check, `_api_post(..., "/submit", ...)` không được gọi dù chỉ 1 lần.
   - Trạng thái trả về là `SubmissionStatus.FAILED`, ghi nhận đầy đủ danh sách check thất bại trong `evidence_refs`.
2. **Hấp Thụ Phản Hồi Tự Tương Quan Không Cần Lỗi 403**:
   - Dữ liệu `selfCorrelated.records` từ endpoint `check` được parse chuẩn xác và nạp vào `ResearchMemory` tương đương như khi gặp lỗi 403 trước đây.
3. **Thực Thi Submit Trơn Tru Khi Vượt Qua Check**:
   - Khi tất cả checks đều `PASS`, quy trình `POST /submit` được kích hoạt và chuyển trạng thái alpha sang `OS` thành công.
4. **Bảo Toàn Tương Thích & 100% Test Pass**:
   - Toàn bộ test suite unit/acceptance hiện tại đều vượt qua, bao gồm các kịch bản mock cũ và mock mới.
   - Mã nguồn tuân thủ tiêu chuẩn gõ tĩnh (mypy) và quy chuẩn định dạng (ruff).

---

## 4. Rủi Ro & Kế Hoạch Hoàn Tác (Risks & Rollback)

- **Rủi ro**: Nền tảng WorldQuant Brain thay đổi cấu trúc schema của `GET /check` hoặc độ trễ tính toán self-correlation kéo dài bất thường.
- **Biện pháp giảm thiểu**:
  - Hỗ trợ timeout thăm dò linh hoạt (`submit_delay_seconds`).
  - Hỗ trợ fallback tự động: nếu `GET /check` gặp lỗi mạng/404, hệ thống fallback về submit trực tiếp.
  - Cung cấp cờ tắt khẩn cấp `WQB_CHECK_SUBMISSION_BEFORE_SUBMIT=false`.
