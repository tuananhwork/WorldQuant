# Báo cáo Audit Lượt Chạy Alpha Research (run_id: run-52654b48-021e-44b4-a644-0f9c84121c2f)

**Trạng thái:** COMPLETED  
**Ngày cập nhật:** 2026-09-14  
**Mục tiêu:** Audit toàn bộ lượt chạy `run-52654b48-021e-44b4-a644-0f9c84121c2f`, đánh giá data/state flow, chất lượng context/prompt của LLM nodes, hiện tượng bẫy sinh công thức, và so sánh với spec đối chiếu tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.  
**Nguồn tham chiếu:** `.local/brain-research.db`; `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`; `src/brain_research/graph/autonomous.py`; `src/brain_research/agents/research_agent.py`; `src/brain_research/application/pipeline_contracts.py`; `src/brain_research/application/generation.py`; `src/brain_research/application/service.py`.  
**Assumption:** Đợt audit thực hiện ở chế độ READ-ONLY trên cơ sở dữ liệu SQLite local `.local/brain-research.db` và mã nguồn hiện tại của hệ thống.  
**Câu hỏi mở:** Cần thống nhất quy tắc aliasing danh mục (category aliases) ở tất cả các node trong pipeline để loại bỏ hoàn toàn hiện tượng lệch contract giữa research manager, experiment planner và browser simulate.  
**Tác giả / Agent:** Auditor Subagent  
**Change log:** 2026-09-14 — Khởi tạo báo cáo audit chi tiết cho lượt chạy run-52654b48-021e-44b4-a644-0f9c84121c2f.

---

## I. Tổng quan lượt chạy và Kết quả đối chiếu Spec

Lượt chạy `run-52654b48-021e-44b4-a644-0f9c84121c2f` được thực hiện với policy `runtime-2026-09-14`, chủ đề `ANALYST_SENTIMENT` (`analyst_consensus`), mục tiêu khám phá cơ hội *"Sell-Side Disagreement & Target Price Revision Velocity"*.

Kết quả chung: Lượt chạy kết thúc ở trạng thái **BLOCKED** ngay tại node `browser_simulate` trước khi tiến hành simulation thực tế. Không có simulation nào được thực thi trên platform WorldQuant Brain.

### Bảng so sánh giữa Thực tế lượt chạy và Spec Kỳ vọng (`expected-autonomous-alpha-flow-after-remediation.md`)

| Thành phần / Node | Trạng thái Kỳ vọng theo Spec | Thực tế Lượt chạy (Evidence DB/Logs) | Đánh giá / Lệch pha |
| :--- | :--- | :--- | :--- |
| **Policy & Catalog Loading** | Tải policy v2 enforced, catalog live-rich đầy đủ fields/operators. | Node `load_policy` và `load_catalog` đã tải policy `runtime-2026-09-14` và catalog `live-rich-2026-09-10` (4.367 fields, 66 operators). | **ĐẠT** |
| **Research Agent** | Tìm kiếm nguồn nghiên cứu mới, thu thập bài báo/macro/news phù hợp chủ đề, truyền dữ liệu mới downstream. | Nhận 3 nguồn tĩnh (arXiv, FRED, Quantpedia). Cơ chế `resolve_packet` bị short-circuit khi có `existing` packet, khiến các iteration lặp lại 100% dữ liệu cũ. | **LỆCH PHÁ (Nghiêm trọng)** |
| **Research Manager** | Khởi tạo `allocation_contract` khớp chính xác danh mục dữ liệu vật lý và ý định kinh tế. | Tạo `allocation_contract` với `target_categories: ["Analyst", "Sentiment"]`. | **LỆCH PHA CONTRACT** |
| **Hypothesis & Planner Agent** | Chuyển tiếp hợp đồng allocation đồng bộ vào `experiment_plan`. | `planner_agent` sao chép nguyên trạng `["Analyst", "Sentiment"]` vào `plan.parameters["allocation_contract"]`. | **LỆCH PHA CONTRACT** |
| **Expression Agent** | Sinh candidate đa dạng, đúng cú pháp AST, dùng 100% trường có sẵn trong catalog. | Sinh 8 candidate: 3 bị từ chối do `UNSUPPORTED_FIELD`, 2 bị từ chối do `structural_repeat`, 3 candidate còn lại chỉ là biến thể toán học đơn giản của 2 trường `anl4_fs_detail_estimates_basic_af_v4_nd_eps_median` và `snt_value`. | **LỆCH PHA (Bẫy thế hệ)** |
| **Browser Simulate & Contract Gate** | Xác minh hợp đồng allocation trước simulation; tiến hành mô phỏng nếu qua gate. | Bị **BLOCKED** tại `browser_simulate` với lý do `ALLOCATION_CONTRACT_PLAN_CATEGORIES_MISSING:news`. | **THẤT BẠI (Blocker)** |

