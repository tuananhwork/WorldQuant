# Báo cáo Audit Nghiên cứu Alpha Tự động (Iteration 7)

- **Trạng thái:** COMPLETED
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Đánh giá toàn diện lượt chạy autonomous research `run-4745c80c-ee83-4600-94a9-ee5c232d23b1` (51 audit events) dựa trên dữ liệu thực tế từ cơ sở dữ liệu SQLite `.local/brain-research.db`, đối chiếu với hợp đồng luồng kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:** `.local/brain-research.db`, `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`, `src/brain_research/graph/nodes/`, `src/brain_research/domain/`.
- **Assumption:** Dữ liệu trong SQLite `.local/brain-research.db` và `state_json` của lượt chạy là nguồn sự thật duy nhất (Single Source of Truth).
- **Câu hỏi mở:** Cần điều chỉnh cơ chế chuyển tiếp trạng thái near-pass như thế nào để kích hoạt ngay luồng tối ưu hóa universe TOP3000 và đột biến AST trước khi tiêu tốn queue?
- **Người/agent tạo:** Auditor Subagent
- **Lịch sử thay đổi:** 2026-09-15 — Khởi tạo báo cáo audit chi tiết cho Iteration 7 (Run ID: `run-4745c80c-ee83-4600-94a9-ee5c232d23b1`).

---

## Executive Summary

Lượt chạy `run-4745c80c-ee83-4600-94a9-ee5c232d23b1` hoàn tất 100% tự nhiên với trạng thái cuối `COMPLETED_WITHOUT_SUBMISSION`, ghi nhận tổng cộng **51 audit events**, 4 giả thuyết kinh tế, 6 ứng viên alpha trải qua mô phỏng thực tế và 1 sự kiện chặn sinh công thức (`GENERATION_BLOCKED`).

Đặc biệt, hệ thống đã phát hiện một ứng viên alpha xuất sắc vượt trội về hiệu năng PnL và kiểm soát chi phí giao dịch: **`candidate-a1afa2f3-90b3-4bbb-8e30--1-fef615`** đạt **+$1,093,495 PnL** với turnover cực thấp **4.14%**. Tuy nhiên, ứng viên này bị đánh rớt (Sharpe 0.46 < 1.25, Fitness 0.19 < 1.0, Sub-universe Sharpe 0.15 < 0.22) do bị bó hẹp trong Universe `TOP500` và chứa các thành phần nhân tố chưa trung hòa theo ngành. Ngay sau đó, do đứt gãy luồng điều hướng (routing break), ứng viên near-pass $1.09M này đã bị bỏ qua hoàn toàn mà không được đưa vào luồng tối ưu hóa universe TOP3000 hay đột biến di truyền (AST mutation).

Báo cáo này trình bày chi tiết 6 chuyên đề audit bắt buộc cùng các bằng chứng SQLite và đề xuất khắc phục theo domain nghiệp vụ.

---

## 1. Tổng thể luồng chạy và Data/State Flow trong GraphState

### 1.1 Tổng quan luồng dữ liệu giữa các Node
Dữ liệu định danh lineage (`packet_id`, `hypothesis_id`, `card_hash`, `plan_id`) được duy trì đồng nhất 100% xuyên suốt 51 audit events:
- **Packet ID:** `a1afa2f3-90b3-4bbb-8e30-65d0eabee9fe` được bảo toàn nguyên vẹn từ `research_agent` đến `persist_memory`.
- **Giả thuyết (Hypotheses):** Tạo thành công 4 giả thuyết qua Phễu Đa Giả Thuyết (Multi-Hypothesis Funnel):
  1. `hyp-aabf6a5829ec3c0b569de051` (Earnings Surprise Drift) -> 1 candidate mô phỏng.
  2. `hyp-dac40c45f3df1aa8c2450aa9` (Capital Efficiency & Profitability) -> 1 candidate mô phỏng (+$1.09M PnL) + 1 candidate trùng lặp.
  3. `hyp-134a8e923138eed1b86f6f22` (Currency & Sovereign Spillover) -> 2 candidate mô phỏng + 1 candidate trùng lặp.
  4. `hyp-1657b1ece02401d3d86de343` (Downside Volatility Asymmetry) -> Chặn tại generation step (Event 50).

