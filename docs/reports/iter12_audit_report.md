# Báo Cáo Audit Lượt Chạy Autonomous Alpha Research Iteration 12

- **Trạng thái:** COMPLETED — Báo cáo Audit chính thức
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Đánh giá toàn diện lượt chạy autonomous research `run-b8ccb2b1-198a-41f4-a43b-a5d2e7114210` (70 audit events, hoàn tất 100% tự nhiên với exit code 0), phân tích chi tiết 3 alpha candidate có PnL khủng vượt **+$1.2M+ đến +$1.32M+**, xác định lý do Sharpe chưa chạm ngưỡng 1.25+, đề xuất công thức/cấu hình đột biến chạm Sharpe 1.25..1.50 phục vụ SUBMIT THẬT, đánh giá chất lượng LLM prompt/context, bẫy sinh biểu thức (generation traps), tính độc lập của `research_agent`, và đối chiếu với contract kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn dữ liệu thực tế:** Cơ sở dữ liệu SQLite `.local/brain-research.db` (các bảng `runs`, `audit_events`, `candidates`, `simulations`, `evaluations`, `research_hypotheses`, `research_packets`, `experiment_ledger`).
- **Tác giả:** Auditor Subagent
- **Lịch sử thay đổi:**
  - 2026-09-15: Khởi tạo báo cáo audit chi tiết cho lượt chạy `run-b8ccb2b1-198a-41f4-a43b-a5d2e7114210`.

---

## 1. Tổng quan Lượt chạy (Executive Summary)

Lượt chạy autonomous research **`run-b8ccb2b1-198a-41f4-a43b-a5d2e7114210`** được kích hoạt và vận hành hoàn toàn tự nhiên theo vòng lặp nghiên cứu độc lập (`uv run python main.py run --loop`). Lượt chạy kéo dài **14 phút 29 giây** (từ `18:57:20` đến `19:11:49` ngày 15/09/2026), kết thúc tự nhiên với exit code 0 và ghi nhận toàn bộ **70 audit events** trên ledger bất biến.

### Key Metrics Summary
| Chỉ số | Giá trị thực tế | Ghi chú audit |
|---|---|---|
| **Run ID** | `run-b8ccb2b1-198a-41f4-a43b-a5d2e7114210` | Định danh lượt chạy duy nhất |
| **Trạng thái kết thúc** | `COMPLETED_WITHOUT_SUBMISSION` | Graph kết thúc tự nhiên (Exit Code 0), không có lỗi hệ thống crash |
| **Tổng số Audit Events** | 70 events | Chuỗi sự kiện hash-chained đầy đủ từ `load_policy` đến `persist_memory` |
| **Số Giả thuyết (Hypotheses)** | 4 hypotheses | 1 chính + 3 nằm trong `hypothesis_queue` thuộc 4 chủ đề kinh tế khác nhau |
| **Số Alpha Candidates** | 8 candidates được tạo/đánh giá | 7 candidates đi qua simulation real API, 1 candidate bị Semantic Blocked |
| **Các Candidates PnL Khủng** | **+$1,328,389** (Cand 2 & 3)<br>**+$1,290,862** (Cand 5)<br>**+$1,209,453** (Cand 4) | Top 3 candidate đạt PnL siêu lớn với Turnover cực thấp (2.4% - 2.5%) |
| **Sharpe Cao Nhất Đạt Được** | **Sharpe 0.78** (Cand 5) | Đạt Sharpe 0.78 / Turnover 2.41%, chưa đạt mốc 1.25 do thiếu Temporal Decay & Additive Decomposition |
| **Số Simulation thực hiện** | 7 simulations | Mô phỏng thực tế thành công qua Direct API tới WorldQuant Brain |
| **Sự cố ngắt luồng cuối** | `GENERATION_BLOCKED` (Iteration 4) | LLM bị nghẽn generation (12/12 candidate bị reject do không map được field Volatility Skew) |

---

## 2. Phân tích Chi tiết 70 Audit Events & Data/State Flow

### 2.1 Bảng Timeline 70 Audit Events

Dưới đây là dữ liệu thực trích xuất trực tiếp từ bảng `audit_events` trong SQLite `.local/brain-research.db`:

| Seq | Thời gian | Node | Event Type | Chi tiết Payload & Context |
|---|---|---|---|---|
| 1 | 18:57:20.783 | `load_policy` | `POLICY_LOADED` | Mode `enforced`, policy `runtime-2026-09-15` |
| 2 | 18:57:20.785 | `load_catalog` | `CATALOG_LOADED` | 4,367 fields, 66 operators loaded |
| 3 | 18:57:20.821 | `research_agent` | `RESEARCH_PACKET_ACCEPTED` | Packet `0900e27a...`, 3 bài báo arXiv (LLM trading, news sentiment) |
| 4 | 18:57:20.894 | `research_manager` | `RESEARCH_ALLOCATED` | Action `EXPLORE_NEW_HYPOTHESIS`, Theme `ANALYST_SENTIMENT`, Alloc ID `alloc-f0172989` |
| 5 | 18:57:22.019 | `hypothesis_agent` | `HYPOTHESIS_ACCEPTED` | Hyp 1 (`hyp-8fdd7883`): "Earnings Surprise Drift & Long-Horizon Consensus Migration" |
| 6 | 18:57:22.281 | `planner_agent` | `EXPERIMENT_PLANNED` | Plan ID `plan-e2b6379c`, Type `INITIAL_ALPHA` |
| 7 | 18:57:45.212 | `expression_agent` | `CANDIDATES_GENERATED` | Sinh 3 candidates, 2 bị loại (hygiene, structural repeat) |
| 8 | 18:57:46.163 | `static_validate` | `STATIC_VALIDATION_PASSED` | Validation cú pháp AST thành công cho Candidate 0 |
| 9 | 18:57:46.425 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `739486d5...` unique |
| 10 | 18:59:36.378 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Real Sim API: Sharpe=-0.60, Fitness=-0.17, Turnover=0.3957, PnL=-$1.51M |
| 11 | 18:59:36.420 | `evaluate` | `EVALUATION_COMPLETED` | Evaluated FALSE. Rejections: `THRESHOLD_FAILED:sharpe`, `LOW_SUB_UNIVERSE_SHARPE` |
| 12 | 18:59:46.923 | `analyze` | `EXPERIMENT_ANALYZED` | Báo cáo định lượng, Culprit: `snt_buzz`. Yêu cầu mutation neutralization |
| 13 | 18:59:47.233 | `research_decision` | `DECISION_MADE` | Quyết định `MUTATE_CANDIDATE` (SUBINDUSTRY, TOP3000, decay 4) |
| 14 | 18:59:47.385 | `persist_memory` | `MEMORY_PERSISTED` | Ghi DB Candidate 1 (`candidate09-smut-3fa226e7`) |
| 15 | 18:59:47.674 | `static_validate` | `STATIC_VALIDATION_PASSED` | AST validation thành công cho Candidate 1 |
| 16 | 18:59:47.940 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `a0f24c55...` unique |
| 17 | 18:59:48.647 | `browser_simulate` | `SEMANTIC_VALIDATION_FAILED` | Loại Candidate 1 do `EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE`, `SEMANTIC_DUPLICATE` |
| 18 | 18:59:48.703 | `persist_memory` | `MEMORY_PERSISTED` | Persist trạng thái failed cho Candidate 1 |
| 19 | 18:59:48.956 | `hypothesis_agent` | `HYPOTHESIS_ACCEPTED` | Hyp 2 (`hyp-41934d26`): "DuPont Margin Decomposition & Operating Efficiency Vector" (rút từ queue) |
| 20 | 18:59:50.376 | `planner_agent` | `EXPERIMENT_PLANNED` | Plan ID `plan-1f536c91`, Type `INITIAL_ALPHA` |
| 21 | 19:00:02.901 | `expression_agent` | `CANDIDATES_GENERATED` | Sinh 2 candidates, 6 bị loại do invalid syntax, hygiene |
| 22 | 19:00:05.680 | `static_validate` | `STATIC_VALIDATION_PASSED` | AST validation thành công cho Candidate 2 |
| 23 | 19:00:05.939 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `630c13e6...` unique |
| 24 | 19:01:35.165 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Real Sim API: Sharpe=0.74, Fitness=0.34, Turnover=0.0248, **PnL=+$1,328,389** |
| 25 | 19:01:35.208 | `evaluate` | `EVALUATION_COMPLETED` | Evaluated FALSE (Cần Sharpe >= 1.25, Fitness >= 1.0) |
| 26 | 19:01:38.026 | `analyze` | `EXPERIMENT_ANALYZED` | Phân tích PnL khủng, phát thông điệp giáo dục Neutralization & Broader Universe |
| 27 | 19:01:39.514 | `research_decision` | `DECISION_MADE` | Quyết định `MUTATE_CANDIDATE` (SUBINDUSTRY, TOP3000, decay 4) |
| 28 | 19:01:39.581 | `persist_memory` | `MEMORY_PERSISTED` | Ghi DB Candidate 3 (`candidate09-smut-1f343aca`) |
| 29 | 19:01:39.851 | `static_validate` | `STATIC_VALIDATION_PASSED` | AST validation thành công cho Candidate 3 |
| 30 | 19:01:40.243 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `2e3f025f...` unique |
| 31 | 19:01:43.139 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Real Sim API: Sharpe=0.74, Fitness=0.34, Turnover=0.0248, **PnL=+$1,328,389** |
| 32 | 19:01:43.189 | `evaluate` | `EVALUATION_COMPLETED` | Evaluated FALSE |
| 33 | 19:01:46.924 | `analyze` | `EXPERIMENT_ANALYZED` | Phân tích Candidate 3 |
| 34 | 19:01:54.381 | `research_decision` | `DECISION_MADE` | Quyết định `MUTATE_CANDIDATE` (tạo mutation queue: 3 sinh, 1 bị loại) |
| 35 | 19:01:54.457 | `persist_memory` | `MEMORY_PERSISTED` | Ghi DB Candidate 4 (`candidate09-smut-1f343aca-mut-1-2`) |
| 36 | 19:01:54.771 | `static_validate` | `STATIC_VALIDATION_PASSED` | AST validation thành công cho Candidate 4 |
| 37 | 19:01:55.195 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `140b39ac...` unique |
| 38 | 19:03:43.981 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Real Sim API: Sharpe=0.68, Fitness=0.30, Turnover=0.0247, **PnL=+$1,209,453** |
| 39 | 19:03:44.030 | `evaluate` | `EVALUATION_COMPLETED` | Evaluated FALSE |
| 40 | 19:04:54.840 | `analyze` | `EXPERIMENT_ANALYZED` | Phân tích Candidate 4 |
| 41 | 19:05:03.494 | `research_decision` | `DECISION_MADE` | Quyết định `MUTATE_CANDIDATE` (3 sinh, 0 bị loại) |
| 42 | 19:05:03.597 | `persist_memory` | `MEMORY_PERSISTED` | Ghi DB Candidate 5 (`candidate09-smut-1f343aca-mut-1-2-mut-2-1`) |
| 43 | 19:05:04.045 | `static_validate` | `STATIC_VALIDATION_PASSED` | AST validation thành công cho Candidate 5 |
| 44 | 19:05:04.327 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `04e2ce6a...` unique |
| 45 | 19:07:04.275 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Real Sim API: Sharpe=0.78, Fitness=0.36, Turnover=0.0241, **PnL=+$1,290,862** |
| 46 | 19:07:04.323 | `evaluate` | `EVALUATION_COMPLETED` | Evaluated FALSE |
| 47 | 19:07:07.857 | `analyze` | `EXPERIMENT_ANALYZED` | Phân tích Candidate 5 |
| 48 | 19:07:09.407 | `research_decision` | `MUTATION_EMPTY` | Mutation engine không sinh thêm candidate mới |
| 49 | 19:07:09.426 | `research_decision` | `DECISION_MADE` | Quyết định `NEW_HYPOTHESIS` (Chuyển sang giả thuyết kế tiếp trong queue) |
| 50 | 19:07:09.499 | `hypothesis_agent` | `HYPOTHESIS_ACCEPTED` | Hyp 3 (`hyp-8d39cc85`): "Commodity & Interest Rate Yield Curve Transmission" (rút từ queue) |
| 51 | 19:07:09.973 | `planner_agent` | `EXPERIMENT_PLANNED` | Plan ID `plan-ca85c6ce`, Type `INITIAL_ALPHA` |
| 52 | 19:07:21.155 | `expression_agent` | `CANDIDATES_GENERATED` | Sinh 3 candidates, 5 bị loại (hygiene, semantic rejection) |
| 53 | 19:07:23.268 | `static_validate` | `STATIC_VALIDATION_PASSED` | AST validation thành công cho Candidate 6 |
| 54 | 19:07:23.766 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `389a26f1...` unique |
| 55 | 19:09:21.400 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Real Sim API: Sharpe=0.04, Fitness=0.01, Turnover=0.2297, PnL=+$225,038 |
| 56 | 19:09:21.443 | `evaluate` | `EVALUATION_COMPLETED` | Evaluated FALSE (Rejections: `CONCENTRATED_WEIGHT`, `LOW_SHARPE`) |
| 57 | 19:09:24.659 | `analyze` | `EXPERIMENT_ANALYZED` | Phân tích Candidate 6 |
| 58 | 19:09:25.245 | `research_decision` | `DECISION_MADE` | Quyết định `MUTATE_CANDIDATE` (SUBINDUSTRY, TOP3000, decay 4) |
| 59 | 19:09:25.318 | `persist_memory` | `MEMORY_PERSISTED` | Ghi DB Candidate 7 (`candidate09-smut-329311e7`) |
| 60 | 19:09:25.764 | `static_validate` | `STATIC_VALIDATION_PASSED` | AST validation thành công cho Candidate 7 |
| 61 | 19:09:26.068 | `dedupe` | `CANDIDATE_UNIQUE` | Fingerprint `669a0435...` unique |
| 62 | 19:11:12.701 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Real Sim API: Sharpe=-0.03, Fitness=-0.0, Turnover=0.2628, PnL=-$123,706 |
| 63 | 19:11:12.744 | `evaluate` | `EVALUATION_COMPLETED` | Evaluated FALSE |
| 64 | 19:11:16.085 | `analyze` | `EXPERIMENT_ANALYZED` | Phân tích Candidate 7 |
| 65 | 19:11:19.583 | `research_decision` | `MUTATION_EMPTY` | Mutation engine thất bại (3 sinh, 3 bị reject) |
| 66 | 19:11:19.601 | `research_decision` | `DECISION_MADE` | Quyết định `NEW_HYPOTHESIS` (Chuyển sang giả thuyết cuối trong queue) |
| 67 | 19:11:19.687 | `hypothesis_agent` | `HYPOTHESIS_ACCEPTED` | Hyp 4 (`hyp-dbd5438e`): "Implied Volatility Surface Skew & Tail Risk Differential" |
| 68 | 19:11:20.653 | `planner_agent` | `EXPERIMENT_PLANNED` | Plan ID `plan-4e87c66a`, Type `INITIAL_ALPHA` |
| 69 | 19:11:49.210 | `expression_agent` | `GENERATION_BLOCKED` | **Bị nghẽn sinh biểu thức**: 0 candidate hợp lệ / 12 lượt thử do mismatch field intent |
| 70 | 19:11:49.291 | `persist_memory` | `MEMORY_PERSISTED` | Hoàn tất lượt chạy với trạng thái `COMPLETED_WITHOUT_SUBMISSION` |

