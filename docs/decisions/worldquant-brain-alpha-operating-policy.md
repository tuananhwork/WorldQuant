# Quyết định vận hành — WorldQuant Brain Alpha Factory

**Trạng thái:** PROPOSED — chưa mở live write
**Ngày cập nhật:** 2026-08-25
**Mục tiêu:** Chốt default an toàn để bắt đầu implement graph và adapter offline.
**Tài liệu liên quan:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md)
**Assumption:** Browser session do người dùng cấp quyền; không tự xử lý MFA/CAPTCHA/consent.
**Câu hỏi mở:** Account quota, CDP profile, write contract và confirmation flow cần probe có kiểm soát.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — chốt policy offline và khóa live submit mặc định.

## Quyết định

- `autonomous_submit_enabled=false` mặc định và trong mọi fixture local.
- `browser_automation_enabled=false` cho production cho tới khi browser contract được xác minh.
- Read-only catalog có thể được probe sau khi xác nhận session/account; Simulate/Submit write vẫn `UNKNOWN`.
- Timeout sau external action luôn là `UNKNOWN_EXTERNAL_RESULT` và yêu cầu reconcile.
- Mỗi submission có `operation_key` duy nhất, lưu durable trước khi gọi browser.
- Policy không được LLM tự sửa; thay đổi policy phải qua config/approval và version mới.
- Không bypass CAPTCHA, MFA, consent, rate limit, anti-bot hoặc private endpoint.
