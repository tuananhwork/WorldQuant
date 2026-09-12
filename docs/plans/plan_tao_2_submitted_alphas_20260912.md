# Kế hoạch Tạo và Nộp Thành công 2 Submitted Alphas lên WorldQuant Brain

**Trạng thái:** IN_PROGRESS  
**Ngày cập nhật:** 2026-09-12  
**Tác giả / Agent:** DeepSeek Harness / Claude Code  
**Mục tiêu:** Tạo, mô phỏng (real simulation), đánh giá tiêu chuẩn và nộp thành công 2 alphas mới lên hệ thống WorldQuant Brain (WQB) direct API, đạt chứng nhận chính thức tại trạng thái Out-of-Sample (OS).

---

## 1. Nguồn tham chiếu & Quy định áp dụng

- `CLAUDE.md`: Quy định tiêu chuẩn nộp alpha thực tế (Live WQ Brain Standard), không dùng mock/fixture.
- `docs/dev_rules/AI_DOCUMENT_RULES.md`: Quy tắc tạo tài liệu tiếng Việt.
- `src/brain_research/adapters/direct_api.py`: Adapter kết nối trực tiếp WorldQuant BRAIN API.
- `src/brain_research/application/submission.py`: Pipeline kiểm tra preflight và thực thi nộp alpha.

---

## 2. Giả định & Điều kiện đầu vào (Assumptions)

1. Tài khoản WorldQuant BRAIN đã được xác thực thành công qua API (`Session validation succeeded`).
2. Chế độ nộp tự động đã được bật (`WQB_AUTONOMOUS_SUBMIT_ENABLED=true`).
3. Quota nộp alpha trong ngày còn khả dụng (giới hạn 10 alphas/ngày).
4. Hệ thống kiểm tra trùng lặp (Self-Correlation Guard) hoạt động chính xác đối với các alpha đã nộp trước đó.

---

## 3. Tiêu chí nghiệm thu (Acceptance Criteria)

1. **Mô phỏng thực tế (REAL Simulation):** Cả 2 alpha phải được chạy trên hệ thống mô phỏng thực của WorldQuant BRAIN.
2. **Đạt chuẩn chỉ số hiệu năng (Evaluation Gates):**
   - Sharpe ratio $\ge 1.25$
   - Fitness mode $\ge 0.70$
   - Turnover $\le 70\%$ (0.70)
   - Train/Test Sharpe gap $\le 1.50$
   - Tương quan chuỗi PnL với tập alpha đã nộp (Portfolio Self-Correlation) $< 0.70$.
3. **Kiểm tra Pre-flight (Submission Precheck Gate):** Hàm `check_submission()` trả về `READY_FOR_SUBMISSION` (đạt 8/8 kiểm tra nền tảng).
4. **Nộp thành công qua API:** Đã nhận được Alpha ID chính thức từ WorldQuant (mã ID 8 ký tự).
5. **Xác minh trạng thái Out-of-Sample (OS Verification):** Gọi API live probe kiểm tra danh sách `submitted` của tài khoản trên WQ BRAIN và xác nhận cả 2 Alpha ID đều hiển thị ở `stage="OS"`.
6. **Lưu trữ nhật ký (Persistence):** Toàn bộ bản ghi nộp alpha được ghi lại đầy đủ trong bảng `submission_operations` của cơ sở dữ liệu local SQLite (`.local/brain-research.db`).

---

## 4. Các bước thực hiện (Execution Plan)

- **Bước 1:** Kiểm tra preflight hệ thống, quota và danh sách alpha hiện có trên WQ BRAIN.
- **Bước 2:** Nghiên cứu và tạo các ứng viên Alpha có ý tưởng kinh tế rõ ràng (Fundamental Ratios, Liquidity Momentum, Analyst Sentiment, Price/Volume Divergence).
- **Bước 3:** Chạy mô phỏng thực tế (REAL simulation) trên các cấu hình universe (`TOP3000`, `TOP1000`, `TOP500`), decay, delay và truncation phù hợp.
- **Bước 4:** Lọc và kiểm tra các ứng viên đạt tiêu chuẩn hiệu năng + vượt qua `check_submission()`.
- **Bước 5:** Thực thi nộp 2 alphas đạt chuẩn lên WorldQuant BRAIN via API.
- **Bước 6:** Gọi API live xác minh 2 alphas mới xuất hiện ở `stage="OS"`.
- **Bước 7:** Viết báo cáo nghiệm thu hoàn thành mục tiêu tại `docs/reports/bao_cao_tao_2_submitted_alphas_20260912.md` và cập nhật trạng thái kế hoạch sang `COMPLETED`.

---

## 5. Rủi ro & Phương án xử lý (Risks & Mitigation)

- **Rủi ro 1: Turnover hoặc Self-Correlation vượt ngưỡng:**
  - *Xử lý:* Áp dụng toán tử làm mượt chuỗi thời gian `ts_decay_linear(expr, d)` và trung hòa ngành `group_neutralize(expr, subindustry/sector)`.
- **Rủi ro 2: Lỗi kết nối session WQ BRAIN:**
  - *Xử lý:* Đã có cơ chế tự động gia hạn session/cookie trong `BrainAuthSession`.
- **Rủi ro 3: Quota simulation hoặc submission bị cạn:**
  - *Xử lý:* Kiểm tra quota trước khi phát lệnh submit.

---

## 6. Nhật ký thay đổi (Change Log)

- **2026-09-12:** Khởi tạo kế hoạch tạo và nộp thành công 2 submitted alphas.