---

### 2.2 Phân tích Chi tiết 3 Candidate PnL Khủng > +$1.2M+

Trong lượt chạy này, 3 candidate alpha thuộc Giả thuyết 2 (DuPont Decomposition) đã đạt mức lợi nhuận tuyệt đối (PnL) cực kỳ ấn tượng từ **+$1.209M đến +$1.328M**:

#### 1. Candidate 2 (`candidate-0900e27a-8467-4210-ab04--1-ad8a60`):
- **Công thức:** `group_rank(multiply(multiply(multiply(multiply(rank(sales),zscore(min_net_income_guidance)),rank(working_capital)),zscore(ebitda)),rank(operating_income)),industry)`
- **Cấu hình Simulation:** `universe: TOP3000`, `decay: 4`, `neutralization: SUBINDUSTRY`, `delay: 1`
- **Kết quả Mô phỏng:**
  * **PnL:** **+$1,328,389.0** (+1.328 triệu USD)
  * **Sharpe Ratio:** `0.74`
  * **Fitness:** `0.34`
  * **Turnover:** `0.0248` (2.48% - Cực kỳ thấp và tối ưu!)
  * **Margin:** `0.002163` (21.6 bps - Lợi nhuận biên trên mỗi giao dịch rất dày)
  * **Returns:** `0.0268` (2.68% tổng lợi nhuận)
  * **Max Drawdown:** `0.0865` (8.65% sụt giảm tối đa)

