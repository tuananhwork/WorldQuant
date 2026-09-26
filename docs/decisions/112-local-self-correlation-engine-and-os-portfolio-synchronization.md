# Quyết định Kiến trúc 112: Triển Khai Bộ Tính Self-Correlation Cục Bộ và Đồng Bộ Chuỗi Lợi Nhuận Danh Mục OS Đã Nộp

**Trạng thái:** APPROVED  
**Ngày cập nhật:** 2026-09-26  
**Tác giả / Agent:** Lead Quantitative Architect & Platform Safety Specialist  
**Mục tiêu:** Xây dựng cơ chế tải và đồng bộ toàn diện chuỗi lợi nhuận theo ngày (Daily PnL) của các Alpha đã nộp thành công (trạng thái OS) từ API WorldQuant Brain, tính toán tương quan Pearson cục bộ trước khi gửi lệnh Submit, ngăn chặn triệt để lỗi HTTP 403 do SELF_CORRELATION và thiết lập quy tắc xoay chuyển Hypothesis khi gặp không gian tín hiệu bão hòa.  
**Nguồn tham chiếu:**
- Bằng chứng thực nghiệm từ Trace ID: `8dc623db84eca25c35834aea71d97968` (Run ID: `run-92a46214-d017-43e9-8620-6d137183f90c`)
- Quyết định Kiến trúc 111 (`docs/decisions/111-robustness-candidate-immutability-and-dynamic-correlation-threshold.md`)
- `docs/dev_rules/CLAUDE.md` (Quy định nghiêm ngặt về phân định SIMULATED vs REAL và chuẩn nộp sàn)
- `docs/dev_rules/AI_DOCUMENT_RULES.md`
- `src/brain_research/adapters/direct_api.py`
- `src/brain_research/application/evaluator.py`
- `src/brain_research/graph/nodes/decision_promotion.py`

**Phạm vi tác động:**
- `src/brain_research/adapters/direct_api.py`
- `src/brain_research/application/evaluator.py`
- `src/brain_research/application/portfolio.py`
- `src/brain_research/persistence/models.py`
- `src/brain_research/graph/nodes/decision_promotion.py`
- `src/brain_research/graph/nodes/evaluation_nodes.py`
- `tests/unit/`

---

## 1. Bối cảnh & Vấn đề Thực tế (Context & Problem Statement)

### 1.1. Hiện tượng trong Trace thực nghiệm `8dc623db84eca25c35834aea71d97968`
Trong Run `run-92a46214-d017-43e9-8620-6d137183f90c`, hệ thống đã sản sinh và tối ưu hóa 2 Alpha vượt qua toàn bộ tiêu chuẩn khắt khe của In-Sample (IS):
1. **Alpha `MPadJ2wz`** (`candidatepk-refine-696ca610-opt-s3v2-neut-scale-sector`):
   - IS Sharpe = **1.64**, Fitness = **1.18**, Turnover = **0.2648**, Sub-Universe Sharpe = **1.00**, Concentrated Weight = **PASS**.
   - Biểu thức: `group_scale(group_rank(ts_decay_linear(multiply(rank(reverse(multiply(rank(ts_scale(close,5)),rank(ts_corr(returns,volume,5))))),rank(accrued_liabilities_total)),2),sector),sector)`
2. **Alpha `omLJz21b`** (`candidatepk-refine-b18df33f-opt-s2v2`):
   - IS Sharpe = **1.49**, Fitness = **1.16**, Turnover = **0.2019**, Sub-Universe Sharpe = **0.87**, Concentrated Weight = **PASS**.
   - Biểu thức: `group_neutralize(ts_decay_linear(multiply(rank(reverse(multiply(rank(ts_scale(close,10)),rank(ts_corr(returns,volume,10))))),rank(accrued_liabilities_total)),2),sector)`

Tuy nhiên, khi tiến hành gửi request nộp sàn thực tế (`POST /alphas/{alpha_id}/submit`), WorldQuant Brain API lập tức phản hồi **HTTP 403 Forbidden** kèm lỗi kiểm tra:
- `MPadJ2wz`: `SELF_CORRELATION: FAIL` (giá trị tương quan quan sát **0.8637** > ngưỡng tối đa **0.70**), tương quan trực tiếp với Alpha OS `Wj723qRZ` (0.8637), `6XlknYoO` (0.7871), `A10G1X5Q` (0.7592).
- `omLJz21b`: `SELF_CORRELATION: FAIL` (giá trị tương quan quan sát **0.8572** > ngưỡng tối đa **0.70**), tương quan trực tiếp với Alpha OS `Wj723qRZ` (0.8572), `6XlknYoO` (0.8151), `A10G1X5Q` (0.7564).

