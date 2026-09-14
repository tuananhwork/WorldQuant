# Báo cáo Audit Kết quả Lượt chạy Iteration 2 (run_id: run-c50c0d91-9fdb-4438-9d16-dbb257b02763)

- **Trạng thái:** COMPLETED
- **Ngày cập nhật:** 2026-09-14
- **Mục tiêu:** Báo cáo audit chi tiết lượt chạy Iteration 2 (`run-c50c0d91-9fdb-4438-9d16-dbb257b02763`) và đối chiếu với spec quy chuẩn tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:** `.local/brain-research.db`, `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`, log audit events, `src/brain_research/graph/autonomous.py`, `src/brain_research/agents/research_agent.py`.
- **Assumption:** Local runtime sử dụng SQLite database tại `.local/brain-research.db`; adapter mode là `direct_api` thực hiện mô phỏng thực tế trên WorldQuant BRAIN API.
- **Câu hỏi mở:** Có nên bổ sung cơ chế tự động quy đổi/fallback các chỉ số tài chính tổng quát (financial ratio intents) sang catalog field proxies trước khi đánh giá Intent Coverage Gate hay không?
- **Người/agent tạo:** Auditor Subagent (Iteration 2)
- **Lịch sử thay đổi:** 2026-09-14 — Khởi tạo báo cáo audit hoàn chỉnh cho Iteration 2.

---

## 1. Tổng quan lượt chạy Iteration 2

Lượt chạy **Iteration 2** (`run-c50c0d91-9fdb-4438-9d16-dbb257b02763`) đã ghi nhận bước tiến quan trọng khi **thực hiện thành công 3 mô phỏng THẬT (REAL execution mode) trên WorldQuant BRAIN API** thông qua adapter `direct_api`.

### Tóm tắt các candidate đã mô phỏng thực tế:
1. **Candidate 1** (`candidate-d43cf5b9-919f-4c05-b95d--1-b2e305`):
   - **Giả thuyết 1:** *Earnings Surprise Drift & Long-Horizon Consensus Migration*
   - **Biểu thức:** `zscore(subtract(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_eps_median,20)),rank(ts_mean(snt_value,10))))`
   - **Kết quả WQ API:** Sharpe = -0.39, Fitness = -0.13, Turnover = 0.1337 (Status: `REJECTED`)
2. **Candidate 2** (`candidate-d43cf5b9-919f-4c05-b95d--1-b2e305-mut-1-1` - Biến đổi Đột biến 1):
   - **Biểu thức:** `zscore(subtract(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean,20)),rank(ts_mean(snt_social_value,10))))`
   - **Kết quả WQ API:** Sharpe = -0.28, Fitness = -0.06, Turnover = 0.1504 (Status: `REJECTED`)
3. **Candidate 3** (`candidate-d43cf5b9-919f-4c05-b95d--1-b2e305-mut-1-1-mut-2-1` - Biến đổi Đột biến 2):
   - **Biểu thức:** `zscore(subtract(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_eps_low,20)),rank(ts_mean(snt_value_fast_d1,10))))`
   - **Kết quả WQ API:** Sharpe = -0.22, Fitness = -0.05, Turnover = 0.1297 (Status: `REJECTED`)

Đến candidate thứ 4 (thuộc Giả thuyết 2: `High-Quality Capital Efficiency & Profitability Spread`), lượt chạy đã bị dừng ở trạng thái **`BLOCKED`** tại node `expression_agent` với mã lỗi `ACTIVE_CATALOG_INTENT_MAP_NOT_SUPPORTED` (`REQUIRED_INTENT_COVERAGE` gate).

---

## 2. Chi tiết các Phát hiện Audit (Findings)

---

### Finding 1: Dừng lượt chạy đột ngột (BLOCKED Terminal) khi bị chặn Intent Map dù Hypothesis Queue còn 6 Giả thuyết

#### 1. Vấn đề hiện tại (Current Problem)
Sau khi Candidate 3 không đạt ngưỡng chất lượng, `research_decision` chuyển hướng tạo giả thuyết mới (`NEW_HYPOTHESIS`) và rút Giả thuyết 2 (`High-Quality Capital Efficiency & Profitability Spread`) từ hàng đợi. Giả thuyết này đưa ra 12 `required_intents` bao gồm: `sales`, `net_income`, `working_capital`, `ebitda`, `fnd_roe`, `fnd_roa`, `roe`, `roic`, `gross_margin`, `operating_margin`, `net_margin`, `asset_turnover`.