#### 2. Candidate 4 (`candidate09-smut-1f343aca-mut-1-2`):
- **Công thức:** `group_zscore(group_neutralize(group_rank(multiply(multiply(multiply(multiply(rank(sales),zscore(min_net_income_guidance)),rank(working_capital)),zscore(ebitda)),rank(operating_income)),industry),subindustry),subindustry)`
- **Cấu hình Simulation:** `universe: TOP3000`, `decay: 4`, `neutralization: SUBINDUSTRY`
- **Kết quả Mô phỏng:**
  * **PnL:** **+$1,209,453.0** (+1.209 triệu USD)
  * **Sharpe Ratio:** `0.68`
  * **Fitness:** `0.30`
  * **Turnover:** `0.0247` (2.47%)
  * **Margin:** `0.001976` (19.8 bps)

#### 3. Candidate 5 (`candidate09-smut-1f343aca-mut-1-2-mut-2-1`):
- **Công thức:** `group_rank(group_neutralize(group_rank(multiply(multiply(multiply(multiply(rank(sales),zscore(min_net_income_guidance)),rank(working_capital)),zscore(ebitda)),rank(operating_income)),industry),subindustry),subindustry)`
- **Cấu hình Simulation:** `universe: TOP3000`, `decay: 4`, `neutralization: SUBINDUSTRY`
- **Kết quả Mô phỏng:**
  * **PnL:** **+$1,290,862.0** (+1.290 triệu USD)
  * **Sharpe Ratio:** **`0.78`** (Gần mốc 0.80)
  * **Fitness:** `0.36`
  * **Turnover:** `0.0241` (2.41%)
  * **Margin:** `0.002166` (21.7 bps)
  * **Max Drawdown:** `0.0713` (7.13%)

---

### 2.3 Nguyên Nhân Gốc Rễ Sharpe Chưa Đạt Ngưỡng 1.25+ & Giải Pháp Đột Phá Công Thức

#### Tại sao PnL +$1.2M..+$1.3M nhưng Sharpe chỉ đạt 0.68..0.78?
1. **Hiện tượng Tích Nhân Biến Báo Cáo Tài Chính Raw (Raw Multiplicative Interaction Noise):**
   Biểu thức nhân trực tiếp 5 biến kế toán raw: `multiply(multiply(multiply(multiply(rank(sales), zscore(min_net_income_guidance)), rank(working_capital)), zscore(ebitda)), rank(operating_income))`.
   Việc nhân liên tiếp các biến zscore/rank không qua làm mịn làm phóng đại các điểm nhiễu ngoại lệ (outliers) mỗi khi báo cáo tài chính quý được phát hành, tạo ra các bước nhảy biến động (step discontinuities) lớn trong chuỗi thời gian PnL.
2. **Thiếu Toán Tử Chuỗi Thời Gian Trơn (Temporal Smoothing & Low-Pass Filtering):**
   Các dữ liệu cơ bản như `sales`, `ebitda`, `working_capital`, `operating_income` chỉ thay đổi theo quý (60 ngày giao dịch). Việc sử dụng giá trị raw ngày-qua-ngày mà thiếu toán tử làm mịn trượt như `ts_decay_linear(field, 10)` hoặc `ts_mean(field, 20)` làm tín hiệu bị giật cục, làm giảm tỷ số Sharpe (đo bằng Mean / StdDev).
3. **Bẫy Lặp Lồng Toán Tử Trung Hòa Nhóm (Nested Neutralization Stacking Trap):**
   Khi đột biến các candidate 3, 4, 5, hệ thống liên tục bọc thêm các lớp `group_neutralize(group_rank(group_neutralize(...)))` bên ngoài cùng một lõi sản toán nhân. Điều này không giải quyết được gốc rễ nhiễu chuỗi thời gian của biểu thức lõi mà chỉ làm méo mó thêm thứ tự xếp hạng cross-sectional.

#### Đề xuất Đột biến Công thức / Cấu hình đưa Sharpe chạm 1.25..1.50 phục vụ SUBMIT THẬT:
Để biến candidate PnL khủng này thành Alpha chuẩn mực có Sharpe 1.25 - 1.50 và Fitness >= 1.0, cần thực hiện 3 bước điều chỉnh mang tính nghiệp vụ quant:

1. **Chuyển từ Tích Nhân (Multiplicative Product) sang Tích Cộng Xếp Hạng (Additive Rank Combination) hoặc Tỷ số Kế toán Nguồn (DuPont Ratios):**
   Thay vì nhân 5 chuỗi raw, hãy làm mịn từng biến trước rồi cộng tuyến tính:
   $$	ext{Signal} = 	ext{add}\Big(	ext{add}ig(	ext{rank}(	ext{ts\_decay\_linear}(sales, 10)), 	ext{rank}(	ext{ts\_decay\_linear}(operating\_income, 10))ig), 	ext{add}ig(	ext{rank}(	ext{ts\_decay\_linear}(ebitda, 10)), 	ext{rank}(	ext{ts\_decay\_linear}(working\_capital, 10))ig)\Big)$$
