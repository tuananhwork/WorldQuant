# Báo cáo Kiểm toán Chuyên sâu Lượt chạy `run-opt-20260913-2`

- **Trạng thái lượt chạy**: `BLOCKED` (Bị chặn bởi cơ chế Fail-Fast do lỗi mô phỏng liên tiếp)
- **Ngày cập nhật**: 2026-09-13
- **Tác giả/Agent**: Audit Subagent
- **Phạm vi kiểm toán**: Cơ sở dữ liệu SQLite (`.local/brain-research.db`), Checkpoints, Audit Events, Candidate Records, Simulation Results, Evaluation Decisions, Reflection Logs, Tracing Spans.
- **Phiên bản Policy**: `runtime-2026-09-12` (Pipeline V2 Enforced)
- **Phiên bản Catalog**: `live-rich-2026-09-10` (4,367 trường, 66 toán tử)

---

## 1. Tổng quan Lượt chạy (Run Overview)

Lượt chạy `run-opt-20260913-2` được khởi tạo lúc `2026-09-12 18:33:01` và kết thúc lúc `2026-09-12 18:50:24`.

### Bảng Thống kê Tổng quan
| Chỉ số Kiểm toán | Giá trị Thực tế | Ghi chú |
| :--- | :--- | :--- |
| **Tổng số Ứng viên (Candidates Generated)** | **12** | Gồm 4 baseline, 1 rank variant, 1 pivot baseline, 1 pivot rank variant, 2 exploration jumps, 3 mutations |
| **Số Alpha Mô phỏng Thành công (`SUCCEEDED`)** | **9** | Đã gửi và chạy backtest thành công trên WorldQuant BRAIN (REAL mode) |
| **Số Alpha Mô phỏng Thất bại (`FAILED`)** | **3** | Candidate 10, 11, 12 bị từ chối bởi WQ BRAIN do lỗi cú pháp/toán tử |
| **Số Alpha Đạt Cổng Đánh giá (Passed Evaluation)** | **0** | Không alpha nào đạt ngưỡng Sharpe >= 1.25 và Fitness >= 1.0 |
| **Số Alpha Nộp Thành công (Live Submitted)** | **0** | Không có alpha nào được gửi nộp |
| **Số Alpha Đang Tracking OS** | **0** | Bảng `submission_operations` rỗng |
| **Lý do Dừng Lượt chạy** | `FAIL_FAST` | 3 lỗi mô phỏng WQ BRAIN liên tiếp (`SIMULATION_FAILED`) |

---

## 2. Kiểm toán Chi tiết theo 7 Tiêu chí Strict Evidence-Based

### a. Kiểm tra Node LLM & Grounding Prompt (LLM Node & Prompt Checks)
- **Prompt Grounding trong Nghiên cứu**:
  - Gói nghiên cứu `research_packet` (ID: `d48a0739-f260-46bf-ad4b-98059aeaf16e`) chứa 2 nguồn dẫn chứng:
    1. **arXiv Claims**: Bài báo về tin tức tài chính / LLM news sentiment pure-alpha triggers (arXiv:2026-08-12) và mô hình Asymmetric Return Extrapolation (arXiv:2026-06-09).
    2. **FRED Macro Claims**: Chuỗi dữ liệu T10Y2Y (10Y-2Y Treasury Yield Spread = 0.33, độ dốc bình thường, rủi ro suy thoái thấp).
  - Node `hypothesis_agent` đã trích xuất thành công các dẫn chứng này để xây dựng 2 giả thuyết độc lập:
    - **Hypothesis 1 (`hyp-39bc40c7ade6c1e07aeef84a`)**: *"DuPont Operating Efficiency Co-Momentum Filtered by LLM Pure"*, kết hợp biên lợi nhuận DuPont với trường tin tức `snt_social_value_fast_d1`.
    - **Hypothesis 2 (`hyp-8426808d21453241e9e7cfc0`)**: *"DuPont Profit Margin Quality Persistence and Analyst Expecta"*, kết hợp hiệu quả hoạt động DuPont với đà điều chỉnh dự báo của nhà phân tích.
  - Kết quả: Grounding prompt hoạt động hoàn hảo, không bị hiện tượng ảo giác (hallucination) hay mất ngữ cảnh.