---

## II. Chi tiết các Phát hiện Audit (Findings)

---

### Finding 1: Lỗi Lệchpha Hợp đồng Danh mục (Category Contract Mismatch) gây BLOCK Lượt chạy tại `browser_simulate`

#### 1. Vấn đề hiện tại (Current Problem)
Lượt chạy `run-52654b48-021e-44b4-a644-0f9c84121c2f` bị dừng khẩn cấp và chuyển sang trạng thái `BLOCKED` ngay tại node `browser_simulate`. Nguyên nhân được ghi nhận trong audit log là `ALLOCATION_CONTRACT_PLAN_CATEGORIES_MISSING:news`. Candidate không thể đi tiếp vào bước mô phỏng (simulation) dù đã vượt qua bước Static Validation và Deduplication.

#### 2. Trạng thái kỳ vọng (Expected Behavior)
Hợp đồng phân bổ (`allocation_contract`) phải duy trì tính đồng nhất tuyệt đối về tên danh mục dữ liệu (`target_categories`) xuyên suốt từ `research_manager` -> `hypothesis_agent` -> `planner_agent` -> `browser_simulate`. Danh mục dữ liệu đề xuất trong kế hoạch thử nghiệm phải trùng khớp với danh mục dữ liệu được kiểm tra tại gate bảo vệ hợp đồng.

#### 3. Bằng chứng thực tế (Evidence)
- **Log Audit Event tại `research_manager`**:
  ```json
  "allocation_contract": {
    "allocation_id": "alloc-bd996fe7",
    "selected_theme": "ANALYST_SENTIMENT",
    "target_categories": ["Analyst", "Sentiment"]
  }
  ```
- **Log Audit Event tại `planner_agent`**:
  ```json
  "plan_contract": {
    "target_categories": ["Analyst", "Sentiment"]
  }
  ```
- **Log Audit Event tại `browser_simulate`**:
  ```json
  "event": "ALLOCATION_CONTRACT_BLOCKED",
  "payload": {
    "reasons": ["ALLOCATION_CONTRACT_PLAN_CATEGORIES_MISSING:news"]
  }
  ```

#### 4. Nguyên nhân gốc rễ (Root Cause)
Tồn tại sự bất đồng bộ trong logic xử lý bí danh danh mục (category aliases) giữa node quản lý phân bổ và node kiểm tra hợp đồng:
1. `research_manager` khởi tạo hợp đồng với `target_categories = ["Analyst", "Sentiment"]`.
2. `planner_agent` sao chép trực tiếp mảng này vào `experiment_plan.parameters["allocation_contract"]`.
3. Khi đến node `browser_simulate`, hàm kiểm tra hợp đồng `_allocation_contract_mismatches()` gọi `_allocation_contract_targets()`. Dựa trên quy tắc ánh xạ bí danh cho theme `ANALYST_CONSENSUS` (`ANALYST_SENTIMENT`), `_allocation_contract_targets()` tự động chuyển đổi từ khóa `"Sentiment"` thành danh mục chuẩn trên platform là `"News"` (vì danh mục vật lý trong catalog ghi là `News`).
4. Kết quả là `_allocation_contract_targets()` kỳ vọng danh mục phải là `["Analyst", "News"]`.
5. Hàm kiểm tra so sánh danh mục kỳ vọng (`"news"`) với danh mục có trong hợp đồng của plan (`"sentiment"`). Do thiếu `"news"`, hệ thống kích hoạt lỗi `ALLOCATION_CONTRACT_PLAN_CATEGORIES_MISSING:news` và phong tỏa lượt chạy.

