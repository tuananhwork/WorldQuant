# Báo cáo Audit Trace DB và Phân tích Nguyên nhân Gốc rễ Logic Thiết kế Alpha

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-13  
**Mục tiêu:** Phân tích các trace lịch sử thử nghiệm trong SQLite DB (`.local/brain-research.db`) để xác định nguyên nhân cốt lõi tại sao hệ thống hiện tại chưa tạo được alpha đạt chất lượng nộp (0% pass rate / 100% rejection rate trên 597 candidate đã qua bước đánh giá).  
**Tác giả / Agent:** Prime Agent  

---

## 1. Dữ liệu Thống kê Tổng quan từ Database Trace

Dựa trên truy vấn dữ liệu từ 29 lượt chạy (`runs`), 1,003 alpha ứng viên (`candidates`), 816 kết quả mô phỏng (`simulations`), và 597 bản ghi đánh giá (`evaluations`):

- **Tổng số Candidate đã khởi tạo:** 1,003 candidates
- **Số Candidate được mô phỏng & đánh giá hoàn chỉnh (`EVALUATED`):** 597 candidates
- **Số Alpha ĐẠT CHUẨN (`PASSED`):** **0 alphas (Pass Rate: 0.0%)**
- **Số Alpha BỊ BÁC BỎ (`REJECTED`):** **597 alphas (Rejection Rate: 100.0%)**

### Phân bổ Nguyên nhân Bác bỏ (Rejection Reasons Breakdown)

| Mã Lý do Bác bỏ (Rejection Tag) | Số lượng Alpha | Tỷ lệ (%) | Mô tả Nguyên nhân |
| :--- | :---: | :---: | :--- |
| `THRESHOLD_FAILED:sharpe` / `WQ_CHECK_FAILED:LOW_SHARPE` | 591 | 99.0% | Chỉ số Sharpe không đạt ngưỡng tối thiểu theo Policy |
| `WQ_CHECK_FAILED:LOW_FITNESS` / `THRESHOLD_FAILED:fitness` | 574 | 96.1% | Chỉ số Fitness (Sharpe * sqrt(Returns/Turnover)) quá thấp |
| `CONCENTRATED_WEIGHT` / `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT` | 289 | 48.4% | Trọng số vị thế bị tập trung quá mức vào một nhóm nhỏ cổ phiếu |
| `LOW_SUB_UNIVERSE_SHARPE` / `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE` | 279 | 46.7% | Sharpe bị sụt giảm nghiêm trọng khi kiểm thử trên các sub-universe (Top 500 / Top 1000) |
| `WQ_CHECK_FAILED:LOW_TURNOVER` | 25 | 4.2% | Turnover quá thấp (tín hiệu bị đóng băng / không giao dịch) |
| `MISSING_METRIC:fitness` / `METRICS_EXTRACTION_SUSPECT` | 18 | 3.0% | Thiếu chỉ số mô phỏng hoặc lỗi trích xuất dữ liệu |

---

## 2. Phân tích Hiện tượng "Kỳ lạ": Alpha Sharpe Rất Cao Nhưng Vẫn Bị Loại

Kiểm tra chi tiết bảng `simulations` cho thấy hệ thống **đã sinh ra các công thức có Sharpe và Fitness cực cao trong mô phỏng thô**:
- Candidate `candidate-0b49f371-6dc9-4436-ba09--1-8a4f3d`: **Sharpe 11.89**, **Fitness 9.62**, Turnover 0.545.
- Candidate `candidate-0b49f371...mut-1-1`: **Sharpe 6.77**, **Fitness 4.70**, Turnover 0.526.
- Candidate `candidate-54c2ca7d-0e75-4f3f-84d1--1-69db48`: **Sharpe 4.97**, **Fitness 3.14**, Turnover 0.499.

**Tuy nhiên, 100% các alpha này đều bị hệ thống bác bỏ tại cổng Evaluation với lý do:**  
`['WQ_CHECK_FAILED:CONCENTRATED_WEIGHT', 'WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE', 'LOW_SUB_UNIVERSE_SHARPE', 'CONCENTRATED_WEIGHT']`

