# Báo cáo Audit Chuyên sâu Lượt chạy Autonomous Research Iteration 17

- **Trạng thái:** COMPLETED
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Đánh giá và audit toàn bộ luồng thực thi, dữ liệu state, chất lượng prompt LLM, bottleneck và độ tuân thủ contract của lượt chạy nghiên cứu tự động 100% tự nhiên (Run ID: `run-702eba51-8afa-4efd-9616-6e8afe2b3b7d` — exit code 0, 79 audit events).
- **Nguồn tham chiếu:** Cơ sở dữ liệu SQLite `.local/brain-research.db`, spec contract `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`, mã nguồn `src/brain_research/`.
- **Assumption:** Auditor subagent thực hiện truy vấn dữ liệu thực tế, đối soát codebase/log và viết báo cáo tài liệu; tuyệt đối KHÔNG chỉnh sửa bất kỳ file mã nguồn ứng dụng nào (.py, .ts, v.v.).
- **Câu hỏi mở:** Làm thế nào để cải thiện bộ sinh ứng viên dự phòng (`_catalog_fallback_expressions`) nhằm tránh bẫy phép chia không an toàn `UNCONSTRAINED_DIVIDE` khi cạn kiệt LLM candidates?
- **Người/agent tạo:** Auditor Subagent
- **Lịch sử thay đổi:**
  - 2026-09-15: Hoàn tất audit 79 audit events của `run-702eba51-8afa-4efd-9616-6e8afe2b3b7d` và khởi tạo báo cáo audit Iteration 17.

---

## 1. Tổng quan Lượt chạy Nghiên cứu (Run Summary)

Lượt chạy nghiên cứu tự động `run-702eba51-8afa-4efd-9616-6e8afe2b3b7d` đã kết thúc tự nhiên 100% không qua can thiệp (Exit code: 0).

- **Mã lượt chạy (Run ID):** `run-702eba51-8afa-4efd-9616-6e8afe2b3b7d`
- **Tổng số Audit Events:** 79 events ghi nhận trong bảng `audit_events` tại `.local/brain-research.db`.
- **Trạng thái kết thúc:** `COMPLETED_WITHOUT_SUBMISSION` (Hoàn thành chu kỳ nghiên cứu nhưng chưa phát sinh alpha đủ điều kiện submit).
- **Thống kê các sự kiện chính:**
  - `POLICY_LOADED`: 1 event (Policy `runtime-2026-09-15`)
  - `CATALOG_LOADED`: 1 event (Catalog `live-rich-2026-09-10`, 4367 fields, 66 operators)
  - `RESEARCH_PACKET_ACCEPTED`: 4 events (4 đợt nạp tài liệu nghiên cứu độc lập)
  - `RESEARCH_ALLOCATED`: 4 events (4 đợt phân bổ cơ hội nghiên cứu)
  - `HYPOTHESIS_ACCEPTED`: 4 events (4 giả thuyết được chấp nhận)
  - `EXPERIMENT_PLANNED`: 4 events (4 kế hoạch thử nghiệm được lập)
  - `CANDIDATES_GENERATED`: 3 events (Sinh candidate thành công cho 3 giả thuyết đầu)
  - `GENERATION_BLOCKED`: 1 event (Bị chặn ở giả thuyết thứ 4 do 100% ứng viên bị loại tại bộ lọc local CPU)
  - `STATIC_VALIDATION_PASSED`: 8 events
  - `CANDIDATE_UNIQUE`: 8 events
  - `EXTERNAL_RESULT_RECONCILED`: 8 events (8 lần gửi mô phỏng API WorldQuant BRAIN thành công)
  - `EVALUATION_COMPLETED`: 8 events (8 lần đánh giá tiêu chuẩn alpha)
  - `EXPERIMENT_ANALYZED`: 8 events (8 lần phân tích nguyên nhân thất bại)
  - `DECISION_MADE`: 8 events (5 lần `MUTATE_CANDIDATE`, 3 lần `NEW_HYPOTHESIS`)
  - `MUTATION_EMPTY`: 3 events (Cạn kiệt hướng đột phá candidate)
  - `MEMORY_PERSISTED`: 6 events (Lưu checkpoint bộ nhớ)

---

## 2. Phân tích Chuyên sâu 6 Nội dung Audit Bắt buộc

### Nội dung 1: Tổng thể Flow và Data/State Flow giữa các Node trong GraphState

#### 1.1. Phân tích chi tiết Tiến trình 79 Audit Events qua 4 Vòng lặp Giả thuyết

