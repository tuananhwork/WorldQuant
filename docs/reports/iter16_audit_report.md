# Báo cáo Audit Lượt chạy Autonomous Research (Iteration 16 - Run ID: run-e083895b-116e-4191-9cfd-cc27ffc9027e)

- **Trạng thái:** COMPLETED / AUDITED
- **Ngày cập nhật:** 2026-09-15
- **Mục tiêu:** Đánh giá toàn diện lượt chạy nghiên cứu tự động (Autonomous Alpha Research Loop) hoàn thành 100% tự nhiên (Run ID: `run-e083895b-116e-4191-9cfd-cc27ffc9027e`, exit code 0, 28 audit events), truy vấn dữ liệu thực tế từ cơ sở dữ liệu SQLite `.local/brain-research.db`, kiểm tra chất lượng context/prompt của LLM nodes, kiểm tra các remediation trước (`_research_manager` short-circuit fix, candidate reset khi re-research, sự kiện `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT`), phân tích nguyên nhân luồng không bị ngắt dừng lơ lửng, đánh giá hiệu quả của `research_agent` và so sánh với contract kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Quy tắc tuân thủ (Strict Compliance):** Auditor chỉ thực hiện truy vấn audit dữ liệu, đọc log/codebase và viết tài liệu báo cáo tại `docs/reports/`. Tuyệt đối KHÔNG sửa đổi bất kỳ tệp mã nguồn nào (.py, .ts, v.v.).
- **Nguồn tham chiếu:**
  - Cơ sở dữ liệu SQLite: `.local/brain-research.db` (các bảng `audit_events`, `candidates`, `simulations`, `evaluations`, `experiments`, `runs`, `research_packets`, `research_hypotheses`)
  - Mã nguồn pipeline: `src/brain_research/graph/autonomous.py`, `src/brain_research/graph/nodes/research_nodes.py`, `src/brain_research/graph/nodes/hypothesis_nodes.py`, `src/brain_research/graph/nodes/planning_nodes.py`, `src/brain_research/graph/nodes/expression_nodes.py`, `src/brain_research/graph/nodes/persistence_nodes.py`
  - Tài liệu spec contract: `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
- **Assumptions:** Runtime chạy trên môi trường local với SQLite và Direct API adapter kết nối thật tới WorldQuant Brain API.
- **Tác giả / Agent:** Auditor Subagent

---

## 1. Phân tích Tổng thể Luồng Chạy & Data/State Flow giữa các Node trong GraphState

### 1.1 Phân tích Chi tiết 28 Audit Events của Run `run-e083895b-116e-4191-9cfd-cc27ffc9027e`

Lượt chạy bao gồm **28 audit events** được ghi nhận tuần tự trong cơ sở dữ liệu SQLite `.local/brain-research.db` (bảng `audit_events`):

| # | Event ID (Prefix) | Node | Event Type | Thời gian (UTC) | Tóm tắt Payload & Trạng thái |
|---|---|---|---|---|---|
| 1 | `5ae03964` | `load_policy` | `POLICY_LOADED` | 21:57:23.682 | Nạp policy version `runtime-2026-09-15` (pipeline_v2_mode=`enforced`). |
| 2 | `24e176db` | `load_catalog` | `CATALOG_LOADED` | 21:57:23.688 | Nạp catalog version `live-rich-2026-09-10` (4,367 fields, 66 operators). |
| 3 | `06bae119` | `research_agent` | `RESEARCH_PACKET_ACCEPTED` | 21:57:23.724 | Ingest Packet 1 (`4538cc21-6462-4478-a8c1-3169048f7b8e`) chứa tri thức arXiv LLM trading, FRED UMCSENT, Quantpedia 0-DTE. |
| 4 | `16bd88cd` | `research_manager` | `RESEARCH_ALLOCATED` | 21:57:23.807 | Phân bổ chủ đề `ANALYST_SENTIMENT` (Action: `EXPLORE_NEW_HYPOTHESIS`, Objective: Sell-Side Disagreement). |
| 5 | `fbf59608` | `hypothesis_agent` | `HYPOTHESIS_ACCEPTED` | 21:57:24.902 | Khởi tạo Active Hypothesis 1 `hyp-c8b389e131d5bdafae5de41d` (*Sell-Side Disagreement & Target Price Revision Velocity*) và hàng đợi 5 giả thuyết rảnh rỗi. |
| 6 | `aeb158ea` | `planner_agent` | `EXPERIMENT_PLANNED` | 21:57:25.287 | Lập kế hoạch `plan-76099981` thử nghiệm công thức cơ sở cho Hypothesis 1 (field gate status: `SUPPORTED`). |
| 7 | `81024127` | `expression_agent` | `CANDIDATES_GENERATED` | 21:57:45.697 | Sinh batch 3 công thức alpha. 1 công thức bị loại sớm do `structural_repeat`. Chọn Candidate 1: `candidate-4538cc21-6462-4478-a8c1--1-ea2c16`. |
| 8 | `25db3297` | `static_validate` | `STATIC_VALIDATION_PASSED` | 21:57:46.978 | Kiểm tra cú pháp AST & catalog gate cho Candidate 1 thành công. |
| 9 | `7f9feccd` | `dedupe` | `CANDIDATE_UNIQUE` | 21:57:47.219 | Kiểm tra trùng lặp vân tay Candidate 1 (`4160cf493527...`) thành công (độc nhất). |
| 10 | `4f22bfeb` | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | 21:59:30.535 | Mô phỏng thực tế trên WorldQuant Brain Direct API (Alpha ID: `LLNPYkZ6`). Metrics: Sharpe=-0.24, Turnover=0.4171, Fitness=-0.06, Long/Short=34/34. |
| 11 | `05dad9af` | `evaluate` | `EVALUATION_COMPLETED` | 21:59:30.569 | Đánh giá thất bại (`passed=false`). Lý do: `LOW_SHARPE`, `LOW_FITNESS`, `CONCENTRATED_WEIGHT`. Sinh hướng dẫn sửa đổi time-series decay & subindustry neutralization. |
| 12 | `9dbdae87` | `analyze` | `EXPERIMENT_ANALYZED` | 21:59:34.491 | Phân tích quy kết nguyên nhân lỗi (Experiment `exp-ae815df72d99`): Tín hiệu sentiment tần suất cao `snt_buzz` gây nhiễu và biến động danh mục do thiếu làm mịn. |
| 13 | `f3f685fcc` | `research_decision` | `DECISION_MADE` | 21:59:35.002 | Quyết định đột biến công thức `MUTATE_CANDIDATE` (`CONCENTRATED_WEIGHT_HIGH_PNL_NEUTRALIZATION`). Sinh Candidate 2: `candidate45-smut-774ab143`. |
| 14 | `28bb92a4` | `persist_memory` | `MEMORY_PERSISTED` | 21:59:35.067 | Lưu bộ nhớ trạng thái trung gian (Run status: `RUNNING`). |
| 15 | `3ec58807` | `static_validate` | `STATIC_VALIDATION_PASSED` | 21:59:35.342 | Candidate 2 (`candidate45-smut-774ab143`) vượt qua static validation. |
| 16 | `d2994feb` | `dedupe` | `CANDIDATE_UNIQUE` | 21:59:35.626 | Candidate 2 độc nhất về vân tay cấu trúc. |
| 17 | `984ea1f4` | `browser_simulate` | `SEMANTIC_VALIDATION_FAILED` | 21:59:36.555 | Cổng kiểm tra độ bao phủ ngữ nghĩa (coverage gate) chặn Candidate 2 trước khi mô phỏng. Lý do: Thiếu trường dữ liệu ý định bắt buộc (`REQUIRED_INTENT_COVERAGE`). |
| 18 | `80aaf685` | `persist_memory` | `MEMORY_PERSISTED` | 21:59:36.615 | Lưu bộ nhớ trạng thái trung gian (Run status: `RUNNING`). |
| 19 | `24908a80` | `research_agent` | `RESEARCH_PACKET_ACCEPTED` | 21:59:37.361 | Kích hoạt lại research turn. Ingest Packet 2 (`50997208-0bb8-48cb-bacf-79949d90f120`) tìm kiếm bài báo arXiv về forecast dispersion / earnings revision và FRED PPIACO. |
| 20 | `1afc55ce` | `research_manager` | `RESEARCH_ALLOCATED` | 21:59:37.393 | Phân bổ hợp đồng `ANALYST_SENTIMENT` cho thử nghiệm kế tiếp. |
| 21 | `9490e945` | `hypothesis_agent` | `HYPOTHESIS_ACCEPTED` | 21:59:37.428 | Rút Giả thuyết 2 `hyp-64f5d52f4545e195f1abfb2c` (*DuPont Margin Decomposition*) từ hàng đợi `hypothesis_queue` (`queue_remaining=6`). |
| 22 | `f24debbe` | `planner_agent` | `EXPERIMENT_PLANNED` | 21:59:39.668 | Lập kế hoạch `plan-21c9950e` cho Giả thuyết 2. |
| 23 | `997b0597` | `expression_agent` | `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT` | 22:00:07.994 | Tất cả 12 công thức LLM sinh cho Giả thuyết 2 bị Bộ lọc Local CPU chặn. Tự động chuyển sang Giả thuyết 3 `hyp-11d64007ea270e7db4851c3f` (*Sovereign Spread*). |
| 24 | `c6b748c1` | `persist_memory` | `MEMORY_PERSISTED` | 22:00:08.058 | Lưu trạng thái sau khi tự động chuyển giả thuyết. |
| 25 | `53899660` | `expression_agent` | `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT` | 22:00:44.232 | Tất cả 13 công thức LLM sinh cho Giả thuyết 3 bị Bộ lọc Local CPU chặn. Tự động chuyển sang Giả thuyết 6 `hyp-902ad54445869d95df2c83d4` (*Price Momentum*). |
| 26 | `910476ee` | `persist_memory` | `MEMORY_PERSISTED` | 22:00:44.304 | Lưu trạng thái sau khi tự động chuyển giả thuyết. |
| 27 | `c8436b03` | `expression_agent` | `GENERATION_BLOCKED` | 22:01:17.696 | Tất cả 12 công thức LLM sinh cho Giả thuyết 6 bị Bộ lọc Local CPU chặn. Hàng đợi giả thuyết hoàn toàn cạn kiệt. |
| 28 | `cc6ca357` | `persist_memory` | `MEMORY_PERSISTED` | 22:01:17.767 | Ghi nhận trạng thái kết thúc `COMPLETED_WITHOUT_SUBMISSION`. Graph dừng tự nhiên (exit code 0). |

---

### 1.2 Kiểm tra các Remediation Đã Thực hiện từ các Lượt trước

#### A. Remediation `_research_manager` Short-Circuit Fix
- **Cơ chế:** Trong `src/brain_research/graph/nodes/research_nodes.py` (dòng 250-264), khi `_research_manager` chạy, nếu candidate hiện tại có trạng thái đã xử lý (thuộc danh sách `EVALUATED`, `SIMULATED`, `DUPLICATE`, `BLOCKED`, `REJECTED_EARLY`, `CONTRACT_GATE_BLOCKED`, hoặc đã xuất hiện trong danh sách `experiments` / `evaluation`), node sẽ tự động dọn dẹp `output["candidate"] = None` và `output["candidate_id"] = None`.
- **Xác nhận thực tế:** Tại Event #20, khi `research_manager` chạy lại sau lượt đột biến thất bại của Candidate 2, con trỏ candidate cũ đã được reset sạch sẽ về `None`, không bị treo hay tái sử dụng sai ngữ cảnh.

#### B. Candidate Reset on Re-Research
- **Cơ chế:** Khi chuyển giao lượt chạy sang `research_agent` / `research_manager`, toàn bộ danh sách `candidate_batch` và `candidate_queue` được dọn sạch để chuẩn bị cho giả thuyết hoặc packet mới.
- **Xác nhận thực tế:** Tại Event #19 và #20, `candidate_queue` và `candidate_batch` được ghi nhận rỗng (`[]`), đảm bảo công thức cũ không bị dính sang lượt nghiên cứu mới.

#### C. Phân tích Chi tiết Cơ chế `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT` (Events #23 và #25)
- **Hiện tượng tại Event #23 & Event #25:** Tại Event #23, khi `expression_agent` cố gắng sinh công thức cho Giả thuyết 2 (*DuPont Margin Decomposition*), toàn bộ 12 candidate do LLM sinh ra bị Bộ lọc Local CPU (Fast Local Gate) loại bỏ (do vi phạm các quy tắc: phép chia không bảo vệ `UNCONSTRAINED_DIVIDE`, bẫy tích lũy phép cộng `ADDITIVE_ACCUMULATION_TRAP`, lồng hàm rank > 3 cấp). Tương tự, tại Event #25 với Giả thuyết 3 (*Sovereign Spread*), 13 candidate do LLM sinh ra cũng bị loại hoàn toàn.
- **Tại sao luồng KHÔNG bị crash hay treo lơ lửng?**
  1. Khi kết quả sinh candidate trả về 0 candidate hợp lệ, thay vì ném ra ngoại lệ (exception) hoặc đánh dấu lượt chạy thất bại (`FAILED`), node `expression_nodes.py` lập tức gọi hàm phục hồi `_handle_hypothesis_queue_fallback(...)`.
  2. Hàm `_handle_hypothesis_queue_fallback(...)` gọi tiếp `_pop_next_supported_hypothesis(...)` trong `planning_nodes.py` để kiểm tra hàng đợi `hypothesis_queue`.
  3. `_pop_next_supported_hypothesis(...)` đánh dấu giả thuyết thất bại thành `CONTRACT_GATE_BLOCKED`, sau đó rút giả thuyết tiếp theo trong hàng đợi ra, thực hiện khớp danh mục dữ liệu (`FieldIntentMapper`). Nếu giả thuyết mới hợp lệ (`SUPPORTED`), hàm tiến hành cập nhật lại `current_hypothesis`, `hypothesis_card`, `field_intent_map` và `allocation_contract`, đồng thời dọn rỗng `candidate_batch` và `candidate_queue`.
  4. Hàm phát ra sự kiện audit `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT` và duy trì `status = RUNNING`.
  5. Khi chuyển sang `persist_memory` (Events #24 và #26) và qua bộ định tuyến `_route_after_persist`, do `status` vẫn là `RUNNING` và `current_hypothesis` đã được cập nhật thành giả thuyết mới, luồng tự động quay lại `planner_agent` và `expression_agent` để thử nghiệm giả thuyết mới mà không cần sự can thiệp của con người.
  6. Khi hàng đợi giả thuyết hoàn toàn cạn kiệt (Event #27), hệ thống phát sự kiện `GENERATION_BLOCKED`, chuyển sang `persist_memory` (Event #28) và kết thúc 100% tự nhiên với trạng thái `COMPLETED_WITHOUT_SUBMISSION` (exit code 0).

---

## 2. Phân tích Chất lượng Context/Prompt của các LLM Nodes

### 2.1 Truyền Nhận Diagnostic Failure Feedback giữa các Lượt chạy
- **Dữ liệu thực tế:** Sau khi Candidate 1 (`LLNPYkZ6`) bị từ chối ở Event #11 với các lỗi `CONCENTRATED_WEIGHT` (chỉ có 34 cổ phiếu Long / 34 cổ phiếu Short), `LOW_SHARPE` (-0.24) và `LOW_FITNESS` (-0.06), node `evaluate` và `analyze` đã sinh báo cáo chẩn đoán định lượng:
  - *Root-cause attribution:* Tín hiệu tin tức/sentiment tần suất cao `snt_buzz` không được làm mịn theo thời gian.
  - *Actionable prescription:* Áp dụng trung hòa ngành `group_neutralize(expr, subindustry)` và làm mịn chuỗi thời gian `ts_decay_linear` / `ts_mean`.
- **Hiệu quả truyền nhận downstream:**
  - Node `research_decision` ở Event #13 đã tiếp nhận feedback này và thực hiện đột biến công thức Candidate 1 thành Candidate 2: `group_neutralize(group_rank(zscore(subtract(ts_zscore(sales_estimate_count_2,20),ts_zscore(snt_buzz,20))),subindustry),subindustry)`.
  - **Hạn chế phát hiện:** Việc bọc trực tiếp `group_rank` xung quanh toàn bộ biểu thức đã làm mất thông tin ánh xạ trường dữ liệu ý định (`REQUIRED_INTENT_COVERAGE`), khiến Candidate 2 bị chặn ngay tại cổng kiểm tra ngữ nghĩa `browser_simulate` (Event #17) trước khi được gửi đi mô phỏng.
  - **Khi chuyển đổi giả thuyết:** Khi luồng chuyển sang các giả thuyết mới trong hàng đợi (Giả thuyết 2, 3, 6), hàm `_handle_hypothesis_queue_fallback` đã tự động reset `reflection_directives` và `diagnostic_culprits` về rỗng (`[]`). Điều này là hợp lý về mặt logic nghiệp vụ (vì feedback của chủ đề Sentiment không áp dụng cho chủ đề DuPont Margin hay Sovereign Spread), nhưng làm lộ ra một khoảng trống: LLM ở node `expression_agent` không nhận được các chỉ dẫn cấm cứng về quy tắc kiểm tra cú pháp CPU local gate (Local CPU Validator Rules).

---

## 3. Các Vấn đề Kiến trúc: Hardcode, Assumption, Bias, Bottleneck & Redundant Work

---

### FINDING 1: Vòng lặp Nghiên cứu Thừa (`research_agent` Redundant Turn) & Lệch Tên Nguồn Tri thức với Giả thuyết trong Hàng đợi

- **Current problem (Vấn đề hiện tại):**
  Khi Candidate 2 bị chặn tại Event #17, bộ định tuyến `_route_after_persist` kích hoạt hàm `_should_refresh_packet_for_queue`. Do chủ đề của giả thuyết kế tiếp trong hàng đợi khác với chủ đề của Packet 1, hàm yêu cầu làm mới bài báo nghiên cứu và chuyển luồng về `research_agent` (Event #19). `research_agent` đã tốn tài nguyên gọi API external để lấy Research Packet 2 (`50997208-0bb8-48cb-bacf-79949d90f120`) về chủ đề *earnings revision / forecast dispersion*.
  Tuy nhiên, khi luồng chuyển sang `hypothesis_agent` (Event #21), do `hypothesis_queue` vẫn còn 5 giả thuyết chưa xử lý từ Iteration 1, `hypothesis_agent` **bỏ qua hoàn toàn nội dung nghiên cứu của Packet 2** và rút ngay Giả thuyết 2 (*DuPont Margin Decomposition*) từ hàng đợi cũ ra xử lý. Đồng thời, hệ thống tự động ghi đè mã `packet_id` của Giả thuyết 2 thành mã của Packet 2.
- **Expected outcome (Trạng thái kỳ vọng):**
  Nếu hệ thống đã tốn tài nguyên thu thập một gói nghiên cứu tri thức mới (`Research Packet 2`), `hypothesis_agent` phải sử dụng tri thức mới đó để tổng hợp các giả thuyết mới tương ứng. Ngược lại, nếu chọn ưu tiên giải quyết hết hàng đợi giả thuyết cũ (`hypothesis_queue`), hệ thống không được kích hoạt `research_agent` để thu thập dữ liệu thừa, và nguồn gốc trích dẫn (`packet_id`) của giả thuyết trong hàng đợi phải giữ đúng gói dữ liệu tạo ra nó.
- **Suggest solution (Giải pháp đề xuất):**
  Điều chỉnh logic quản lý hàng đợi: Khi hàng đợi giả thuyết (`hypothesis_queue`) chưa rỗng, hệ thống nên ưu tiên xử lý hết các giả thuyết trong hàng đợi bằng đúng gói tri thức tương ứng của chúng thay vì kích hoạt `research_agent` lấy dữ liệu mới rồi bỏ qua. Chỉ kích hoạt `research_agent` khi hàng đợi giả thuyết hoàn toàn cạn kiệt.

---

### FINDING 2: Bộ Sinh Công thức Dự phòng (`catalog_fallback`) Vi phạm Quy tắc Kiểm tra CPU Local Gate

- **Current problem (Vấn đề hiện tại):**
  Tại các sự kiện #23, #25, #27, khi LLM sinh ra các công thức không đạt chuẩn CPU preflight gate, hệ thống kích hoạt cơ chế sinh công thức dự phòng từ catalog (`catalog_fallback`). Tuy nhiên, tất cả các công thức do `catalog_fallback` sinh ra đều bị loại bỏ ngay lập tức do vi phạm quy tắc `ADDITIVE_ACCUMULATION_TRAP` (chứa 5 phép cộng liên tiếp, ví dụ: `group_neutralize(add(add(add(add(add(rank(sales)...))))))`, trong khi giới hạn tối đa của CPU validator là < 3 phép cộng).
- **Expected outcome (Trạng thái kỳ vọng):**
  Bộ sinh công thức dự phòng (`catalog_fallback`) phải là lớp phòng thủ an toàn tuyệt đối, luôn tạo ra các biểu thức chuẩn chuẩn hóa (canonical structures) tuân thủ 100% các quy tắc kiểm tra cú pháp và ngữ nghĩa của CPU validator.
- **Suggest solution (Giải pháp đề xuất):**
  Chuẩn hóa lại mẫu thiết kế công thức dự phòng (fallback template) trong mã nguồn: Giới hạn số lượng toán tử cộng lồng nhau xuống dưới 3, tự động thêm hằng số bảo vệ mẫu số cho các phép chia, đảm bảo công thức dự phòng luôn vượt qua bộ lọc CPU gate khi LLM gặp sự cố.

---

### FINDING 3: Mất Thông tin Ý định Trường dữ liệu khi Đột biến Công thức qua `group_rank`

- **Current problem (Vấn đề hiện tại):**
  Tại Event #13, khi thực hiện đột biến công thức Candidate 1 để sửa lỗi tập trung danh mục, hàm biến đổi đã bọc hàm `group_rank` xung quanh toàn bộ biểu thức. Việc này làm thay đổi cấu trúc cây AST làm bộ trích xuất ý định (intent extractor) không nhận diện được các trường dữ liệu bắt buộc (`sales_estimate_count_2`, `snt_buzz`), dẫn đến việc Candidate 2 bị từ chối ở Event #17 với lỗi `EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE`.
- **Expected outcome (Trạng thái kỳ vọng):**
  Quá trình đột biến công thức (mutation/refinement) phải bảo toàn các trường dữ liệu ý định cốt lõi của giả thuyết, chỉ thêm các hàm trung hòa hoặc làm mịn ở cấp ngoài cùng mà không phá vỡ tính liên kết ngữ nghĩa.
- **Suggest solution (Giải pháp đề xuất):**
  Nâng cấp quy tắc đột biến công thức: Khi bọc các hàm trung hòa rủi ro (neutralization/ranking wrappers), hệ thống cần bảo tồn nguyên vẹn các nút trường dữ liệu gốc trong cây AST và cập nhật lại danh sách intent tương ứng cho candidate mới.

---

## 4. Kiểm tra Hiện tượng Lặp Công thức (Repetition) & Bẫy Sinh Lặp (Generation Trap)

- **Cơ chế chống lặp hiện tại:**
  - Trạng thái `GraphStateModel` và payload prompt duy trì danh sách cấm công thức lịch sử (`excluded_expressions`), truyền số lượng 50-52 công thức lịch sử vào LLM prompt (`historical_exclusion_count: 50` ở Event #7 và `52` ở Event #27).
  - Kiểm tra vân tay cấu trúc sớm: Event #7 đã phát hiện và loại bỏ sớm 1 công thức vi phạm `structural_repeat`.
  - Đếm số lần trùng lặp liên tiếp (`consecutive_duplicates`) để kích hoạt circuit breaker khi cần thiết.
- **Đánh giá bẫy sinh lặp:**
  Trong lượt chạy `run-e083895b-116e-4191-9cfd-cc27ffc9027e`, mặc dù LLM ở các Giả thuyết 2, 3, 6 liên tục sinh ra các công thức vi phạm cú pháp CPU gate, luồng **không rơi vào bẫy lặp vô hạn (generation trap)**. Nhờ sự kết hợp giữa Bộ lọc Local CPU và cơ chế `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT`, hệ thống đã loại bỏ nhanh các công thức lỗi trên máy cục bộ, tiêu thụ nhanh hàng đợi giả thuyết và kết thúc an toàn.

---

## 5. Đánh giá Riêng cho `research_agent`: Tính Độc lập/Novelty & Hiệu quả downstream

### 5.1 Tính Độc lập & Độ Mới của Tri thức Nghiên cứu (Novelty)
- **Lượt 1 (Event #3):** `research_agent` tìm kiếm bài báo arXiv về LLM Trading trong nhóm cổ phiếu vốn hóa nhỏ, dữ liệu FRED chỉ số tâm lý người tiêu dùng `UMCSENT`, và bài báo Quantpedia về định giá quyền chọn 0-DTE.
- **Lượt 2 (Event #19):** `research_agent` thực hiện truy vấn độc lập trên arXiv về *forecast dispersion*, *earnings revision*, *analyst disagreement* và lấy dữ liệu FRED chỉ số giá sản xuất `PPIACO`.
- **Đánh giá:** Hoạt động tìm kiếm tri thức của `research_agent` đạt tính độc lập và độ mới cao, bám sát các từ khóa phân bổ từ `research_manager`.

### 5.2 Hiệu quả Sử dụng Context Downstream
- **Thực tế:** Như đã phân tích tại **FINDING 1**, tri thức của Packet 2 thu thập ở Event #19 **không được downstream (`hypothesis_agent` & `expression_agent`) khai thác để sinh giả thuyết mới**. Downstream chỉ lấy gói dữ liệu này gán nhãn lên các giả thuyết đã có sẵn trong hàng đợi từ trước. Đây là điểm lãng phí tài nguyên nghiên cứu cần được khắc phục.

---

## 6. So sánh Thực tế Lượt chạy với Contract Kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`