#### 5. Tác động (Impact)
Tất cả các lượt chạy thuộc chủ đề `ANALYST_SENTIMENT` / `ANALYST_CONSENSUS` sử dụng danh mục `"Sentiment"` đều bị block 100% tại bước `browser_simulate`, gây lãng phí tài nguyên LLM đã dùng ở các bước trước và làm ngưng trệ hoàn bộ luồng nghiên cứu tự động.

#### 6. Giải pháp đề xuất (Suggested Solution)
- **Về mặt nghiệp vụ**: Chuẩn hóa khái niệm danh mục dữ liệu ngay từ bước lập kế hoạch. Chuyển đổi toàn bộ các từ khóa danh mục trừu tượng (như `Sentiment`) thành tên danh mục vật lý chuẩn trên platform (như `News`) ngay tại thời điểm tạo hợp đồng phân bổ (`allocation_contract`), trước khi hợp đồng được chuyển giao cho planner và browser simulate.

---

### Finding 2: `research_agent` Bị Đóng Băng Dữ Liệu (Stagnation) và Trùng Lặp 100% Qua Các Iterations

#### 1. Vấn đề hiện tại (Current Problem)
`research_agent` không thực hiện bất kỳ hoạt động tìm kiếm hay thu thập tri thức mới nào sau iteration đầu tiên. Dữ liệu nghiên cứu (`research_packet`) được giữ nguyên 100% qua tất cả các lượt lặp (iterations) của hệ thống.

#### 2. Trạng thái kỳ vọng (Expected Behavior)
Trong mỗi iteration mới hoặc khi một nhánh giả thuyết bị thất bại, `research_agent` phải chủ động truy vấn các nguồn tri thức bên ngoài (arXiv, SEC, NBER, OECD, tin tức tài chính) để tìm kiếm các bằng chứng mới, từ khóa mới và cơ chế kinh tế mới nhằm hỗ trợ cải thiện alpha downstream.

#### 3. Bằng chứng thực tế (Evidence)
- **Mã nguồn `src/brain_research/agents/research_agent.py` (Dòng 167)**:
  ```python
  def resolve_packet(self, *, existing, seed, topic, provider=None, category=None):
      if existing is not None:
          return existing  # Short-circuit ngay lập tức nếu đã có packet trong state!
  ```
- **Dữ liệu DB bảng `research_packets`**:
  Trong số 91 `research_packets` lưu trong SQLite, các packet thuộc cùng một `run_id` có `packet_hash` trùng khớp tuyệt đối (`62dc79556a7027a16113b25129d9ac251d0a4d84d4d14bd3a6f91443de75402d`).
- **Từ khóa trích xuất bị nhiễu**: Các `target_proxies` trích xuất từ văn bản thô bài báo chứa các chuỗi từ ngữ vô nghĩa về mặt định lượng như: `"under_factor"`, `"extend_factor"`, `"framework_factor"`, `"atmaz_factor"`, `"incorporate_factor"`.

#### 4. Nguyên nhân gốc rễ (Root Cause)
1. Hàm `resolve_packet()` áp dụng cơ chế kiên quyết trả về `existing` packet nếu nó đã có trong GraphState, khiến các bước lặp phía sau hoàn toàn không kích hoạt lại module thu thập tin tức/bài báo.
2. Logic trích xuất từ khóa (keyword extraction) từ bài báo arXiv sử dụng phương pháp cắt chuỗi đơn giản theo từ đơn, dẫn đến việc lấy cả các từ dừng (stopwords) hoặc từ tiếng Anh thông thường trong phần tóm tắt (abstract) ghép thêm hậu tố `_factor`.