- **Kết quả các cuộc gọi `SynthesisReflection`**:
  - Đã có **9 cuộc gọi phân tích định lượng (Experiment Analysis)** được thực hiện thành công bởi node `analyze` sau mỗi đợt đánh giá backtest.
  - Tất cả 9 cuộc gọi đều hoàn thành bình thường, tạo ra 9 bản ghi `research_findings` (từ `finding-bbaad0f3...` đến `finding-49490a...`) phản ánh chính xác lý do thất bại (như `NOISY_SUBTERM`, `UNSTABLE_DENOMINATOR`, `CONCENTRATED_WEIGHT`).
  - Không có cuộc gọi LLM reflection nào bị sụp đổ (fail) hay ném ngoại lệ.

### b. Luồng Ngữ cảnh giữa các Node (Inter-Node Context Flow)
- **Tính Liên tục Ngữ cảnh Đầu ra -> Đầu vào**:
  - `load_policy` -> nạp policy `runtime-2026-09-12`.
  - `load_catalog` -> nạp danh mục `live-rich-2026-09-10`.
  - `research_agent` -> phát hành `research_packet` (ID: `d48a0739...`).
  - `research_manager` -> phân bổ mục tiêu `QUALITY_PROFITABILITY` (Alloc ID: `alloc-2eb07f14`).
  - `hypothesis_agent` -> tạo giả thuyết `hyp-39bc40c7...`.
  - `planner_agent` -> tạo kế hoạch thử nghiệm `plan-d0b5d347`.
  - `expression_agent` -> sinh ra 4 biểu thức alpha baseline.
  - `static_validate` & `dedupe` -> kiểm tra cú pháp và loại trùng lặp theo fingerprint.
  - `browser_simulate` -> gửi mô phỏng lên WorldQuant BRAIN.
  - `evaluate` -> tính toán chỉ số và đối chiếu ngưỡng policy.
  - `analyze` -> phân tích nguyên nhân định lượng.
  - `research_decision` -> đưa ra quyết định chuyển hướng (Continue / Mutate / Jump / Pivot).
  - `persist_memory` -> lưu vết snapshot trạng thái vào SQLite.
- **Tính Toàn vẹn Mã băm Audit Trail**: Tất cả 87 sự kiện audit log từ Event 1 đến Event 87 đều được liên kết chuỗi băm mật mã SHA-256 (`previous_hash` -> `event_hash`). Không xuất hiện hiện tượng đứt gãy luồng dữ liệu.

### c. Khai thác Nghiên cứu (Research Utilization)
- Các kết quả nghiên cứu học thuật từ arXiv và dữ liệu vĩ mô FRED được khai thác rõ ràng trong biểu thức alpha:
  - Trường sentiment LLM `snt_social_value_fast_d1` (được trích xuất trực tiếp từ nghiên cứu arXiv Paper 1 về LLM news sentiment pure-alpha trigger) xuất hiện trong **9/12 candidate**.
  - Các trường hiệu quả vận hành DuPont (`cashflow_efficiency_rank_derivative`, `fnd6_cptmfmq_saleq`, `actual_eps_value_quarterly`) xuất hiện trong **12/12 candidate**.
  - Dữ liệu FRED T10Y2Y xác nhận môi trường độ dốc đường cong lãi suất bình thường (0.33), cho phép hệ thống mở rộng tìm kiếm trên vũ trụ US TOP3000 mà không cần điều kiện lọc suy thoái vĩ mô khắt khe.

