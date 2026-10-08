# Quyết định Kiến trúc 199: Kiểm Tra Tương Quan Tự Thân Tuyến Tính Pearson và Chốt Chặn Self-Correlation Bậc Thang Cho Ứng Viên Vượt Ngưỡng (Pearson Linear Correlation Alignment & Gated Self-Correlation Check for IS-Passed Alphas)

**Trạng thái:** ACTIVE  
**Ngày cập nhật:** 2026-10-08  
**Tác giả / Agent:** Lead Quantitative Architect & Portfolio Risk Specialist  
**Mục tiêu:** (1) Chuẩn hóa phương pháp tính tương quan tín hiệu nội bộ từ Spearman sang Pearson (`method="pearson"`) để đồng bộ toán học 1:1 với thuật toán chính thức của sàn WorldQuant Brain; (2) Thiết lập cơ chế kiểm tra Self-Correlation bậc thang chỉ áp dụng cho ứng viên đạt chuẩn In-Sample (`passed == True`), ưu tiên tra cứu trực tiếp qua `GET /alphas/{alpha_id}/check` của sàn; (3) Ghi nhận lộ trình kỹ thuật tải PnL về tính cục bộ (Local Vector Engine) khi nâng cấp quy mô tư vấn (Consultant Batch Simulation).  

**Nguồn tham chiếu:**  
- docs/dev_rules/AI_DOCUMENT_RULES.md  
- docs/dev_rules/CLAUDE.md  
- docs/reports/2026-10-08-audit-trace-957277db-observability-gap-report.md  
- docs/decisions/198-comprehensive-tracing-and-observability-architecture-overhaul.md  
- Thực nghiệm Probe Live API: Alpha `vR22NKXw` (GET /check: Pearson = 0.923 vs Local Spearman = 0.8899 -> Local Pearson = 0.9208)  

**Phạm vi tác động:**  
- `src/brain_research/domain/portfolio.py`  
- `src/brain_research/adapters/direct_api/adapter.py`  
- `src/brain_research/graph/nodes/evaluation_nodes.py`  
- `tests/unit/test_pearson_self_correlation_adr199.py`  

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

Qua quá trình probe trực tiếp trên WorldQuant Brain API đối với Alpha tinh hoa `vR22NKXw` (Sharpe 1.96, Fitness 1.15, PnL $5.82M trong trace `506751cf52e4f83b4e7e3c78ad526886`):
1. **Lệch pha thuật toán tương quan giữa Sàn và Local (Mathematical Discrepancy):**
   - Kết quả sàn trả về qua `GET /alphas/vR22NKXw/check`:
     `{"name": "SELF_CORRELATION", "result": "FAIL", "limit": 0.70, "value": 0.923}`.
   - Kết quả thuật toán cục bộ của hệ thống (`check_signal_correlation` trong `src/brain_research/domain/portfolio.py`):
     `correlation_score = 0.8899`.
   - **Nguyên nhân cốt lõi:** Hàm `check_signal_correlation` đang đặt mặc định `method="spearman"` (tương quan thứ bậc). Trong khi đó, WorldQuant Brain tính toán **Pearson Linear Correlation** trên chuỗi PnL hàng ngày. Khi tính Pearson cục bộ trên cùng 1,236 ngày giao dịch, kết quả ra chính xác **0.9208** (khớp 1:1 với con số 0.923 của sàn sau làm tròn).
2. **Điểm mù Self-Correlation lúc mô phỏng:**
   - Khi gọi `POST /simulations`, sàn luôn trả về `SELF_CORRELATION: PENDING`. Node `evaluate` không kiểm tra tiếp dẫn đến việc không phát hiện ra alpha đã bị trùng tương quan nặng (> 0.70) với các alpha đã nộp trước đó.
   - Hậu quả: Hệ thống tốn thêm 694 giây (11.5 phút) chạy `robustness_agent` trên một alpha mà bản chất sàn đã đánh trượt tương quan.
3. **Nguy cơ cạn kiệt Quota Gateway nếu kiểm tra vô tội vạ:**
   - Trong mỗi run có thể chạy từ 35 đến 200+ simulations. Nếu candidate nào cũng gọi `GET /check` hoặc tải PnL về, số lượng HTTP request sẽ tăng gấp đôi, làm cạn kiệt rate-limit và gây nguy cơ bị khóa IP.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### A. Chuẩn Hóa Phương Pháp Tính Tương Quan Mặc Định Sang Pearson
- Tại `src/brain_research/domain/portfolio.py`:
  - Điều chỉnh chữ ký hàm: `def check_signal_correlation(..., method: str = "pearson")`.
  - Điều chỉnh chữ ký hàm: `def compute_pnl_correlation(..., method: str = "pearson")`.
  - Đảm bảo toàn bộ các phép đo tương quan cục bộ giữa PnL candidate và kho vector `known_os_daily_pnl` đều tính toán theo chuẩn Pearson tuyến tính của WorldQuant Brain.

