# Quyết định vận hành — WorldQuant Brain Alpha Factory

**Trạng thái:** OBSERVED — live write chưa mở
**Ngày cập nhật:** 2026-08-26
**Mục tiêu:** Chốt default an toàn để bắt đầu implement graph và adapter offline.
**Tài liệu liên quan:** [`worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`worldquant-brain-ui-api.md`](../worldquant_api/worldquant-brain-ui-api.md)
**Assumption:** Browser session do người dùng cấp quyền; không tự xử lý MFA/CAPTCHA/consent.
**Câu hỏi mở:** Submit write contract/confirmation và consent state của session cần probe có kiểm soát.
**Người/agent tạo:** Codex
**Change log:** 2026-08-25 — chốt policy offline và khóa live submit mặc định.
2026-08-26 — xác nhận catalog read-only, Simulate reconciliation và quality gate; Submit vẫn chưa có write contract.

## Quyết định

- `autonomous_submit_enabled=false` mặc định và trong mọi fixture local.
- `browser_automation_enabled=false` cho production cho tới khi browser contract được xác minh.
- Read-only catalog đã được probe và cache theo account; Simulate đã có controlled result/reconciliation.
- Submit write vẫn `UNKNOWN`; alpha `INFERIOR`, disabled button hoặc consent gate phải giữ nguyên trạng thái blocked.
- Timeout sau external action luôn là `UNKNOWN_EXTERNAL_RESULT` và yêu cầu reconcile.
- Mỗi submission có `operation_key` duy nhất, lưu durable trước khi gọi browser.
- Policy không được LLM tự sửa; thay đổi policy phải qua config/approval và version mới.
- Không bypass CAPTCHA, MFA, consent, rate limit, anti-bot hoặc private endpoint.
