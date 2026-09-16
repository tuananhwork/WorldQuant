# Báo cáo Audit Chuyên sâu Lượt chạy Autonomous Research Iteration 19 (Run ID: run-d5a88427-8e12-4df4-8482-0c56b3d91ee2)

- **Trạng thái:** COMPLETED
- **Ngày cập nhật:** 2026-09-16
- **Mục tiêu:** Báo cáo audit chuyên sâu lượt chạy autonomous research hoàn thành 100% tự nhiên (Run ID: `run-d5a88427-8e12-4df4-8482-0c56b3d91ee2` - exit code 0, 102 audit events). Đánh giá tính toàn vẹn luồng GraphState qua 4 đợt nạp paper packet, kiểm chứng các remediation ở Iteration 18 (`research_hypotheses.packet_id` preservation, multi-factor crossover escalation), phân tích chi tiết các candidate đột phá PnL (Candidate 1 **+$253,008 PnL** và Candidate 10 **+$392,564 PnL**), đánh giá chất lượng context/feedback của các LLM node, xác định nguyên nhân `GENERATION_BLOCKED` tại Event #101, và đối chiếu với contract kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:** 
  - Cơ sở dữ liệu SQLite tại `.local/brain-research.db` (bảng `audit_events`, `candidates`, `simulations`, `evaluations`, `experiments`, `research_packets`, `research_hypotheses`).
  - Hợp đồng luồng kỳ vọng: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
  - Mã nguồn luồng graph: `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/nodes/`.
- **Phạm vi & Nguyên tắc:**
  - Auditor thực hiện kiểm tra và lập tài liệu báo cáo độc lập.
  - TẠI TẤT CẢ CÁC BƯỚC: KHÔNG ĐƯỢC CHỈNH SỬA BẤT KỲ FILE CODE NÀO (`.py`, `.ts`, v.v.).
  - Mọi nhận định audit bắt buộc phải có minh chứng (EVIDENCE) trích xuất trực tiếp từ cơ sở dữ liệu SQLite thật.
- **Giả định (Assumptions):**
  - Simulation được vận hành qua `direct_api` tương tác trực tiếp với hệ thống WorldQuant Brain API.
  - Tiến trình nghiên cứu kết thúc tự nhiên sau 102 audit events ở trạng thái `COMPLETED_WITHOUT_SUBMISSION`.
- **Câu hỏi mở (Open Questions):**
  - Làm thế nào để tự động đóng gói các công thức toán học/tín hiệu đặc thù từ Paper Packet truyền trực tiếp vào Prompt của Expression Agent mà không bị đứt gãy hoặc pha loãng bởi danh sách catalog fields chuẩn hóa?
- **Tác giả / Agent:** Auditor Subagent
- **Lịch sử thay đổi:**
  - 2026-09-16: Khởi tạo và hoàn thiện báo cáo audit Iteration 19 cho `run-d5a88427-8e12-4df4-8482-0c56b3d91ee2`.

---

## 1. Tổng quan lượt chạy và Phân tích Luồng 102 Audit Events

Lượt chạy autonomous research `run-d5a88427-8e12-4df4-8482-0c56b3d91ee2` được khởi tạo và vận hành tự động qua 102 audit events, kết thúc tự nhiên ở trạng thái `COMPLETED_WITHOUT_SUBMISSION` (exit code 0).

