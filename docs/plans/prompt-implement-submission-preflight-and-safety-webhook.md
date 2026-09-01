# Kế Hoạch & Instruction Prompt: Triển Khai Preflight Checklist & Approval Webhook cho Submit

**PRD/Spec tham chiếu:** [`docs/prds/worldquant-brain-alpha.md`](../prds/worldquant-brain-alpha.md), [`docs/specs/worldquant-brain-submission-enhancements-spec.md`](../specs/worldquant-brain-submission-enhancements-spec.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-27  
**Mục tiêu:** Xây dựng quy trình thẩm định Preflight tự động 100% trước khi nộp Alpha và tích hợp Webhook/CLI approval thông báo kết quả cho người vận hành.  
**Assumptions:** `AUTONOMOUS_SUBMIT_ENABLED` vẫn là cờ an toàn chính; khi cờ này `false`, hệ thống sẽ chuẩn bị sẵn payload Submit và bắn thông báo chờ Human Approval.  
**Câu hỏi mở:** Cần hỗ trợ Telegram Webhook, Discord Webhook hay Generic JSON Webhook URL?  
**Tác giả:** AI Assistant  
**Change log:** 2026-08-27 — Khởi tạo Prompt hướng dẫn agent triển khai Preflight Checklist và Approval Webhook.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy triển khai Quy trình Thẩm định Preflight tự động và Hệ thống Thông báo Phê duyệt (Approval Webhook) theo các yêu cầu chi tiết dưới đây:

### 1. Phạm vi & Tệp Cần Thay Đổi
- `src/brain_research/application/submission.py`
- `src/brain_research/application/notifications.py`
- `src/brain_research/application/worker.py`
- `main.py`
- `tests/unit/test_submission_preflight_webhook.py` (Tạo mới)

### 2. Yêu cầu Chi tiết
1. **Xây dựng Mô-đun Preflight Checklist (`submission.py`):**
   - Cung cấp class `SubmissionPreflightChecker` kiểm tra 5 điều kiện tiên quyết trước khi nộp Alpha:
     - `CHECK 1 (In-Sample Sharpe)`: Sharpe IS >= 1.25
     - `CHECK 2 (Out-of-Sample Sharpe)`: Sharpe OOS >= 1.10
     - `CHECK 3 (Turnover Rule)`: Turnover <= 0.70 và > 0.01
     - `CHECK 4 (Fitness Rule)`: Fitness Score >= 1.0
     - `CHECK 5 (Self-Correlation)`: Correlation với danh mục đã nộp < 0.70
   - Trả về `PreflightResult(passed=True/False, summary=dict)`.

2. **Tích hợp Webhook & Notification System (`notifications.py`):**
   - Định nghĩa `NotificationManager` gửi thông báo khi có Alpha vượt qua Preflight:
     - Nếu `AUTONOMOUS_SUBMIT_ENABLED=true`: Tự động nộp và bắn thông báo thành công.
     - Nếu `AUTONOMOUS_SUBMIT_ENABLED=false`: Bắn thông báo "Alpha Ready for Submit" kèm thông số chi tiết (Sharpe, PnL, Turnover, Expression) và câu lệnh CLI gợi ý để người dùng phê duyệt 1-click: `uv run python main.py approve-submit <alpha_id>`.

3. **Bổ sung CLI Command trong `main.py`:**
   - Thêm lệnh `python main.py approve-submit --alpha-id <id>` cho phép nộp ngay lập tức 1 Alpha đã qua thẩm định Preflight.

4. **Bổ sung Unit Tests (`tests/unit/test_submission_preflight_webhook.py`):**
   - Test case 1: Alpha vi phạm Sharpe IS = 1.0 -> Preflight trượt ở CHECK 1.
   - Test case 2: Alpha đạt đủ 5 checks -> Preflight pass và gửi notification payload hợp lệ.
   - Test case 3: Lệnh CLI `approve-submit` thực thi thành công việc chuyển đổi trạng thái submit.

### 3. Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands)
Chạy chính xác các lệnh sau từ thư mục gốc repository:
```bash
uv run pytest tests/unit/test_submission_preflight_webhook.py -q
uv run pytest -q
uv run mypy src/brain_research
uv run ruff check src tests main.py
```
```