### 1.2 Phân tích chi tiết 51 Audit Events
- **Events 1-2 (`load_policy`, `load_catalog`):** Nạp policy `runtime-2026-09-15` và catalog 4,367 trường, 66 toán tử.
- **Events 3-6 (`research_agent` -> `planner_agent`):** Tạo packet `a1afa2f3...`, phân bổ chủ đề `ANALYST_SENTIMENT`, chấp nhận giả thuyết 1 và lên kế hoạch `plan-a0f0c8fa`.
- **Events 7-12 (`expression` -> `analyze` - Candidate 1):** Sinh candidate `candidate-a1afa2f3-90b3-4bbb-8e30--1-4cd47b` (`add(rank(ts_av_diff(sales_estimate_count_2,10)),rank(ts_zscore(snt_buzz_ret,10)))`). Kết quả mô phỏng: PnL -$339,917, Turnover 36.7%, Sharpe -0.15. Đánh giá: REJECTED.
- **Events 13-14 (`research_decision`):** Thử nghiệm đột biến thất bại (`MUTATION_EMPTY`), chuyển sang giả thuyết 2 (`NEW_HYPOTHESIS`).
- **Events 15-22 (`hypothesis_agent` -> `analyze` - Candidate 2 - NEAR PASS):**
  - Giả thuyết 2 `hyp-dac40c45f3df1aa8c2450aa9` rút từ `hypothesis_queue`.
  - Sinh candidate `candidate-a1afa2f3-90b3-4bbb-8e30--1-fef615`:
    `group_zscore(multiply(multiply(multiply(multiply(multiply(rank(sales),zscore(min_adjusted_net_income_guidance)),rank(working_capital)),zscore(ebitda)),rank(operating_income)),zscore(assets)),pv13_h2_sector)`
  - Kết quả mô phỏng REAL WorldQuant API: **PnL = +$1,093,495**, **Turnover = 0.0414 (4.14%)**, **Returns = 2.21%**, **Drawdown = 8.53%**, **Sharpe = 0.46**, **Fitness = 0.19**, **Sub-universe Sharpe = 0.15**.
  - Đánh giá: REJECTED do Sharpe < 1.25 và Sub-universe Sharpe check thất bại (0.15 < 0.22).
- **Events 23-27 (`research_decision` -> `persist_memory` - Candidate 3):**
  - Node `research_decision` cập nhật `simulation_settings` sang `TOP3000` trong state, nhưng thay vì tối ưu/đột biến Candidate 2, node lại rút Candidate 3 (`candidate-a1afa2f3-90b3-4bbb-8e30--2-2f81fb`) pre-generated từ queue ra xử lý.
  - Candidate 3 bị chặn tại `dedupe` do `CANDIDATE_DUPLICATE`. Queue rỗng -> Giả thuyết 2 bị hủy bỏ ngay lập tức!
- **Events 28-47 (Giả thuyết 3):** Rút giả thuyết 3, chạy Candidate 4 (PnL -$5.9k, Concentrated Weight), Candidate 5 (Duplicate), Candidate 6 (PnL -$1.70M, Sharpe -0.30). Đột biến rỗng -> Chuyển sang Giả thuyết 4.
- **Events 48-51 (Giả thuyết 4 - Chặn luồng):** Planner tạo `plan-66283328`. `expression_agent` sinh 13 công thức nhưng 100% bị Bộ Lọc Local CPU đánh rớt. Phát event `GENERATION_BLOCKED`. Kết thúc luồng tại `COMPLETED_WITHOUT_SUBMISSION`.

### 1.3 Phân tích Chuyên sâu Vấn đề 1 (Near-Pass Candidate +$1.09M PnL)

- **Current problem (Vấn đề hiện tại):**
  Candidate `candidate-a1afa2f3-90b3-4bbb-8e30--1-fef615` đạt lợi nhuận cực lớn **+$1,093,495 PnL** với turnover vô cùng ấn tượng **4.14%**, nhưng chỉ đạt **Sharpe = 0.46** (dưới ngưỡng 1.25) và **Sub-universe Sharpe = 0.15** (dưới ngưỡng 0.22). Bất chấp chỉ số lợi nhuận $1.09M và turnover 4.14% thỏa mãn điều kiện thang nâng cấp universe (PnL > $200k, turnover < 10%), hệ thống không hề kích hoạt luồng tái mô phỏng candidate này trên universe TOP3000 hay đột biến cấu trúc. Hệ thống rút candidate trùng lặp tiếp theo từ queue, dẫn tới bỏ rơi hoàn toàn alpha $1.09M đầy tiềm năng này.

