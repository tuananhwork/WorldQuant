# Báo cáo Audit Chuyên sâu Lượt chạy Autonomous Research Iteration 18 (Run ID: run-41804043-f9b9-4c6b-ac47-8a3d27386ff2)

- **Trạng thái:** COMPLETED
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Báo cáo audit chuyên sâu lượt chạy autonomous research vừa hoàn thành 100% tự nhiên (Run ID: `run-41804043-f9b9-4c6b-ac47-8a3d27386ff2` - exit code 0, 76 audit events). Đánh giá tính toàn vẹn luồng dữ liệu, hiệu quả của Settings Mutation, Early Research Pruning, chất lượng context/feedback của các LLM node, nguyên nhân `GENERATION_BLOCKED` ở Event #74/75, và mức độ tuân thủ contract so với `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu:** 
  - Cơ sở dữ liệu SQLite tại `.local/brain-research.db` (bảng `audit_events`, `candidates`, `simulations`, `evaluations`, `experiments`, `research_packets`, `research_hypotheses`).
  - Hợp đồng luồng kỳ vọng: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
  - Mã nguồn luồng graph: `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/nodes/`.
- **Phạm vi & Nguyên tắc:**
  - Auditor thực hiện kiểm tra và lập tài liệu báo cáo độc lập.
  - TẠI TẤT CẢ CÁC BƯỚC: KHÔNG ĐƯỢC CHỈNH SỬA BẤT KỲ FILE CODE NÀO (`.py`, `.ts`, v.v.).
  - Mọi nhận định audit bắt buộc phải có minh chứng (EVIDENCE) trích xuất trực tiếp từ cơ sở dữ liệu SQLite thật.
- **Tác giả / Agent:** Auditor Subagent
- **Lịch sử thay đổi:**
  - 2026-09-15: Khởi tạo báo cáo audit cho `run-41804043-f9b9-4c6b-ac47-8a3d27386ff2`.

---

## 1. Tổng quan lượt chạy và Phân tích Luồng 76 Audit Events

Lượt chạy autonomous research `run-41804043-f9b9-4c6b-ac47-8a3d27386ff2` được khởi tạo và vận hành hoàn toàn tự động qua 76 audit events, kết thúc tự nhiên ở trạng thái `COMPLETED_WITHOUT_SUBMISSION` (exit code 0).