Tuy nhiên, 8/12 intents (`fnd_roe`, `fnd_roa`, `roe`, `roic`, `gross_margin`, `operating_margin`, `net_margin`, `asset_turnover`) không có field khớp trực tiếp hoặc intent alias trong `BrainCatalog`, dẫn đến `field_intent_map.status` bị đánh giá là `PARTIAL`. Node `expression_agent` lập tức trả về `status = BLOCKED` và dừng toàn bộ luồng chạy. Lúc này, trong `hypothesis_queue` vẫn còn **6 giả thuyết hợp lệ khác chưa được tiêu thụ** (`hyp-macro_cr-299066`, `hyp-volatili-4cb61e`, `hyp-fundamen-eb85e4`, `hyp-price_mo-bb37e4`, `hyp-volume_l-fd1973`, `hyp-analyst_-a2785f`).

#### 2. Minh chứng thực tế từ DB và Logs (Evidence & Root Cause)
- **Minh chứng DB (`audit_events`):** Event ID `f422375fcd68...` tại node `expression_agent` ghi nhận: `gate: REQUIRED_INTENT_COVERAGE`, `reasons: ["ACTIVE_CATALOG_INTENT_MAP_NOT_SUPPORTED"]`.
- **Minh chứng State:** `hypothesis_queue` trong `state_json` ghi nhận chính xác 6 giả thuyết còn nguyên chưa tiêu thụ.
- **Nguyên nhân gốc (Root Cause):** Node `expression_agent` xử lý lỗi intent coverage theo dạng lỗi hệ thống không thể hồi phục (`output["status"] = RunStatus.BLOCKED.value`), thay vì đánh dấu riêng giả thuyết đó là không hỗ trợ (`UNSUPPORTED`) và chuyển giao luồng về xử lý giả thuyết kế tiếp trong hàng đợi (`hypothesis_queue`).

#### 3. Tác động (Impact)
Hệ thống bị lãng phí ngân sách nghiên cứu và dừng chạy sớm mà không tiêu thụ hết các giả thuyết tiềm năng đã được sinh ra trong hàng đợi.

#### 4. Hành vi kỳ vọng (Spec Alignment)
Theo **Spec Section 6**, khi một candidate/giả thuyết bị chặn bởi contract gate:
> *"Dừng candidate, chuyển sang recovery/hypothesis path; không biến thành run terminal nếu còn đường an toàn."*

#### 5. Giải pháp đề xuất (Suggested Solution)
- **Nghiệp vụ / Domain Logic:** Khi một giả thuyết gặp lỗi không tương thích danh mục (Catalog Intent Coverage Partial/Unsupported), hệ thống không được dừng toàn bộ hệ thống. Cần chuyển trạng thái của giả thuyết hiện tại sang `UNSUPPORTED_CATALOG_GATE`, ghi nhận lý do vào nhật ký nghiên cứu, và tự động rút giả thuyết tiếp theo trong hàng đợi giả thuyết (`hypothesis_queue`) để tiếp tục luồng nghiên cứu tự động cho đến khi hết hàng đợi hoặc hết ngân sách.

---

### Finding 2: `research_agent` bị lặp lại nguồn tin và thu thập dữ liệu không liên quan đến chủ đề

#### 1. Vấn đề hiện tại (Current Problem)
`research_agent` giữa các lượt chạy (Iteration 1 vs Iteration 2) không đảm bảo tính độc lập và sáng tạo (novelty). Trong Iteration 2 (`run-c50c0d91...`), 2/3 nguồn tin được thu thập (66.7%) trùng khớp hoàn toàn với nguồn tin của Iteration 1 (`run-52654b48...`). Bên cạnh đó, nội dung trích dẫn (claims) thu thập từ nguồn tin RSS chứa các văn bản chào hỏi chung chung không có giá trị tri thức định lượng.

