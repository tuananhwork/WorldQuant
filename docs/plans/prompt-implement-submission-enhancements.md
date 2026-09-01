# Kế Hoạch & Instruction Prompt Triển Khai: Nâng Cấp Submit 2-Step, Phân Loại Factor & Xử Lý Tương Quan

**PRD/Spec tham chiếu:** [`docs/specs/worldquant-brain-submission-enhancements-spec.md`](../specs/worldquant-brain-submission-enhancements-spec.md)  
**Trạng thái:** READY_FOR_IMPLEMENTATION  
**Ngôn ngữ:** Tiếng Việt  
**Ngày cập nhật:** 2026-08-31  
**Tác giả:** DeepSeek Harness / Autonomous Quant Agent  
**Change log:** 2026-08-31 — Khởi tạo Prompt hướng dẫn chi tiết dành cho Agent lập trình thực thi các nâng cấp hệ thống Submit & Decorrelation.

---

## 📌 Prompt Dành Cho Agent Lập Trình (Copy nguyên văn phần dưới đây cho Agent tiếp theo)

```markdown
Bạn là một Agent lập trình Python chuyên nghiệp. Hãy đọc kỹ tài liệu đặc tả [`docs/specs/worldquant-brain-submission-enhancements-spec.md`](docs/specs/worldquant-brain-submission-enhancements-spec.md) và thực thi 4 hạng mục nâng cấp sau cho codebase WorldQuant BRAIN Alpha Research:

### Hạng mục 1: Chuẩn hóa Submit 2-Step & Auth Expiry Renewal
- **Tệp**: `src/brain_research/adapters/direct_api.py`
- **Yêu cầu**:
  1. Nâng cấp phương thức `submit(self, request: SubmissionRequest)`:
     - POST 1: Gửi `/alphas/{alpha_id}/submit` ban đầu.
     - Chờ 30s (`time.sleep(30)`).
     - Re-open/refresh auth client (`self._client()`) trước khi gửi POST 2.
     - POST 2: Gửi lại `/alphas/{alpha_id}/submit` lần hai để hoàn tất kiểm tra `SELF_CORRELATION` server-side.
     - GET `/alphas/{alpha_id}` để đối soát kết quả `stage` == 'OS' hoặc `dateSubmitted` is not None.
     - Trả về `SubmissionRecord(status=SubmissionStatus.SUCCEEDED, ...)` nếu thành công.

### Hạng mục 2: Bóc tách `CorrelationFeedback` & Thử nghiệm Adaptive Decay
- **Tệp**: `src/brain_research/adapters/direct_api.py`, `src/brain_research/domain/models.py`
- **Yêu cầu**:
  1. Định nghĩa Data Model `CorrelationFeedback` lưu trữ `max_correlation`, `correlated_alpha_ids`.
  2. Viết hàm parser trích xuất dữ liệu từ JSON response 403 / FAIL của WQ Submit endpoint.
  3. Cung cấp helper hỗ trợ tự động gợi ý mốc `decay` cao hơn (ví dụ: `decay: 5` -> `15` -> `35`) khi một candidate vượt qua tiêu chuẩn IS nhưng trượt do `SELF_CORRELATION`.

### Hạng mục 3: Đa dạng hóa Factor Taxonomy trong Alpha Generator
- **Tệp**: `src/brain_research/agents/alpha_generation.py` (hoặc module generator tương ứng)
- **Yêu cầu**:
  1. Khai báo dictionary `FUNDAMENTAL_TAXONOMY` bao gồm 3 nhóm tỷ số chính:
     - `leverage_assets`: `divide(liabilities, assets)`, `divide(working_capital, assets)`, `divide(retained_earnings, assets)`
     - `cashflow_profit`: `divide(capex, equity)`, `divide(cashflow_op, assets)`, `divide(ebitda, assets)`, `divide(gross_profit, assets)`
     - `efficiency_turnover`: `divide(inventory, equity)`, `divide(sales, assets)`, `divide(sales, liabilities)`
  2. Đảm bảo generator tạo danh sách candidate sinh tự động luân phiên giữa 3 nhóm yếu tố này để tránh bị đụng độ portfolio OS.

### Hạng mục 4: Chuẩn hóa SQLite Persistence
- **Tệp**: `src/brain_research/adapters/db.py` (hoặc persistence repository)
- **Yêu cầu**:
  1. Đảm bảo bảng SQLite `submission_operations` lưu trữ đầy đủ các cột: `alpha_id`, `stage`, `status`, `date_submitted`, `sharpe`, `fitness`, `turnover`, `returns`, `expression`.
  2. Viết hàm truy vấn / cập nhật nhất quán bản ghi submit.

### Lệnh Kiểm Trả Độc Lập Sau Khi Hoàn Thành (Verification Commands):
Chạy chính xác các lệnh sau từ thư mục gốc của repository để xác minh không gây vỡ code:
```bash
uv run pytest -q
uv run ruff check src tests main.py
uv run python -m compileall -q src tests main.py
```
```

---

## 📋 Tiêu Chí Đánh Giá Cho Đợt Audit Check Sau Cùng

Sau khi Agent tiếp theo báo cáo hoàn thành, ta sẽ audit theo các tiêu chí:
1. **Coverage**: Phương thức `submit` 2-step có xử lý ngoại lệ HTTP 403 gia hạn auth đầy đủ.
2. **Lint & Static Types**: `ruff` và `compileall` không báo lỗi trên `src/`, `tests/` và `main.py`.
3. **Unit Tests**: Các test case cho `submit()`, `CorrelationFeedbackParser`, và `FUNDAMENTAL_TAXONOMY` đều PASS xanh.