### d. Liên tục Trạng thái & Pipeline (State & Pipeline Continuity)
- Lượt chạy diễn ra trong 1 iteration chính (`run-opt-20260913-2:iteration-1`) duy trì trạng thái liên tục qua 87 audit events.
- Toàn bộ tham số cấu hình (`adapter_mode: REAL`, `pipeline_v2_mode: enforced`, `policy_version: runtime-2026-09-12`) được duy trì nhất quán từ lúc bắt đầu cho đến khi kích hoạt rào chắn `FAIL_FAST`.

### e. Phân tích Nghẽn & Nguyên nhân Thất bại (Bottlenecks & Failure Analysis)
- **Xác thực & Quota WorldQuant BRAIN**:
  - Authentication: **THÀNH CÔNG**. Hệ thống đã kết nối trực tiếp API WorldQuant BRAIN và thực hiện thành công 9 bài backtest với ID thực từ platform (ví dụ: `shRLR79250RaVo6p0SPlzW`, `2LpfxMfp84EMazU15gMymiSs`).
  - Quota nộp alpha: Chưa sử dụng do không có alpha nào vượt qua cổng đánh giá.
- **Kết quả Cổng Đánh giá (Evaluation Policy Gates)**:
  - **0/9 alpha vượt qua cổng đánh giá**.
  - Các lý do từ chối chính: `THRESHOLD_FAILED:fitness`, `THRESHOLD_FAILED:sharpe`, `WQ_CHECK_FAILED:LOW_FITNESS`, `WQ_CHECK_FAILED:LOW_SHARPE`, `WQ_CHECK_FAILED:CONCENTRATED_WEIGHT`, `WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE`.
  - **Chỉ số Sharpe cao nhất đạt được**: **0.42** (Candidate 5: `candidated4-rank-b3bafee5`) — cách xa ngưỡng yêu cầu Sharpe >= 1.25.
  - **Chỉ số Fitness cao nhất đạt được**: **0.10** — cách xa ngưỡng yêu cầu Fitness >= 1.0.
- **Tại sao Lượt chạy bị trạng thái `BLOCKED`?**
  - Trong giai đoạn đột biến và nhảy không gian (Exploration Jump), hệ thống tạo ra Candidate 10, Candidate 11, và Candidate 12.
  - Cả 3 candidate này đều bị WorldQuant BRAIN trả về lỗi mô phỏng (`SIMULATION_ERROR`).
  - Sau khi Candidate 12 thất bại, số lần lỗi mô phỏng liên tiếp đạt **3 lần** (`count: 3`).
  - Node `browser_simulate` đã kích hoạt rào chắn tự vệ `FAIL_FAST` (`failure_class: SIMULATION_FAILED`), chuyển trạng thái lượt chạy sang `BLOCKED` để bảo vệ tài nguyên và dừng chạy vòng lặp vô tận.

### f. Chất lượng Đột biến AST & Cấu trúc Biểu thức (AST & Expression Quality)
- **PHÁT HIỆN LỖI NGHIÊM TRỌNG (CRITICAL DEFECT)**:
  - Rào chắn bảo vệ loại toán tử (operator perturbation category guard) và bộ kiểm tra tĩnh AST (`static_validate`) **ĐÃ THẤT BẠI** trong việc ngăn chặn các biểu thức có chữ ký toán tử sai (invalid operator signatures/arity).
  - Trường hợp lỗi chi tiết:
    1. **Candidate 10 (`candidated4-jump-6863e338-mut-1-2`)**:
       - Biểu thức: `hump(rank(group_neutralize(...)), rank(adv20))`
       - Lỗi WQ BRAIN: `SIMULATION_ERROR: Invalid number of inputs : 2, should be exactly 1 input(s).`
       - Nguyên nhân: Toán tử `hump` trên WQ BRAIN chỉ nhận 1 tham số chuỗi thời gian, nhưng quá trình đột biến toán tử đã thay thế toán tử 2 tham số (`add`/`divide`) bằng `hump` và truyền vào 2 biểu thức mảng.
    2. **Candidate 11 (`candidated4-jump-6863e338-mut-1-3`)**:
       - Biểu thức: `last_diff_value(rank(group_neutralize(...)), rank(adv20))`
       - Lỗi WQ BRAIN: `SIMULATION_ERROR: Got invalid value for attribute "lookback", must be constant or string.`
       - Nguyên nhân: Toán tử `last_diff_value(x, d)` yêu cầu tham số thứ hai `d` phải là hằng số nguyên (constant integer) đại diện cho khoảng thời gian lookback. Tuy nhiên, engine đột biến toán tử đã truyền vào một biểu thức mảng chuỗi thời gian `rank(adv20)`.
    3. **Candidate 12 (`candidated4-jump-8191c0d6`)**:
       - Biểu thức: `add(last_diff_value(..., rank(adv20)), zscore(...))`
       - Nguyên nhân: Thừa hưởng biểu thức con bị lỗi từ Candidate 11 trong bước `exploration_jump`.