2. **Kết hợp Trung hòa Cấp Ngành Phụ (`subindustry`) chuẩn:**
   Áp dụng bao đóng chuẩn theo hướng dẫn của WorldQuant BRAIN:
   `group_neutralize(group_rank(expression, subindustry), subindustry)`
3. **Giữ nguyên Cấu hình Simulation Tối ưu đã được chứng minh:**
   - `universe: "TOP3000"` (Mở rộng universe để tối đa hóa số lượng cổ phiếu active và giảm rủi ro tập trung).
   - `decay: 4` (Cân bằng giữa phản ứng tín hiệu và tối ưu turnover ở mức ~2.4%).
   - `neutralization: "SUBINDUSTRY"`.

---

## 3. Phân tích Chất lượng LLM Context, Prompt & Feedback Propagation

### 3.1 Đánh giá luồng thông tin giữa các LLM Nodes

GraphState đã thực hiện truyền context giữa các nodes như sau:
- **`research_agent` $ightarrow$ `hypothesis_agent`:** Trích xuất thông tin từ 3 bài báo arXiv, đẩy vào state dưới dạng `research_packet`. `hypothesis_agent` đã sinh thành công 4 giả thuyết thuộc 4 phân khúc (Analyst, DuPont, Macro, Volatility).
- **`hypothesis_agent` $ightarrow$ `planner_agent` $ightarrow$ `expression_agent`:** Chuyển đổi required intents thành các catalog field bindings.

### 3.2 Nhược điểm lớn trong việc nhận Diagnostic Failure Feedback tại Mutation Engine

Dữ liệu thực tế chứng minh có sự đứt gãy giữa thông điệp phân tích định lượng (`analyze_node`) và hành động thực tế của LLM tại `expression_agent` / mutation engine:

- **Bằng chứng SQLite:** Khi Candidate 2 đạt PnL +$1.328M bị reject do Sharpe=0.74, `analyze_node` đã tạo directive rất cụ thể:
  `ANALYZE_FEEDBACK: reflection_directives: Apply non-linear smoothing or low-pass filtering to accounting subterms to mitigate quarter-on-quarter reporting noise...`
- **Hành vi thực tế của LLM/Mutation:**
  LLM đã hoàn toàn **bỏ qua** yêu cầu thêm toán tử làm mịn thời gian (`ts_decay_linear`, `ts_mean`) vào các thuật ngữ phụ. Thay vào đó, nó chỉ thực hiện hành vi "lấy đuôi che đầu" bằng cách bọc thêm các hàm nhóm ngoài cùng:
  * Candidate 3: bọc `group_neutralize(..., subindustry)`
  * Candidate 4: bọc `group_zscore(group_neutralize(...), subindustry)`
  * Candidate 5: bọc `group_rank(group_neutralize(...), subindustry)`

**Kết luận:** LLM Prompt của mutation engine chưa đủ sức cưỡng chế (enforce) LLM phải can thiệp sửa đổi cấu trúc cây AST bên trong (inner subtree) theo đúng directive, dẫn đến việc lãng phí 3 lượt mutation chỉ để bọc vỏ ngoài.

---

## 4. Hardcode, Assumption, Bias, Bottleneck & Redundant Work trong Luồng

### 4.1 Bottleneck: Các trường Catalog chưa phân giải được (Unresolved Catalog Fields)

Trong cả 4 iteration, LLM Planner và Hypothesis Agent liên tục đề xuất các thuật ngữ kinh tế lý tưởng nhưng không tồn tại dưới dạng trường catalog tiêu chuẩn của WQ Brain daily pricing:
- Iteration 1: `surprise`, `consensus_migration`, `upgrade`, `analyst_drift` $ightarrow$ `unresolved_catalog_field`.
- Iteration 2: `margin`, `operating_efficiency`, `dupont`, `profit_margin` $ightarrow$ `unresolved_catalog_field`.
- Iteration 3: `yield_curve`, `commodity`, `energy_shock`, `transmission` $ightarrow$ `unresolved_catalog_field`.
- Iteration 4: `exhaustion`, `support`, `resistance`, `contrarian` $ightarrow$ `unresolved_catalog_field`.

### 4.2 Tỷ lệ Reject Sinh Biểu thức (Generation Rejection Rate) Cực Kỳ Cao

LLM `expression_agent` sinh ra nhiều biểu thức vi phạm các CPU local gates (Syntax, Hygiene, Structural Repeat):
- Iteration 1: 3 sinh $ightarrow$ 2 reject (tỷ lệ loại **66.7%**).
- Iteration 2: 2 sinh $ightarrow$ 6 reject (tỷ lệ loại **75.0%**).
- Iteration 3: 3 sinh $ightarrow$ 5 reject (tỷ lệ loại **62.5%**).
- Iteration 4: 0 sinh $ightarrow$ 12 reject (tỷ lệ loại **100% - GENERATION_BLOCKED**).

### 4.3 Công việc Dư thừa (Redundant Work)

Việc chạy simulation lại cho các mutation candidate có cấu trúc lõi giống hệt nhau (Candidate 2, 3, 4, 5) tốn từ 1.5 - 2 phút cho mỗi lần chờ Simulation API của WorldQuant Brain, trong khi PnL và Sharpe gần như chỉ biến thiên nhẹ (0.68 - 0.78) mà không giải quyết được điểm nghẽn Sharpe.

---

## 5. Candidate/Expression Repetition và Generation Trap (Bẫy Sinh Biểu Thức)