### 1.2. Nguyên nhân gốc rễ (Root Cause Analysis)
1. **Đặc thù của WorldQuant Brain Platform API**:
   - Khi thực hiện mô phỏng (`POST /simulations`), WQ Brain chỉ tính toán các chỉ số IS đơn lẻ của Alpha. Trạng thái của kiểm tra `SELF_CORRELATION` luôn được đặt là `"PENDING"` vì việc tính tương quan toàn danh mục tiêu tốn tài nguyên tính toán lớn.
   - WQ Brain chỉ kích hoạt tính Self-Correlation khi nhận request Submit (`POST /alphas/{alpha_id}/submit`).
2. **Khiếm khuyết trong các bộ kiểm tra cục bộ hiện hành**:
   - Hàm `check_in_memory_decorrelation` chỉ tính toán độ tương đồng Jaccard dựa trên tên trường AST (`cand_fields`). Do các Alpha này phối hợp Price/Volume (`close`, `volume`, `returns`) với Fundamental (`accrued_liabilities_total`), còn Alpha OS `Wj723qRZ` sử dụng `cashflow_op`, `equity`, `vwap`, độ tương đồng AST chỉ đạt mức thấp (< 0.50), dẫn đến đánh giá sai là đã decorrelated.
   - Class `LocalCorrelationProxy` trong `src/brain_research/application/evaluator.py` được thiết kế để tính Pearson Correlation trên mảng `list[float]`. Tuy nhiên, endpoint `/alphas/{id}` chỉ trả về PnL tổng dạng số vô hướng (`int`/`float`), khiến mảng chuỗi thời gian nạp vào proxy luôn rỗng (`len == 0`), vô hiệu hóa hoàn toàn cơ chế tính Pearson cục bộ.

---

## 2. Quyết định Kiến trúc (Architectural Decision)

### 2.1. Đồng bộ toàn bộ chuỗi Daily PnL của danh mục Alpha OS (Submitted Alphas Sync)
1. **API Endpoint khai thác**:
   - `GET /users/self/alphas?stage=OS&limit=100`: Lấy danh sách toàn bộ Alpha đã pass OS / submitted trong tài khoản.
   - `GET /alphas/{alpha_id}/recordsets/daily-pnl`: Lấy chuỗi PnL từng ngày giao dịch (Daily PnL recordset) có cấu trúc:
     ```json
     {
       "schema": {"name": "daily-pnl", "properties": [{"name": "date", "type": "date"}, {"name": "pnl", "type": "amount"}]},
       "records": [
         ["2019-01-02", -5173.0],
         ["2019-01-03", 46562.0],
         ...
       ]
     }
     ```
2. **Cơ chế Lưu trữ & Cache Cục bộ**:
   - Bổ sung bảng `known_os_daily_pnl` trong cơ sở dữ liệu SQLite / PostgreSQL (`brain-research.db` và `simulation_cache.sqlite`):
     - `alpha_id` (PRIMARY KEY, TEXT)
     - `expression` (TEXT)
     - `date_submitted` (TIMESTAMP)
     - `sharpe` (FLOAT)
     - `fitness` (FLOAT)
     - `daily_pnl_json` (TEXT - JSON mapping `{"YYYY-MM-DD": float_pnl}`)
     - `updated_at` (TIMESTAMP)
   - Tự động chạy nền hoặc đồng bộ định kỳ khi khởi động worker, đảm bảo 100% các Alpha OS có đầy đủ chuỗi Daily PnL trong bộ nhớ cục bộ.

### 2.2. Kiểm tra Self-Correlation cục bộ ngay sau khi mô phỏng (Post-Simulation Local Decorrelation Gate)
1. **Truy xuất chuỗi Daily PnL của Candidate Alpha**:
   - Ngay khi Candidate Alpha đạt điểm IS (Sharpe $\ge 1.25$, Fitness $\ge 1.0$), hệ thống gọi `GET /alphas/{candidate_alpha_id}/recordsets/daily-pnl`.
   - *Lưu ý*: Đây là HTTP GET thông thường, phản hồi trong ~150-250ms, **hoàn toàn không tiêu tốn hạn ngạch submit** và **không kích hoạt trạng thái submit**.
2. **Thuật toán tính toán Pearson Correlation chuẩn xác**:
   - Căn chỉnh ngày giao dịch $t \in T_{	ext{common}} = T_{	ext{candidate}} \cap T_{	ext{os}}$:
     $$ho(X, Y) = rac{\sum_{t=1}^N (X_t - ar{X})(Y_t - ar{Y})}{\sqrt{\sum_{t=1}^N (X_t - ar{X})^2 \cdot \sum_{t=1}^N (Y_t - ar{Y})^2}}$$
   - Tính toán ma trận tương quan đối với toàn bộ tập hợp OS alphas trong database:
     $$ho_{\max} = \max_{Y \in 	ext{Portfolio}_{	ext{OS}}} |ho(X, Y)|$$