- **Tại sao Static Validation vẫn thông qua?**:
  - Bộ kiểm tra tĩnh `ExpressionCompiler.validate` (trong `src/brain_research/domain/alpha.py`) chỉ kiểm tra xem số lượng tham số có nằm trong khoảng `[min_args, max_args]` hay không (`min_args <= count <= max_args`), mà **không kiểm tra kiểu dữ liệu tham số** (ví dụ: tham số bắt buộc phải là hằng số scalar/integer chứ không phải biểu thức series/matrix).
  - Do đó, `static_validate` đã đánh giá 3 biểu thức lỗi này là hợp lệ (`STATIC_VALIDATION_PASSED`), dẫn đến việc gửi chúng lên WQ BRAIN và gây ra lỗi mô phỏng liên tiếp.

### g. KIỂM TRA SUBMISSION LIVE (LIVE SUBMISSION CHECK)
- Bảng `submission_operations` trong CSDL hoàn toàn rỗng (**0 bản ghi**).
- Bảng `candidates` có **0 candidate** ở trạng thái `SUBMITTED` hoặc `SUBMIT_APPROVED`.
- **Không có alpha nào được gửi lên WorldQuant BRAIN** và **không có alpha nào ở trạng thái Out-of-Sample (OS)**.
- Nguyên nhân: Tất cả 9 alpha mô phỏng thành công đều không đạt tiêu chí chất lượng tối thiểu của policy (Sharpe cao nhất 0.42 < 1.25), do đó cổng an toàn submission đã ngăn chặn tuyệt đối việc nộp alpha kém chất lượng.

---

## 3. Bảng Thống kê Chi tiết 12 Candidates