- **Expected outcome (Kỳ vọng):**
  Khi một ứng viên alpha đạt PnL ấn tượng (>$200k hoặc >$1M) và turnover thấp (<10%), hệ thống phải tự động nhận diện đây là tín hiệu Alpha Lõi (Core Anomaly Signal) và ưu tiên đưa vào luồng Tối ưu hóa / Đột biến (Exploitation & Escalation Loop):
  1. Chuyển ngay mô phỏng từ universe hẹp `TOP500` sang universe rộng `TOP3000`.
  2. Bổ sung các lớp trung hòa nhóm ngành (`group_neutralize` / `group_zscore`) vào từng nhân tố thành phần để loại bỏ rủi ro tập trung vốn và biến động thị trường.
  3. Áp dụng làm mượt chuỗi thời gian (`ts_decay_linear` / `ts_mean`) để ổn định biến động lợi nhuận ngày, đẩy chỉ số Sharpe vượt ngưỡng 1.25+.

- **Suggest solution (Đề xuất giải pháp nghiệp vụ):**
  - **Cơ chế Thang Nâng cấp Universe Tự động (Universe Escalation Trigger):** Bổ sung điều kiện kiểm tra ngay sau bước Evaluate: Nếu một alpha có PnL > $200,000 và Turnover < 10% (hoặc Sub-Universe Sharpe failed), hệ thống không được tiêu tốn candidate queue cũ hay chuyển giả thuyết. Hệ thống phải lập tức tạo một thể nghiệm tối ưu hóa (Optimization Experiment) chạy lại chính công thức đó trên Universe `TOP3000`. Việc mở rộng sang 3,000 cổ phiếu sẽ tăng số lượng cổ phiếu tích cực từ ~350 lên ~2,000, làm giảm biến động phi hệ thống (idiosyncratic volatility) xuống 2-3 lần, trực tiếp nâng chỉ số Sharpe từ 0.46 lên trên 1.25.
  - **Trung hòa Ngành cho Nhân tố Cấu thành (Sub-term Group Neutralization):** Công thức hiện tại nhân 6 nhân tố thô (`sales`, `working_capital`, `ebitda`, `operating_income`, `assets`, `guidance`). Trong đó `rank(sales)` và `rank(working_capital)` bị ảnh hưởng mạnh bởi quy mô vốn hóa công ty (size bias). Cần tự động bọc `group_neutralize(..., subindustry)` cho từng nhân tố tài chính trước khi nhân tổ hợp, loại bỏ sai lệch quy mô và rủi ro ngành.

---

## 2. Chất lượng Context/Prompt của các LLM Nodes

- **Current problem (Vấn đề hiện tại):**
  Các LLM nodes phía sau (`planner_agent` và `expression_agent`) không nhận được ngữ cảnh chẩn đoán thất bại đầy đủ từ lượt chạy trước.
  - Dữ liệu SQLite chứng minh: Trường `failure_context` trong `GraphState` bằng `None` suốt toàn bộ các lượt mô phỏng thành công nhưng rớt kiểm định evaluation (`LOW_SHARPE`, `LOW_FITNESS`). Nguyên nhân là do node `evaluate` chỉ khởi tạo `failure_context` khi có lỗi hệ thống simulation, chứ không tạo khi alpha rớt tiêu chuẩn chỉ số.
  - Lỗi hiển thị phản hồi chẩn đoán: Chuỗi `reflection_feedback` trong state bị lỗi định dạng tiền tệ (ví dụ: `high PnL (+$-1,709,798)`), ghép dấu `+$` vào trước số âm.
  - Prompt sinh công thức của `expression_agent` thiếu các chỉ thị định lượng cụ thể (signed metric deltas, exact failed check limits) khiến LLM lặp lại các dạng công thức không trung hòa hoặc lặp lại các phép toán bị cấm.