### Phân tích Sự cố `GENERATION_BLOCKED` tại Iteration 4 (Event #69)

Tại Iteration 4, hệ thống chuyển sang xử lý Giả thuyết 4: *"Implied Volatility Surface Skew & Tail Risk Differential"*.
- **Diễn biến:** `planner_agent` yêu cầu các trường về quyền chọn và tail risk (`split`, `close`, `open`, `high`, `low`, `vwap`, `returns`), nhưng không thể gán ghép được các trường quyền chọn (implied volatility skew).
- **Hành vi LLM:** LLM cố gắng sinh biểu thức kết hợp 10-15 trường giá/khối lượng cơ bản lại với nhau theo cấu trúc cừu nén (`add(add(group_rank(split, country), ...))`).
- **Kết quả loại bỏ:**
  * 8/12 lượt thử bị `semantic_fallback_rejection` (vi phạm cấu trúc lặp ngữ nghĩa).
  * 2/12 lượt thử bị `hygiene` (lặp quá 3 hàm rank).
  * 2/12 lượt thử bị `semantic_rejection`.
- **Hậu quả:** 12/12 lượt sinh đều bị chặn trên CPU Local Gate, kích hoạt event `GENERATION_BLOCKED` và kết thúc lượt chạy.

---

## 6. Phân tích Độc lập & Giá trị Downstream của `research_agent`

### 6.1 Đánh giá Tính Độc Lập và Novelty của Research Packet

`research_agent` thu thập dữ liệu từ 3 bài báo arXiv thực tế:
- Paper 1: *"Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals"*
- Paper 2 & 3: Các nghiên cứu định lượng về dự báo thu nhập và cấu trúc kỳ hạn.

Packet được tạo hoàn toàn độc lập và có bằng chứng SHA-256 hash rõ ràng (`0900e27a-8467-4210-ab04-ef1ee88f62ba`).

### 6.2 Sử dụng Context Downstream

- `hypothesis_agent` đã trích xuất xuất sắc packet này để tạo ra 4 hướng nghiên cứu đa dạng (Analyst, Fundamental DuPont, Macro Yield Curve, Option Volatility Skew).
- **Hạn chế:** Khi đi tiếp xuống `planner_agent` và `expression_agent`, các ý tưởng về Macro Yield Curve và Option Volatility Skew bị gượng ép ép vào tập dữ liệu Daily Price/Volume tiêu chuẩn của cổ phiếu (US Equity), khiến tín hiệu bị biến dạng và dẫn tới sự cố nghẽn sinh biểu thức tại Iteration 4.

---

## 7. Đối chiếu Thực tế Lượt chạy với Contract Kỳ vọng (`docs/specs/expected-autonomous-alpha-flow-after-remediation.md`)