| Tiêu chí Contract Kỳ vọng | Trạng thái Thực tế trong DB | Đánh giá Compliance |
|---|---|---|
| **Trạng thái Kết thúc Luồng** | Exit code 0, status `COMPLETED_WITHOUT_SUBMISSION`. | **PASS (Đạt 100%)** |
| **Cổng Kiểm tra Ngữ nghĩa trước Simulation** | Candidate 2 bị chặn ở Event #17 do thiếu intent coverage; chỉ Candidate 1 hợp lệ mới được gửi đi mô phỏng. | **PASS (Đạt 100%)** |
| **Độ Đầy đủ Dữ liệu Đánh giá & Chẩn đoán** | Candidate 1 (`LLNPYkZ6`) ghi nhận đầy đủ chỉ số Sharpe (-0.24), Fitness (-0.06), lý do từ chối và báo cáo chẩn đoán nguyên nhân lỗi. | **PASS (Đạt 100%)** |
| **Bảo toàn Truyen vết Data Lineage** | Phép join từ `run_id` → `packet_id` → `hypothesis_id` → `card_hash` → `candidate_id` → `simulation` → `evaluation` → `experiment` hoạt động chính xác cho Candidate 1. | **PASS (Đạt 100%)** |
| **Khả năng Tự phục hồi Hàng đợi Giả thuyết** | Khi LLM sinh công thức lỗi, `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT` tự động rút giả thuyết tiếp theo trong hàng đợi, không gây treo luồng. | **PASS (Đạt 100%)** |
| **Bảo toàn Gói Tri thức với Giả thuyết Hàng đợi** | Giả thuyết trong hàng đợi bị gán đè `packet_id` của gói dữ liệu mới thu thập ở Lượt 2 thay vì giữ gói dữ liệu gốc. | **GAP / FAIL (Cần điều chỉnh)** |
| **Chỉ dẫn Quy tắc CPU Validator trong LLM Prompt** | LLM ở `expression_agent` không nhận được chỉ dẫn cứng về các quy tắc CPU Validator (phép chia an toàn, giới hạn phép cộng), dẫn đến 100% candidate ở Giả thuyết 2, 3, 6 bị loại. | **GAP / FAIL (Cần điều chỉnh)** |