---

## 3. Phân tích Nguyên nhân Gốc rễ Theo Nhóm Logic Thiết kế (Root Causes Analysis)

### Nhóm 1: Logic Tổng hợp Biểu thức & Anti-Pattern Toán học (Syntactic & Structural Logic)

1. **Lạm dụng Toán tử Boolean / Rời rạc (`and`, `or`, `greater`, `less`, `if_else`)**:
   - Có **29 candidates** sử dụng toán tử logic `and(...)` hoặc các hàm bước nhảy rời rạc.
   - *Hệ quả:* Khi áp dụng `and` lên các tín hiệu chuỗi thời gian liên tục, giá trị đầu ra bị ép về dạng boolean rời rạc (0 hoặc 1). Điều này làm sụt giảm tính liên tục của trọng số danh mục, gây ra các nhọn vị thế đột biến (**`CONCENTRATED_WEIGHT`**) và sụt giảm Sharpe trên sub-universe.
2. **Biến đổi Dấu Không Trung hòa (Root Absolute Sign - `abs(...)`)**:
   - Các công thức dạng `abs(group_neutralize(...))` ép toàn bộ giá trị alpha về số dương.
   - *Hệ quả:* Ép danh mục chỉ nắm giữ vị thế Mua (100% Long, 0% Short), phá vỡ hoàn toàn tính trung hòa thị trường (Market/Group Neutrality), dẫn tới vi phạm nghiêm trọng quy định trọng số tập trung.
3. **Cộng tuyến tính nhiều trường không chuẩn hóa quy mô ("Kitchen Sink" Stacking)**:
   - Các alpha đạt Sharpe thô > 4.0 đều là dạng cộng tuyến tính 7-8 trường tín hiệu: `ts_zscore(snt_social_value_fast_d1,20) + ts_zscore(volume,20) + ts_zscore(adv20,20) + ts_zscore(returns,20) + ts_zscore(historical_volatility_10,20) + ts_zscore(actual_eps_value_quarterly,20) + ...`
   - *Hệ quả:* Việc cộng thô 8 thuật ngữ `ts_zscore` không qua chuẩn hóa quy mô làm tăng nhiễu tín hiệu và tạo ra các cực trị trọng số ở các cổ phiếu thanh khoản bất cân đối.
4. **Chuỗi lồng toán tử thoái hóa (`ts_zscore(ts_zscore(ts_zscore(...)))`)**:
   - Một số ứng viên lồng toán tử zscore 3 lần liên tiếp, làm phẳng độ lệch chuẩn và tiêu diệt tín hiệu cross-sectional (Sharpe rớt xuống 0.10).

---

### Nhóm 2: Logic Chọn Trường Dữ liệu & Context Compiler (Feature & Prompt Context Bias)

1. **Bẫy Đơn văn hóa Trường Dữ liệu (Field Monoculture & Recycler Trap)**:
   - **542 / 1,003 candidates (54.0%)** sử dụng duy nhất một trường: `snt_social_value_fast_d1`.
   - Hơn 80% công thức sinh ra bị lặp lại quanh 7 trường cố định: `snt_social_value_fast_d1`, `adv20`, `returns`, `volume`, `historical_volatility_10`, `cashflow_efficiency_rank_derivative`, `actual_eps_value_quarterly`.
   - *Nguyên nhân:* Hàm `retrieve_semantic_fields()` trong `context_compiler.py` bị thiên kiến truy xuất cố định, trả về cùng một danh sách 20 trường cho LLM trong các vòng lặp nghiên cứu.
2. **Thiếu Chuẩn hóa Quy mô cho các Trường Kế toán Cổ điển (Scale Normalization Deficit)**:
   - Các trường kế toán như `working_capital`, `sales`, `cashflow_op`, `equity`, `liabilities` được đưa trực tiếp vào phép trừ hoặc xếp hạng mà không chia cho quy mô tài sản (`assets`), doanh thu (`sales`), hoặc vốn hóa (`cap`).
   - *Hệ quả:* Phép trừ tuyệt đối giữa các giá trị dollar làm cho công thức bị thiên lệch nặng theo cổ phiếu vốn hóa lớn, dẫn tới lỗi `CONCENTRATED_WEIGHT`.