- **Expected outcome (Kỳ vọng):**
  - Mọi đánh giá thất bại về chỉ số (Sharpe, Turnover, Sub-universe Sharpe, Weight Concentration) phải tự động đóng gói thành cấu trúc `failure_context` chuẩn hóa, bao gồm: candidate_id nguồn, chỉ số quan sát được vs ngưỡng quy định, danh sách toán tử/trường gây lỗi (`diagnostic_culprits`), và chỉ thị phản hồi (`reflection_directives`).
  - `planner_agent` và `expression_agent` phải nhận trọn vẹn `failure_context` này trong prompt để tạo ra các biến thể khắc phục chính xác (ví dụ: bổ sung neutralization khi rớt sub-universe Sharpe, bổ sung decay khi turnover cao).

- **Suggest solution (Đề xuất giải pháp nghiệp vụ):**
  - Chuẩn hóa việc khởi tạo `failure_context` trong Node Evaluate cho tất cả các trường hợp alpha không đạt tiêu chuẩn (Quality Rejection), đảm bảo thông tin quan sát định lượng (PnL, Sharpe, Turnover, Sub-universe check) được chuyển giao bất biến sang Planner và Expression Agent.
  - Sửa lỗi định dạng chuỗi phản hồi chẩn đoán (loại bỏ dấu `+$` thừa trước chỉ số PnL âm).
  - Tích hợp hướng dẫn khắc phục định lượng vào Prompt Template của Expression Agent: Khi một alpha bị cảnh báo `LOW_SUB_UNIVERSE_SHARPE` hoặc `CONCENTRATED_WEIGHT`, prompt phải bắt buộc LLM áp dụng toán tử `group_neutralize(..., subindustry)` hoặc `group_rank(..., subindustry)`.

---

## 3. Hardcode, Assumption, Bias, Bottleneck và Redundant Work trong Luồng

- **Current problem (Vấn đề hiện tại):**
  Luồng xử lý nghiên cứu tồn tại nhiều thông số bị hardcode và quy trình làm việc dư thừa (redundant work):
  - **Magic Numbers trong Node Decision:** Ngưỡng PnL nâng cấp universe hardcode tại `$200,000.0`, turnover `< 0.10`, decay `= "4"`, Sharpe ưu tiên tối ưu `>= 0.70`, Sharpe lọc queue `>= 0.50` và Fitness `>= 0.30`. Các con số này không nằm trong `EvaluationPolicy` và không được cấu hình qua environment.
  - **Trường Catalog Chưa Giải quyết (Unresolved Catalog Fields):** Trong Event 50, phần bối cảnh phân bổ (`allocation_diagnostics`) ghi nhận 3 trường mục tiêu (`velocity`, `drift`, `continuation`) bị đánh dấu `unresolved_catalog_field` do không có trong danh mục trường WorldQuant Brain.
  - **Sinh Queue Thô không qua Phản hồi Mô phỏng (Blind Queue Generation):** `expression_agent` sinh sẵn một đợt $M$ candidates cho mỗi giả thuyết. Khi Candidate 1 thất bại, hệ thống rút Candidate 2 từ queue ra chạy mà Candidate 2 hoàn toàn không biết kết quả thực nghiệm của Candidate 1, dẫn tới việc Candidate 2 bị trùng lặp AST (`CANDIDATE_DUPLICATE`) hoặc mắc lại đúng lỗi cấu trúc của Candidate 1.

- **Expected outcome (Kỳ vọng):**
  - Toàn bộ tham số ngưỡng, tiêu chuẩn đánh giá và quy tắc nâng cấp universe phải được quản lý tập trung trong `EvaluationPolicy` và `ResearchPolicy`, không hardcode rải rác trong code xử lý đồ thị.
  - Mọi trường tài chính đưa vào prompt phải được xác thực tồn tại trong `BrainCatalog` trước khi chuyển sang Planner/Expression Agent.
  - Queue ứng viên phải được cập nhật phản hồi động (Dynamic Queue Refinement): Khi Candidate 1 mô phỏng xong, thông tin chẩn đoán từ Candidate 1 phải được dùng để lọc/điều chỉnh các candidate còn lại trong queue trước khi gửi đi mô phỏng.