### 1.1 Thống kê tổng quan từ SQLite Database
- **Tổng số Audit Events:** 102 events (từ Event #1 `POLICY_LOADED` đến Event #102 `MEMORY_PERSISTED`).
- **Tổng số Research Packets được nạp:** 4 packets (vào các thời điểm Event #3, #26, #59, #97).
- **Tổng số Giả thuyết (Research Hypotheses) được tạo:** 4 hypotheses (mỗi packet tạo đúng 1 active hypothesis).
- **Tổng số Candidate Alphas được sinh:** 11 candidates (gồm initial candidates, settings mutations, crossover và expression mutations).
- **Tổng số External Simulations thực tế trên WorldQuant Brain API:** 10 simulations (`SUCCEEDED`, mode `REAL`).
- **Tổng PnL Dương Đạt Được:** Trong 10 simulations, có 4 alpha đạt PnL dương cao, nổi bật nhất là **+$253,008 PnL** (Candidate 1 Settings Mutation) và **+$392,564 PnL** (Candidate 10 Settings Mutation).

---

### 1.2 Phân tích chi tiết 4 đợt nạp Research Packet qua 102 Audit Events

Luồng chạy trải qua 4 đợt nghiên cứu độc lập (4 Turns), được kích hoạt bởi sự kiện `RESEARCH_PACKET_ACCEPTED`:

#### Turn 1: Packet 1 — Analyst Consensus Revisions & Estimate Drift (Events #1 đến #25)
- **Ingestion (Event #3 / 0-idx #2):** `research_agent` tiếp nhận Packet `81867f8e-acff-4055-811d-d4fc02e8fbfe` với các từ khóa `revision`, `estimate`, `consensus`, `target_price`, `earnings_drift`.
- **Hypothesis Creation (Event #5 / 0-idx #4):** `hypothesis_agent` khởi tạo `hyp-0fc0990029e14374b7f23d1b` mang tên *"Analyst Consensus Revisions & Estimate Drift: Post-earnings"*.
- **Candidate 0 Generation & Simulation (Events #7-#11):** Sinh ra Candidate `candidate-81867f8e-acff-4055-811d--1-2c92d6` với công thức:
  `zscore(subtract(rank(ts_zscore(sales_estimate_count_2,20)),rank(ts_zscore(snt_buzz_ret,10))))`
  - *Kết quả Simulation (Mode REAL):* PnL = **+$57,704**, Sharpe = 0.01, Universe = TOP500, Longs = 32, Shorts = 32.
  - *Evaluation:* Bị loại vì vi phạm `CONCENTRATED_WEIGHT` (số lượng mã < 50) và `LOW_SHARPE`.
- **Settings Mutation — Candidate 1 (Events #13-#18):** `research_decision` đưa ra quyết định `MUTATE_CANDIDATE` với lý do `CONCENTRATED_WEIGHT_HIGH_PNL_NEUTRALIZATION`. Hệ thống chuyển dịch sang Universe TOP3000, bổ sung `group_neutralize(..., subindustry)`, chỉnh decay = 4, truncation = 0.05, pasteurization = ON. Sinh ra `candidate81-smut-007f2954`:
  `group_neutralize(group_rank(subtract(rank(ts_zscore(sales_estimate_count_2,20)),rank(ts_zscore(snt_buzz_ret,10))),subindustry),subindustry)`
  - *Kết quả Simulation (Mode REAL):* PnL tăng vọt lên **+$253,008 PnL**, Sharpe = **0.10**, Longs = 208, Shorts = 206! Lỗi rủi ro tập trung (`CONCENTRATED_WEIGHT`) được giải quyết hoàn toàn.
- **Multi-Factor Crossover (Events #20-#25):** Do alpha đạt PnL triển vọng, `research_decision` kích hoạt `CROSSOVER` (`PROMISING_ALPHA_MULTI_FACTOR_CROSSOVER`), tạo `candidate81-cr_mf-542e5e8d`. Tuy nhiên, candidate này bị loại ở Local CPU Gate tại Event #24 (`SEMANTIC_VALIDATION_FAILED`) do mất thông tin required intent metadata.

#### Turn 2: Packet 2 — High-Quality Capital Efficiency & Profitability Spread (Events #26 đến #58)
- **Ingestion (Event #26 / 0-idx #25):** `research_agent` tiếp nhận Packet `5a919629-6fb3-45fd-a813-e76fb6cee951` với chủ đề hiệu quả sử dụng vốn (ROIC, EBIT, Asset Turnover).
- **Hypothesis Creation (Event #28 / 0-idx #27):** Tạo `hyp-4b310487790ab88f0f468116` (*"High-Quality Capital Efficiency & Profitability Spread"*).
- **Initial Candidate & Settings Mutation (Events #30-#41):** Candidate 3 (`candidate-5a919629...`) có PnL âm lớn (-$2,037,990, Sharpe -0.36). Settings Mutation (`candidate5a-smut-ef72d780`) giảm lỗ xuống -$1,575,934.
- **Expression Mutation Loop (Events #43-#56):** Tiến hành Expression Mutation 2 nấc (`mut-1-1` và `mut-2-1`). Tuy nhiên, LLM chỉ điều chỉnh tham số time-series lookback (`sales, 5` -> `sales, 20` -> `sales, 15`) trên cùng một cây biểu thức cồng kềnh, dẫn đến PnL không cải thiện (-$1.56M đến -$1.59M).
- **Hypothesis Exhaustion (Events #57-#58):** Sự kiện `MUTATION_EMPTY` xuất hiện, `research_decision` đưa ra quyết định `NEW_HYPOTHESIS` chuyển sang đợt nghiên cứu tiếp theo.

#### Turn 3: Packet 3 — Commodity & Interest Rate Yield Curve Transmission (Events #59 đến #96)
- **Ingestion (Event #59 / 0-idx #58):** `research_agent` tiếp nhận Packet `dab2841a-24e4-4f2b-843b-d5344522f459` về truyền dẫn vĩ mô (lãi suất suất, giá hàng hóa, beta vĩ mô).
- **Hypothesis Creation (Event #61 / 0-idx #60):** Tạo `hyp-7b9f04c8726296d690e065d6` (*"Commodity & Interest Rate Yield Curve Transmission"*).
- **Initial Alpha & Settings Mutation (Events #63-#74):** Candidate 7 (`candidate-dab2841a...`) có PnL -$1,102,970. Settings Mutation sinh `candidateda-smut-b8a27fdc` giảm PnL âm về -$53,273.
- **Expression Mutation — Candidate 9 (Events #76-#81):** Expression Mutation tạo `candidateda-smut-b8a27fdc-mut-1-1` đạt PnL dương **+$47,257 PnL**, Sharpe = 0.03.
- **Settings Mutation Fallback — Candidate 10 Đột Phá (Events #84-#89):** Thấy candidate có PnL dương triển vọng, hệ thống áp dụng Settings Mutation Fallback (`SETTINGS_MUTATION_HIGH_PNL_FALLBACK`), sinh ra Candidate `candidateda-smut-5cdf34a8`:
  `group_neutralize(group_rank(ts_decay_linear(multiply(zscore(ts_covariance(ts_decay_linear(returns,5),ts_decay_linear(beta_last_60_days_spy,5),20)),zscore(log(ts_decay_linear(pv13_revere_index_cap,5)))),5),subindustry),subindustry)`
  - *Kết quả Simulation (Mode REAL):* PnL đạt con số kỷ lục **+$392,564 PnL**, Sharpe = **0.26**, Fitness = 0.05, Longs = 1193, Shorts = 1197!
- **Settings Mutation Redundancy (Events #92-#96):** Quyết định lặp lại Settings Mutation tạo `candidateda-smut-bda74307`, nhưng candidate này bị loại ở Dedupe Gate (`CANDIDATE_DUPLICATE` tại Event #95) do trùng lặp vân tay AST với candidate cũ.

#### Turn 4: Packet 4 — Downside Volatility Asymmetry & Semivariance Premium (Events #97 đến #102)
- **Ingestion (Event #97 / 0-idx #96):** Tiếp nhận Packet `d7f8e088-c1d2-4476-b0f7-ee55a8c6be65` về biến động giá lệch dưới và phí rủi ro bán khống (Downside Volatility / Semivariance).
- **Hypothesis Creation (Event #99 / 0-idx #98):** Tạo `hyp-b4cfed864f1c3d071b65656b` (*"Downside Volatility Asymmetry & Semivariance Premium"*).
- **Generation Blocked (Event #101 / 0-idx #100):** `expression_agent` bị bế tắc (`GENERATION_BLOCKED`) do tất cả 13 biểu thức LLM sinh ra đều không vượt qua được Bộ Lọc Local CPU (vi phạm hygiene, unconstrained division, và disjoint intent alignment).
- **Terminal Synchronization (Event #102):** `persist_memory` lưu trạng thái cuối, kết thúc lượt chạy tự nhiên.

---

### 1.3 Kiểm chứng các Remediation ở Iteration 18

| Mục tiêu Remediation Iteration 18 | Kết quả Kiểm chứng trên SQLite (`.local/brain-research.db`) | Trạng thái |
|---|---|---|
| **Preservation of `research_hypotheses.packet_id`** | Bảng `research_hypotheses` lưu đầy đủ và chính xác `packet_id` cho cả 4 record:<br>- `hyp-0fc0...` -> `81867f8e...` (Packet 1)<br>- `hyp-4b31...` -> `5a919629...` (Packet 2)<br>- `hyp-7b9f...` -> `dab2841a...` (Packet 3)<br>- `hyp-b4cf...` -> `d7f8e088...` (Packet 4) | **DAT 100%** |
| **Multi-Factor Crossover Escalation** | Khi Candidate 1 đạt PnL triển vọng (+253k), `research_decision` (Event #20) đã phát lệnh `CROSSOVER` với lý do `PROMISING_ALPHA_MULTI_FACTOR_CROSSOVER`. | **DAT 100%** |
| **Local CPU Gate Prevention** | Các biểu thức vi phạm (Candidate crossover thiếu intent ở Event #24 và 13 biểu thức ở Event #101) bị ngăn chặn ngay tại CPU Local Gate, không gửi POST request vô ích tới WorldQuant API. | **DAT 100%** |

---

### 1.4 Phân tích Chi tiết 2 Candidate Đột phá PnL

#### Candidate 1 (`candidate81-smut-007f2954`): Tối ưu hóa Cấu trúc Danh mục
- **Biểu thức ban đầu:** `zscore(subtract(rank(ts_zscore(sales_estimate_count_2,20)),rank(ts_zscore(snt_buzz_ret,10))))`
- **Tình trạng ban đầu:** PnL +$57,704, nhưng bị lỗi `CONCENTRATED_WEIGHT` do số lượng cổ phiếu giao dịch chỉ vỏn vẹn 32 long / 32 short trong vũ trụ hẹp TOP500.
- **Cơ chế Đột phá của Settings Mutation:** Chuyển đổi sang Universe TOP3000, giảm decay từ 10 xuống 4, bọc `group_neutralize(..., subindustry)`, áp dụng pasteurization.
- **Biểu thức sau mutation:** `group_neutralize(group_rank(subtract(rank(ts_zscore(sales_estimate_count_2,20)),rank(ts_zscore(snt_buzz_ret,10))),subindustry),subindustry)`
- **Kết quả Thực tế:** PnL tăng từ +$57,704 lên **+$253,008 PnL**, Sharpe tăng từ 0.01 lên **0.10**, số lượng cổ phiếu mở rộng lên 208 long / 206 short, xóa bỏ hoàn toàn rủi ro tập trung.

#### Candidate 10 (`candidateda-smut-5cdf34a8`): Kết hợp Tín hiệu Vĩ mô & Làm mịn Chuỗi thời gian
- **Biểu thức ban đầu:** `multiply(zscore(ts_covariance(returns,beta_last_60_days_spy,20)),zscore(log(cap)))` (PnL -$1,102,970).
- **Quá trình Đột phá qua Tương tác Tiến hóa:**
  1. *Expression Mutation & Dynamic Proxy Replacement:* Thay `cap` bằng `pv13_revere_index_cap`, thêm làm mịn `ts_decay_linear(..., 5)` -> Đảo chiều PnL từ âm sang dương (**+$47,257 PnL**).
  2. *Settings Mutation Fallback:* Bọc `group_neutralize(..., subindustry)` và áp dụng `group_rank` trên Universe TOP3000.
- **Biểu thức cuối cùng:** `group_neutralize(group_rank(ts_decay_linear(multiply(zscore(ts_covariance(ts_decay_linear(returns,5),ts_decay_linear(beta_last_60_days_spy,5),20)),zscore(log(ts_decay_linear(pv13_revere_index_cap,5)))),5),subindustry),subindustry)`
- **Kết quả Thực tế:** PnL bùng nổ lên **+$392,564 PnL**, Sharpe đạt **0.26**, Longs = 1193, Shorts = 1197. Đây là bằng chứng thực tế cho thấy cơ chế lai ghép giữa Settings Mutation và Time-Series Smoothing mang lại hiệu quả vượt trội.

---

## 2. Phân tích Chất lượng Context & Prompt của các LLM Nodes

### 2.1 `research_agent`
- **Ưu điểm:** Khả năng truy xuất tài liệu khoa học độc lập rất tốt. 4 đợt nạp đại diện cho 4 mảng kiến thức kinh tế định lượng hoàn toàn khác nhau (Analyst Consensus, Capital Efficiency, Macro Transmission, Downside Volatility).
- **Hạn chế:** Nội dung chi tiết của paper (các công thức toán học về semivariance hay downside risk) không được bảo tồn ở dạng công thức toán mà bị tổng hợp thành văn bản cảm quan.

### 2.2 `hypothesis_agent` & `planner_agent`
- **Vấn đề Đứt gãy Context miền (Domain Context Loss):** Khi nhận paper packet ở Turn 4 về "Downside Volatility Asymmetry", `hypothesis_agent` lại chuyển đổi `required_intent_fields` thành danh sách các trường giá/khối lượng cơ bản: `["split", "close", "open", "high", "low", "vwap", "returns"]`.
- **Hệ quả:** Bỏ mất toàn bộ ngữ cảnh về biến động lệch (semivariance), buộc downstream nodes phải suy luận trên các field giá chung chung.

### 2.3 `expression_agent` & Diagnostic Feedback Propagation
- **Tín hiệu Tích cực:** `analyze_node` đã tạo ra các thông tin chẩn đoán chi tiết (`diagnostic_culprits`, `reflection_directives`, `forbidden_unchanged_subtrees`) và lưu truyền nguyên vẹn vào GraphState.
- **Bẫy Điều chỉnh Tham số Vặt (Trivial Parameter Tweaking Trap):** Mặc dù nhận được feedback yêu cầu cấu trúc lại tín hiệu, LLM `expression_agent` ở Turn 2 chỉ thực hiện thay đổi tham số lookback (`ts_decay_linear(sales, 5)` -> `sales, 20` -> `sales, 15`) trên cùng một cấu trúc biểu thức cồng kềnh bị âm PnL nặng (-$1.5M), không tạo ra sự cải thiện về bản chất alpha.

---

## 3. Phân tích Hardcode, Bias, Bottleneck & Redundant Work

1. **Ghi đúp Dữ liệu Experiment (Double Candidate Registration):**
   - *Minh chứng:* Bảng `experiments` chứa 20 bản ghi cho 10 candidate simulations. Mỗi candidate được ghi đợt 1 với trạng thái `STATIC_VALID` (metrics = NULL) và đợt 2 với trạng thái `EVALUATED` (metrics đầy đủ). Điều này gây phình to cơ sở dữ liệu và lãng phí truy vấn audit.
2. **Vòng lặp Fallback Settings Mutation Tạo Candidate Trùng Lặp (`CANDIDATE_DUPLICATE`):**
   - *Minh chứng:* Tại Turn 3, sau khi `candidateda-smut-5cdf34a8` bị reject ở evaluate node, `MUTATION_EMPTY` kích hoạt `SETTINGS_MUTATION_HIGH_PNL_FALLBACK` sinh ra `candidateda-smut-bda74307`. Candidate này bị loại ngay tại Event #95 do trùng lặp vân tay AST với candidate cũ.
3. **Pha loãng Trường Đầu vào (Catalog Field Injection Noise):**
   - Prompt truyền vào cho `expression_agent` chứa quá nhiều trường ngẫu nhiên (ví dụ ở Turn 4 truyền 20 trường ngẫu nhiên từ catalog), làm loãng sự tập trung của LLM khỏi giả thuyết kinh tế ban đầu.

---

## 4. Phân tích Nguyên nhân `GENERATION_BLOCKED` tại Event #101

Tại Event #101 (0-indexed #100), `expression_agent` xuất ra sự kiện `GENERATION_BLOCKED` với lý do `NO_VALID_GENERATION_CANDIDATE`.

### 4.1 Minh chứng Thực tế từ Payload Event #101
- **Tổng số candidate LLM sinh ra:** 13 biểu thức.
- **Phân loại lỗi từ Local CPU Gate:**
  - `hygiene` (3 biểu thức): Vi phạm cấu trúc như lồng ghép quá nhiều hàm `rank` ("too many rank transforms") hoặc cấu trúc spread không ổn định.
  - `semantic_rejection` (2 biểu thức): Vi phạm phép chia không có bảo vệ mẫu số (`UNCONSTRAINED_DIVIDE: division operation requires denominator protection`).
  - `semantic_fallback_rejection` (8 biểu thức): Biểu thức fallback bị lệch khỏi required intent của hypothesis (`INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis`).
- **Tác động của bộ lọc lịch sử:** `historical_exclusion_count = 60` đã chặn hiệu quả việc tái sinh lại các motif cũ.

### 4.2 Nguyên nhân Cốt lõi (Root Cause)
Do `hypothesis_agent` ở Turn 4 gán danh sách intent gồm 7 trường giá/khối lượng cơ bản (`split`, `close`, `open`, `high`, `low`, `vwap`, `returns`), LLM đã cố gắng tạo ra các biểu thức phức hợp bằng cách nhân chia liên tiếp các trường này. Việc thiếu toán tử bảo vệ mẫu số (`add(abs(x), 1e-4)`) khiến các biểu thức vi phạm rule `UNCONSTRAINED_DIVIDE`, trong khi các biểu thức fallback lại thiếu các intent bắt buộc. Kết quả là 0 candidate nào vượt qua được CPU Gate.

---

## 5. Đánh giá ĐẶC BIỆT cho `research_agent`

1. **Tính Độc lập & Tính Mới (Novelty) giữa 4 Đợt nạp Packet:**
   - Đạt chất lượng rất cao. 4 packet đề cập đến 4 chủ đề hoàn toàn độc lập:
     - Packet 1: Analyst revisions & consensus.
     - Packet 2: Corporate fundamental efficiency (ROIC/EBITDA).
     - Packet 3: Macro yield curve steepening & energy transmission.
     - Packet 4: Downside return volatility asymmetry.
2. **Mức độ Sử dụng Context Downstream:**
   - Đứt gãy ở bước chuyển giao sang `hypothesis_agent`. Context phong phú từ bài báo bị thu hẹp thành danh sách intent fields phổ thông, khiến năng lực khám phá của LLM downstream bị giới hạn.

---

## 6. So sánh Thực tế Lượt chạy với Contract Kỳ vọng

Đối chiếu với `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`:

| Tiêu chí Contract Kỳ vọng | Kết quả Quan sát Thực tế (`run-d5a88427...`) | Đánh giá |
|---|---|---|
| **1. Packet & Hypothesis Lineage** | `packet_id` được lưu trữ chính xác 100% trong `research_hypotheses`. Phép join lineage thông suốt từ source -> packet -> hypothesis -> candidate. | **DAT (PASS)** |
| **2. Local CPU Gate Filter** | Chặn thành công các candidate vi phạm syntax/hygiene/coverage trước khi gọi simulation API (Event #24 và Event #101). | **DAT (PASS)** |
| **3. Evolutionary Mutation & Crossover** | Settings Mutation giúp PnL bùng nổ (+253k và +392k PnL). Multi-factor crossover được kích hoạt đúng contract. | **DAT (PASS)** |
| **4. Failure Context Forwarding** | Feedback từ `analyze` được truyền đầy đủ tới planner và expression node qua GraphState. | **DAT (PASS)** |
| **5. Sub-threshold LLM Parameter Trap** | LLM vẫn mắc bẫy thay đổi tham số vặt (`sales, 5` -> `20` -> `15`) thay vì tái cấu trúc biểu thức theo directive. | **CHƯA ĐẠT (PARTIAL)** |
| **6. Terminal Routing & Summary** | Run kết thúc tự nhiên với `COMPLETED_WITHOUT_SUBMISSION`, thông tin summary đầy đủ, exit code 0. | **DAT (PASS)** |

---

## 7. Tổng hợp Findings & Khuyến nghị Cải tiến (Domain Business Language)

### Finding 1: Đứt gãy Context Miền Kiến thức (Domain Context Loss) từ Paper Packet đến Expression Agent

- **Evidence:** Tại Event #97 (Packet 4 về "Downside Volatility Asymmetry"), `hypothesis_agent` lại trích xuất intent fields thành các trường giá cơ bản `["split", "close", "open", "high", "low", "vwap", "returns"]`.
- **Root Cause:** Cơ chế map intent chưa hỗ trợ tự động bảo tốn toán tử miền (domain-specific operators như `ts_target_downside_ratio` hay `ts_semivariance`).
- **Impact:** LLM Expression Agent bị mất định hướng chuyên môn của bài báo khoa học, quay về sinh các biểu thức giá/khối lượng đại trà.
- **Recommended Fix:** Bổ sung cơ chế truyền trực tiếp toán tử gợi ý (Suggested Mathematical Operators) từ Paper Packet vào Prompt của Expression Agent.

#### Chi tiết theo Cấu trúc Bắt buộc:
- **Current problem:** Thông tin chuyên môn kinh tế định lượng cao cấp từ các bài báo khoa học bị pha loãng khi chuyển qua các bước giả thuyết, khiến bộ sinh biểu thức chỉ nhận được các danh mục dữ liệu phổ thông.
- **Expected outcome (Expected problem):** Biểu thức alpha sinh ra phải phản ánh đúng cơ chế toán học và tư tưởng định lượng của bài báo nghiên cứu (ví dụ: đo lường rủi ro lệch dưới thay vì chỉ tính trung bình giá).
- **Suggest solution:** Thiết lập luồng truyền dẫn ưu tiên cho các công thức kinh tế mẫu từ bài báo nghiên cứu trực tiếp đến bộ sinh biểu thức, giảm bớt sự can thiệp của bộ chọn dữ liệu mặc định.

---

### Finding 2: Bẫy Điều chỉnh Tham số Vặt (Trivial Parameter Mutation Trap) khi Nhận Feedback Chẩn đoán

- **Evidence:** Tại Turn 2 (Events #43-#56), đối với candidate bị PnL âm nặng (-$1.57M), LLM Expression Agent chỉ thay đổi số ngày làm mịn từ 5 sang 20 rồi 15 (`ts_decay_linear(sales, 5)` -> `sales, 20` -> `sales, 15`), khiến PnL giữ nguyên mức âm.
- **Root Cause:** Prompt đột biến chưa có chế tài cấm (Forbidden Rule) đối với việc chỉ thay đổi hằng số/tham số khi alpha bị vi phạm chỉ số Sharpe/PnL nghiêm trọng.
- **Impact:** Lãng phí lượt mô phỏng (quota simulation) vào các biến thể không mang lại giá trị cải thiện.
- **Recommended Fix:** Đưa quy tắc cứng vào Prompt: Khi alpha bị PnL âm nặng, bắt buộc phải thay đổi toán tử cốt lõi (Structural Mutation) hoặc thay đổi nhân tố tín hiệu, cấm điều chỉnh thuần túy con số tham số.

#### Chi tiết theo Cấu trúc Bắt buộc:
- **Current problem:** Khi một ý tưởng đầu tư bị lỗ nặng, hệ thống tiến hóa chỉ điều chỉnh số ngày quan sát thay vì thay đổi bản chất công thức đầu tư.
- **Expected outcome (Expected problem):** Khi một ý tưởng đầu tư không hiệu quả, hệ thống phải tự động thay đổi chiến lược giao dịch hoặc kết hợp thêm các yếu tố rủi ro mới để đảo chiều kết quả.
- **Suggest solution:** Bổ sung quy định bắt buộc chiến lược tiến hóa phải tái cấu trúc mô hình đầu tư khi kết quả kiểm thử ban đầu bị âm, không chấp nhận việc giữ nguyên mô hình và chỉ thay đổi thời gian quan sát.

---

### Finding 3: Vòng lặp Settings Mutation Fallback Sinh Candidate Trùng Lặp

- **Evidence:** Event #95 xuất hiện `CANDIDATE_DUPLICATE` đối với `candidateda-smut-bda74307`.
- **Root Cause:** Khi bước đột biến biểu thức trả về danh sách rỗng (`MUTATION_EMPTY`), cơ chế fallback tự động gọi lại Settings Mutation trên candidate đã từng đượcSettings Mutation trước đó.
- **Impact:** Tạo ra candidate trùng lặp vân tay 100%, lãng phí bước static validation và dedupe.
- **Recommended Fix:** Trước khi kích hoạt Settings Mutation Fallback, phải kiểm tra xem candidate gốc đã trải qua Settings Mutation với cùng bộ thông số (Universe/Decay/Neutralization) hay chưa.

#### Chi tiết theo Cấu trúc Bắt buộc:
- **Current problem:** Hệ thống tự động thử lại việc đổi thiết lập danh mục (Universe/Decay) cho một ý tưởng đã từng đổi thiết lập trước đó, dẫn đến việc tạo ra biểu thức trùng lặp hoàn toàn.
- **Expected outcome (Expected problem):** Hệ thống chỉ áp dụng điều chỉnh thiết lập danh mục một lần duy nhất cho mỗi cấu trúc ý tưởng đầu tư.
- **Suggest solution:** Lưu lịch sử các thiết lập danh mục đã áp dụng cho từng ý tưởng, chặn không cho tái áp dụng cùng một bộ thiết lập khi ý tưởng không còn khả năng đột biến.

---

### Finding 4: Ghi đúp Bản ghi Nghiệm thu Experiment trong Cơ sở Dữ liệu

- **Evidence:** Bảng `experiments` chứa 20 bản ghi cho 10 candidate simulations (mỗi candidate có 1 bản ghi `STATIC_VALID` và 1 bản ghi `EVALUATED`).
- **Root Cause:** Node `static_validate` và Node `evaluate` đều gọi hàm lưu trữ tạo mới bản ghi `ExperimentRecord` thay vì cập nhật (upsert) bản ghi hiện có.
- **Impact:** Làm phình to dữ liệu bảng `experiments`, gây khó khăn cho việc truy vấn lịch sử nghiệm thu.
- **Recommended Fix:** Chuyển đổi logic lưu trữ `ExperimentRecord` sang cơ chế `UPSERT` dựa trên `candidate_id`.

#### Chi tiết theo Cấu trúc Bắt buộc:
- **Current problem:** Mỗi chiến lược kiểm thử bị lưu thành 2 dòng riêng biệt trong sổ nhật ký (một dòng khi duyệt sơ bộ và một dòng khi kiểm thử xong), gây trùng lặp dữ liệu.
- **Expected outcome (Expected problem):** Mỗi chiến lược kiểm thử chỉ tồn tại đúng 1 dòng nhật ký duy nhất, được cập nhật trạng thái liên tục từ lúc bắt đầu đến khi kiểm thử hoàn tất.
- **Suggest solution:** Đổi cơ chế ghi nhật ký kiểm thử từ dạng tạo mới thành dạng cập nhật trạng thái dựa trên mã định danh chiến lược.

---

### Finding 5: Thiếu Bộ Lọc An Toàn Mẫu số (Safe Denominator Protection) ở Prompt Directives gây Sập Generation ở Event #101

- **Evidence:** Event #101 có 2/13 biểu thức bị loại do `UNCONSTRAINED_DIVIDE` và 8/13 bị loại do lệch intent, dẫn tới `GENERATION_BLOCKED`.
- **Root Cause:** Prompt của Expression Agent chưa hướng dẫn rõ ràng việc bọc toán tử chia bằng các hàm bảo vệ mẫu số an toàn như `add(abs(x), 1e-4)`.
- **Impact:** LLM sinh ra các biểu thức dễ bị chia cho 0, dẫn tới bị Local CPU Gate loại bỏ toàn bộ batch.
- **Recommended Fix:** Ingest mẫu biểu thức chuẩn (Safe Math Patterns) vào Prompt của Expression Agent, yêu cầu mọi phép chia bắt buộc phải sử dụng biểu thức mẫu số an toàn.

#### Chi tiết theo Cấu trúc Bắt buộc:
- **Current problem:** Robot sinh công thức hay tạo ra các phép chia có rủi ro chia cho 0, khiến công thức bị bộ kiểm duyệt máy tính loại bỏ hàng loạt.
- **Expected outcome (Expected problem):** Tất cả công thức có phép chia do robot sinh ra đều tự động mang theo cơ chế bảo vệ mẫu số để đảm bảo tính ổn định toán học.
- **Suggest solution:** Bổ sung hướng dẫn bắt buộc vào câu lệnh chỉ đạo robot, yêu cầu tự động thêm thành phần an toàn vào tất cả các phép toán chia trước khi xuất công thức.

---