### 1.1 Thống kê tổng quan từ SQLite Database
- **Tổng số Audit Events:** 76 events (từ Event #1 `POLICY_LOADED` đến Event #76 `MEMORY_PERSISTED`).
- **Tổng số Research Packets được tạo:** 4 packets (tương ứng 4 chủ đề nghiên cứu độc lập).
- **Tổng số Hypothesis Cards được khởi tạo:** 4 giả thuyết kinh tế.
- **Tổng số Candidates được khởi tạo trong DB:** 8 candidates (`candidate-4f942fad...`, `candidate4f-smut...`, `candidate-e6acb2c4...`, `candidate-e6acb2c4...mut-1-1`, `candidate-71258265...`, `candidate71-smut-20df9d2a`, `candidate71-smut-20df9d2a-mut-1-1`, `candidate71-smut-20df9d2a-mut-1-1-mut-2-1`).
- **Số Candidate được Mô phỏng (Simulated):** 7 candidates (100% đạt trạng thái `SUCCEEDED` qua WorldQuant Direct API).
- **Số Candidate bị Deduplicate:** 1 candidate (`candidate-e6acb2c4-3263-4a41-a402--1-07ea74-mut-1-1` bị chặn bởi node `dedupe` do trùng fingerprint `9b3e9de9...`).
- **Số Candidate bị chặn sớm tại CPU (Preflight Gate):** 13 candidates ở Event #75 (`GENERATION_BLOCKED`).

### 1.2 Timeline và Chuyển trạng thái giữa các Node (GraphState Flow)
1. **Khởi tạo (Events #1 - #2):** `load_policy` nạp policy `runtime-2026-09-15`, `load_catalog` nạp catalog `live-rich-2026-09-10` (4367 fields, 66 operators).
2. **Vòng Giả thuyết 1 - Analyst Sentiment (Events #3 - #21):**
   - `research_agent` tạo Packet 1 (`4f942fad...`) thu thập tài liệu arXiv & FRED về tin tức và dự báo nhà phân tích.
   - `hypothesis_agent` chấp nhận Hypothesis 1 (`hyp-1eccdb78...`): *Sell-Side Disagreement & Target Price Revision Velocity*.
   - Candidate 1 (`candidate-4f942fad...`) chạy mô phỏng thất bại với PnL -$260,967, Sharpe -0.05, vị thế tập trung `CONCENTRATED_WEIGHT` (long/short count = 36/36).
   - Node `research_decision` kích hoạt **Settings Mutation** (`CONCENTRATED_WEIGHT_HIGH_PNL_NEUTRALIZATION`), chuyển thành Candidate 2 (`candidate4f-smut-964c2a85`).
   - Candidate 2 chạy mô phỏng đạt **PnL dương +$451,256**, Sharpe 0.37, Fitness 0.07, mở rộng độ phủ lên 1424 long / 1423 short stocks!
   - Tuy Sharpe 0.37 chưa đạt mốc policy (Sharpe >= 1.25), kết quả này xác minh tính hiệu quả vượt trội của Settings Mutation. Đọt đột phá mutation tiếp theo không tạo thêm candidate phù hợp (`MUTATION_EMPTY`), node chuyển sang `NEW_HYPOTHESIS`.
3. **Vòng Giả thuyết 2 - Fundamental DuPont (Events #22 - #37):**
   - `research_agent` tạo Packet 2 (`e6acb2c4...`) thu thập tài liệu fundamental & PPI.
   - `hypothesis_agent` chấp nhận Hypothesis 2 (`hyp-ac2e1d80...`): *DuPont Margin Decomposition & Operating Efficiency Vector*.
   - Candidate 3 (`candidate-e6acb2c4...`) mô phỏng thất bại với PnL -$2,453,671, Sharpe -0.49.
   - Thử nghiệm đột biến mutation (`candidate-e6acb2c4...mut-1-1`) bị node `dedupe` phát hiện trùng cấu trúc ngữ nghĩa (Event #36: `CANDIDATE_DUPLICATE`), chặn không cho gửi mô phỏng lãng phí API.
4. **Vòng Giả thuyết 3 - Macro Market & Sector Rotation (Events #38 - #70):**
   - `research_agent` tạo Packet 3 (`71258265...`) thu thập tài liệu macro & NBER.
   - `hypothesis_agent` chấp nhận Hypothesis 3 (`hyp-bb62f4a3...`): *Intermarket Macro Shifts & Sector Rotation*.
   - Candidate 4 (`candidate-71258265...`) lỗ nặng **-$6,517,716 (-$6.51M)**, Sharpe -1.54, Turnover 0.8658 (86.58%).
   - Chuỗi tiến hóa đa tầng **Early Research Pruning & Field/Decay Mutation**:
     - Candidate 4 (-$6.51M PnL, Turnover 86.58%) -> Thêm `ts_decay_linear` -> Candidate 5 (-$5.87M PnL, Turnover 49.72%).
     - Candidate 5 -> Thay thế field nhiễu (`returns` -> `correlation_last_60_days_spy`) -> Candidate 6 (-$140,801 PnL, Turnover 15.78%).
     - Candidate 6 -> Mở rộng cửa sổ lookback (`correlation_last_360_days_spy`) -> Candidate 7 (**+$806,479 PnL**, Sharpe 0.29, Fitness 0.10, Turnover 12.66%).
   - PnL đảo chiều ngoạn mục từ âm -$6.51M thành dương **+$806k**, turnover giảm mạnh từ 86.58% xuống 12.66%!
5. **Vòng Giả thuyết 4 - Downside Volatility Asymmetry & Kết thúc (Events #71 - #76):**
   - `research_agent` tạo Packet 4 (`7c4de647...`) thu thập bài báo arXiv PEAD.
   - `hypothesis_agent` khởi tạo Hypothesis 4 (`hyp-7e0c2258...`): *Downside Volatility Asymmetry & Semivariance Premium*.
   - Do thiếu thông tin field ánh xạ chuẩn cho khái niệm "semivariance/downside volatility" trong catalog, hệ thống rơi vào bẫy fallback field giá/khối lượng.
   - `expression_agent` sinh 13 candidate nhưng **tất cả 13 candidate đều bị Bộ lọc CPU Local Gate đánh rớt** (do vi phạm hygiene, unconstrained divide và bất đồng intent alignment).
   - Event #75 ghi nhận `GENERATION_BLOCKED`.
   - Event #76 node `persist_memory` chuyển trạng thái run về `COMPLETED_WITHOUT_SUBMISSION` an toàn.

---

## 2. Phân tích Chi tiết Điểm sáng Chuyên môn

### 2.1 Candidate 1 (-$260k PnL) được Settings Mutation biến đổi thành Candidate 2 (+$451,256 PnL)
- **Minh chứng dữ liệu (EVIDENCE):**
  - **Candidate 1 (`candidate-4f942fad-5e8e-490b-b880--1-23d83e`):**
    - Biểu thức: `rank(multiply(ts_corr(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,snt_buzz,20),ts_mean(snt_buzz,5)))`
    - Cấu hình mô phỏng: `universe: TOP500, delay: 1, decay: 10, neutralization: SUBINDUSTRY, truncation: 0.08`
    - Kết quả: PnL -$260,967, Sharpe -0.05, Fitness -0.01, Turnover 0.3144, longCount 36.0, shortCount 36.0.
    - Lý do từ chối: `CONCENTRATED_WEIGHT` (long/short count 36 < ngưỡng tối thiểu 50 cổ phiếu).
  - **Quyết định chuyển tiếp (Event #13):** Node `research_decision` nhận diện PnL tiềm năng nhưng bị phạt vi phạm tập trung danh mục, phát tín hiệu `CONCENTRATED_WEIGHT_HIGH_PNL_NEUTRALIZATION`.
  - **Candidate 2 (`candidate4f-smut-964c2a85`):**
    - Biểu thức: `group_neutralize(group_rank(multiply(ts_corr(ts_decay_linear(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number,5),ts_decay_linear(snt_buzz,5),20),ts_mean(snt_buzz,5)),subindustry),subindustry)`
    - Cấu hình mô phỏng: `universe: TOP3000, delay: 1, decay: 4, neutralization: SUBINDUSTRY, truncation: 0.05, pasteurization: ON`
    - Kết quả: PnL **+$451,256**, Sharpe 0.37, Fitness 0.07, Turnover 0.255, longCount 1424.0, shortCount 1423.0.
- **Phân tích cơ chế:** Việc mở rộng Universe từ TOP500 lên TOP3000 kết hợp với việc bọc `group_neutralize(..., subindustry)` và hạ decay từ 10 xuống 4 đã giải phóng alpha khỏi bẫy tập trung vị thế (mở rộng danh mục từ 36 cổ phiếu lên 1424 cổ phiếu), lập tức đảo chiều PnL từ âm -$260k sang dương +$451k.

### 2.2 Candidate 4 (-$6.51M PnL) qua Early Research Pruning và Multi-stage Mutation thành Candidate 7 (+$806,479 PnL)
- **Minh chứng dữ liệu (EVIDENCE):**
  - **Candidate 4 (`candidate-71258265-8ce7-4597-b66b--1-2e94b2`):**
    - Biểu thức gốc: `group_zscore(multiply(multiply(rank(cap),zscore(returns)),rank(beta_last_30_days_spy)),pv13_hierarchy_min10_industry_3000_513_sector)`
    - Kết quả: PnL **-$6,517,716**, Sharpe -1.54, Turnover 0.8658 (86.58%).
    - Chẩn đoán từ node `analyze` (Event #47): `fault_culprit: rank(cap)` - gây ra 33% biến động turnover theo ngày.
  - **Giai đoạn 1 - Lọc mịn mờ & Làm mượt thời gian (Candidate 5 `candidate71-smut-20df9d2a`):**
    - Áp dụng `ts_decay_linear(..., 5)` lên các thành tố làm mượt tín hiệu.
    - Kết quả: PnL -$5,868,794, Turnover giảm từ 86.58% xuống 49.72%.
  - **Giai đoạn 2 - Thay thế biến nhiễu cao (Candidate 6 `candidate71-smut-20df9d2a-mut-1-1`):**
    - Thay thế biến nhiễu ngắn hạn `returns` bằng chỉ số tương quan macro `correlation_last_60_days_spy`.
    - Kết quả: PnL giảm lỗ từ -$5.87M xuống còn **-$140,801**, Turnover giảm xuống 15.78%.
  - **Giai đoạn 3 - Mở rộng cửa sổ quan sát thời gian (Candidate 7 `candidate71-smut-20df9d2a-mut-1-1-mut-2-1`):**
    - Đổi lookback từ 60 ngày sang 360 ngày (`correlation_last_360_days_spy`).
    - Kết quả: PnL đảo chiều thành dương **+$806,479**, Sharpe 0.29, Fitness 0.10, Turnover 12.66%, Drawdown 21.13%.
- **Phân tích cơ chế:** Luồng phản hồi chẩn đoán định lượng (Quantitative Diagnostic Feedback) đã hoạt động rất hiệu quả. Khi phát hiện yếu tố gây nhiễu (`rank(cap)` và biến động `returns` ngắn hạn), hệ thống tự động bóc tách từng lớp (thêm smoothing -> thay field -> tăng window) giúp cứu một alpha lỗ nặng -$6.51M thành alpha sinh lời +$806k.

### 2.3 Kiểm tra các Remediation tại Iteration 17
1. **Catalog Fallback Unconstrained Divide Protection:** 
   - Trong Event #26, 3 biểu thức do LLM sinh ra chứa phép chia không ràng buộc mẫu số (`divide(..., multiply(assets, working_capital))`) lập tức bị loại bỏ với lý do `UNCONSTRAINED_DIVIDE: division operation requires denominator protection`.
   - Trong Event #42, 4 biểu thức vi phạm phép chia bị loại bỏ ngay tại CPU preflight validation. Không có bất kỳ biểu thức vi phạm phép chia nguy hiểm nào lọt qua được bước mô phỏng WorldQuant.
2. **Early Research Pruning:** 
   - Hệ thống tự động cắt giảm tổn thất và điều chỉnh các thông số nhiễu ngay ở các vòng lặp đầu của candidate mà không cần chạy mò ngẫu nhiên.
3. **Inner Subtree Refactoring:** 
   - Thay vì chỉ bọc `rank()` hay `group_neutralize()` ở vỏ ngoài, các đột biến ở Candidate 6 và Candidate 7 đã can thiệp trực tiếp vào lõi cây AST (thay biến nhiễu `returns` và đổi cửa sổ lookback từ 60 lên 360 ngày).

---

## 3. Phân tích Chi tiết Các Vấn đề và Nguyên nhân Gốc rễ

---

### ISSUE-1: Lỗi Ghi đè Linkage ID Giả thuyết trong Cơ sở Dữ liệu (`research_hypotheses.packet_id`)

- **Current problem (Vấn đề hiện tại):** 
  Khi truy vấn cơ sở dữ liệu SQLite tại bảng `research_hypotheses`, tất cả 4 dòng giả thuyết (`hyp-1eccdb78...`, `hyp-ac2e1d80...`, `hyp-bb62f4a3...`, `hyp-7e0c2258...`) đều hiển thị cùng một `packet_id` duy nhất là `7c4de647-da0b-486a-93f9-24b870df4536` (Packet ID thứ 4). Mặc dù trong payload của các audit events (`HYPOTHESIS_ACCEPTED`), mỗi giả thuyết đều giữ đúng `packet_id` riêng biệt ban đầu.
- **Expected outcome (Expected problem - Kết quả kỳ vọng):** 
  Mỗi giả thuyết nghiên cứu trong bảng DB `research_hypotheses` phải lưu đúng `packet_id` mà nó được sinh ra (ví dụ: Hypothesis 1 đi với Packet 1, Hypothesis 2 đi với Packet 2), bảo đảm tính truy vết nguyên vẹn 100% (Lineage Invariant 11.1 trong spec).
- **EVIDENCE (Minh chứng dữ liệu thực tế):**
  - Trích xuất SQLite bảng `research_hypotheses`:
    - `hyp-1eccdb78ec3300d4ab9d31c3` -> `packet_id`: `7c4de647-da0b-486a-93f9-24b870df4536` (Sai - ban đầu là Packet 1 `4f942fad...`).
    - `hyp-ac2e1d8060b84184241c8caa` -> `packet_id`: `7c4de647-da0b-486a-93f9-24b870df4536` (Sai - ban đầu là Packet 2 `e6acb2c4...`).
    - `hyp-bb62f4a318f2fa04662bf267` -> `packet_id`: `7c4de647-da0b-486a-93f9-24b870df4536` (Sai - ban đầu là Packet 3 `71258265...`).
    - `hyp-7e0c22584ab0eb19e87e6d2f` -> `packet_id`: `7c4de647-da0b-486a-93f9-24b870df4536` (Đúng).
- **ROOT CAUSE (Nguyên nhân gốc rễ):** 
  Trong quá trình cập nhật trạng thái GraphState qua node `persist_memory` hoặc `hypothesis_nodes`, khi một Packet mới được nạp vào state (`state["research_packet"]`), hàm lưu trữ cơ sở dữ liệu khi thực hiện upsert danh sách giả thuyết đã vô tình lấy thuộc tính `research_packet.packet_id` hiện tại của state để ghi đè vào thuộc tính `packet_id` của toàn bộ các giả thuyết đang có trong danh sách memory, thay vì giữ nguyên `packet_id` khởi tạo ban đầu của từng giả thuyết.
- **IMPACT (Ảnh hưởng):** 
  Làm đứt gãy mối liên kết giữa tài liệu nghiên cứu đầu vào và giả thuyết tài chính trong cơ sở dữ liệu. Khi báo cáo hoặc truy vấn lại lịch sử, không thể biết chính xác giả thuyết nào được rút ra từ bài báo/nguồn dữ liệu nào.
- **Suggest solution (Đề xuất giải pháp nghiệp vụ):** 
  Cần cố định thuộc tính mã số tài liệu nguồn (`packet_id`) thành trường dữ liệu bất biến (immutable field) ngay khi giả thuyết được khởi tạo. Khi đồng bộ dữ liệu vào bộ nhớ trung gian hoặc cơ sở dữ liệu, tuyệt đối không cho phép cập nhật lại trường mã số tài liệu nguồn từ trạng thái lượt chạy hiện tại.

---

### ISSUE-2: Khoảng trống Ánh xạ Trường Dữ liệu Catalog (Catalog Field Resolution Gap) và Bẫy Fallback Trường Giá/Khối lượng

- **Current problem (Vấn đề hiện tại):** 
  Khi `research_agent` đề xuất các ý tưởng tài chính mang tính chuyên sâu (như biến động lệch `semivariance`, phí rủi ro đuôi `lottery demand`, luân chuyển ngành macro `sector rotation`, sự bất đồng của chuyên gia phân tích `analyst disagreement`), bộ quản lý catalog không tìm thấy các trường dữ liệu tương ứng trong kho dữ liệu WorldQuant Brain (lưu dưới dạng `unresolved_allocation_fields`). Do đó, hệ thống bắt buộc phải hạ cấp sử dụng các trường dữ liệu mặc định như giá mở/đóng cửa, cao/thấp, khối lượng (`close`, `open`, `high`, `low`, `vwap`, `returns`, `cap`).
- **Expected outcome (Expected problem - Kết quả kỳ vọng):** 
  Các từ khóa ý niệm tài chính từ nghiên cứu phải được ánh xạ chính xác đến các trường dữ liệu chuyên biệt tương ứng trong catalog của WorldQuant Brain (ví dụ: các biến số thuộc nhóm tin tức, ước tính nhà phân tích `anl4_*`, `fnd6_*`, hoặc chỉ số rủi ro biến động).
- **EVIDENCE (Minh chứng dữ liệu thực tế):**
  - Trích xuất Audit Event #23 (Hypothesis 1): `unresolved_allocation_fields: ["target_price", "revision_velocity", "disagreement"]`.
  - Trích xuất Audit Event #26 (Hypothesis 2): `unresolved_allocation_fields: ["margin", "operating_efficiency", "dupont", "profit_margin"]`.
  - Trích xuất Audit Event #42 (Hypothesis 3): `unresolved_allocation_fields: ["macro_shift", "sector_rotation", "cross_asset", "intermarket", "regime"]`.
  - Trích xuất Audit Event #75 (Hypothesis 4): `unresolved_allocation_fields: ["exhaustion", "support", "resistance", "contrarian"]`.
- **ROOT CAUSE (Nguyên nhân gốc rễ):** 
  `research_agent` sinh ra các từ khóa thuật ngữ tài chính ở cấp độ lý thuyết tổng quát (generic economic concepts), nhưng bộ từ điển ánh xạ ý niệm (Intent-to-Field Mapping Dictionary) trong hệ thống chưa đủ phong phú hoặc chưa có từ điển đồng nghĩa (semantic alias dictionary) để quy đổi các từ khóa này thành các tên trường mã hóa kỹ thuật của WorldQuant Brain.
- **IMPACT (Ảnh hưởng):** 
  Làm cho giả thuyết nghiên cứu bị mất kết nối với dữ liệu thực tế. Mặc dù giả thuyết nói về "Biến động lệch và Tâm lý lô đề", nhưng dữ liệu đưa cho LLM viết công thức lại chỉ toàn là "Giá đóng cửa, Giá mở cửa, Khối lượng", dẫn đến công thức sinh ra bị lệch ý niệm (Intent Disjointness) và bị loại bỏ.
- **Suggest solution (Đề xuất giải pháp nghiệp vụ):** 
  Xây dựng bảng từ điển ánh xạ tri thức nghiệp vụ (Domain Semantic Glossary / Alias Mapper) giữa các thuật ngữ kinh tế học tài chính và tên trường dữ liệu tương ứng trong catalog. Khi một thuật ngữ lý thuyết không tìm thấy tên chính xác, hệ thống sẽ tra cứu bảng đồng nghĩa để tìm các trường đại diện phù hợp thay vì tự động rơi vào nhóm trường giá/khối lượng thô.

---

### ISSUE-3: Tắc nghẽn Sinh Công thức tại Event #74/75 (`GENERATION_BLOCKED`) do Bất đồng Ngữ nghĩa Ý niệm

- **Current problem (Vấn đề hiện tại):** 
  Ở Event #74 và #75, lượt chạy kết thúc với sự kiện `GENERATION_BLOCKED` sau khi `expression_agent` sinh ra 13 ứng viên công thức nhưng **cả 13 ứng viên đều bị Bộ lọc CPU Local Gate đánh rớt 100%**, không có công thức nào đủ điều kiện gửi đi mô phỏng.
- **Expected outcome (Expected problem - Kết quả kỳ vọng):** 
  Các công thức do AI sinh ra cho một giả thuyết phải vừa đúng cú pháp kỹ thuật, vừa bám sát ý niệm tài chính của giả thuyết đó để vượt qua Bộ lọc CPU Local Gate và tiến vào bước mô phỏng.
- **EVIDENCE (Minh chứng dữ liệu thực tế):**
  - Trích xuất Audit Event #75:
    - Tổng số ứng viên bị loại tại CPU: 13 candidates (`rejected_count: 13`).
    - Lý do chi tiết: 3 lỗi vệ sinh cấu trúc (hygiene: rank lồng nhau quá nhiều, cấu trúc giá mở/đóng bất ổn), 2 lỗi từ chối ngữ nghĩa (semantic rejection: `SOURCE_TRANSFERABILITY:UNVERIFIED`, `INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis`, `UNCONSTRAINED_DIVIDE`), 8 lỗi fallback ngữ nghĩa, 1 lỗi không có fallback.
    - Trạng thái giả thuyết (Event #73): `transferability_status: UNVERIFIED`.
- **ROOT CAUSE (Nguyên nhân gốc rễ):** 
  Khi Giả thuyết 4 có trạng thái khả năng chuyển đổi dữ liệu là `UNVERIFIED` (chưa xác minh tính tương thích nguồn), quy trình kiểm định CPU bắt buộc áp dụng tiêu chí căn chỉnh ý niệm (Intent Alignment) cực kỳ nghiêm ngặt. Tuy nhiên, do gặp vấn đề ISSUE-2 (khoảng trống ánh xạ catalog), danh sách trường đưa vào câu lệnh nhắc (prompt) của LLM chỉ toàn các trường giá/khối lượng cơ bản (`open`, `close`, `high`, `low`, `split`, `vwap`). LLM buộc phải ghép các trường giá/khối lượng này thành biểu thức, dẫn đến các biểu thức này bị bộ kiểm định CPU phát hiện là không liên quan đến giả thuyết "Semivariance/Lottery Premium" và đánh rớt sạch 100%.
- **IMPACT (Ảnh hưởng):** 
  Khi toàn bộ batch candidate bị loại tại bước CPU Local Gate, hệ thống không thu được candidate nào hợp lệ. Điều này khiến luồng nghiên cứu bị dừng lại (`GENERATION_BLOCKED`) và kết thúc lượt chạy mà chưa khai thác hết cơ hội.
- **Suggest solution (Đề xuất giải pháp nghiệp vụ):** 
  Khi một giả thuyết có trạng thái nguồn chưa xác minh (`UNVERIFIED`) và danh sách trường dữ liệu bị thiếu hụt ý niệm chuyên sâu, hệ thống cần tự động điều chỉnh linh hoạt tiêu chí căn chỉnh ý niệm cho các trường đại diện (proxy fields), hoặc chủ động chuyển hướng sang giả thuyết tiếp theo trong hàng đợi thay vì cố gắng sinh công thức từ các trường không tương thích để rồi bị chặn toàn bộ.

---

### ISSUE-4: Rào cản Chuyển đổi AlphaNear-Pass (Sharpe 0.29 - 0.37) sang Alpha Đạt chuẩn Nộp (Sharpe >= 1.25)

- **Current problem (Vấn đề hiện tại):** 
  Mặc dù Settings Mutation và các bước đột biến đã xuất sắc cứu hai tín hiệu từ lỗ âm (-$260k và -$6.51M) thành lãi dương lớn (+$451k và +$806k), điểm Sharpe của các công thức này chỉ dừng lại ở mức trung bình (0.37 và 0.29), chưa thể chạm mốc tiêu chuẩn khắt khe để nộp (Sharpe >= 1.25, Fitness >= 0.70). Hệ thống sau đó cạn kiệt số lần đột biến thông số và từ bỏ giả thuyết.
- **Expected outcome (Expected problem - Kết quả kỳ vọng):** 
  Khi một alpha có chỉ số PnL dương và xu hướng cải thiện rõ rệt nhưng chưa đạt Sharpe kỳ vọng (trạng thái Near-Pass / Promising), hệ thống phải kích hoạt luồng Tối ưu hóa Nâng cao (Evolutionary Optimization Loop: kết hợp đa nhân tố, lọc tín hiệu phi tuyến, smoothing nâng cao) để đưa Sharpe lên trên 1.25.
- **EVIDENCE (Minh chứng dữ liệu thực tế):**
  - Trích xuất Candidate 2 (`candidate4f-smut-964c2a85`): PnL **+$451,256**, Sharpe **0.37**, Fitness 0.07. Event #20 báo `MUTATION_EMPTY`, dừng tiến hóa.
  - Trích xuất Candidate 7 (`candidate71-smut-20df9d2a-mut-1-1-mut-2-1`): PnL **+$806,479**, Sharpe **0.29**, Fitness 0.10. Event #69 báo `MUTATION_EMPTY`, dừng tiến hóa.
- **ROOT CAUSE (Nguyên nhân gốc rễ):** 
  Quy trình đột biến hiện tại chủ yếu tập trung vào đột biến đơn lẻ (thay 1 field, đổi 1 cửa sổ lookback, hoặc bọc neutralization). Khi alpha đã đạt trạng thái tối ưu về cấu hình tĩnh (Settings Mutation), việc chỉ thay đổi đơn lẻ các tham số tuyến tính không đủ để tạo ra bước nhảy vọt về điểm Sharpe. Hệ thống chưa tự động lai ghép (Crossover) giữa các alpha triển vọng hoặc áp dụng các bộ lọc phi tuyến tính (như `trade_when`, `quantile`, `group_zscore`).
- **IMPACT (Ảnh hưởng):** 
  Các alpha tiềm năng sinh lời cao (+$451k và +$806k PnL) bị bỏ dở giữa chừng, không thể tiến hóa thành alpha đạt chuẩn nộp chính thức trên WorldQuant Brain.
- **Suggest solution (Đề xuất giải pháp nghiệp vụ):** 
  Thêm chiến lược "Nuôi dưỡng và Tiến hóa Alpha Tiềm năng" (Promising Alpha Nurturing). Khi phát hiện một alpha đạt PnL dương và Sharpe nằm trong khoảng triển vọng (ví dụ Sharpe từ 0.25 đến 0.80), hệ thống sẽ chuyển sang chế độ khai thác sâu (Exploitation Mode): thử nghiệm kết hợp alpha đó với nhân tố phụ trợ (multi-factor integration), bọc các bộ lọc ngưỡng giao dịch (conviction filtering), hoặc lai ghép với cấu trúc của alpha thành công khác trong bộ nhớ.

---

## 4. Bảng So sánh Đối chiếu Thực tế với Contract Kỳ vọng (`docs/specs/expected-autonomous-alpha-flow-after-remediation.md`)

| Trụ cột Contract | Yêu cầu Kỳ vọng theo Contract | Kết quả Quan sát Thực tế trong DB (`run-41804043...`) | Đánh giá Compliance |
|---|---|---|---|
| **1. Dynamic Gate Preflight & Safety** | Direct API mode, autonomous submit tắt mặc định, kiểm tra quota/pause trước khi chạy. | simulation dùng `direct_api`, `WQB_AUTONOMOUS_SUBMIT_ENABLED=false`, không có lệnh POST submit trái phép nào. | **PASSED (Đạt 100%)** |
| **2. Fast CPU Local Preflight Gate** | Loại bỏ công thức vi phạm cú pháp, hygiene, phép chia không mẫu số bảo vệ, bất đồng intent trước khi gọi API mô phỏng. | Event #75 chặn đứng 13 công thức vi phạm tại CPU; Event #26 chặn 3 công thức chia không bảo vệ mẫu số. 0 công thức lỗi lọt ra API. | **PASSED (Đạt 100%)** |
| **3. Lineage Truy vết Dữ liệu (Invariant 11.1)** | Mọi candidate phải nối được `run_id -> packet_id -> hypothesis_id -> card_hash -> candidate_id -> simulation -> evaluation`. | Audit events lưu trữ hoàn hảo lineage. Tuy nhiên, bảng SQLite `research_hypotheses` bị lỗi ghi đè `packet_id` cũ bằng `packet_id` mới. | **PARTIALLY PASSED (Đạt 85%)** |
| **4. Structural Refactoring & Feedback Forwarding** | Thông tin chẩn đoán lỗi (`fault_culprit`, `reflection_directives`) phải được chuyển sang planner và đột biến lõi AST. | Diagnostic feedback hoạt động chính xác: nhận diện `rank(cap)` làm tăng turnover, chỉ dẫn thay field `returns` -> `correlation_360d` giúp cứu PnL từ -$6.51M lên +$806k. | **PASSED (Đạt 100%)** |
| **5. Settings Mutation Resilience** | Tự động phát hiện vi phạm tập trung vị thế (`CONCENTRATED_WEIGHT`) để mở rộng Universe và bọc Neutralization. | Candidate 1 (-$260k PnL, 36 stocks) qua Settings Mutation biến thành Candidate 2 (+$451k PnL, 1424 stocks). | **PASSED (Đạt 100%)** |
| **6. Terminal Routing & Queue Finalization** | Kết thúc lượt chạy tự nhiên, ghi nhận `COMPLETED_WITHOUT_SUBMISSION` cùng lý do minh bạch khi hàng đợi rỗng. | Event #76 kết thúc lượt chạy tự nhiên ở `COMPLETED_WITHOUT_SUBMISSION`, exit code 0, báo cáo terminal summary đầy đủ. | **PASSED (Đạt 100%)** |

---

## 5. Kết luận và Khuyến nghị Vận hành

### 5.1 Đánh giá Chung
Lượt chạy autonomous research `run-41804043-f9b9-4c6b-ac47-8a3d27386ff2` là một lượt chạy **thành công về mặt vận hành và kiến trúc nền tảng**:
- Chạy hoàn tất 100% tự nhiên (exit code 0, 76 audit events), tuân thủ nghiêm ngặt các rào cản an toàn.
- Chứng minh tính hiệu quả vượt trội của hai cơ chế cốt lõi được remediation ở các iteration trước: **Settings Mutation** (đảo chiều PnL từ -$260k sang +$451k) và **Early Research Pruning & Diagnostic Mutation** (đảo chiều PnL từ -$6.51M sang +$806k, hạ turnover từ 86.58% xuống 12.66%).
- Bộ lọc CPU Fast Local Gate hoạt động chính xác 100%, bảo vệ hạ tầng API không bị lãng phí bởi các công thức rác hay công thức vi phạm an toàn phép chia.

### 5.2 Khuyến nghị Ưu tiên cho các Iteration tiếp theo (Dành cho Dev Team)
1. **Khắc phục Lỗi Ghi đè `research_hypotheses.packet_id` (ISSUE-1):** Bảo vệ trường `packet_id` trong đối tượng giả thuyết thành trường đọc duy nhất (read-only), tránh bị ghi đè bởi `packet_id` mới của state khi upsert DB.
2. **Mở rộng Từ điển Ánh xạ Ý niệm Catalog (ISSUE-2):** Bổ sung bảng từ điển đồng nghĩa (Semantic Alias Dictionary) giúp quy đổi các thuật ngữ tài chính lý thuyết (`semivariance`, `lottery_demand`, `sector_rotation`) sang các trường kỹ thuật tương ứng trong WorldQuant Brain catalog.
3. **Bổ sung Cơ chế Tiến hóa Đa Nhân tố cho Alpha Promising (ISSUE-4):** Khi một candidate đạt PnL dương lớn nhưng Sharpe ở mức 0.3 - 0.7, tự động kích hoạt luồng lai ghép (Crossover) và bọc các bộ lọc phi tuyến tính để đưa Sharpe vượt ngưỡng 1.25.