---

## 7. Tổng kết & Đề xuất Hành động cho Lượt tiếp theo

Lượt chạy `run-e083895b-116e-4191-9cfd-cc27ffc9027e` đã chứng minh tính bền vững vượt trội của kiến trúc Autonomous Alpha Research Platform sau các đợt remediation:
1. Luồng chạy hoàn thành 100% tự nhiên (exit code 0, 28 audit events), không bị dừng lơ lửng hay crash.
2. Các cơ chế remediation cũ (`_research_manager` short-circuit fix, reset candidate khi re-research) vận hành chính xác.
3. Cơ chế `GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT` xử lý linh hoạt và thông minh khi gặp lỗi sinh công thức từ LLM, tự động tiêu thụ hàng đợi và dừng an toàn.

**Khuyến nghị ưu tiên cho đợt cải tiến kế tiếp:**
1. **Tối ưu hóa Bộ định tuyến Hàng đợi:** Ưu tiên tiêu thụ hết hàng đợi giả thuyết (`hypothesis_queue`) trước khi cho phép `research_agent` thu thập gói tri thức mới, tránh lãng phí lượt chạy nghiên cứu.
2. **Nâng cấp LLM System Prompt cho Expression Agent:** Bổ sung các chỉ dẫn cấm cứng về quy tắc CPU Validator (bắt buộc thêm hằng số cho mẫu số phép chia `divide(A, add(abs(B), 0.001))`, không lồng quá 2 phép cộng) vào system prompt để tăng tỷ lệ sinh công thức hợp lệ từ LLM.
3. **Sửa mẫu Công thức Dự phòng (`catalog_fallback`):** Đảm bảo công thức dự phòng từ catalog luôn tuân thủ quy tắc CPU gate (< 3 phép cộng).