#### 5. Tác động (Impact)
Hệ thống rơi vào trạng thái "nghiên cứu giả lập": `research_agent` chỉ chạy đúng 1 lần ở đầu lượt chạy, cung cấp gói thông tin tĩnh. Các LLM agent ở downstream (Hypothesis Agent, Alpha Agent) không bao giờ nhận được phản hồi hay tri thức mới để điều chỉnh hướng đi khi alpha bị thất bại.

#### 6. Giải pháp đề xuất (Suggested Solution)
- **Về mặt nghiệp vụ**: Cơ cấu lại quy trình nghiên cứu thành quy trình động. Khi một thử nghiệm bị từ chối hoặc thất bại ở bước đánh giá, `research_agent` phải nhận được phản hồi (diagnostic feedback) để mở rộng phạm vi tìm kiếm sang các từ khóa hoặc nguồn dữ liệu khác, thay vì dùng lại gói nghiên cứu cũ. Đồng thời, lọc sạch các từ khóa trích xuất để chỉ giữ lại các khái niệm tài chính thực sự.

---

### Finding 3: Khung Prompt LLM bị Nhiễu Thông Tin và Mất Kết Nối với Validator Validator (`UNSUPPORTED_FIELD` Trap)

#### 1. Vấn đề hiện tại (Current Problem)
LLM sinh công thức (`expression_agent`) liên tục sinh ra các công thức chứa các tên trường không hợp lệ hoặc không được phân quyền authoritative cho giả thuyết hiện tại, dẫn đến việc candidate bị loại bỏ hàng loạt ở bước Static Validation với lý do `UNSUPPORTED_FIELD`.

#### 2. Trạng thái kỳ vọng (Expected Behavior)
Tất cả các trường dữ liệu (fields) được đưa vào prompt gợi ý cho LLM phải là các trường **100% hợp lệ**, đã được bộ lọc `FieldIntentMapper` xác nhận là authoritative và thuộc catalog hiện hành, đảm bảo LLM không bao giờ bị "đánh lừa" bởi các tên trường rác trong prompt.

#### 3. Bằng chứng thực tế (Evidence)
- **Log Audit Event tại `expression_agent`**:
  Prompt đưa vào danh sách `selected_prompt_fields` gồm 20 trường, trong đó có: `composite_factor_score_derivative`, `fscore_bfl_momentum`, `max_adj_net_income_quarterly_estimate`, `sales_estimate_dispersion`, `avg_total_assets_quarterly_estimate`.
- **Kết quả Static Validation**:
  LLM đã sử dụng các trường trên để tạo biểu thức và bị loại bỏ ngay lập tức:
  - Expression 1 bị loại: `UNSUPPORTED_FIELD:avg_total_assets_quarterly_estimate`, `UNSUPPORTED_FIELD:fscore_bfl_momentum`, `UNSUPPORTED_FIELD:max_adj_net_income_quarterly_estimate`.
  - Expression 2 bị loại: `UNSUPPORTED_FIELD:composite_factor_score_derivative`, `UNSUPPORTED_FIELD:sales_estimate_dispersion`.
  - Expression 3 bị loại: `UNSUPPORTED_FIELD:anl4_fs_detail_estimate_1qf_v4_nd_ptp_high`, `UNSUPPORTED_FIELD:composite_factor_score_derivative`.