#### 2. Minh chứng thực tế từ DB và Logs (Evidence & Root Cause)
- **Minh chứng DB (`research_packets`):**
  - Iteration 1 Packet `3f881118...`: Nguồn 1 = `8738feeb...` (Bài báo arXiv về LLM small-cap trading), Nguồn 3 = `52f54532...` (Bản tin Quantpedia).
  - Iteration 2 Packet `d43cf5b9...`: Nguồn 1 = `8738feeb...` (TRÙNG BÀI BÁO ARXIV ITER 1), Nguồn 3 = `52f54532...` (TRÙNG BẢN TIN QUANTPEDIA ITER 1).
- **Minh chứng Claim text:** Trích dẫn claim ID `ba50f0a4...` ghi nhận văn bản: `"Hello all, We hope you had a great end to the summer..."` (Bản tin RSS chào mừng tháng 8/2026 của Quantpedia).
- **Nguyên nhân gốc (Root Cause):** Bộ thu thập dữ liệu (`SourceCollector`) truy vấn từ các nguồn tĩnh (RSS feed chung và top kết quả arXiv tĩnh) thay vì tìm kiếm động theo từ khóa chủ đề (topic keywords). Đồng thời, hệ thống thiếu bộ lọc loại trừ các URI nguồn đã được tiêu thụ trong các lượt chạy trước (Cross-run Source Deduplication).

#### 3. Tác động (Impact)
Dữ liệu đầu vào cho các LLM node downstream bị nhiễu, làm đứt gãy mối liên hệ bằng chứng (provenance lineage) giữa tài liệu nghiên cứu thực tế và giả thuyết đầu tư sinh ra.

#### 4. Hành vi kỳ vọng (Spec Alignment)
Theo **Spec Section 4.1**:
> *"research_agent tạo packet bất biến cho một research turn... claim-level evidence, không gộp nhiều paper thành một claim mơ hồ."*

#### 5. Giải pháp đề xuất (Suggested Solution)
- **Nghiệp vụ / Domain Logic:** Bổ sung cơ chế truy vấn động theo từ khóa chủ đề nghiên cứu (Dynamic Search Routing) khi giao tiếp với các cổng tri thức (arXiv, NBER, SEC). Áp dụng bộ lọc loại trùng nguồn tin qua các lượt chạy (Cross-run URI Exclusion Filter) và bộ lọc chất lượng trích dẫn để loại bỏ các đoạn văn bản tin tức/chào hỏi không mang nội dung cơ chế kinh tế.

---

### Finding 3: `hypothesis_agent` sinh chỉ số tài chính nằm ngoài danh mục trường khả thi của Brain Catalog

#### 1. Vấn đề hiện tại (Current Problem)
`hypothesis_agent` sinh ra thẻ giả thuyết với danh sách `required_intents` chứa các tên chỉ số tài chính tổng quát (ví dụ: `roic`, `fnd_roe`, `gross_margin`, `net_margin`) không khớp với bất kỳ tên trường (field name) nào trong danh mục `BrainCatalog` hiện tại.

#### 2. Minh chứng thực tế từ DB và Logs (Evidence & Root Cause)
- **Minh chứng DB (State JSON `field_intent_map`):** Các intent `fnd_roe`, `fnd_roa`, `roe`, `roic`, `gross_margin`, `operating_margin`, `net_margin`, `asset_turnover` đều có `mapping_kind: UNSUPPORTED` và lý do: `"no catalog field is semantically mapped to this required intent"`.
- **Nguyên nhân gốc (Root Cause):** LLM prompt tại `hypothesis_agent` chưa được gắn với tri thức về danh mục trường khả thi (Catalog Capability Awareness), cho phép LLM tự do tạo ra các tên chỉ số học thuật mà danh mục dữ liệu của platform không hỗ trợ trực tiếp.

#### 3. Tác động (Impact)
Giả thuyết tạo ra chắc chắn sẽ bị chặn ở cổng kiểm tra Intent Coverage trước khi tới được bước mô phỏng.

#### 4. Hành vi kỳ vọng (Spec Alignment)
Theo **Spec Section 4.2**:
> *"hypothesis_agent phải tạo canonical card... Nếu structured LLM completion lỗi hoặc evidence không đủ, card không được silently biến abstract thành active trading hypothesis. Hệ thống phải chọn retry hoặc lưu EXPLORATION_ONLY."*