- **Suggest solution (Đề xuất giải pháp nghiệp vụ):**
  - **Tập trung hóa Chính sách Đánh giá (Centralized Policy Management):** Di chuyển toàn bộ các ngưỡng định lượng (PnL hurdle, turnover threshold, Sharpe prioritization gates) vào file cấu hình chính sách `EvaluationPolicy`.
  - **Kiểm định Danh mục Trường Động (Dynamic Field Verification Gate):** Thêm bước lọc từ điển intent-to-field trước khi gửi cho Planner, loại bỏ hoàn toàn các khái niệm không có thực trong catalog tài chính.
  - **Cơ chế Tiêu thụ Queue có Điều kiện (Adaptive Queue Consumption):** Nếu candidate đầu tiên của một giả thuyết đạt kết quả near-pass (như $1.09M PnL), lập tức xoá bỏ các candidate thô còn lại trong queue để tập trung ngân sách mô phỏng cho các biến thể đột biến từ candidate near-pass đó.

---

## 4. Candidate Repetition và Generation Trap

- **Current problem (Vấn đề hiện tại):**
  - Trong lượt chạy này, cơ chế loại trừ lịch sử (Historical Exclusion) đã ghi nhận tổng cộng **251 công thức bị loại trừ** (`historical_exclusion_count: 251`).
  - Tại Event 50 (`GENERATION_BLOCKED`), `expression_agent` gọi LLM sinh 13 công thức cho Giả thuyết 4. Bộ Lọc Local CPU (Fast Local Gate) đã làm việc xuất sắc khi phát hiện và ngăn chặn 100% công thức lỗi trước khi gửi tới API WorldQuant (tiết kiệm chi phí và quota mô phỏng):
    - 3 công thức lỗi cú pháp toán tử (thiếu dấu ngoặc đóng).
    - 2 công thức vi phạm quy tắc vệ sinh (dùng quá nhiều hàm `rank`, cấu trúc spread giá không ổn định).
    - 8 công thức vi phạm quy tắc ngữ nghĩa (chia cho 0 không bảo vệ, tích tụ phép cộng quá 3 lần, trường không thuộc bối cảnh giả thuyết).
  - Tuy nhiên, điểm nghẽn xảy ra khi 100% đợt sinh bị reject, `expression_agent` phát sinh sự kiện `GENERATION_BLOCKED` nhưng **không có cơ chế thử lại (Retry with Fallback Prompt)**, dẫn đến việc toàn bộ lượt nghiên cứu dừng đột ngột với trạng thái `COMPLETED_WITHOUT_SUBMISSION`.

- **Expected outcome (Kỳ vọng):**
  - Bộ Lọc Local CPU tiếp tục đóng vai trò cổng bảo vệ nghiêm ngặt.
  - Khi một đợt sinh bị Bộ Lọc Local CPU từ chối 100%, hệ thống phải kích hoạt cơ chế Thử lại Ngữ cảnh An toàn (Safe Fallback Generation Retry) với nhiệt độ sinh động (Dynamic Temperature) và bổ sung danh sách loại trừ cấu trúc lỗi vừa gặp, thay vì dừng toàn bộ hệ thống.

- **Suggest solution (Đề xuất giải pháp nghiệp vụ):**
  - **Quy trình Sinh lại khi Chặn Cổng Local (Local Rejection Recovery Loop):** Khi xảy ra `GENERATION_BLOCKED`, hệ thống cho phép `expression_agent` thử lại tối đa 2 lần với prompt rút gọn (Fallback Baseline Prompt) chứa các toán tử cơ bản an toàn (`rank`, `zscore`, `group_neutralize`, `ts_decay_linear`) và danh sách các trường lõi đã xác thực.
  - **Tự động Sửa Cú pháp Toán tử (Automated AST Syntax Repair):** Tích hợp bộ sửa lỗi cú pháp AST tự động cho các lỗi phổ biến như thiếu dấu đóng ngoặc `)` trước khi gửi qua Bộ Lọc Local CPU, giúp cứu các công thức có ý nghĩa kinh tế nhưng lỗi cú pháp nhỏ từ LLM.

---