#### 4. Nguyên nhân gốc rễ (Root Cause)
1. Node `ContextCompiler` thu gom danh sách trường gợi ý (`selected_prompt_fields`) dựa trên truy vấn ngữ nghĩa rộng từ catalog mà **không kiểm tra qua bộ lọc `FieldIntentMapper`**.
2. Trong khi đó, module kiểm tra tĩnh `pipeline_contracts.py` lại áp dụng quy tắc kiểm soát rất nghiêm ngặt ở chế độ `enforced`: Bất kỳ trường nào xuất hiện trong công thức nhưng không có trong danh mục binding chính thức (`binding_by_field`) hoặc không có trạng thái `metadata_authoritative = True` đều bị coi là `UNSUPPORTED_FIELD`.
3. LLM thấy các tên trường này xuất hiện trong prompt nên tin rằng chúng hợp lệ và đưa vào công thức, tạo ra một cái bẫy từ chối (rejection trap).

#### 5. Tác động (Impact)
Tỷ lệ candidate bị từ chối ở bước sinh công thức rất cao (3/8 candidate trong đợt này, và lên tới 100% ở các run bị `GENERATION_BLOCKED`). Việc này làm lãng phí chi phí gọi LLM và làm giảm khả năng tìm ra candidate chất lượng.

#### 6. Giải pháp đề xuất (Suggested Solution)
- **Về mặt nghiệp vụ**: Lọc sạch danh sách trường dữ liệu hiển thị trong prompt LLM. Chỉ cho phép các trường dữ liệu đã được xác thực tính chính danh (authoritative) và vượt qua bước kiểm tra ý định kinh tế (`FieldIntentMapper`) xuất hiện trong ngữ cảnh cung cấp cho LLM.

---

### Finding 4: Bẫy Sinh Công Thức (Generation Trap) và Hiện Tượng Trùng Lặp Cấu Trúc Hàng Loạt

#### 1. Vấn đề hiện tại (Current Problem)
LLM bị rơi vào vòng lặp sinh ra các công thức cực kỳ đơn giản và trùng lặp cấu trúc với các alpha trong quá khứ. Các công thức mới sinh ra chỉ là các phép toán tầm thường dựa trên cùng một cặp trường duy nhất.

#### 2. Trạng thái kỳ vọng (Expected Behavior)
LLM phải kết hợp đa dạng các trường dữ liệu và sử dụng các toán tử tài chính chuyên sâu (time-series decay, cross-sectional ranking, group neutralization, moving average ratios) để tạo ra các tín hiệu alpha có tính đột phá và không trùng lặp dấu vết cấu trúc (structural fingerprint) với lịch sử.

#### 3. Bằng chứng thực tế (Evidence)
- Trong tổng số 8 candidate được tạo ra ở lượt chạy `run-52654b48-021e-44b4-a644-0f9c84121c2f`:
  - 3 candidate bị từ chối do `UNSUPPORTED_FIELD` (như đã phân tích ở Finding 3).
  - 2 candidate bị loại bỏ ngay lập tức do `structural_repeat`: *"provider expression matches a historical structural fingerprint"*.
  - 3 candidate duy nhất vượt qua static validation chỉ là sự xáo trộn toán học đơn giản của đúng 2 trường `anl4_fs_detail_estimates_basic_af_v4_nd_eps_median` và `snt_value`:
    1. `group_neutralize(divide(rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_median), rank(snt_value)), pv13_new_6l_scibr)`
    2. `subtract(zscore(anl4_fs_detail_estimates_basic_af_v4_nd_eps_median), zscore(snt_value))`
    3. `group_zscore(divide(reverse(anl4_fs_detail_estimates_basic_af_v4_nd_eps_median), reverse(snt_value)), pv13_new_6l_scibr)`

#### 4. Nguyên nhân gốc rễ (Root Cause)
1. Do hầu hết các trường gợi ý khác bị loại khỏi danh mục hợp lệ, LLM chỉ còn đúng 2 trường khả thi để sử dụng (`anl4_fs_detail_estimates_basic_af_v4_nd_eps_median` và `snt_value`).
2. Prompt không cung cấp đủ các mẫu công thức tiên tiến (formula archetypes) hoặc hướng dẫn kết hợp toán tử theo chiều sâu thời gian (time-series), dẫn đến việc LLM chỉ quanh quẩn với các phép toán cơ bản `divide`, `subtract`, `rank`, `zscore`.
3. Bộ nhớ lịch sử lưu trữ 239 dấu vết cấu trúc (historical fingerprints), nhưng LLM không nhận được phản hồi cảnh báo trước về các cấu trúc bị cấm này trước khi sinh công thức.