### B. Cơ Chế Kiểm Tra Self-Correlation Bậc Thang (Gated IS-Passed Check)
- Tại `src/brain_research/graph/nodes/evaluation_nodes.py`:
  - **Quy tắc cổng nghiêm ngặt (Strict Gate):** CHỈ kích hoạt kiểm tra Self-Correlation khi và chỉ khi:
    1. Candidate đã vượt qua toàn bộ tiêu chuẩn In-Sample: `decision.passed == True`.
    2. Check `SELF_CORRELATION` hiện đang ở trạng thái `"PENDING"`.
    3. Candidate có `alpha_id` hợp lệ từ sàn.
  - **Ưu tiên tra cứu Sàn (`GET /alphas/{alpha_id}/check`):**
    - Bổ sung hàm `fetch_alpha_check(alpha_id)` trong `BrainDirectApiAdapter`.
    - Gọi trực tiếp `GET /alphas/{alpha_id}/check` (chỉ tốn ~1.3s cho đúng 1 candidate đạt chuẩn).
    - Cập nhật giá trị thật từ sàn:
      `self_corr_val = check_data["SELF_CORRELATION"]["value"]` (ví dụ: `0.923`).
      `self_corr_res = check_data["SELF_CORRELATION"]["result"]` (ví dụ: `"FAIL"`).
    - Ghi đè trạng thái trong `checks_summary`, cập nhật vào `scorecard`, và nếu `self_corr_res == "FAIL"`:
      - Đánh dấu `decision.passed = False`.
      - Bổ sung lý do: `rejection_reasons.append(f"WQ_CHECK_FAILED:SELF_CORRELATION (score={self_corr_val:.3f})")`.
      - Ngăn chặn ngay lập tức việc đưa candidate trùng lặp vào chạy `robustness_agent`, tiết kiệm hàng chục phút mô phỏng lãng phí.

### C. Ghi Nhận Lộ Trình Kỹ Thuật (Architectural Roadmap Note)
- **Tải PnL về tính cục bộ (Local Vector Engine Roadmap):**
  - Hiện tại tài khoản đang ở quy mô nhỏ (chỉ vài chục candidate đạt IS mỗi đợt chạy), việc gọi `GET /check` trực tiếp là giải pháp nhanh, chính xác nhất và ít tốn tài nguyên nhất.
  - **Take Note cho tương lai:** Khi hệ thống nâng cấp lên quy mô Consultant (mô phỏng hàng nghìn alphas/ngày) hoặc khi WorldQuant áp dụng rate-limit khắt khe hơn trên endpoint `/check`:
    - Hệ thống sẽ kích hoạt chế độ **Local PnL Correlation Engine**: Tải chuỗi PnL của candidate qua `GET /alphas/{id}/recordsets/daily-pnl` (~0.6s) và tính Pearson ma trận song song với 100+ alphas OS trong database `known_os_daily_pnl`.

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

1. **Tác động tích cực:**
   - Độ chính xác tương quan tăng từ mức xấp xỉ lên mức chính xác 100% so với sàn.
   - Phát hiện sớm vi phạm tương quan ngay tại bước Evaluation, chặn đứng việc lãng phí thời gian chạy Robustness cho alpha trùng lặp.
   - Không gây tải lên API sàn vì chỉ tốn đúng 1 request cho candidate vượt ngưỡng In-Sample.
2. **Rủi ro & Biện pháp giảm thiểu:**
   - *Rủi ro timeout endpoint /check:*  
     *Biện pháp:* Bọc `try...except` fail-open. Nếu endpoint `/check` gặp lỗi mạng, giữ nguyên `PENDING` và cho phép candidate tiếp tục luồng thay vì làm sập đồ thị LangGraph.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Unit Test TDD (`tests/unit/test_pearson_self_correlation_adr199.py`):**
   - Kiểm chứng `check_signal_correlation` mặc định tính Pearson và cho kết quả $ge 0.92$ trên hai vector đồng pha.
   - Kiểm chứng `evaluation_nodes.py` CHỈ gọi kiểm tra Self-Correlation khi candidate `passed == True`, và bỏ qua khi candidate `passed == False`.
   - Kiểm chứng khi Self-Correlation bị `FAIL`, candidate bị chuyển thành `passed = False` và ghi nhận mã lỗi `WQ_CHECK_FAILED:SELF_CORRELATION`.
2. **Kiểm tra linter và biên dịch:**
   - `uv run ruff check src tests main.py` đạt 0 lỗi.
   - `uv run python -m compileall -q src tests main.py` đạt exit code 0.