---

### Nhóm 3: Logic Tham số Mô phỏng & Trung hòa (WorldQuant Simulation Execution Settings)

1. **Cấp độ Trung hòa Quá Thô (`market` / `industry` thay vì `subindustry`)**:
   - Hầu hết các candidate có Sharpe thô cao đều sử dụng neutralization ở cấp `industry` hoặc `market`.
   - *Hệ quả:* Trung hòa `industry` không loại bỏ được rủi ro factor ở cấp phân ngành hẹp (`subindustry`). Khi WorldQuant Brain chạy kiểm thử trên các sub-universe (Top 500 / Top 1000), rủi ro phân ngành chưa được phòng hộ khiến Sharpe âm/sụt giảm, dẫn tới dán nhãn `LOW_SUB_UNIVERSE_SHARPE`.
2. **Thiếu Hàm Làm mượt / Turnover Quá Cao**:
   - Công thức thiếu hàm mượt thời gian `ts_decay_linear(..., d)`, dẫn tới Turnover vượt 0.50 (thậm chí > 1.0). Turnover cao bào mòn Fitness và vi phạm chính sách giao dịch.

---

### Nhóm 4: Logic Đột biến & Remediation Tự động (MCTS & AST Evolution)

1. **Biến đổi Remediation Giữ nguyên Anti-Pattern**:
   - Khi `ASTGeneticEngine` hoặc `ASTDecorrelator` thực hiện đột biến sửa lỗi các alpha gần đạt, engine chỉ thay đổi tham số lookback window (ví dụ: 20 -> 15) mà giữ nguyên cấu trúc lỗi gốc (phép cộng 8 trường hoặc toán tử `and`).
   - *Hệ quả:* Thay đổi tham số cửa sổ không thể sửa được lỗi cấu trúc trọng số tập trung.
2. **Cổng Screening Ban đầu Quá Dễ Dãi**:
   - Cổng lọc Stage 1 (`ScreeningEvaluationPolicy`) chỉ kiểm tra Sharpe > 0.8 và Turnover < 0.9, nhưng **không kiểm tra `CONCENTRATED_WEIGHT` hoặc `LOW_SUB_UNIVERSE_SHARPE`**.
   - *Hệ quả:* 100% ngân sách mô phỏng bị lãng phí vào các công thức chắc chắn bị từ chối tại cổng nộp chính thức.

---

## 4. Đề xuất Kiến trúc Kỹ thuật Để Giải quyết Triệt để Blockers

1. **Khử hoàn toàn Anti-Pattern Toán học trong Cú pháp AST**:
   - Bổ sung AST Pre-flight Sanitizer: Tự động loại bỏ toán tử `and`, `or`, `abs()` ở gốc biểu thức trước khi mô phỏng.
   - Ép buộc cấp độ trung hòa tối thiểu là `subindustry` cho toàn bộ alpha thương mại.
2. **Bắt buộc Chuẩn hóa Quy mô (Scale Normalization Guard)**:
   - Mọi trường kế toán nguyên giá trị dollar (`working_capital`, `sales`, `equity`, `liabilities`, `capex`) bắt buộc phải được bọc qua phép chia tỷ lệ (`divide(X, assets)` hoặc `divide(X, cap)`) hoặc `group_rank(..., subindustry)`.
3. **Đa dạng hóa Truy xuất Trường Dữ liệu (Semantic Retrieval Diversification)**:
   - Cập nhật `retrieve_semantic_fields()` để xoay vòng 94 trường trong catalog theo mô hình Round-Robin / Stratified Sampling theo 10 nhóm danh mục (Fundamental, Analyst, ESG, Options, Microstructure, Sentiment).
4. **Siết chặt Cổng Stage 1 Screening**:
   - Đưa kiểm tra `CONCENTRATED_WEIGHT` và `LOW_SUB_UNIVERSE_SHARPE` vào ngay cổng lọc Stage 1 để loại bỏ sớm các công thức thô lỗi trước khi tốn tài nguyên mô phỏng.

---