#### 5. Tác động (Impact)
Các alpha sinh ra thiếu tính sáng tạo, không khám phá được các mối quan hệ phi tuyến hoặc chuỗi thời gian, dễ bị trùng lặp với kho alpha lịch sử và có xác xuất rất cao bị loại ở bước kiểm tra tương quan hoặc Sharpe ratio trên platform.

#### 6. Giải pháp đề xuất (Suggested Solution)
- **Về mặt nghiệp vụ**: Mở rộng không gian tìm kiếm bằng cách cung cấp cho LLM một tập hợp trường hợp lệ phong phú hơn. Đưa các mẫu cấu trúc bị cấm (negative structural patterns) vào prompt để LLM né tránh trước khi sinh, đồng thời khuyến khích LLM sử dụng các toán tử chuỗi thời gian biến đổi phức tạp hơn.

---

### Finding 5: Các Giả Định Hardcode, Phụ Thuộc Tĩnh và Điểm Nghẽn Vận Hành

#### 1. Vấn đề hiện tại (Current Problem)
Hệ thống phụ thuộc vào nhiều đường dẫn URL, chuỗi truy vấn và danh mục ánh xạ cố định (hardcoded), làm giảm tính linh hoạt và khả năng tự thích ứng khi vận hành thực tế.

#### 2. Trạng thái kỳ vọng (Expected Behavior)
Mọi địa chỉ truy vấn nguồn dữ liệu bên ngoài, chuỗi tìm kiếm và ánh xạ chủ đề phải được cấu hình động (dynamically retrieved/configured) dựa trên trạng thái catalog thực tế và phản hồi từ môi trường runtime.

#### 3. Bằng chứng thực tế (Evidence)
- **Nguồn dữ liệu cứng trong `thematic_research.py`**:
  - Truy vấn arXiv được gán cứng: `cat:q-fin.PM AND (sentiment OR "analyst recommendation" OR "target price" OR "earnings surprise")`.
  - Chuỗi dữ liệu kinh tế vĩ mô FRED bị gán cứng duy nhất một mã: `https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y`.
  - Kênh RSS Quantpedia bị gán cứng: `https://quantpedia.com/feed/`.
- **Ánh xạ theme bị gán cứng**: Bảng `THEME_ARXIV_QUERIES` và `category_aliases` sử dụng các dictionary cố định trong code thay vì đọc từ cấu hình chính sách hoặc catalog metadata.

#### 4. Nguyên nhân gốc rễ (Root Cause)
Thiết kế ban đầu sử dụng các giá trị mặc định để phục vụ thử nghiệm đơn luồng (unit test/fixture), chưa được chuyển đổi thành các module truy vấn động dựa trên cấu hình môi trường và dữ liệu catalog động.

#### 5. Tác động (Impact)
Hệ thống luôn thu thập các bài báo và dữ liệu vĩ mô giống nhau trong mọi lượt chạy, không phản ánh được sự thay đổi của thị trường thực tế và không thể mở rộng sang các dòng sản phẩm dữ liệu mới trên WorldQuant Brain.

#### 6. Giải pháp đề xuất (Suggested Solution)
- **Về mặt nghiệp vụ**: Động hóa toàn bộ quy trình xây dựng truy vấn nghiên cứu. Cho phép hệ thống tự động sinh câu truy vấn tìm kiếm dựa trên danh mục dữ liệu thực tế đang có sẵn và dựa trên các mục tiêu nghiên cứu cụ thể của từng lượt lặp.

---