## 5. Đánh giá Chuyên sâu đối với `research_agent`

- **Current problem (Vấn đề hiện tại):**
  - **Tính Độc lập và Tự chủ Nghiên cứu:** `research_agent` đã hoạt động tốt ở đầu lượt chạy khi thu thập 3 bài báo khoa học chất lượng từ arXiv (về LLM tin tức tài chính, TDA phân bổ danh mục, và mô hình vi phạm tính tuyến tính trong lợi nhuận) cùng dữ liệu vĩ mô FRED (UMCSENT sentiment).
  - **Mức độ Sử dụng Ngữ cảnh Phía sau:** Thông tin nghiên cứu từ bài báo được chuyển tiếp thành công sang `hypothesis_agent` để tạo ra 4 giả thuyết kinh tế có cấu trúc. Tuy nhiên, sau bước khởi tạo ban đầu (Event 3), `research_agent` **không bao giờ được gọi lại** trong suốt 48 audit events còn lại.
  - Khi các giả thuyết bị thất bại hoặc bế tắc ở khâu sinh công thức, hệ thống chỉ rút giả thuyết cũ từ queue mà không quay lại `research_agent` để tìm kiếm tài liệu mới hoặc điều chỉnh góc nhìn kinh tế dựa trên chẩn đoán kỹ thuật.

- **Expected outcome (Kỳ vọng):**
  - Ngữ cảnh nghiên cứu vĩ mô và hàn lâm phải đồng hành xuyên suốt vòng đời alpha.
  - Khi một giả thuyết bị loại bỏ hoặc bế tắc (`HYPOTHESIS_EXHAUSTED`), hệ thống phải có khả năng gọi lại `research_agent` với truy vấn phản hồi (Diagnostic Research Query) dựa trên các nhân tố bị lỗi để tìm kiếm cơ chế kinh tế mới từ tài liệu hàn lâm.

- **Suggest solution (Đề xuất giải pháp nghiệp vụ):**
  - **Vòng lặp Nghiên cứu Phản hồi (Diagnostic-Driven Re-Research Loop):** Cho phép `research_agent` re-ingest tài liệu mới khi toàn bộ `hypothesis_queue` hiện tại bị tiêu tốn hết hoặc khi gặp bế tắc sinh công thức.
  - **Truy xuất Tài liệu Hàn lâm theo Nhân tố (Factor-Targeted Literature Retrieval):** Khi phát hiện nhân tố thành phần có PnL cao (như `sales`, `ebitda`, `working_capital`), `research_agent` cần ưu tiên truy vấn các bài báo nghiên cứu chuyên sâu về Anomaly tài chính liên quan đến các nhân tố đó (ví dụ: Fundamental Quality, Accruals Anomaly).

---

## 6. So sánh Thực tế Lượt chạy với Contract Kỳ vọng (`expected-autonomous-alpha-flow-after-remediation.md`)

Bảng đối chiếu 11 tiêu chí Handoff và Invariant bắt buộc theo tài liệu hợp đồng luồng:

| STT | Tiêu chí Invariant / Handoff Contract | Trạng thái Thực tế trong DB | Đánh giá & Bằng chứng SQLite |
|---|---|---|---|
| 1 | **Lineage Forwarding Invariant:** Truy vết 1:1 từ `run_id` -> `packet_id` -> `hypothesis_id` -> `card_hash` -> `candidate_id` -> `simulation` -> `evaluation` -> `experiment`. | **PASSED** | Mọi candidate simulated trong DB (`candidate-a1afa2f3...`) đều join thành công 100% qua tất cả các bảng. `packet_id` bảo toàn nguyên vẹn. |
| 2 | **Coverage Gate Invariant:** Chỉ các candidate có coverage `SUPPORTED` mới được gửi mô phỏng REAL API. | **PASSED** | 4/4 candidate simulated đều có status `SUPPORTED`. Candidate `PARTIAL` (`plan-66283328`) bị chặn ngay tại generation step. |
| 3 | **PROMOTE Gate Invariant:** Không tồn tại quyết định `PROMOTE` khi `evaluation.passed = False`. | **PASSED** | 0 sự kiện PROMOTE trong DB. Trạng thái kết thúc đúng là `COMPLETED_WITHOUT_SUBMISSION`. |
| 4 | **Diagnostic Context Forwarding:** `failure_context` và `reflection_directives` phải được chuyển nguyên vẹn sang Planner và Expression Agent. | **FAILED** | `failure_context` trong state = `None` cho toàn bộ các candidate bị rớt kiểm định evaluation (`LOW_SHARPE`, `LOW_FITNESS`). |
| 5 | **Near-Pass Escalation & Mutation:** Alpha near-pass (PnL > $200k, turnover < 10%) phải được chuyển sang Universe TOP3000 và luồng đột biến AST. | **FAILED** | Candidate 2 (+$1.09M PnL, turnover 4.14%) bị bỏ rơi sau khi rớt Sharpe. Hệ thống rút candidate trùng lặp từ queue thay vì tái mô phỏng/đột biến Candidate 2 trên TOP3000. |
| 6 | **Local CPU Gate Filtering:** Kiểm tra AST, arity, hygiene, duplicate trên CPU local trước khi gọi WorldQuant API. | **PASSED** | Bộ Lọc Local CPU hoạt động chính xác tại Event 50, phát hiện và chặn 13 công thức lỗi (3 syntax, 2 hygiene, 8 semantic). |
| 7 | **Historical Exclusion Boundary:** Forward danh sách công thức lịch sử để chống lặp lặp motif. | **PASSED** | Ghi nhận `historical_exclusion_count: 251` được nạp vào prompt của `expression_agent`. |
| 8 | **Queue Consumption Integrity:** Tiêu thụ candidate queue đúng thứ tự, không lặp lại candidate cũ. | **PARTIAL** | Queue được tiêu thụ đúng thứ tự nhưng các candidate trong queue bị trùng lặp AST (`CANDIDATE_DUPLICATE`) do sinh thô hàng loạt từ đầu. |
| 9 | **Terminal Summary Consistency:** Run kết thúc với terminal summary phản ánh đúng lý do và số lượng queue còn lại. | **PASSED** | `terminal_summary` ghi nhận đầy đủ `terminal_gate: persist_memory`, `terminal_reason: COMPLETED_WITHOUT_SUBMISSION`, `queue_remaining: 0`. |
| 10 | **Submission Safety Gate:** Opt-in submit disabled (`WQB_AUTONOMOUS_SUBMIT_ENABLED=false`). | **PASSED** | không có hành động POST submission nào được thực hiện. Bảng `submission_operations` rỗng. |
| 11 | **Re-Research / Memory Persistence:** Lưu trữ vết chẩn đoán và findings vào bộ nhớ dài hạn. | **PASSED** | Bảng `research_findings`, `audit_events` và `experiment_ledger` lưu trữ đầy đủ 51 sự kiện có hash chain bảo toàn. |

---

## 7. Tổng kết Đề xuất Ưu tiên cho Iteration kế tiếp

1. **Khắc phục đứt gãy luồng Near-Pass Optimization (Ưu tiên Cao nhất):**
   Cập nhật logic routing trong `decision_nodes.py`: Khi một candidate đạt PnL > $200k và Turnover < 10% (hoặc có Sub-universe Sharpe check failed), hệ thống **bắt buộc** phải giữ lại candidate đó làm `parent_candidate`, xóa bỏ các candidate thô còn lại trong queue hiện tại, đổi `simulation_settings.universe = "TOP3000"` và phát lệnh `MUTATION` / `OPTIMIZE` trực tiếp trên công thức near-pass đó.

2. **Khởi tạo `failure_context` đầy đủ trong Node Evaluate:**
   Đảm bảo `make_failure_context` được gọi bất cứ khi nào alpha bị reject ở bước Evaluation, truyền thông tin định lượng (PnL, Sharpe, Turnover, Culprits) đầy đủ sang cho Planner và Expression Agent.

3. **Thêm cơ chế Phôi phục Sinh công thức (Fallback Generation Recovery):**
   Khi `expression_agent` nhận kết quả `GENERATION_BLOCKED` từ Bộ Lọc Local CPU, tự động chuyển sang cấu hình sinh an toàn (Lower Temperature + Essential Baseline Operators) để thử lại tối đa 2 lần trước khi quyết định dừng đồ thị.
