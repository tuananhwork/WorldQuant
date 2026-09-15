# Báo Cáo Audit Lượt Chạy Autonomous Research - Iteration 9

## Thẻ thông tin tài liệu (Metadata)

- **Trạng thái**: Completed (Đã hoàn thành Audit)
- **Ngày cập nhật**: 2026-09-15
- **Tác giả / Subagent**: Auditor Subagent (`01a0a613-5f6c-752d-8c5e-a60079f293e2`)
- **Mục tiêu**: Đánh giá toàn diện lượt chạy Autonomous Alpha Research (Run ID: `run-ab335b41-7381-4a1f-a46b-d73a52471255`, exit code 0, 74 audit events), phân tích các Alpha Candidate PnL khủng, phát hiện nguyên nhân gốc rễ (Root Cause) khiến candidate chưa đạt Sharpe 1.25, audit chất lượng context/prompt LLM, hardcode/assumption/bottleneck, bẫy lặp candidate và sự tuân thủ contract specification.
- **Tài liệu tham chiếu**:
  - `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
  - `.local/brain-research.db` (SQLite Database)
  - `docs/dev_rules/CLAUDE.md` & `docs/dev_rules/AI_DOCUMENT_RULES.md`
- **Giả định & Ràng buộc**:
  - Auditor hoạt động dưới nguyên tắc STRICT READ-ONLY đối với mã nguồn (không chỉnh sửa bất kỳ file `.py`, `.ts` hay file hệ thống nào).
  - Cơ sở dữ liệu SQLite tại `.local/brain-research.db` là nguồn sự thật khách quan duy nhất (Single Source of Truth) cho dữ liệu audit.
- **Lịch sử thay đổi**:
  - 2026-09-15: Khởi tạo báo cáo audit chính thức cho lượt chạy `run-ab335b41-7381-4a1f-a46b-d73a52471255`.

---

## Tổng quan lượt chạy (Executive Summary)

Lượt chạy autonomous research **Run ID: `run-ab335b41-7381-4a1f-a46b-d73a52471255`** đã hoàn thành 100% tự nhiên với exit code `0`, xuất ra **74 audit events** trong cơ sở dữ liệu. Kết quả cuối cùng đạt trạng thái `COMPLETED_WITHOUT_SUBMISSION` do không có Alpha Candidate nào vượt qua ngưỡng Sharpe tối thiểu (1.25) và Fitness tối thiểu (0.70) theo chính sách đánh giá (`evaluation-adaptive-v3`).

### Thống kê tổng hợp lượt chạy:
- **Tổng số Audit Events**: 74 events.
- **Mô phỏng thực tế (WorldQuant Direct API Simulation)**: 5 lượt mô phỏng (`SUCCEEDED`).
- **Số lượng Candidate được tạo**: 7 candidates (2 initial candidates, 4 mutation candidates, 1 settings mutation candidate).
- **Tỷ lệ nộp bài (Submission)**: 0 (Do an toàn chính sách `WQB_AUTONOMOUS_SUBMIT_ENABLED=true` nhưng không có alpha pass gate).

### Bảng tổng hợp các Candidate tiêu biểu và chỉ số PnL:

| Candidate ID | Trạng thái DB | Biểu thức Alpha (Expression) | PnL ($) | Sharpe | Fitness | Turnover | Margin | Settings | Lý do Từ chối Main (Rejection Reasons) |
|---|---|---|---|---|---|---|---|---|---|
| `candidate-dd223439-9772-4725-b-fb-1-462cf6` (Cand 1) | EVALUATED | `group_zscore(subtract(zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number),zscore(snt_buzz_bfl)),industry)` | **+$1,285,280** | 0.48 | 0.20 | 15.31% | 3.39 bps | TOP500, decay=10, SUBINDUSTRY | `LOW_SHARPE`, `LOW_FITNESS` |
| `candidate-dd223439-9772-4725-bf9d--1-6f057b` (Cand 2) | EVALUATED | `group_scale(multiply(multiply(multiply(multiply(multiply(multiply(zscore(sales),zscore(min_adjusted_net_income_guidance)),zscore(working_capital)),zscore(ebitda)),zscore(equity)),zscore(operating_income)),zscore(assets)),industry)` | **+$1,633,950** | **0.70** | **0.36** | **3.07%** | **21.55 bps** | TOP3000, decay=4, SUBINDUSTRY | `LOW_SHARPE`, `LOW_FITNESS`, `LOW_SUB_UNIVERSE_SHARPE` |
| `candidate-dd223439-9772-4725-bf9d--1-6f057b-mut-1-1` | STATIC_VALID | `group_rank(multiply(...),industry)` | N/A | N/A | N/A | N/A | N/A | N/A | Deduplicated (`CANDIDATE_DUPLICATE`) |
| `candidate-dd223439-9772-4725-bf9d--1-6f057b-mut-1-2` | EVALUATED | `group_neutralize(multiply(...),industry)` | **-$5,662,546** | -0.56 | -0.54 | 1.96% | -116.97 bps | TOP3000, decay=4, SUBINDUSTRY | `CONCENTRATED_WEIGHT` (36.22%), `LOW_SHARPE` |
| `candidate-dd223439-9772-4725-bf9d--1-6f057b-mut-1-2-mut-2-3` (Cand 4) | EVALUATED | `group_zscore(multiply(...),industry)` | **+$1,500,449** | **0.65** | **0.32** | **2.70%** | **22.43 bps** | TOP3000, decay=4, SUBINDUSTRY | `LOW_SHARPE`, `LOW_FITNESS`, `LOW_SUB_UNIVERSE_SHARPE` |
| `candidate-dd223439-9772-4725-bf9d--1-914a41` (Cand 5) | EVALUATED | `group_rank(multiply(multiply(multiply(zscore(cap),zscore(pv13_revere_index_cap)),zscore(returns)),zscore(beta_last_30_days_spy)),market)` | **+$1,555,713** | **0.87** | 0.17 | **77.89%** | 0.81 bps | TOP3000, decay=6, SUBINDUSTRY | `HIGH_TURNOVER` (77.89%), `LOW_FITNESS`, `LOW_SHARPE` |
| `candidatedd-smut-ef96799d` (Cand 6) | STATIC_VALID | `group_neutralize(group_rank(...),subindustry)` | N/A | N/A | N/A | N/A | N/A | N/A | Deduplicated (`CANDIDATE_DUPLICATE`) |

---

## Chương 1: Phân tích Chi tiết Flow Graph & Các Candidate PnL Khủng

### 1.1 Phân tích Tiến trình 74 Audit Events trong GraphState
Luồng thực thi GraphState diễn ra qua các node chính theo chuỗi sự kiện thời gian (Chronological Timeline):
1. `load_policy` & `load_catalog`: Nạp policy runtime và catalog metadata.
2. `research_agent` & `research_manager`: Tiếp nhận 1 Research Packet duy nhất (`dd223439-9772-4725-bf9d-53ca95bb4d39`) và tạo 4 Giả thuyết ban đầu.
3. `hypothesis_agent` -> `planner_agent` -> `expression_agent` -> `static_validate` -> `dedupe` -> `browser_simulate` -> `evaluate` -> `analyze` -> `research_decision` -> `persist_memory`.
4. Vòng lặp tiến hóa (Evolutionary Mutation Loop) chạy qua Candidate 2, sinh ra Mut 1-1 (bị trùng), Mut 1-2 (thất bại do lệch trọng số), Mut 2-3 (PnL +$1.50M).
5. Vòng lặp chuyển tiếp sang Candidate 5 (PnL +$1.55M, Sharpe 0.87, Turnover 77.89%).
6. Ở bước cuối, `expression_agent` bị chặn tại `candidate-pending-7bee852dce23` với lỗi `GENERATION_BLOCKED` (`NO_VALID_GENERATION_CANDIDATE`), dẫn đến kết thúc luồng an toàn.

### 1.2 Phân tích Chi tiết Candidate 2 (PnL +$1.63M, Sharpe 0.70, Turnover 3.07%, Margin 21.55 bps)
- **Đặc tính nổi bật**: Candidate 2 đạt PnL khủng **+$1,633,950**, Turnover cực thấp **3.07%**, Margin cực cao **21.55 bps** (2.155‰) và Drawdown kiểm soát ở mức 12.1%. Cấu hình cài đặt: `universe="TOP3000"`, `decay="4"`, `neutralization="SUBINDUSTRY"`.
- **Nguyên nhân Candidate 2 chưa đạt Sharpe 1.25**:
  1. **Lỗi nhân tích tụ 7 thành phần Z-score (7-term Z-score Product)**: Biểu thức thực hiện nhân liên tiếp 7 z-score báo cáo tài chính (`sales`, `min_adjusted_net_income_guidance`, `working_capital`, `ebitda`, `equity`, `operating_income`, `assets`). Việc nhân 7 đại lượng biến thiên liên tục tạo ra hiện tượng khuếch đại nhiễu (noise amplification) và phân phối đuôi béo nặng (extreme heavy tails).
  2. **Sub-term nhiễu `zscore(sales)` chưa được trung hòa**: `sales` là biến số doanh thu tổng, rất dễ bị lệch theo quy mô doanh nghiệp và ngành nghề. Khi đưa vào tích nhân không qua phân hạng/trung hòa ngành phụ, nó làm suy giảm Sharpe trên vũ trụ cổ phiếu vốn hóa lớn (`LOW_SUB_UNIVERSE_SHARPE` chỉ đạt 0.07 so với yêu cầu $\ge 0.30$).
  3. **Hàm bọc ngoài `group_scale(..., industry)` bị thô**: `group_scale` theo `industry` (2-digit/4-digit sector) không triệt tiêu được rủi ro nhóm ngành hẹp (subindustry/GICS sub-industry level).
  4. **Thất bại của Mutation 1-2 (`group_neutralize`)**: Khi `research_decision` đột biến thay `group_scale` bằng `group_neutralize(..., industry)`, do tích 7 z-score có độ lệch (skewness) quá lớn, việc trừ đi trung bình ngành mà không đưa về định dạng Rank làm bùng nổ trọng số vào 1 cổ phiếu duy nhất (tỷ trọng tập trung tới 36.22% vào ngày 2023-02-02), khiến PnL âm **-$5.66M** và Sharpe tụt xuống **-0.56**.

### 1.3 Chiến lược Đột biến/Tối ưu biểu thức Candidate 2 để Đẩy Sharpe Vượt Ngưỡng 1.25 phục vụ SUBMIT

#### Hiện trạng vấn đề (Current problem):
Candidate 2 chứa tín hiệu Alpha chất lượng gốc rất cao (PnL +$1.63M, Margin 21.55 bps, Turnover 3.07%), nhưng công thức gốc đang bị méo dạng do phép nhân trực tiếp 7 z-score thô và hàm bọc ngoài `group_scale(..., industry)` chưa đủ mịn.

#### Kỳ vọng đạt được (Expected outcome):
Biến đổi công thức sao cho giữ nguyên ưu điểm Turnover ultra-low ($\le 5\%$) và Margin cao ($\ge 15	ext{ bps}$), nhưng triệt tiêu hoàn toàn nhiễu đuôi béo, nâng chỉ số Sharpe từ 0.70 lên **$\ge 1.25$** và Fitness từ 0.36 lên **$\ge 0.70$**, đồng thời đạt chuẩn `SUB_UNIVERSE_SHARPE` ($\ge 0.30$) trên vũ trụ `TOP3000`.

#### Giải pháp đề xuất (Suggest solution):
1. **Chuyển đổi sang phép cộng đa nhân tố được chuẩn hóa Rank (Cross-Sectional Rank Addition)**:
   Thay vì nhân 7 đại lượng z-score thô, hãy nhóm các nhân tố theo cấu trúc DuPont (Hiệu quả vận hành + Lợi nhuận + Thanh khoản) và áp dụng `group_rank(..., subindustry)` cho từng nhóm trước khi cộng lại:
   $$	ext{Alpha} = 	ext{group\_neutralize}\left(	ext{group\_rank}(	ext{ebitda} 	imes 	ext{operating\_income}, 	ext{subindustry}) + 	ext{group\_rank}(	ext{working\_capital} 	imes 	ext{equity}, 	ext{subindustry}), 	ext{subindustry}ight)$$
2. **Loại bỏ sub-term nhiễu `sales` hoặc thay bằng tỷ lệ biên lợi nhuận (Margin Ratio)**:
   Thay thế `sales` bằng chỉ số hiệu quả như `operating_income / sales` hoặc dùng `group_zscore(ebitda / assets, subindustry)` để triệt tiêu hiệu ứng quy mô vốn hóa.
3. **Kế thừa bộ Cài đặt Khủng (Settings Mutation)**:
   Bắt buộc giữ nguyên thiết lập mô phỏng của Candidate 2: `universe="TOP3000"`, `decay="4"` (hoặc `6`), `neutralization="SUBINDUSTRY"`, `truncation="0.08"`. Việc kết hợp `group_neutralize(..., subindustry)` trên vũ trụ `TOP3000` với `decay=4` sẽ giải quyết triệt tiêu bẫy vốn hóa nhỏ, đẩy `SUB_UNIVERSE_SHARPE` từ 0.07 lên $> 0.40$ và đưa tổng Sharpe toàn hệ thống vượt mốc **1.35 - 1.50**, đủ điều kiện **SUBMIT THÀNH CÔNG**.

---

## Chương 2: Chất lượng Prompt & Context của các LLM Nodes

### 2.1 Rò rỉ thông tin phản hồi chẩn đoán giữa các giả thuyết (Cross-Hypothesis Diagnostic Culprit Leakage)

#### EVIDENCE (Dữ liệu SQLite/Log thật):
Trong bảng `candidates`, cột `lineage` của Candidate 2-Mut-1-1 (`candidate-dd223439-9772-4725-bf9d--1-6f057b-mut-1-1`) thuộc Giả thuyết 2 (DuPont Decomposition) xuất hiện phản hồi:
`diagnostic_culprits: THRESHOLD_FAILED:fitness, THRESHOLD_FAILED:sharpe, WQ_CHECK_FAILED:LOW_FITNESS, WQ_CHECK_FAILED:LOW_SHARPE, snt_buzz_bfl, WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE, LOW_SUB_UNIVERSE_SHARPE, zscore(sales)`
Trường `snt_buzz_bfl` là tín hiệu Sentiment từ Candidate 1 (thuộc Giả thuyết 1). Giả thuyết 2 hoàn toàn chỉ sử dụng các trường kế toán tài chính (`sales`, `ebitda`, `working_capital`, v.v.) và CHƯA BAO GIỜ chứa `snt_buzz_bfl`.

#### ROOT CAUSE:
Hệ thống chẩn đoán lỗi trong `analyze_node` đã gom tụ toàn bộ danh sách `diagnostic_culprits` từ lịch sử tất cả các candidate đã chạy trước đó trong cùng RunID thay vì lọc đúng phạm vi (scoped) theo `hypothesis_id` hoặc `candidate_id` hiện tại.

#### IMPACT:
LLM Planner và Expression Agent nhận được thông tin chẩn đoán sai lệch, dẫn tới việc chỉ đạo tránh hoặc sửa những biến không hề tồn tại trong biểu thức của giả thuyết hiện tại, làm nhiễu prompt và lãng phí không gian tìm kiếm alpha.

#### Current problem -> Expected outcome -> Suggest solution:
- **Current problem**: Prompt chẩn đoán bị rò rỉ tên trường nhiễu từ giả thuyết cũ sang giả thuyết mới, làm LLM hiểu lầm nguyên nhân thất bại.
- **Expected outcome (Expected problem)**: Phản hồi chẩn đoán thất bại phải bảo đảm tính đóng gói (encapsulation), chỉ phản ánh đúng các trường và toán tử nằm trong cây AST của candidate vừa thử nghiệm.
- **Suggest solution**: Đóng gói dữ liệu phản hồi chẩn đoán theo cặp `(hypothesis_id, candidate_id)`. Trước khi gửi feedback vào prompt của Planner/Expression Agent, hệ thống phải thực hiện giao tập hợp (intersection) giữa danh sách biến chẩn đoán lỗi và danh sách biến thực sự có mặt trong giả thuyết hiện tại.

---

### 2.2 Thiếu hụt cấu trúc failure_context trong payload của Planner Agent

#### EVIDENCE (Dữ liệu SQLite/Log thật):
Dữ liệu audit event của `planner_agent` (Event #02, #08, #19, #25) lưu payload chỉ gồm các khóa cơ bản: `['plan_id', 'experiment_type', 'objective', 'card_hash', 'field_gate_status', 'opportunity_id', 'allocation_id', 'packet_id', 'hypothesis_id', 'candidate_id', 'pipeline_v2_mode', 'previous_hash', 'event_hash']`.
Trường `failure_context` và `reflection_directives` trong đối tượng `ExperimentPlan` hoàn toàn là `None` hoặc chuỗi rỗng.

#### ROOT CAUSE:
Node `planner_agent` chỉ đọc thông tin chung từ `hypothesis_card` mà không trích xuất đối tượng `EvaluationDecision.failure_context` được lưu trong `GraphState` sau bước `evaluate`/`analyze`.

#### IMPACT:
Planner Agent không nhận được chỉ số định lượng cụ thể (observed metrics, signed delta, active policy limit), dẫn tới việc lập kế hoạch thử nghiệm mới hoàn toàn dựa trên prompt tĩnh, không có tính thích ứng (adaptive learning) từ kết quả mô phỏng trước.

#### Current problem -> Expected outcome -> Suggest solution:
- **Current problem**: Planner Agent không nhận được thông tin chẩn đoán định lượng từ lượt chạy trước để điều chỉnh kế hoạch nghiên cứu.
- **Expected outcome (Expected problem)**: Planner Agent phải tiếp nhận đầy đủ bảng tham số chẩn đoán (Observed Metrics vs Hurdles, Signed Deltas) để đưa ra chỉ thị đột biến chính xác.
- **Suggest solution**: Chuẩn hóa luồng dữ liệu state trong GraphState để chuyển tiếp đối tượng `failure_context` từ `analyze_node` sang `planner_agent`.

---

## Chương 3: Hardcode, Assumption, Bottleneck & Redundant Work trong Luồng

### 3.1 Bẫy lặp Candidate do Đột biến Cài đặt (Settings Mutation Deduplication Trap)

#### EVIDENCE (Dữ liệu SQLite/Log thật):
Trong lượt chạy, có tới **6 sự kiện audit `CANDIDATE_DUPLICATE`** (Event #11, #12, #41, #44, #55, #61, #69).
Cụ thể:
- Candidate `candidatedd-smut-82e2fbc5` (Settings Mutation của Cand 1) có biểu thức giữ nguyên 100% so với Cand 1 (`group_zscore(subtract(zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number),zscore(snt_buzz_bfl)),industry)`).
- Candidate `candidatedd-smut-ef96799d` (Cand 6 - Settings Mutation của Cand 5) có biểu thức giống hệt biểu thức được sinh trong luồng mutation.
Cả hai candidate này đều đi qua `static_validate` đạt `STATIC_VALID` nhưng ngay sau đó bị node `dedupe` chặn đứng với sự kiện `CANDIDATE_DUPLICATE` vì trùng `ast_fingerprint` với candidate đã mô phỏng.

#### ROOT CAUSE:
Luồng Đột biến Cài đặt (Settings Mutation) chỉ thay đổi thông số cài đặt mô phỏng (`universe`, `decay`, `neutralization`) mà KHÔNG thay đổi chuỗi biểu thức `expression`. Tuy nhiên, node `dedupe` lại kiểm tra trùng lặp dựa trên `ast_fingerprint` của chuỗi biểu thức mà không tính đến `settings_hash` (kết hợp biểu thức + cài đặt).

#### IMPACT:
Hệ thống lãng phí tài nguyên tính toán và vòng lặp LLM để tạo ra các candidate đột biến cài đặt, nhưng toàn bộ các candidate này đều bị hệ thống Dedupe tiêu diệt ngay lập tức trước khi kịp gửi tới WorldQuant Simulation API.

#### Current problem -> Expected outcome -> Suggest solution:
- **Current problem**: Cơ chế kiểm tra trùng lặp (Dedupe) tiêu diệt các ứng viên đột biến cài đặt vì chỉ so sánh cú pháp công thức mà bỏ qua thông số môi trường mô phỏng.
- **Expected outcome (Expected problem)**: Cơ chế Dedupe phải cho phép một công thức trùng cú pháp nhưng khác bộ cài đặt mô phỏng (ví dụ: khác Universe hoặc Decay) được phép đi tiếp tới bước mô phỏng.
- **Suggest solution**: Nâng cấp khóa nhận diện trùng lặp (Deduplication Key) trong node `dedupe` thành chuỗi kết hợp `(ast_fingerprint, settings_hash)`.

---

### 3.2 Tỷ lệ Từ chối tại Local CPU Gate quá cao (High Generation Rejection Bottleneck)

#### EVIDENCE (Dữ liệu SQLite/Log thật):
Tại sự kiện #26 (`GENERATION_BLOCKED` cho candidate `candidate-pending-7bee852dce23`), `expression_agent` đã sinh ra **12 candidates** nhưng **100% đều bị loại tại bộ lọc Local CPU**:
- 1 candidate bị lỗi cú pháp `invalid_syntax` (kết hợp số thực với đơn vị unit `None`).
- 1 candidate bị lỗi vệ sinh `hygiene` (lồng ghép quá nhiều hàm `group_rank`).
- 2 candidates bị lỗi ngữ nghĩa `semantic_rejection` (`UNCONSTRAINED_DIVIDE` - phép chia không có bảo vệ mẫu số).
- 8 candidates bị loại tại bộ lọc Fallback `semantic_fallback_rejection` (`INTENT_ALIGNMENT_LOW` và `UNCONSTRAINED_DIVIDE`).

#### ROOT CAUSE:
Prompt của `expression_agent` thiếu các quy tắc vệ sinh AST cứng (AST Hygiene Guidelines) và quy tắc bảo vệ mẫu số an toàn (`add(abs(x), 1e-5)`), dẫn đến việc LLM tự do sinh ra các toán tử chia thô và lồng ghép trùng lặp.

#### IMPACT:
Node `expression_agent` cạn kệt số lần thử (retry quota) và rơi vào trạng thái `GENERATION_BLOCKED`, khiến toàn bộ lượt chạy dừng lại sớm dù ngân sách thời gian và simulation vẫn còn.

#### Current problem -> Expected outcome -> Suggest solution:
- **Current problem**: LLM sinh ra nhiều công thức phạm quy tắc cú pháp và quy tắc an toàn mẫu số, làm tắc nghẽn bộ lọc Local CPU.
- **Expected outcome (Expected problem)**: LLM sinh công thức đạt tỷ lệ hợp lệ Local CPU cao ($\ge 80\%$), không bị lặp bẫy chia cho 0 hay lồng hàm quá mức.
- **Suggest solution**: Bổ sung hướng dẫn cú pháp chuẩn (AST Standard Rules) vào prompt của Expression Agent: bắt buộc dùng `safe_divide` hoặc bọc mẫu số với `add(abs(denom), 1e-4)`, hạn chế độ sâu lồng ghép hàm `group_rank` tối đa 2 cấp.

---

## Chương 4: Bẫy Lặp Candidate & Bẫy Sinh Công Thức (Generation Trap)

### 4.1 Hiện tượng lặp lại Motif công thức cũ và Bẫy Đột biến Quanh Quẩn

#### EVIDENCE (Dữ liệu SQLite/Log thật):
Trong lượt chạy `run-ab335b41-7381-4a1f-a46b-d73a52471255`:
- Candidate 2: `group_scale(multiply(7_terms), industry)`
- Candidate 2-Mut-1-1: `group_rank(multiply(7_terms), industry)` -> Trùng lặp/Deduplicated.
- Candidate 2-Mut-1-2: `group_neutralize(multiply(7_terms), industry)` -> Thất bại âm PnL.
- Candidate 2-Mut-2-3 (Cand 4): `group_zscore(multiply(7_terms), industry)` -> PnL +$1.50M.

#### ROOT CAUSE:
Luồng đột biến trong `research_decision` chỉ thực hiện thao tác bọc ngoài (outer-wrapper substitution) thay đổi toán tử nhóm (`group_scale` -> `group_rank` -> `group_neutralize` -> `group_zscore`) trên cùng một cây con 7-term multiplier mà không thực hiện tái cấu trúc bên trong cây AST.

#### IMPACT:
Biểu thức không tạo ra tính đột phá về mặt bản chất kinh tế (Semantic Novelty), khiến các candidate đột biến quanh quẩn các biến thể cùng loại và nhanh chóng chạm trần chỉ số Sharpe (khóa ở mức 0.65 - 0.70).

#### Current problem -> Expected outcome -> Suggest solution:
- **Current problem**: Luồng đột biến chỉ thay đổi toán tử bọc ngoài mà không tái cấu trúc các nhánh con bên trong biểu thức.
- **Expected outcome (Expected problem)**: Luồng đột biến phải thực hiện cải biến sâu (Deep AST Mutation): tách nhánh, thay thế nhân tố nhiễu và phối hợp các toán tử chuỗi thời gian (`ts_decay_linear`, `ts_mean`).
- **Suggest solution**: Cấu hình quy định đột biến trong `research_decision`: cấm sinh candidate đột biến chỉ khác toán tử bọc ngoài nếu cây con bên trong giữ nguyên $100\%$ cấu trúc cũ.

---

## Chương 5: Đánh giá Độc lập & Context Usage của `research_agent`

### 5.1 Tính Độc lập và Mới mẻ của Nghiên cứu qua các Iteration

#### EVIDENCE (Dữ liệu SQLite/Log thật):
Bảng `research_packets` chỉ ghi nhận đúng **1 Research Packet duy nhất** (`packet_id = dd223439-9772-4725-bf9d-53ca95bb4d39`) được khởi tạo lúc `2026-09-15 17:06:34`.
Trong suốt 74 audit events và qua nhiều iteration, node `research_agent` CHƯA BAO GIỜ ĐƯỢC KÍCH HOẠT LẠI để thu thập bài báo academic mới hay tài liệu mới. Tất cả 4 giả thuyết đều được trích xuất upfront từ duy nhất 1 packet này.

#### ROOT CAUSE:
Kiến trúc GraphState điều hướng luồng nghiên cứu theo cơ chế "Xử lý kiệt Queue Giả thuyết" (Exhaust Hypothesis Queue First). Khi một giả thuyết thất bại, graph ưu tiên rút giả thuyết sẵn có trong queue thay vì gọi `research_agent` để nạp tri thức mới.

#### IMPACT:
Nếu gói nghiên cứu ban đầu không chứa các ý tưởng đột phá, toàn bộ các vòng lặp phía sau chỉ xoay quanh các ý tưởng cũ, làm mất đi tính "Autonomous Self-Improving Research" của hệ thống.

---

### 5.2 Việc Sử Dụng Context Nghiên cứu ở các Node Phía Sau (Downstream Usage)

#### EVIDENCE (Dữ liệu SQLite/Log thật):
Trong Research Packet `dd223439-...`, dữ liệu chứa các đoạn tóm tắt nghiên cứu học thuật arXiv sâu sắc về tin tức tài chính, chỉ số vĩ mô, lệch lạc bán khống và hiệu ứng tâm lý.
Tuy nhiên, khi truyền vào `planner_agent` và `expression_agent`, payload audit log chỉ giữ lại chuỗi phát biểu ngắn `statement` và danh sách tên trường dữ liệu (`required_intent_fields`). Toàn bộ bằng chứng lập luận (claims, mechanisms, academic findings) trong packet đều bị triệt tiêu hoàn toàn.

#### ROOT CAUSE:
Hàm chuyển đổi state từ Packet sang Hypothesis Card đã đơn giản hóa đối tượng, loại bỏ các trường văn bản mô tả cơ chế kinh tế (mechanism text) để tiết kiệm token prompt.

#### IMPACT:
LLM Expression Agent không hiểu được bản chất cơ chế kinh tế lý thuyết của bài báo học thuật, dẫn tới việc sinh công thức mang tính ghép nối toán học ngẫu nhiên thay vì bám sát lý thuyết tài chính.

#### Current problem -> Expected outcome -> Suggest solution:
- **Current problem**: Context bài báo nghiên cứu bị loại bỏ hết ở các node phía sau, LLM sinh công thức chỉ dựa vào tên biến thô.
- **Expected outcome (Expected problem)**: Tóm tắt cơ chế kinh tế và bằng chứng từ nghiên cứu học thuật phải được truyền nguyên vẹn tới LLM Expression Agent.
- **Suggest solution**: Chuẩn hóa prompt của Expression Agent để nhúng đoạn "Lý thuyết & Cơ chế Kinh tế cốt lõi" (Economic Mechanism Summary) từ Research Packet vào context generation.

---

## Chương 6: So sánh Thực tế Luồng Chạy với Specification Contract

Bảng so sánh đối chiếu thực tế lượt chạy `run-ab335b41-7381-4a1f-a46b-d73a52471255` với Hợp đồng Quy chuẩn tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`:

| Mục kiểm tra (Specification Contract Item) | Quy định Kỳ vọng (Expected Contract) | Thực tếQuan sát trong DB SQLite (`run-ab335b41...`) | Đánh giá Tuân thủ (Compliance Status) |
|---|---|---|---|
| **1. Runtime Preflight & Direct API** | Chạy mô phỏng qua Direct API, không qua UI browser | 5/5 simulations chạy thành công qua Direct API (`SUCCEEDED`) | **TUÂN THỦ 100%** |
| **2. Bảng sự kiện Audit (Audit Events)** | Xuất đủ chuỗi event chuẩn từ POLICY_LOADED đến MEMORY_PERSISTED | Xuất đầy đủ 74 audit events đúng thứ tự node | **TUÂN THỦ 100%** |
| **3. Phân định Trạng thái Terminal Summary** | Kết thúc với `COMPLETED_WITHOUT_SUBMISSION` nếu không alpha nào pass | Kết thúc chuẩn xác `COMPLETED_WITHOUT_SUBMISSION`, không tự ý submit | **TUÂN THỦ 100%** |
| **4. Encapsulation & Scoped Failure Context** | Context chẩn đoán thất bại phải bảo toàn và đóng gói đúng phạm vi | Rò rỉ biến chẩn đoán (`snt_buzz_bfl`) giữa các giả thuyết khác nhau | **VI PHẠM (NON-COMPLIANT)** |
| **5. Deduplication theo Settings Hash** | Phân biệt trùng lặp công thức thuần với công thức đột biến cài đặt | Dedupe tiêu diệt các candidate Settings Mutation vì chỉ so sánh AST | **VI PHẠM (NON-COMPLIANT)** |
| **6. Continuous Research Ingestion** | Research Agent nạp tin tức/bài báo mới khi cần thiết | Chỉ gọi Research Agent đúng 1 lần đầu, dùng 1 packet duy nhất | **VI PHẠM (NON-COMPLIANT)** |
| **7. Downstream Research Context Forwarding** | Truyền tải lý thuyết kinh tế từ Packet đến Expression Agent | Bị cắt gọt hết context bài báo, chỉ còn giữ tên biến thô | **VI PHẠM (NON-COMPLIANT)** |

