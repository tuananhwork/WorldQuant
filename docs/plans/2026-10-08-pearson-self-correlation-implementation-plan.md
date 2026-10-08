# Kế Hoạch Thực Hiện: Chuẩn Hóa Tương Quan Pearson và Chốt Chặn Self-Correlation Bậc Thang (ADR-199)

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-10-08  
**Mục tiêu:** Kế hoạch thực hiện theo chuẩn TDD để triển khai các quyết định tại ADR-199: (1) Chuẩn hóa phương pháp tính tương quan tín hiệu sang Pearson; (2) Tích hợp hàm `fetch_alpha_check` trong direct_api adapter; (3) Tích hợp chốt chặn Self-Correlation bậc thang chỉ kiểm tra cho candidate đạt chuẩn IS tại `evaluation_nodes.py`.  
**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/decisions/199-pearson-self-correlation-and-gated-check-for-is-passed-alphas.md  
- docs/reports/2026-10-08-audit-trace-957277db-observability-gap-report.md  

**Assumption:**  
- Chỉ ứng viên đạt `decision.passed == True` mới được gọi kiểm tra `GET /alphas/{alpha_id}/check` để bảo vệ hạn ngạch API sàn và giảm thiểu latency.  
- Gọi fail-open khi endpoint `/check` gặp lỗi mạng (giữ nguyên `PENDING`, không làm dừng vòng lặp).  

**Câu hỏi mở:** Có cần bổ sung thêm trường `max_correlated_alpha_id` vào scorecard hay không? (Có, bổ sung để phục vụ LLM reflection né tránh alpha đó trong tương lai).  
**Người/agent tạo:** Lead Quantitative Architect & Portfolio Risk Specialist  
**Change log:** 2026-10-08 — Khởi tạo kế hoạch triển khai ADR-199.  

**Phạm vi tác động:**  
- `src/brain_research/domain/portfolio.py`  
- `src/brain_research/adapters/direct_api/adapter.py`  
- `src/brain_research/graph/nodes/evaluation_nodes.py`  
- `tests/unit/test_pearson_self_correlation_adr199.py`  

---

## 1. Phân Tách Nhiệm Vụ (WBS)

1. **Giai đoạn 1: Chuẩn hóa thuật toán tương quan sang Pearson (`portfolio.py`):**
   - Đổi mặc định `method="pearson"` trong `compute_pnl_correlation` và `check_signal_correlation`.
2. **Giai đoạn 2: Bổ sung phương thức `fetch_alpha_check` trong adapter (`direct_api/adapter.py`):**
   - Viết hàm `fetch_alpha_check(alpha_id: str)` thực hiện gọi `GET /alphas/{alpha_id}/check` phân tích trả về dict các check In-Sample.
3. **Giai đoạn 3: Tích hợp chốt chặn Self-Correlation bậc thang trong `evaluation_nodes.py`:**
   - Khi candidate `decision.passed == True` và có `alpha_id` và `SELF_CORRELATION` là `PENDING`:
   - Gọi `fetch_alpha_check(alpha_id)`. Cập nhật điểm số và kết quả thật vào scorecard, output và Langfuse score.
   - Nếu bị sàn đánh `FAIL`, chuyển `decision.passed = False` và thêm rejection reason.
4. **Giai đoạn 4: Viết unit tests TDD và kiểm tra chất lượng mã.**