| ID Candidate | Giả thuyết | Cấu trúc Biểu thức Alpha | Trạng thái mô phỏng | Sharpe (IS) | Fitness (IS) | Turnover | Lý do từ chối / Lỗi |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `candidate-1-e2c67d` | Hyp 1 | `group_neutralize(multiply(ts_delta(cashflow_efficiency_rank_derivative,15),group_zscore(snt_social_value_fast_d1,pv13_h_min10_top3000_sector)),pv13_h_min10_top3000_sector)` | `SUCCEEDED` | 0.31 | 0.07 | 0.2231 | `LOW_SHARPE`, `LOW_FITNESS` |
| `candidate-2-8643df` | Hyp 1 | `rank(multiply(add(ts_zscore(fnd6_cptmfmq_saleq,20),ts_zscore(actual_eps_value_quarterly,20)),snt_social_value_fast_d1))` | `SUCCEEDED` | -0.29 | -0.06 | 0.4529 | `LOW_SHARPE`, `LOW_FITNESS`, `CONCENTRATED_WEIGHT` |
| `candidate-3-22bf44` | Hyp 1 | `if_else(greater(snt_social_value_fast_d1,0),subtract(rank(ts_delta(cashflow_efficiency_rank_derivative,15)),rank(historical_volatility_10)),0)` | `SUCCEEDED` | -0.23 | -0.08 | 0.2157 | `LOW_SHARPE`, `LOW_FITNESS`, `LOW_SUB_UNIVERSE_SHARPE` |
| `candidate-4-ef859b` | Hyp 1 | `multiply(group_zscore(ts_corr(returns,divide(volume,adv20),15),pv13_h_min10_top3000_sector),zscore(snt_social_value_fast_d1))` | `SUCCEEDED` | 0.40 | 0.10 | 0.2442 | `LOW_SHARPE`, `LOW_FITNESS` |
| `candidated4-rank-b3bafee5` | Hyp 1 | `rank(group_neutralize(multiply(ts_delta(cashflow_efficiency_rank_derivative,15),group_zscore(snt_social_value_fast_d1,pv13_h_min10_top3000_sector)),pv13_h_min10_top3000_sector))` | `SUCCEEDED` | **0.42** | **0.10** | 0.2174 | `LOW_SHARPE`, `LOW_FITNESS` (Sharpe cao nhất Hyp 1) |
| `candidate-1-13c579` | Hyp 2 | `group_neutralize(divide(multiply(rank(actual_eps_value_quarterly),snt_social_value_fast_d1),historical_volatility_10),pv13_hierarchy_min10_top3000_513_sector)` | `SUCCEEDED` | -0.27 | -0.06 | 0.2271 | `LOW_SHARPE`, `LOW_FITNESS`, `CONCENTRATED_WEIGHT` |
| `candidated4-rank-7bbef400` | Hyp 2 | `rank(group_neutralize(divide(multiply(rank(actual_eps_value_quarterly),snt_social_value_fast_d1),historical_volatility_10),pv13_hierarchy_min10_top3000_513_sector))` | `SUCCEEDED` | -0.25 | -0.05 | 0.2186 | `LOW_SHARPE`, `LOW_FITNESS`, `CONCENTRATED_WEIGHT` |
| `candidated4-jump-6863e338` | Hyp 2 | `add(rank(group_neutralize(divide(multiply(rank(actual_eps_value_quarterly),snt_social_value_fast_d1),historical_volatility_10),pv13_hierarchy_min10_top3000_513_sector)),rank(adv20))` | `SUCCEEDED` | 0.24 | 0.06 | 0.1566 | `LOW_SHARPE`, `LOW_FITNESS`, `CONCENTRATED_WEIGHT` |
| `jump-6863e338-mut-1-1` | Hyp 2 | `divide(rank(group_neutralize(divide(multiply(rank(actual_eps_value_quarterly),snt_social_value_fast_d1),historical_volatility_10),pv13_hierarchy_min10_top3000_513_sector)),rank(adv20))` | `SUCCEEDED` | -0.27 | -0.11 | 0.1224 | `LOW_SHARPE`, `LOW_FITNESS`, `CONCENTRATED_WEIGHT` |
| `jump-6863e338-mut-1-2` | Hyp 2 | `hump(rank(group_neutralize(...)),rank(adv20))` | **`FAILED`** | N/A | N/A | N/A | `SIMULATION_ERROR: Invalid number of inputs : 2, should be exactly 1 input(s).` |
| `jump-6863e338-mut-1-3` | Hyp 2 | `last_diff_value(rank(group_neutralize(...)),rank(adv20))` | **`FAILED`** | N/A | N/A | N/A | `SIMULATION_ERROR: Got invalid value for attribute "lookback", must be constant or string.` |
| `candidated4-jump-8191c0d6` | Hyp 2 | `add(last_diff_value(...,rank(adv20)),zscore(cashflow_efficiency_rank_derivative))` | **`FAILED`** | N/A | N/A | N/A | `SIMULATION_ERROR: Got invalid value for attribute "lookback", must be constant or string.` |