- **Vòng lặp 1 (Events #01 - #21): Giả thuyết 1 — Analyst Sentiment Drift**
  - **Packet 1 (`2b470db4-56d7-4107-8272-a0fad7925d92`):** Thu thập tài liệu arXiv (LLM trading & sentiment), FRED (UMCSENT), Quantpedia (0-DTE Options Skellam Framework).
  - **Hypothesis 1 (`hyp-4e6321cf27abff0ffc764f07`):** *"Earnings Surprise Drift & Long-Horizon Consensus Migration"*.
  - **Candidate 1:** `rank(multiply(ts_zscore(snt_buzz_ret,10),ts_zscore(ts_delta(anl4_fs_detail_estimates_basic_af_v4_nd_currency,5),20)))`.
  - **Mô phỏng & Đánh giá (Event #10 - #11):** Reconciled thành công. Đánh giá thất bại: Sharpe = -0.02, Fitness = -0.00, bị dính lỗi tập trung trọng số danh mục (`CONCENTRATED_WEIGHT`).
  - **Đột phá (Event #13 - #19):** Quyết định `MUTATE_CANDIDATE`, bọc `group_neutralize(..., subindustry)`. Đánh giá lần 2 thất bại (Sharpe = -0.15, Fitness = -0.05).
  - **Chuyển hướng (Event #20 - #21):** Báo lỗi `MUTATION_EMPTY` do không tạo thêm candidate mới hợp lệ. Quyết định `NEW_HYPOTHESIS` (Reason: `HYPOTHESIS_EXHAUSTED_CREATING_NEW`).

- **Vòng lặp 2 (Events #22 - #54): Giả thuyết 2 — High-Quality Capital Efficiency**
  - **Re-research (Event #22):** Kích hoạt nạp **Packet 2 (`09241d72-d18c-4bda-af0f-a1d538da2e23`)** từ arXiv (forecast dispersion) & FRED (PPIACO).
  - **Hypothesis 2 (`hyp-92cf59801a0945d5cd34ef68`):** *"High-Quality Capital Efficiency & Profitability Spread"*.
  - **Candidate 2:** Chuỗi trừ 6 biến `group_neutralize(subtract(subtract(subtract(subtract(subtract(zscore(sales),zscore(guidance)),zscore(working_capital)),zscore(ebitda)),zscore(operating_income)),zscore(assets)),pv13_h2_sector)`.
  - **Mô phỏng & Đánh giá (Event #29 - #31):** Đánh giá thất bại: Sharpe = -0.73, Fitness = -0.46. Phân tích chẩn đoán xác định `zscore(sales)` gây biến động mạnh.
  - **Đột phá lặp lại (Event #32 - #52):** Thực hiện 3 đợt đột phá biến đổi tham số `ts_decay_linear` (Events #35, #42, #49). Cả 3 lần mô phỏng đều thất bại với Sharpe âm sâu (-0.24 đến -0.25).
  - **Chuyển hướng (Event #53 - #54):** Báo lỗi `MUTATION_EMPTY`. Quyết định `NEW_HYPOTHESIS` (Reason: `HYPOTHESIS_EXHAUSTED_CREATING_NEW`).

- **Vòng lặp 3 (Events #55 - #73): Giả thuyết 3 — Intermarket Macro Shifts**
  - **Re-research (Event #55):** Kích hoạt nạp **Packet 3 (`54937b92-a5f2-4655-b253-7775fb2dad61`)** từ arXiv (sentiment & recommendation), FRED (BUSLOANS), NBER (OSHA spillover).
  - **Hypothesis 3 (`hyp-d9901ef1e0fed9145ff5cda1`):** *"Intermarket Macro Shifts & Sector Rotation"*.
  - **Candidate 3:** `ts_decay_linear(multiply(zscore(subtract(returns,multiply(beta_last_90_days_spy,ts_mean(returns,20)))),rank(log(cap))),5)`.
  - **Mô phỏng & Đánh giá (Event #62 - #64):** Đánh giá thất bại: Sharpe = -0.99, Turnover = 0.72 (vượt ngưỡng 0.70).
  - **Đột phá (Event #65 - #71):** Đột phá bọc `subindustry` neutralization. Đánh giá lại thất bại (Sharpe = -0.93, Turnover = 0.36).
  - **Chuyển hướng (Event #72 - #73):** Báo lỗi `MUTATION_EMPTY`. Quyết định `NEW_HYPOTHESIS`.

- **Vòng lặp 4 (Events #74 - #79): Giả thuyết 4 — Downside Volatility Asymmetry**
  - **Re-research (Event #74):** Kích hoạt nạp **Packet 4 (`d325cc11-9e2a-4ebb-b2a9-8ad37d7688e6`)** từ arXiv (PEAD & revenue surprise).
  - **Hypothesis 4 (`hyp-bbf7d6cbdc1b5087158ada9a`):** *"Downside Volatility Asymmetry & Semivariance Premium"*.
  - **Thất bại tại Nút Sinh ứng viên (Event #78):** `expression_agent` bị chặn (`GENERATION_BLOCKED`). 13/13 biểu thức ứng viên (cả từ LLM và từ bộ dự phòng fallback) bị loại hoàn toàn tại bộ lọc CPU Local Fast Gate.
  - **Kết thúc (Event #79):** `persist_memory` ghi nhận trạng thái `COMPLETED_WITHOUT_SUBMISSION`.

#### 1.2. Kiểm chứng các Đề xuất Điều chỉnh (Remediation) ở Iteration 16

1. **Giới hạn lồng toán tử cộng (`_catalog_fallback_expressions` nested add restriction <= 3 terms):**
   - **Bằng chứng code:** Tại `src/brain_research/application/generation.py` dòng 697 có đoạn mã:
     `if operator_name == "add" and len(terms) > 3: terms = terms[:3]`
   - **Kết quả kiểm chứng:** XÁC NHẬN ĐẠT. Không có biểu thức nào trong 79 events bị loại bởi bẫy lặp phép cộng quá 3 tầng (`ADDITIVE_ACCUMULATION_TRAP`).

2. **Ràng buộc `packet_id` khi Re-Research (Packet Binding on Re-Research):**
   - **Bằng chứng SQLite:** Tại Event #54 (sau khi Hyp 2 cạn kiệt), hệ thống phát `NEW_HYPOTHESIS`. Event #55 `research_agent` sinh **Packet 3 (`54937b92-a5f2-4655-b253-7775fb2dad61`)**. Tại Event #57, `hypothesis_agent` rút Hyp 3 từ `hypothesis_queue` và gán chính xác `packet_id = 54937b92-a5f2-4655-b253-7775fb2dad61` cho Hyp 3 và Hypothesis Card tương ứng.
   - **Kết quả kiểm chứng:** XÁC NHẬN ĐẠT. Sự liên kết dữ liệu giữa Packet mới nạp và Giả thuyết rút từ hàng đợi hoạt động hoàn toàn chính xác.

3. **Bảo toàn Ý định Trường Bắt buộc (Required Intent Preservation):**
   - **Bằng chứng SQLite:** Các payload sự kiện `CANDIDATES_GENERATED` (Events #07, #26, #59) đều lưu trữ đầy đủ danh sách `required_intent_fields` và khẳng định `required_field_preservation: true`.
   - **Kết quả kiểm chứng:** XÁC NHẬN ĐẠT.

#### 1.3. Phân tích Chi tiết Cơ chế Kích hoạt Re-Research tại Event #54

- **Hiện tượng:** Tại Event #53, candidate đột phá của Hyp 2 bị báo lỗi `MUTATION_EMPTY`. Ngay sau đó tại Event #54, nút `research_decision` đưa ra quyết định `NEW_HYPOTHESIS` và Graph lập tức kích hoạt `research_agent` (Event #55) để nạp Packet 3 mới thay vì lấy ngay giả thuyết trong hàng đợi.
- **Nguyên nhân kỹ thuật:** Trong hàm điều hướng `_route_after_research_decision` (file `persistence_nodes.py`), khi quyết định là `NEW_HYPOTHESIS`, hệ thống thực hiện kiểm tra `_should_refresh_packet_for_queue(current)`.
- **Cơ chế đánh giá:** Hàm kiểm tra xem chủ đề (`theme`) hoặc danh mục mục tiêu (`target_categories`) của giả thuyết đầu hàng đợi có khớp với `research_packet` hiện tại hay không. Do Hyp 3 trong hàng đợi thuộc chủ đề vĩ mô khác biệt với Packet 2 cũ, hàm trả về `True` (cần nạp lại tài liệu). Do đó, Graph điều hướng về `research_agent` để crawl/build Packet 3 chuẩn cho Hyp 3 trước khi bước vào `hypothesis_agent`.

---

### Nội dung 2: Chất lượng Context và Diagnostic Feedback giữa các LLM Nodes

#### 2.1. Phân tích Dòng truyền Context Chẩn đoán Thất bại

- **Dữ liệu chẩn đoán:** Nút `analyze` tạo ra báo cáo chẩn đoán chi tiết (ví dụ Event #12 chẩn đoán `snt_buzz_ret` gây nhiễu tần suất cao; Event #31 chẩn đoán `zscore(sales)` gây sụt giảm tài sản draw-down 37.6%). Dữ liệu này được đóng gói vào `diagnostic_culprits` và `reflection_directives`.
- **Sự chuyển tiếp sang LLM:** Dữ liệu chẩn đoán được chuyển đầy đủ vào GraphState và gửi tới `planner_agent` và `expression_agent` ở các lượt lặp tiếp theo.

#### 2.2. Hạn chế và Điểm nghẽn trong Tiếp thu Context của LLM

- **Current problem (Vấn đề hiện tại):**
  Mặc dù `expression_agent` nhận được đầy đủ danh sách các thành phần gây lỗi (`diagnostic_culprits: ['zscore(sales)', 'sales']`) và các chỉ dẫn phản hồi (`reflection_directives`), nhưng trong các vòng lặp đột phá (Mutation Loop) của Giả thuyết 2 (Events #31 - #53), mô hình LLM đã không thực hiện tái cấu trúc (refactor) hoặc đơn giản hóa cây toán học bị lỗi.
  - *Dẫn chứng:* Công thức ban đầu ở Event #26 chứa chuỗi trừ 6 biến phức tạp:
    `subtract(subtract(subtract(subtract(subtract(zscore(sales),zscore(guidance)),zscore(working_capital)),zscore(ebitda)),zscore(operating_income)),zscore(assets))` có Sharpe âm nặng (-0.73).
  - Ở 3 lần đột phá tiếp theo (Events #38, #45, #52), LLM giữ nguyên 100% cây trừ 6 biến lỗi này và chỉ bọc thêm các toán tử `ts_decay_linear(..., 5)` và `ts_decay_linear(..., 20)` ở bên ngoài. Kết quả là chỉ số Sharpe vẫn giữ nguyên mức âm sâu (-0.24 đến -0.25), gây lãng phí 3 lần mô phỏng API.
- **Expected outcome (Expected problem - Kết quả kỳ vọng):**
  Khi một công thức alpha bị chẩn đoán có cấu trúc toán học lỗi hoặc chỉ số hiệu quả quá kém (Sharpe âm sâu), LLM ở bước đột phá phải nhận diện được các nhánh cây toán học bị cấm lặp lại (`forbidden_unchanged_subtrees`), từ đó chủ động tái cấu trúc toán học, thay thế biến lỗi hoặc giản lược công thức thành các cấu trúc gọn hơn.
- **Suggest solution (Giải pháp đề xuất theo ngôn ngữ nghiệp vụ):**
  - *Quy tắc tái cấu trúc biểu thức lỗi:* Bổ sung quy định kiểm duyệt nghiệp vụ trong câu lệnh hướng dẫn (prompt directive): Cấm tuyệt đối việc giữ nguyên công thức toán học bị chẩn đoán kém hiệu quả để chỉ bọc thêm các hàm làm mượt hoặc trung hòa bên ngoài.
  - *Yêu cầu biến đổi thuật toán cốt lõi:* Khi một công thức alpha bị từ chối do chỉ số kinh tế kém, bước đột phá bắt buộc mô hình phải thay đổi thuật toán toán học cốt lõi (ví dụ: chuyển từ phép trừ chuỗi nhiều biến sang phép tính tỷ lệ tài chính chuẩn hoặc phép so sánh tương đối).

---

### Nội dung 3: Hardcode, Assumption, Bias, Bottleneck và Redundant Work trong Luồng

#### 3.1. Tự động Đè Cấu hình Mô phỏng (Hardcoded Simulation Settings Escalation)

- **Current problem (Vấn đề hiện tại):**
  Tại nút `research_decision` (file `decision_nodes.py`), khi phát hiện ứng viên gặp lỗi tập trung trọng số (`CONCENTRATED_WEIGHT`) hoặc PnL > $200k, hệ thống tự động ghi đè cấu hình mô phỏng cứng thành: `universe="TOP3000"`, `decay="4"`, `neutralization="SUBINDUSTRY"`, `truncation="0.05"`.
  - *Dẫn chứng:* Tại Event #13, #32, #65, cấu hình mô phỏng bị đè tự động. Việc đè cứng cấu hình `SUBINDUSTRY` và `TOP3000` cho mọi ứng viên làm triệt tiêu các đặc tính nghiên cứu riêng biệt của những giả thuyết vĩ mô (Macro Shifts) hoặc ngành (Sector Rotation) vốn đòi hỏi không gian đầu tư và phương pháp trung hòa nhóm khác.
- **Expected outcome (Expected problem - Kết quả kỳ vọng):**
  Cấu hình mô phỏng phải tuân thủ định hướng kinh tế của Giả thuyết Card gốc (Hypothesis Card) thay bị đè cứng bởi quy tắc chung cho mọi ứng viên.
- **Suggest solution (Giải pháp đề xuất theo ngôn ngữ nghiệp vụ):**
  Chuyển quyền quyết định không gian danh mục và phương pháp trung hòa rủi ro về cho Giả thuyết Card định hướng. Chỉ áp dụng việc mở rộng danh mục đầu tư khi Giả thuyết Card cho phép, tránh việc tự động áp đặt một cấu hình mô phỏng duy nhất cho tất cả các loại tín hiệu alpha khác nhau.

#### 3.2. Lặp lại Mô phỏng Thừa đối với Ứng viên Alpha Hiệu suất Quá Kém (Redundant Simulation Loop)

- **Current problem (Vấn đề hiện tại):**
  Hệ thống vẫn tiến hành 2-3 đợt đột phá mô phỏng đối với các ứng viên alpha có chỉ số Sharpe âm rất sâu (Sharpe = -0.73 ở Giả thuyết 2, Sharpe = -0.99 ở Giả thuyết 3).
  - *Dẫn chứng:* Events #31 - #52 tốn 3 lần mô phỏng API cho công thức âm Sharpe nặng mà không cải thiện được kết quả (Sharpe chỉ thay đổi nhẹ từ -0.73 lên -0.24 rồi đứng yên), làm tiêu tốn thời gian thực thi và hạn ngạch (quota) mô phỏng API.
- **Expected outcome (Expected problem - Kết quả kỳ vọng):**
  Những công thức alpha có hiệu suất toán học quá kém (Sharpe âm sâu dưới ngưỡng tối thiểu) cần được loại bỏ sớm (early pruning) để chuyển sang giả thuyết mới, không lãng phí tài nguyên mô phỏng cho các tinh chỉnh nhỏ.
- **Suggest solution (Giải pháp đề xuất theo ngôn ngữ nghiệp vụ):**
  Thiết lập cơ chế cắt lỗ nghiên cứu (Early Research Pruning): Khi một công thức alpha ban đầu thu được kết quả chỉ số Sharpe âm sâu (dưới -0.50), hệ thống phải lập tức hủy bỏ hướng nghiên cứu đó và chuyển sang giả thuyết mới thay vì thực hiện các vòng đột phá mô phỏng tốn kém.

#### 3.3. Phép chia Không An toàn trong Bộ Sinh Ứng viên Dự phòng (`_catalog_fallback_expressions`)

- **Current problem (Vấn đề hiện tại):**
  Hàm sinh ứng viên dự phòng `_catalog_fallback_expressions` (file `generation.py`) sử dụng thuật toán gộp toán tử chia `_fold("divide", terms)` tạo ra các chuỗi phép chia thô như `divide(divide(zscore(A), zscore(B)), zscore(C))`.
  - *Dẫn chứng:* Các biểu thức này 100% bị bộ kiểm định CPU local gate từ chối với lý do phép chia không có bảo vệ mẫu số (`UNCONSTRAINED_DIVIDE`). Điều này khiến toàn bộ 8 ứng viên dự phòng tại Event #78 bị loại sạch, dẫn đến bẫy tắc nghẽn sinh alpha (`GENERATION_BLOCKED`).
- **Expected outcome (Expected problem - Kết quả kỳ vọng):**
  Mọi biểu thức alpha dự phòng được tạo ra từ danh mục mẫu phải bảo đảm tính an toàn toán học (luôn có hàm bảo vệ mẫu số tránh lỗi chia cho 0) để luôn vượt qua bộ lọc CPU nội bộ.
- **Suggest solution (Giải pháp đề xuất theo ngôn ngữ nghiệp vụ):**
  Chuẩn hóa danh mục công thức dự phòng nghiệp vụ: Loại bỏ hoàn toàn thuật toán ghép phép chia thô. Mọi công thức dự phòng liên quan đến phép chia phải tự động tích hợp cơ chế bảo vệ rủi ro mẫu số bằng 0 (chẳng hạn như cộng thêm hằng số an toàn hoặc giới hạn biên mẫu số) trước khi đưa vào kiểm tra.

---

### Nội dung 4: Candidate/Expression Repetition và Generation Trap (`GENERATION_BLOCKED` tại Event #77 - #78)

#### 4.1. Phân tích Nguyên nhân Gốc rễ của Sự kiện `GENERATION_BLOCKED` tại Event #78

- **Bối cảnh sự kiện:**
  - Tại Event #76, Giả thuyết 4 (`hyp-bbf7d6cbdc1b5087158ada9a` — *Downside Volatility Asymmetry*) được rút từ hàng đợi.
  - Tại Event #77, `planner_agent` lập kế hoạch `plan-00189346`. Trạng thái kiểm duyệt trường dữ liệu đạt `PARTIAL`.
  - Tại Event #78, `expression_agent` tiến hành sinh batch ứng viên và phát sự kiện `GENERATION_BLOCKED` với thông số: `rejected_count: 13`, lý do từ chối: `{"hygiene": 4, "semantic_rejection": 1, "semantic_fallback_rejection": 8, "fallback_unavailable": 1}`.
- **Phân tích nguyên nhân chi tiết:**
  1. **Thất bại từ LLM (5 biểu thức):**
     - 4 biểu thức bị loại bởi quy tắc vệ sinh cú pháp (`hygiene`): 1 công thức vi phạm lồng phép xếp hạng nhóm (`too many rank transforms` khi lồng `group_rank` nhiều tầng); 3 công thức vi phạm cấu trúc biến động giá mở/đóng cửa (`unstable close/open spread topology`).
     - 1 biểu thức bị loại bởi bộ kiểm định ngữ nghĩa do chứa phép chia không an toàn (`UNCONSTRAINED_DIVIDE`) và nguồn tài liệu chưa xác minh (`SOURCE_TRANSFERABILITY:UNVERIFIED`).
  2. **Thất bại từ Bộ dự phòng Fallback (8 biểu thức):**
     - Do 100% biểu thức từ LLM bị từ chối, hệ thống kích hoạt bộ sinh dự phòng `_catalog_fallback_expressions`.
     - Tuy nhiên, như đã phân tích tại Mục 3.3, bộ sinh dự phòng đã tạo ra 8 công thức chứa chuỗi phép chia thô dạng `divide(divide(divide(zscore(split), zscore(close)), ...))`.
     - Cả 8 công thức dự phòng này đều bị bộ lọc CPU local gate loại bỏ ngay lập tức do lỗi `UNCONSTRAINED_DIVIDE` và lệch ý định kinh tế (`INTENT_ALIGNMENT_LOW`).
  3. **Hậu quả:** Hệ thống rơi vào trạng thái `fallback_unavailable` (không còn ứng viên dự phòng nào đạt chuẩn), buộc Graph phải chặn luồng tại Event #78 và dừng lượt chạy ở Event #79 với trạng thái `COMPLETED_WITHOUT_SUBMISSION`.

#### 4.2. Khung Giải pháp Khắc phục Bẫy Sinh Alpha (Generation Trap)

- **Current problem:** Lỗi `GENERATION_BLOCKED` xảy ra khi cả LLM và bộ dự phòng đều sinh ra công thức vi phạm quy tắc an toàn CPU local gate.
- **Expected outcome:** Nút sinh alpha phải đảm bảo luôn sản xuất được ít nhất 1-2 ứng viên alpha đạt chuẩn an toàn toán học và ngữ nghĩa để gửi đi mô phỏng API.
- **Suggest solution (Ngôn ngữ nghiệp vụ):**
  - *Cơ chế tự sửa lỗi cú pháp cho LLM:* Khi LLM sinh công thức bị lỗi cú pháp xếp hạng hoặc biến động giá, hệ thống cần tự động điều hướng sửa lỗi dựa trên quy tắc chuẩn hóa toán học trước khi đưa qua bộ lọc.
  - *Tái thiết kế bộ mẫu dự phòng an toàn tuyệt đối:* Thay thế bộ thuật toán sinh công thức thô bằng danh mục các công thức mẫu nghiệp vụ đã được chứng minh an toàn toán học (100% vượt qua kiểm tra CPU), đảm bảo luồng nghiên cứu không bao giờ bị dừng đột ngột do thiếu ứng viên dự phòng.

---

### Nội dung 5: Đánh giá Chuyên sâu dành riêng cho `research_agent`

#### 5.1. Tính Độc lập và Sự Mới mẻ của Nghiên cứu qua các Iterations

- **Bằng chứng dữ liệu SQLite (`audit_events` payload):**
  - *Lượt 1 (Event #03):* Truy vấn tài liệu arXiv về LLM Trading & Sentiment (`cs.CL`, `q-fin.PM`), FRED (UMCSENT Sentiment Index), Quantpedia (0-DTE Options Skellam Framework).
  - *Lượt 2 (Event #22):* Truy vấn tài liệu arXiv với từ khóa Forecast Dispersion & Analyst Disagreement (`start=20`), FRED (PPIACO Producer Price Index).
  - *Lượt 3 (Event #55):* Truy vấn tài liệu arXiv với từ khóa Target Price & Recommendation Change (`start=40`), FRED (BUSLOANS Commercial Loans), NBER (Spillover Effects of OSHA Inspections).
  - *Lượt 4 (Event #74):* Truy vấn tài liệu arXiv với từ khóa Post-Earnings Announcement Drift & PEAD (`start=60`).
- **Đánh giá:** Nút `research_agent` hoạt động rất tốt về mặt độc lập và tìm kiếm tri thức mới. Việc áp dụng công thức dịch chuyển chỉ số tìm kiếm `start_offset = (retrigger_count * 20) % 200` giúp mỗi đợt re-research thu thập được các bài báo академи và chuỗi dữ liệu kinh tế FRED hoàn toàn mới mẻ, không bị lặp lại tài liệu cũ.

#### 5.2. Mức độ Sử dụng Context Nghiên cứu ở các Nút Downstream

- **Current problem (Vấn đề hiện tại):**
  Mặc dù `research_agent` thu thập được nhiều bài báo và dữ liệu kinh tế vĩ mô rất phong phú (như mô hình định giá quyền chọn 0-DTE của Quantpedia hay tác động lan tỏa kiểm tra OSHA từ NBER), nhưng các tri thức định lượng chi tiết này **chưa được chuyển hóa triệt để** vào công thức alpha ở các nút downstream (`planner_agent` và `expression_agent`).
  - *Dẫn chứng:* `research_manager` và `planner_agent` chỉ trích xuất tên các trường dữ liệu (`field_intent_map` như `snt_buzz_ret`, `sales`, `ebitda`), trong khi toàn bộ nội dung tóm tắt bài báo (abstract text) và lập luận toán học định lượng trong bài báo bị bỏ qua, làm cho tri thức bài báo nghiên cứu mang tính hình thức ở bước sinh công thức.
- **Expected outcome (Expected problem - Kết quả kỳ vọng):**
  Tri thức từ tài liệu nghiên cứu thu thập được phải được cô đọng thành các mẫu công thức toán học hoặc mối quan hệ kinh tế định lượng cụ thể để hướng dẫn LLM ở bước sinh alpha.
- **Suggest solution (Giải pháp đề xuất theo ngôn ngữ nghiệp vụ):**
  Bổ sung bước tổng hợp tri thức định lượng (Quantitative Insight Extraction): Nút nghiên cứu cần tự động trích xuất các công thức toán học mẫu hoặc quy tắc kết hợp biến số từ các bài báo академи thu thập được, biến chúng thành gợi ý cấu trúc công thức cho nút sinh alpha thay vì chỉ truyền danh sách từ khóa tên trường dữ liệu.

---

### Nội dung 6: So sánh Thực tế Lượt chạy với Contract Kỳ vọng (`expected-autonomous-alpha-flow-after-remediation.md`)

Bảng đối soát chi tiết giữa thực tế lượt chạy `run-702eba51-8afa-4efd-9616-6e8afe2b3b7d` và hợp đồng kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`:

| Tiêu chí Contract Kỳ vọng | Trạng thái Thực tế | Dẫn chứng Chi tiết & Kết luận Audit |
|---|---|---|
| **1. Chuỗi Lineage Bất biến (Contract 11.1)** | **ĐẠT (PASSED)** | Khai thác dữ liệu SQLite cho thấy phép join `run_id -> packet_id -> hypothesis_id -> card_hash -> candidate_id -> operation_key -> evaluation -> experiment -> decision` duy trì 100% tính toàn vẹn trên tất cả 79 audit events. |
| **2. Bộ lọc Local CPU Fast Gate (Contract 5.1)** | **ĐẠT (PASSED)** | 100% biểu thức vi phạm cú pháp AST, lồng toán tử quá mức hoặc chứa phép chia thô đều bị chặn tại local CPU gate (Event #78 chặn 13/13 biểu thức lỗi). Không có ứng viên lỗi nào bị gửi vô lý sang API WorldQuant. |
| **3. Re-research & Packet Binding (Contract 4.2 & 6)** | **ĐẠT (PASSED)** | Khi đợt re-research xảy ra ở Event #54, Packet 3 mới (`54937b92...`) được nạp và `hypothesis_agent` đã cập nhật chính xác `packet_id` mới vào Hyp 3 và Hypothesis Card tương ứng (Event #57). |
| **4. Kiểm soát Quyết định PROMOTE (Contract 5.5)** | **ĐẠT (PASSED)** | Tuyệt đối không xuất hiện quyết định `PROMOTE` bất hợp lệ khi ứng viên chưa đạt chuẩn evaluation (`passed=false`). 8 candidate thất bại đều được chuyển đúng sang `MUTATE_CANDIDATE` hoặc `NEW_HYPOTHESIS`. |
| **5. An toàn cho Biểu thức Dự phòng Fallback (Contract 5.1)** | **KHÔNG ĐẠT (FAILED)** | Bộ sinh biểu thức dự phòng `_catalog_fallback_expressions` tạo ra các chuỗi phép chia thô không an toàn (`UNCONSTRAINED_DIVIDE`), dẫn đến 100% ứng viên dự phòng bị CPU gate loại bỏ, gây ra sự kiện `GENERATION_BLOCKED` tại Event #78. |
| **6. Tái cấu trúc Cây toán học khi Đột phá (Contract 5.4)** | **KHÔNG ĐẠT (FAILED)** | Mô hình LLM ở bước đột phá (Mutation) lặp lại nguyên vẹn cây trừ 6 biến bị lỗi Sharpe âm (-0.73) ở Giả thuyết 2 trong 3 vòng lặp liên tiếp, chỉ bọc thêm hàm mượt bên ngoài mà không tái cấu trúc lại sơ đồ toán học cốt lõi. |
| **7. Trạng thái Kết thúc Luồng Nghiên cứu (Contract 6 & 8)** | **ĐẠT (PASSED)** | Luồng nghiên cứu kết thúc an toàn với trạng thái `COMPLETED_WITHOUT_SUBMISSION`, có terminal summary rõ ràng ghi nhận lý do dừng do cạn kiệt ứng viên đạt chuẩn, không tự nhận gửi thành công khi chưa đủ điều kiện. |

---

## 3. Tổng hợp Khuyến nghị và Hướng Khắc phục cho Iteration 18

Dựa trên kết quả audit chuyên sâu, Auditor đề xuất 4 nhóm giải pháp nâng cấp nghiệp vụ cho lượt chạy Iteration 18:

1. **Chuẩn hóa danh mục công thức dự phòng an toàn (Fix Fallback Generator):**
   Thay thế hoàn toàn thuật toán ghép phép chia thô trong `_catalog_fallback_expressions` bằng danh mục các cấu trúc công thức mẫu nghiệp vụ đạt chuẩn an toàn toán học 100%, bảo đảm không bao giờ xảy ra lỗi `UNCONSTRAINED_DIVIDE` làm tắc nghẽn luồng (`GENERATION_BLOCKED`).

2. **Quy định bắt buộc Tái cấu trúc Biểu thức lỗi khi Đột phá (Enforce Subtree Refactoring):**
   Bổ sung chỉ dẫn nghiệp vụ chặt chẽ cho bước đột phá alpha: Khi một công thức bị chẩn đoán có chỉ số kinh tế kém (Sharpe âm), mô hình bắt buộc phải loại bỏ hoặc thay thế thuật toán cốt lõi bị lỗi (`forbidden_unchanged_subtrees`), cấm lặp lại nguyên vẹn công thức cũ để chỉ bọc thêm các hàm làm mượt bên ngoài.

3. **Bổ sung Cơ chế Cắt lỗ Nghiên cứu Sớm (Early Research Pruning):**
   Khi ứng viên alpha ban đầu đạt chỉ số Sharpe âm sâu (dưới -0.50), hệ thống cần lập tức dừng hướng đột phá tham số của giả thuyết đó để chuyển sang giả thuyết mới, tránh lãng phí 2-3 đợt mô phỏng API không hiệu quả.

4. **Khai thác Tri thức bài báo Định lượng vào Công thức Alpha (Quantitative Paper Insight Integration):**
   Nâng cấp nút nghiên cứu để trích xuất các công thức toán học mẫu và cơ chế kinh tế định lượng từ các bài báo академи thu thập được, biến chúng thành các gợi ý cấu trúc công thức toán học cho bước sinh alpha thay vì chỉ truyền danh sách từ khóa tên trường dữ liệu.