#### 5. Giải pháp đề xuất (Suggested Solution)
- **Nghiệp vụ / Domain Logic:** Tiêm trực tiếp ngữ cảnh danh mục intent khả thi (Catalog Intent Schema) vào prompt của `hypothesis_agent`. Trường hợp giả thuyết yêu cầu các chỉ số tổng hợp (như Margin, ROIC), hệ thống cần có bước ánh xạ tự động sang công thức tổ hợp các trường nền tảng (ví dụ: `gross_margin` = `gross_profit / sales`) trước khi đóng gói thẻ giả thuyết chính thức.

---

### Finding 4: Bẫy lặp cấu trúc biểu thức (AST Structural Repeat) trong luồng Đột biến Candidate

#### 1. Vấn đề hiện tại (Current Problem)
Cả 3 candidate được sinh ra và gửi đi mô phỏng trong Iteration 2 đều sở hữu **100% cùng một cấu trúc biểu thức AST**:
`zscore(subtract(rank(ts_av_diff(FIELD_A, 20)), rank(ts_mean(FIELD_B, 10))))`
Luồng đột biến (Mutation) chỉ thực hiện thay thế tên trường tương đương (`median` -> `mean` -> `low`), hoàn toàn bỏ qua các chỉ dẫn chẩn đoán định lượng về việc thay đổi toán tử hay cấu trúc.

#### 2. Minh chứng thực tế từ DB và Logs (Evidence & Root Cause)
- **Minh chứng DB (`candidates`):**
  - Candidate 1: `zscore(subtract(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_eps_median,20)),rank(ts_mean(snt_value,10))))`
  - Candidate 2: `zscore(subtract(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean,20)),rank(ts_mean(snt_social_value,10))))`
  - Candidate 3: `zscore(subtract(rank(ts_av_diff(anl4_fs_detail_estimates_basic_af_v4_nd_eps_low,20)),rank(ts_mean(snt_value_fast_d1,10))))`
- **Minh chứng DB (`experiments` Diagnostic Report):** Báo cáo chẩn đoán định lượng khuyến nghị rõ ràng:
  - `"Replace 'zscore(subtract(...))' with orthogonal feature or apply cross-sectional/time-series normalization."`
  - Khuyến nghị sử dụng các họ toán tử: `group_neutralize`, `group_zscore`, `ts_decay_linear`.
- **Nguyên nhân gốc (Root Cause):** Bộ lọc tính mới (Novelty Filter) chỉ kiểm tra sự khác biệt về chuỗi biểu thức hoặc tập trường, chưa kiểm tra dấu vân tay cấu trúc cây AST (AST Topology Fingerprint). Đồng thời, prompt đột biến chưa áp đặt các toán tử chẩn đoán làm điều kiện bắt buộc khi sinh candidate mới.

#### 3. Tác động (Impact)
Lãng phí hạn ngạch mô phỏng trên WorldQuant BRAIN API để thử nghiệm các bản sao cấu trúc vốn đã bị chứng minh là kém hiệu quả (Sharpe âm, Fitness âm).

#### 4. Hành vi kỳ vọng (Spec Alignment)
Theo **Spec Section 5.1 & 5.4**:
> *"Candidate mới phải chứng minh thay đổi AST/field/operator phù hợp; chỉ bọc thêm rank, add, group_neutralize quanh cùng subtree không được coi là remediation hợp lệ."*

#### 5. Giải pháp đề xuất (Suggested Solution)
- **Nghiệp vụ / Domain Logic:** Bổ sung bước kiểm tra dấu vân tay cấu trúc (AST Topology Fingerprint Novelty Gate) đối với các candidate đột biến. Nếu candidate mới có cùng hình thái cây toán tử với candidate đã thất bại, hệ thống phải buộc LLM tái cấu trúc lại biểu thức hoặc áp dụng các toán tử trung hòa/làm mượt đã được chẩn đoán khuyến nghị (`group_neutralize`, `ts_decay_linear`).

---

