# Quyết định Vận hành 01: Chính Sách Vận Hành WorldQuant Brain Alpha Factory

**Trạng thái:** OBSERVED — live write chưa mở
**Ngày cập nhật:** 2026-08-29
**Mục tiêu:** Chốt default an toàn và quy trình xác minh nộp Alpha thực sự (Submit Verification Protocol).
**Tài liệu liên quan:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md), [`worldquant-brain-alpha-adapter-contracts.md`](../specs/worldquant-brain-alpha-adapter-contracts.md)
**Assumption:** Browser session do người dùng cấp quyền; không tự xử lý MFA/CAPTCHA/consent.
**Câu hỏi mở:** Quản lý ngân sách nộp hàng ngày khi có nhiều Alpha cùng qua quality gate.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — chốt policy offline và khóa live submit mặc định.
2026-08-26 — xác nhận catalog read-only, Simulate reconciliation và quality gate; Submit vẫn chưa có write contract.
2026-08-29 — bổ sung quy định bắt buộc Two-step Submit Verification (không tin tưởng HTTP 201 Created) và xử lý Self-Correlation / Quality check failures thành SubmissionStatus.FAILED.

## Quyết định

- `autonomous_submit_enabled=false` mặc định và trong mọi fixture local.
- `browser_automation_enabled=false` cho production cho tới khi browser contract được xác minh.
- Read-only catalog đã được probe và cache theo account; Simulate đã có controlled result/reconciliation.
- **Quy trình xác minh Submit 2 bước bắt buộc:** Không được kết luận Submit thành công dựa trên HTTP Status Code 200/201/204 duy nhất từ `POST /alphas/{id}/submit`. Bắt buộc gọi `GET /alphas/{id}` đối soát `dateSubmitted` và `status == 'ACTIVE'` / `stage == 'OS'`. Nếu `dateSubmitted` là `None` hoặc API trả về HTTP 403 (Self-Correlation > 0.70 / Low Fitness), ghi nhận trạng thái là `SubmissionStatus.FAILED`.
- Timeout sau external action luôn là `UNKNOWN_EXTERNAL_RESULT` và yêu cầu reconcile.
- Mỗi submission có `operation_key` duy nhất, lưu durable trước khi gọi browser.
- Policy không được LLM tự sửa; thay đổi policy phải qua config/approval và version mới.
- Không bypass CAPTCHA, MFA, consent, rate limit, anti-bot hoặc private endpoint.