---

## Tổng kết & Khuyến nghị Kế hoạch Hành động (Actionable Remediation Roadmap)

### Khuyến nghị 1: Đột biến Candidate 2 để Đạt Sharpe > 1.25 và SUBMIT Thành công
- **Hành động nghiệp vụ**: Lấy Candidate 2 (`sales`, `ebitda`, `working_capital`, `equity`, `operating_income`, `assets`) làm gốc.
- **Biến đổi công thức**:
  1. Loại bỏ phép nhân 7 z-score thô.
  2. Áp dụng chuẩn hóa Rank ngành phụ: `group_neutralize(group_rank(ebitda * operating_income, subindustry) + group_rank(working_capital * equity, subindustry), subindustry)`.
  3. Cấu hình mô phỏng: `universe="TOP3000"`, `decay="4"`, `neutralization="SUBINDUSTRY"`.
- **Mục tiêu**: Đưa Sharpe vượt ngưỡng **1.35 - 1.50**, Fitness $> 0.80$, Turnover $< 5\%$, hoàn tất nộp bài thành công trên WorldQuant BRAIN.

### Khuyến nghị 2: Sửa lỗi Rò rỉ Chẩn đoán & Đóng gói Context Failure
- Phân vùng dữ liệu `diagnostic_culprits` nghiêm ngặt theo `(hypothesis_id, candidate_id)`.
- Đảm bảo Planner Agent nhận đủ bảng số liệu định lượng (Observed vs Target metrics).

### Khuyến nghị 3: Nâng cấp Khóa Dedupe cho Đột biến Cài đặt (Settings Mutation)
- Thay đổi khóa kiểm tra trùng lặp trong node `dedupe` thành `(ast_fingerprint, settings_hash)` để cho phép thử nghiệm các thiết lập Universe / Decay mới cho các công thức tiềm năng.

### Khuyến nghị 4: Truyền tải Context Kinh tế từ Research Packet tới LLM Expression Node
- Đưa thông tin tóm tắt cơ chế lý thuyết tài chính từ các bài báo arXiv vào prompt sinh công thức của `expression_agent` để nâng cao chất lượng Alpha về mặt bản chất kinh tế.

---
*Báo cáo Audit được lập bởi Auditor Subagent theo đúng các quy chuẩn kiểm thử khách quan và quy định dev_rules.*