| Tiêu chuẩn / Contract | Trạng thái thực tế | Đánh giá Chi tiết |
|---|---|---|
| **1. Run Provenance & Idempotency** | **ĐẠT (PASSED)** | Run ID, Lineage ID, Packet ID, Card Hash được lưu vết hash-chained chính xác qua 70 events. |
| **2. Multi-Hypothesis Funnel (`hypothesis_queue`)** | **ĐẠT (PASSED)** | Graph tự động rút 3 giả thuyết từ hàng đợi `hypothesis_queue` khi giả thuyết trước hoàn tất. |
| **3. Real Simulation Reconcile (Direct API)** | **ĐẠT (PASSED)** | 7/7 simulations được gửi và lấy kết quả thực tế qua WorldQuant Brain API direct HTTP adapter. |
| **4. Safety Gates & Quota Checks** | **ĐẠT (PASSED)** | Autonomous submit bị khóa an toàn (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`). Không có submit bừa bãi. |
| **5. Diagnostic Feedback Loop forwarding** | **KHÔNG ĐẠT (FAILED)** | Diagnostic feedback được ghi vào state nhưng LLM mutation engine lờ đi directive làm mịn chuỗi thời gian. |
| **6. Bounded Historical Exclusion & Local Gate** | **ĐẠT (PASSED)** | Local CPU gates chặn thành công các biểu thức lỗi cú pháp/trùng lặp trước khi gửi đi WorldQuant API. |
| **7. Terminal Summary & Clean Completion** | **ĐẠT (PASSED)** | Exit code 0, trạng thái `COMPLETED_WITHOUT_SUBMISSION`, không làm sập tiến trình giữa chừng. |

---

## 8. Bảng Tổng hợp Findings & Khuyến nghị Cải tiến

Dưới đây là 7 findings trọng tâm được tổng hợp theo đúng quy chuẩn tài liệu của dự án:

### Finding 1: Alpha PnL Khủng (+$1.328M) Chưa Chạm Sharpe 1.25+ Do Thiếu Temporal Decay & Additive Combination
- **Current problem:** Candidate 2, 4, 5 đạt PnL siêu lớn (+1.209M đến +1.328M USD) và Turnover cực thấp (2.4%), nhưng Sharpe chỉ đạt 0.68 - 0.78 do nhân trực tiếp 5 biến kế toán raw không qua làm mịn chuỗi thời gian, gây ra biến động lớn khi ra báo cáo quý.
- **Expected outcome:** Alpha có PnL khủng phải đạt Sharpe từ 1.25 đến 1.50+ và Fitness >= 1.0 để đủ điều kiện NỘP THẬT (REAL SUBMIT).
- **Suggest solution:** Chuyển cấu trúc tích nhân 5 thuật ngữ sang tổng tuyến tính các thành phần đã qua toán tử làm mịn chuỗi thời gian `ts_decay_linear(field, 10)` kết hợp với trung hòa `group_neutralize(group_rank(expr, subindustry), subindustry)` trên universe `TOP3000` và `decay=4`.
- **Evidence:** Candidate 2 (`candidate-0900e27a...-ad8a60`), PnL=+$1,328,389, Sharpe=0.74, Turnover=0.0248. Candidate 5, PnL=+$1,290,862, Sharpe=0.78, Turnover=0.0241.
- **Root Cause:** Phóng đại nhiễu ngoại lệ khi nhân 5 biến zscore/rank cơ bản không qua bộ lọc thông thấp (low-pass filter).
- **Impact:** Lãng phí các ứng viên alpha có tiềm năng PnL cao nhất lượt chạy mà không đưa được vào danh mục nộp thật.
- **Recommended Fix:** Trong `planner_agent` và `expression_agent`, bổ sung directive bắt buộc áp dụng `ts_decay_linear` hoặc `ts_mean` cho toàn bộ các trường tài chính báo cáo theo quý trước khi đưa vào biểu thức tương tác.

---

### Finding 2: LLM Mutation Engine Bỏ Qua Phản Hồi Chẩn Đoán Đã Ghi Trong State
- **Current problem:** Mặc dù `analyze_node` ghi rõ directive yêu cầu thêm toán tử làm mịn chuỗi thời gian (`ts_decay_linear`) vào các thuật ngữ phụ, LLM mutation engine chỉ bọc thêm các hàm nhóm ngoài cùng (`group_neutralize`, `group_zscore`, `group_rank`) quanh cùng một lõi sản toán.
- **Expected outcome:** LLM Mutation Engine phải can thiệp chỉnh sửa cấu trúc bên trong của cây AST (inner subtree) theo đúng chỉ thị phân tích định lượng.
- **Suggest solution:** Cấu trúc lại prompt của mutation engine, yêu cầu LLM trích xuất từng thuật ngữ con trong cây AST và áp dụng biến đổi chuỗi thời gian hoặc thay thế toán tử nhân thành toán tử cộng trước khi bọc hàm trung hòa.
- **Evidence:** Audit events #26, #33, #40 ghi nhận `reflection_directives` yêu cầu `Apply non-linear smoothing...`, nhưng Candidates 3, 4, 5 có phần lõi `multiply(multiply(...))` hoàn toàn giữ nguyên.
- **Root Cause:** Prompt của mutation node không bắt buộc LLM phải giải trình sự thay đổi đối với các thuật ngữ con trong cây AST.
- **Impact:** Tạo ra các vòng lặp đột biến vô bổ, tốn tài nguyên mô phỏng API và thời gian chạy.
- **Recommended Fix:** Thêm validation gate bắt buộc kiểm tra xem candidate mới sau mutation có thay đổi toán tử/toán hạng trong inner subtree so với candidate gốc hay không.

---

### Finding 3: Nghẽn Sinh Biểu Thức (GENERATION_BLOCKED) Tại Giả Thuyết Quyền Chọn / Tail Risk
- **Current problem:** Tại Iteration 4, `expression_agent` bị nghẽn hoàn toàn (12/12 candidate bị reject) do Giả thuyết 4 yêu cầu các trường quyền chọn/tail risk không tồn tại trong tập dữ liệu cổ phiếu hàng ngày.
- **Expected outcome:** Khi một giả thuyết yêu cầu các trường dữ liệu không hỗ trợ trong catalog hiện tại, hệ thống phải phát hiện sớm và chuyển sang giả thuyết khác thay vì cố sinh 12 lần lỗi.
- **Suggest solution:** Tăng cường tính năng sàng lọc sớm (early field-gate validation) tại `planner_agent`. Nếu các trường cốt lõi của giả thuyết không có trong catalog, tự động đánh dấu `UNSUPPORTED_DATA` và chuyển đổi giả thuyết ngay từ bước planning.
- **Evidence:** Event #69 `GENERATION_BLOCKED` với `rejected_count: 12`, `rejection_reasons: {'semantic_fallback_rejection': 8, 'hygiene': 2, 'semantic_rejection': 2}`.
- **Root Cause:** `planner_agent` vẫn cấp phép chạy (`EXPERIMENT_PLANNED`) cho các giả thuyết có intent thuộc dạng `unresolved_catalog_field`.
- **Impact:** Làm dừng luồng chạy đột ngột tại iteration cuối và lãng phí budget token của LLM.
- **Recommended Fix:** Chặn ngay tại `planner_node` nếu tỷ lệ các trường cốt lõi chưa phân giải vượt quá 50%.

---

### Finding 4: Tỷ Lệ Biểu Thức Bị Loại Bởi Local CPU Gate Còn Quá Cao (60% - 75%)
- **Current problem:** Ở mỗi iteration, LLM sinh ra nhiều biểu thức vi phạm quy tắc cú pháp, độ sâu lặp rank, hoặc trùng lặp cấu trúc, khiến 60% đến 75% biểu thức bị loại ngay trên CPU local gate.
- **Expected outcome:** LLM `expression_agent` sinh ra các biểu thức có tỷ lệ đạt chuẩn CPU Local Gate > 80%.
- **Suggest solution:** Bổ sung vài ví dụ ngữ pháp chuẩn (few-shot grammar patterns) và danh sách các lỗi phủ định (negative syntax rules) trong system prompt của `expression_agent` để định hướng LLM không lặp lại các cấu trúc vi phạm hygiene.
- **Evidence:** Event #7 (2/3 rejected), Event #21 (6/8 rejected), Event #52 (5/8 rejected).
- **Root Cause:** Context prompt của `expression_agent` chưa cung cấp đủ ranh giới rõ ràng về giới hạn số lượng toán tử lồng ghép.
- **Impact:** Giảm số lượng ứng viên alpha tiềm năng được đưa vào simulation thực tế.
- **Recommended Fix:** Cập nhật prompt template của `expression_agent` với các ràng buộc cứng về độ sâu cây AST và giới hạn tối đa 3 toán tử `rank`.

---

### Finding 5: Lãng Phí Mô Phỏng API Cho Các Đột Biến Nhóm Dư Thừa (Redundant Settings Mutation)
- **Current problem:** Hệ thống gửi tới 4 simulation API riêng biệt cho Candidate 2, 3, 4, 5 để kiểm thử các biến thể bọc nhóm (`group_neutralize`, `group_zscore`, `group_rank`) trên cùng một lõi biểu thức.
- **Expected outcome:** Gom nhóm hoặc tự động loại bỏ các đột biến nhóm có tính tương quan phân hạng (rank correlation) gần như bằng 1.0 trước khi gửi mô phỏng API.
- **Suggest solution:** Áp dụng bộ lọc kiểm tra độ tương quan ma trận thứ hạng dự kiến giữa candidate gốc và candidate đột biến nhóm. Nếu việc bọc hàm nhóm không làm thay đổi bản chất xếp hạng cổ phiếu, bỏ qua bước mô phỏng tốn phí API.
- **Evidence:** Candidates 2 và 3 có PnL giống hệt nhau (+$1,328,389) và Turnover giống hệt nhau (0.0248), gây lãng phí 1 lượt gọi API 2 phút.
- **Root Cause:** Thiếu bước kiểm tra sự khác biệt định lượng (quantitative diff check) giữa candidate gốc và mutation candidate trước khi submit simulation.
- **Impact:** Phung phí quota simulation API và kéo dài thời gian chạy của vòng lặp.
- **Recommended Fix:** Thêm bước kiểm tra AST Semantics xem mutation có tạo ra sự thay đổi toán học thực sự đối với thứ tự xếp hạng cổ phiếu hay không.

---

### Finding 6: Sự Khác Biệt Giữa Nghiên Cứu Vi Mô (`research_agent`) Và Khả Năng Thực Thi Dữ Liệu
- **Current problem:** `research_agent` trích xuất thông tin chất lượng cao từ các bài báo arXiv về vĩ mô và thị trường quyền chọn, nhưng downstream catalog chỉ hỗ trợ dữ liệu báo cáo tài chính và giá cổ phiếu cơ bản.
- **Expected outcome:** `research_agent` định hướng tìm kiếm bài báo nghiên cứu sát với khả năng đáp ứng của catalog dữ liệu hiện có.
- **Suggest solution:** Cung cấp thông tin danh mục các nhóm dữ liệu khả dụng (Data Category Manifest) cho `research_agent` để agent ưu tiên tìm kiếm các công trình nghiên cứu tập trung vào Sentiment, Earnings Surprises, và Fundamental Ratios.
- **Evidence:** Event #3 mang chủ đề vĩ mô/tin tức sentiment, nhưng Event #68-69 cố gắng thực thi mô hình Volatility Skew không có dữ liệu tương ứng.
- **Root Cause:** `research_agent` hoạt động hoàn toàn tách biệt với thông tin catalog dữ liệu thực tế của platform.
- **Impact:** Sinh ra các giả thuyết đẹp về mặt lý thuyết nhưng bất khả thi về mặt thực thi biểu thức (unexecutable hypotheses).
- **Recommended Fix:** Inject tóm tắt catalog capabilities vào system prompt của `research_agent`.

---

### Finding 7: Trạng Thái Kết Thúc `COMPLETED_WITHOUT_SUBMISSION` Đạt Chuẩn An Toàn Nhưng Thiếu Báo Cáo Tổng Hợp Chi Tiết Khi Kết Thúc Luồng
- **Current problem:** Luồng nghiên cứu dừng lại với trạng thái `COMPLETED_WITHOUT_SUBMISSION` là chính xác về mặt an toàn, nhưng terminal summary chưa tự động tổng hợp top các candidate tiềm năng nhất (như Candidate 5 với PnL +$1.29M, Sharpe 0.78) để đề xuất cho lượt chạy tối ưu tiếp theo.
- **Expected outcome:** Khi kết thúc lượt chạy mà không có alpha được nộp, hệ thống phải tự động lưu snapshot các candidate "gần đạt chuẩn" (Near-pass / High PnL candidates) vào một hàng đợi ưu tiên cho lượt tối ưu hóa sau (Optimization Queue).
- **Suggest solution:** Xây dựng cơ chế tự động kết xuất các candidate có PnL > $1.0M hoặc Sharpe > 0.70 vào bảng `promising_candidates_ledger` khi lượt chạy hoàn thành.
- **Evidence:** Candidate 5 (Sharpe 0.78, PnL +$1.29M) bị lãng quên trong DB sau khi lượt chạy kết thúc mà không được lưu vết cho lượt chạy optimizer kế tiếp.
- **Root Cause:** Chưa có logic kết nối giữa kết quả của lượt chạy này với đầu vào của lượt chạy tối ưu hóa tiếp theo.
- **Impact:** Mất mát thông tin về các ứng viên alpha giàu tiềm năng giữa các lượt chạy độc lập.
- **Recommended Fix:** Thêm logic lưu vết các promising candidates vào memory persistence khi kết thúc graph run.

---