## III. Tổng kết Nguyên nhân Gốc rễ & Kế hoạch Khắc phục Tổng thể

### 1. Tóm tắt các Nguyên nhân Gốc rễ Chính (Root Causes Summary)

1. **Lệch pha Hợp đồng Danh mục (Category Contract Mismatch)**: Có sự không nhất quán giữa `research_manager` (tạo contract với danh mục `"Sentiment"`), `planner_agent` (giữ nguyên `"Sentiment"`), và `browser_simulate` (tự động đổi `"Sentiment"` thành `"News"` qua quy tắc alias rồi báo lỗi thiếu `"News"` trong contract của plan).
2. **Đóng băng Dữ liệu Nghiên cứu (`research_agent` Stagnation)**: Cơ chế short-circuit `if existing is not None: return existing` trong `resolve_packet()` làm cho `research_agent` chỉ hoạt động ở iteration 1, vô hiệu hóa hoàn toàn khả năng cập nhật tri thức ở các iteration sau.
3. **Nhiễu Ngữ cảnh LLM & Mất kết nối Validator (`UNSUPPORTED_FIELD` Trap)**: `ContextCompiler` đưa các tên trường chưa được xác thực authoritative vào prompt LLM. LLM chọn dùng các trường này và lập tức bị `pipeline_contracts.py` loại bỏ do không có trong danh mục binding chính thức.
4. **Bẫy Sinh Công Thức & Trùng Lặp Cấu Trúc**: Do thiếu trường hợp lệ và thiếu phản hồi cấu trúc bị cấm, LLM bị bó hẹp trong việc hoán đổi 2 trường dữ liệu duy nhất qua các phép toán đơn giản (`divide`, `subtract`), dẫn đến trùng lặp cấu trúc lịch sử.
5. **Cấu hình Tĩnh & Hardcode Nguồn Nghiên cứu**: Các đường dẫn API arXiv, FRED, RSS và bảng ánh xạ chủ đề bị gán cứng, làm giảm tính sáng tạo và khả năng thích ứng của hệ thống.

---

### 2. Danh mục Hành động Khắc phục Đề xuất (Remediation Action Items)

| STT | Hạng mục Khắc phục | Node / Component | Hướng Giải quyết Nghiệp vụ | Mức độ Ưu tiên |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **Đồng bộ Category Aliasing** | `research_manager`, `planner_agent`, `browser_simulate` | Chuyển đổi tên danh mục trừu tượng thành tên danh mục vật lý chuẩn trên platform ngay từ bước tạo `allocation_contract`. | **CRITICAL (Blocker)** |
| 2 | **Cập nhật Nghiên cứu Động** | `research_agent` | Loại bỏ cơ chế short-circuit tĩnh; cho phép `research_agent` thu thập tài liệu/tín hiệu mới khi đổi giả thuyết hoặc khi gặp thất bại. | **HIGH** |
| 3 | **Lọc Ngữ cảnh Prompt LLM** | `context_compiler`, `expression_agent` | Chỉ hiển thị các trường dữ liệu đã được xác thực `authoritative` và vượt qua bộ lọc `FieldIntentMapper` trong prompt LLM. | **HIGH** |
| 4 | **Chống Trùng Lặp & Mở Rộng Toán Tử** | `expression_agent`, `planner_agent` | Đưa danh sách dấu vết cấu trúc bị cấm (negative patterns) vào prompt và mở rộng không gian trường/toán tử cho LLM. | **MEDIUM** |
| 5 | **Động hóa Truy vấn Nguồn Nghiên cứu** | `thematic_research`, `research_agent` | Sinh câu truy vấn tìm kiếm arXiv/tin tức động theo danh mục catalog thực tế thay vì dùng chuỗi tĩnh hardcoded. | **MEDIUM** |

---

*Báo cáo audit này được lập tự động bởi Subagent Auditor dựa trên dữ liệu thực tế từ cơ sở dữ liệu `.local/brain-research.db` và mã nguồn dự án.*