3. **Cổng chặn an toàn trước khi vào `submit_preflight` & `browser_submit`**:
   - Cấu hình ngưỡng `evaluation_max_correlation` (mặc định: `0.70`, ngưỡng an toàn khuyến nghị: `0.68`).
   - Nếu $ho_{\max} \ge 	ext{threshold}$:
     - Đánh dấu trạng thái Candidate là `REJECTED_SELF_CORRELATED`.
     - Chặn luồng submit, không phát sinh lệnh `POST /submit`.
     - Ghi nhận `known_correlations` và trả về chẩn đoán định lượng kèm `correlated_alpha_id` và $ho_{\max}$.

### 2.3. Quy tắc xoay chuyển Hypothesis khi gặp không gian bão hòa (Hypothesis Fast-Rotation Policy)
1. **Hiện tượng bão hòa không gian nhân tố (Crowded Subspace)**:
   - Các biến đổi cục bộ trong cùng 1 Hypothesis (thay đổi độ dài cửa sổ lookback `ts_decay_linear(..., 5)` sang `10`, đổi `rank` sang `scale`, đổi nhóm trung hòa ngành) không làm thay đổi bản chất hướng dòng tiền kinh tế của tín hiệu.
2. **Quy tắc cưỡng chế xoay trục (Mandatory Hypothesis Pivot Rule)**:
   - Nếu một Hypothesis sau **$\ge 2$ lần thử nghiệm công thức độc lập** đều đạt chuẩn IS nhưng đều bị từ chối bởi $ho_{\max} \ge 0.70$ so với danh mục OS:
     - Gắn nhãn Hypothesis là `SATURATED_IN_PORTFOLIO`.
     - Lập tức ngắt luồng tối ưu hóa/refinement của Hypothesis đó.
     - Kích hoạt `research_manager` chuyển sang một Hypothesis mới thuộc chủ đề (Theme/Category) trực giao (ví dụ: chuyển từ *Price/Volume Reversal* sang *Analyst Revisions*, *Short Interest*, *Supply Chain / Customer Momentum*, hoặc *Alternative Sentiment Data*).

---

## 3. Tác động Hệ thống & Rủi ro (Impact & Risks)

### 3.1. Lợi ích Hệ thống
- **Loại bỏ 100% lỗi HTTP 403 Forbidden** do Self-Correlation trên sàn WorldQuant Brain.
- **Tiết kiệm hạn ngạch submit quý giá** (vốn bị giới hạn nghiêm ngặt theo ngày/tuần của tài khoản Brain).
- **Tối ưu hóa năng suất nghiên cứu**: Tránh lãng phí hàng chục vòng lặp mô phỏng và token LLM để tối ưu các công thức bị trùng lặp lợi nhuận với danh mục đã có.

### 3.2. Rủi ro & Giải pháp Kiểm soát
- **Thời gian đồng bộ ban đầu**: Đồng bộ hàng chục Alpha OS lần đầu có thể mất vài giây.
  - *Giải pháp*: Lưu trữ bền vững vào SQLite (`known_os_daily_pnl`) và chỉ tải gia số (incremental fetch) cho các Alpha mới nộp thành công.
- **Lệch số lượng ngày giao dịch giữa các Alpha nộp ở các thời điểm khác nhau**:
  - *Giải pháp*: Thuật toán căn chỉnh theo giao tập ngày (`inner join` trên chuỗi ngày `YYYY-MM-DD`), yêu cầu tối thiểu $N \ge 252$ ngày giao dịch chung để đảm bảo ý nghĩa thống kê.

---

## 4. Tiêu chí Nghiệm thu & Kế hoạch Kiểm chứng (Acceptance Criteria & Verification)

1. **Đồng bộ dữ liệu OS hoàn tất**:
   - `adapter.sync_os_daily_pnl()` tải thành công chuỗi PnL của toàn bộ các Alpha OS đang ACTIVE trong tài khoản.
2. **Kiểm chứng tương quan thực nghiệm**:
   - Kiểm tra tính toán tương quan cục bộ giữa `omLJz21b` và `Wj723qRZ` cho ra kết quả $ho pprox 0.838 - 0.857$, trùng khớp với chẩn đoán API của WorldQuant.
3. **Cổng Pre-Submit Gate hoạt động chính xác**:
   - Bất kỳ candidate nào có $ho_{\max} \ge 0.70$ đều bị chặn tại `submit_preflight` / `browser_submit` trước khi gọi `POST /submit`.
4. **Test Suite**:
   - Toàn bộ unit test và integration test liên quan đến `LocalCorrelationProxy`, `BrainDirectApiAdapter`, `decision_promotion.py` vượt qua với 100% assertion pass.