### Finding 5: Thiếu hụt việc truyền ép buộc chỉ dẫn chẩn đoán (Diagnostic Directives Forwarding Gap)

#### 1. Vấn đề hiện tại (Current Problem)
Kết quả phân tích chẩn đoán (`analyze_node`) tạo ra các báo cáo chẩn đoán định lượng rất chi tiết (Quantitative Diagnostic Reports), nhưng thông tin khuyến nghị này khi truyền xuống LLM sinh biểu thức (`expression_agent`) lại bị coi là thông tin tham khảo tùy chọn thay vì điều kiện biên bắt buộc.

#### 2. Minh chứng thực tế từ DB và Logs (Evidence & Root Cause)
- **Minh chứng DB (`experiments`):** Báo cáo chẩn đoán của Candidate 1 & 2 đều ghi rõ thất bại do `LOW_SUB_UNIVERSE_SHARPE` và `LOW_SHARPE`, đi kèm khuyến nghị cụ thể về họ toán tử `Group Neutralization`. Tuy nhiên, Candidate 2 và 3 tiếp theo hoàn toàn không xuất hiện toán tử `group_neutralize` nào.
- **Nguyên nhân gốc (Root Cause):** Prompt template tại `alpha_agent` đóng gói phản hồi chẩn đoán (`diagnostic_feedback`) dưới dạng ngữ cảnh gợi ý chung, chưa biến chúng thành các ràng buộc kỹ thuật cứng (Hard Generation Constraints) đối với LLM.

#### 3. Tác động (Impact)
Vòng lặp tự cải thiện (self-improving feedback loop) bị giảm hiệu quả, làm hệ thống lặp lại các sai lầm kỹ thuật tương tự nhau.

#### 4. Hành vi kỳ vọng (Spec Alignment)
Theo **Spec Section 5.4 & 11**:
> *"Feedback phải được đưa vào state rồi forward nguyên vẹn đến planner và expression agent."* (Bảng Handoff Contract).

#### 5. Giải pháp đề xuất (Suggested Solution)
- **Nghiệp vụ / Domain Logic:** Thắt chặt hợp đồng giao tiếp giữa bước Phân tích (`analyze`) và bước Sinh biểu thức (`expression_agent`). Các toán tử xử lý rủi ro được khuyến nghị từ bước phân tích phải được chuyển thành yêu cầu bắt buộc trong lệnh tạo alpha tiếp theo đối với cùng một dòng giả thuyết.

---

## 3. Tổng kết và Khuyến nghị Ưu tiên cho Iteration 3

| STT | Vấn đề chính (Root Cause) | Mức độ | Hướng xử lý ưu tiên cho Iteration 3 |
|---|---|---|---|
| 1 | **Chặn lượt chạy khi Intent Coverage Partial dù queue còn giả thuyết** | **CRITICAL** | Sửa luồng chuyển tiếp: khi giả thuyết bị lỗi Catalog Intent, đánh dấu dừng riêng giả thuyết đó và rút giả thuyết kế tiếp trong `hypothesis_queue` để tiếp tục chạy. |
| 2 | **Lặp cấu trúc biểu thức AST (Structural Repeat Trap)** | **HIGH** | Thêm kiểm tra AST Structural Fingerprint Novelty để ngăn sinh các candidate đột biến có cấu trúc trùng lặp 100% với candidate thất bại trước đó. |
| 3 | **`research_agent` bị lặp nguồn tin & trích dẫn nhiễu** | **HIGH** | Tích hợp truy vấn động theo từ khóa chủ đề và thêm bộ lọc loại trừ trùng nguồn tin qua các lượt chạy (Cross-run Source Exclusion). |
| 4 | **LLM sinh Intent nằm ngoài danh mục Brain Catalog** | **MEDIUM** | Tiêm Catalog Intent Schema vào prompt `hypothesis_agent` hoặc tự động quy đổi intent chỉ số về công thức tổ hợp các trường có sẵn. |
| 5 | **Chỉ dẫn chẩn đoán chưa thành ràng buộc cứng** | **MEDIUM** | Ép buộc đưa các toán tử chẩn đoán khuyến nghị (`group_neutralize`, `ts_decay_linear`) vào điều kiện sinh candidate đột biến. |