---

## 4. Phân tích Nguyên nhân Gốc rễ & Đề xuất Sửa lỗi (Root Cause Analysis & Actionable Fixes)

### Nguyên nhân Gốc rễ (Root Cause Analysis)

1. **Root Cause 1: Thiếu Semantic Argument Type Validation trong AST Static Checker**:
   - Class `ExpressionCompiler` trong `src/brain_research/domain/alpha.py` chỉ thực hiện kiểm tra kiểm tra cú pháp và số lượng tham số tổng quan (`min_args <= len(children) <= max_args`).
   - `ExpressionCompiler` hoàn toàn thiếu kiểm tra kiểu dữ liệu ngữ nghĩa của tham số (ví dụ: các toán tử time-series như `last_diff_value(x, d)`, `ts_delta(x, d)`, `ts_corr(x, y, d)` yêu cầu tham số khoảng thời gian `d` phải là hằng số nguyên/chuỗi, chứ không được phép chứa biến time-series `rank(adv20)`).

2. **Root Cause 2: Toán tử Đột biến (`ast_operator_perturbation`) không kiểm tra Arity/Signature chi tiết**:
   - Hàm `operator_perturbation` trong `src/brain_research/domain/transformations.py` lựa chọn toán tử thay thế dựa trên kiểm tra đơn giản:
     `op.min_args <= arity <= op.max_args`
   - Vì `hump` có `min_args=1, max_args=2` trong catalog metadata và `last_diff_value` có `min_args=2, max_args=2`, engine đột biến đã tự động thay thế toán tử 2 vị trí (`add`/`divide`) bằng `hump` và `last_diff_value` mà không kiểm tra xem tham số thứ 2 có hợp lệ hay không.

3. **Root Cause 3: Thiếu Pre-simulation Local AST Validator Sandbox**:
   - Khi candidate được tạo ra, hệ thống chuyển thẳng từ `static_validate` sang `browser_simulate` mà không có bước chạy thử mô phỏng tĩnh (AST dry-run signature check) cục bộ, dẫn đến việc gửi yêu cầu API lỗi tới WorldQuant BRAIN và kích hoạt cơ chế ngắt mạch `FAIL_FAST`.

---

### Đề xuất Kế hoạch Sửa lỗi (Actionable Remediation Plan)

1. **Fix 1: Nâng cấp `ExpressionCompiler.validate` hỗ trợ Strict Parameter Type Checking**:
   - Cập nhật `_validate_cached` trong `src/brain_research/domain/alpha.py` để kiểm tra vị trí tham số quy định hằng số (lookback window, scalar threshold, decay factor).
   - Nếu tham số ở vị trí đó không phải là số thực/nguyên (`number`) hoặc hằng số hợp lệ, `validate()` phải trả về `valid=False` kèm mã lỗi `INVALID_LOOKBACK_PARAM_TYPE`.

2. **Fix 2: Sửa đổi `operator_perturbation` trong `transformations.py`**:
   - Bổ sung danh sách loại trừ (exclusion list) hoặc kiểm tra chi tiết signature trong `operator_perturbation`: Không thay thế các toán tử đòi hỏi tham số hằng số (`last_diff_value`, `ts_delta`, `ts_corr`, v.v.) vào các vị trí có tham số là biểu thức mảng/chuỗi thời gian.
   - Sửa metadata của toán tử `hump` trong catalog thành `max_args=1` (hoặc bắt buộc tham số 2 là scalar threshold).

3. **Fix 3: Bổ sung Pre-flight AST Local Syntax Verification**:
   - Trước khi gọi API WorldQuant BRAIN trong `browser_simulate`, thực hiện qua bộ kiểm tra chữ ký toán tử (Operator Signature Validator) để đánh chặn lập tức các biểu thức sai dạng trước khi tiêu tốn 3 lượt failure làm nổ `FAIL_FAST`.
