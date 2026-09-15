# Báo cáo Audit Chi tiết Lượt chạy Autonomous Research (Run ID: run-7f64bde0-907f-486c-88ec-b3e0d8083b23)

- **Trạng thái**: Hoàn thành (Finalized Audit Report)
- **Ngày cập nhật**: 2026-09-15
- **Mục tiêu**: Audit toàn diện lượt chạy autonomous research `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`, đối soát bằng chứng thực tế từ cơ sở dữ liệu SQLite tại `.local/brain-research.db`, đối chiếu với hợp đồng luồng kỳ vọng tại `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`.
- **Nguồn tham chiếu**:
  - `docs/specs/expected-autonomous-alpha-flow-after-remediation.md`
  - `.local/brain-research.db` (các bảng: `runs`, `iterations`, `research_packets`, `research_hypotheses`, `candidates`, `simulations`, `evaluations`, `audit_events`, `research_findings`)
  - Codebase: `src/brain_research/graph/autonomous.py`, `src/brain_research/agents/research_agent.py`, `src/brain_research/application/thematic_research.py`.
- **Giả định**: Auditor chỉ thực hiện truy vấn dữ liệu, đọc log/codebase và lập báo cáo tài liệu; KHÔNG ĐƯỢC SỬA BẤT KỲ FILE CODE NÀO (`.py`, `.ts`, v.v.).
- **Tác giả/Agent**: Auditor Subagent
- **Lịch sử thay đổi**:
  - `2026-09-15`: Khởi tạo và cập nhật báo cáo audit toàn diện cho lượt chạy `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`.

---

## 1. Tổng quan Lượt chạy `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`

### 1.1 Bằng chứng Thực tế từ Database SQLite (`.local/brain-research.db`)

Dữ liệu truy vấn trực tiếp từ bảng cơ sở dữ liệu xác nhận trạng thái thực tế của lượt chạy như sau:

- **Run ID**: `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`
- **Trạng thái lưu trong DB (`runs.status`)**: `RUNNING` (Lượt chạy chưa bao giờ chuyển sang `COMPLETED` hay `COMPLETED_WITHOUT_SUBMISSION`, bị kẹt lại ở node `persist_memory`).
- **Policy Version**: `runtime-2026-09-15`
- **Số lượng Iterations trong DB (`iterations`)**: 1 iteration (`run-7f64bde0-907f-486c-88ec-b3e0d8083b23:iteration-1`).
- **Số lượng Research Packets (`research_packets`)**: 1 packet (`dd716250-c16e-41bc-8794-c0cd539ab420`).
- **Số lượng Hypotheses (`research_hypotheses`)**: 1 active hypothesis (`hyp-bcc918ade3e4e99e83db8e2d` - *"Analyst Consensus Revisions & Estimate Drift"*) và 6 giả thuyết rảnh rỗi trong `hypothesis_queue`.
- **Số lượng Candidate Alphas được sinh ra (`expression_agent`)**: 5 biểu thức thô (3 bị lọc ở CPU local gate, 2 biểu thức hợp lệ: `candidate-...--1-589fc6` và `candidate-...--2-68bbcb`).
- **Số lượng Candidates ghi nhận trong DB (`candidates`)**: Chỉ có 1 candidate (`candidate-dd716250-c16e-41bc-8794--2-68bbcb`) với trạng thái `STATIC_VALID`. Candidate 1 (`--1-589fc6`) đi vào simulation nhưng không được chèn dòng record vào bảng `candidates`.
- **Số lượng Simulation Operations (`simulations`)**: 1 record với `status = UNKNOWN_EXTERNAL_RESULT` và `error_code = SIMULATION_RESERVATION_REQUIRES_RECONCILIATION` (Execution mode: `UNKNOWN_EXTERNAL_RESULT`).
- **Số lượng Evaluations (`evaluations`)**: 0 record (Bảng `evaluations` rỗng 100%).
- **Số lượng Findings (`research_findings`)**: 0 record (Bảng `research_findings` rỗng 100%).
- **Số lượng Audit Events (`audit_events`)**: 11 sự kiện lưu theo hash chain.

### 1.2 Dấu vết Luồng Thực thi qua Chuỗi Audit Events (Hash Chain)

| # | Thời gian (UTC) | Node | Loại sự kiện (Event Type) | Payload ghi nhận |
|---|---|---|---|---|
| 1 | 13:03:14.668 | `load_policy` | `POLICY_LOADED` | Nạp thành công policy version `runtime-2026-09-15`, `pipeline_v2_mode = enforced`. |
| 2 | 13:03:14.670 | `load_catalog` | `CATALOG_LOADED` | Nạp catalog version `live-rich-2026-09-10` (4367 fields, 66 operators). |
| 3 | 13:03:14.704 | `research_agent` | `RESEARCH_PACKET_ACCEPTED` | Tạo Packet ID `dd716250...` gồm 3 nguồn (arXiv, FRED, RSS Feed). |
| 4 | 13:03:14.778 | `research_manager` | `RESEARCH_ALLOCATED` | Chọn theme `ANALYST_SENTIMENT`, tạo allocation contract `alloc-cf3e1adf`. |
| 5 | 13:03:15.892 | `hypothesis_agent` | `HYPOTHESIS_ACCEPTED` | Tạo active hypothesis ID `hyp-bcc918ade3e4e99e83db8e2d`, card hash `129c639c...`. |
| 6 | 13:03:16.156 | `planner_agent` | `EXPERIMENT_PLANNED` | Tạo plan ID `plan-eb5b9ee5`, field gate status `SUPPORTED`. |
| 7 | 13:03:37.474 | `expression_agent` | `CANDIDATES_GENERATED` | Sinh 2 candidates hợp lệ (`--1-589fc6`, `--2-68bbcb`), reject 3 (1 hygiene, 2 structural_repeat). |
| 8 | 13:03:38.172 | `static_validate` | `STATIC_VALIDATION_PASSED` | Candidate 1 (`--1-589fc6`) vượt qua kiểm duyệt AST và catalog. |
| 9 | 13:03:38.218 | `dedupe` | `CANDIDATE_UNIQUE` | Candidate 1 xác nhận không trùng lặp AST fingerprint. |
| 10 | 13:03:56.406 | `browser_simulate` | `EXTERNAL_RESULT_RECONCILED` | Candidate 1 gặp lỗi simulation (`status: FAILED` sau reconciliation). |
| 11 | 13:03:56.446 | `persist_memory` | `MEMORY_PERSISTED` | Đồng bộ hóa state vào DB với `status: RUNNING`. Tiến trình kết thúc tại đây. |

---

## 2. Phân tích Chi tiết Flow & State Flow trong GraphState

### 2.1 Truyền dẫn Dữ liệu (Data Forwarding) giữa các Node
- **Các trường Identifier thành công**: `packet_id` (`dd716250-c16e-41bc-8794-c0cd539ab420`), `hypothesis_id` (`hyp-bcc918ade3e4e99e83db8e2d`), `card_hash` (`129c639c7fa49b7fc39dffc918720a8dc78bb50e6795fd82880906c566cc61f1`), `plan_id` (`plan-eb5b9ee5`) được chuyển tiếp xuyên suốt từ `research_agent` đến `persist_memory`.
- **Lỗi đứt gãy luồng xử lý Candidate Queue**:
  `expression_agent` tạo ra 2 candidate hợp lệ: Candidate 1 (`--1-589fc6`) và Candidate 2 (`--2-68bbcb`).
  Candidate 1 được gửi tới `browser_simulate` nhưng bị lỗi (status `FAILED`). Do `simulation` bị lỗi/rỗng, hàm điều hướng `_route_after_simulation` chuyển trực tiếp tới `persist_memory`, **bỏ qua hoàn toàn hai node `evaluate` và `analyze`**.
  Tại `persist_memory`, hai trường `candidate_queue` và `candidate_batch` trong `state_json` bị xoá sạch về danh sách rỗng (`[]`). Dù Candidate 2 đã có sẵn trạng thái `STATIC_VALID` và `next_candidate_queued = True`, lượt chạy kết thúc ngay tại `persist_memory` mà không bao giờ đưa Candidate 2 vào mô phỏng.

### 2.2 Kiểm tra Trạng thái các Remediation đã triển khai
1. **Persistence Complete**: Tầng lưu trữ SQLite hoạt động đầy đủ, tạo checkpoint và ghi nhật ký audit event hash chain sau mỗi bước. Tuy nhiên, logic ghi nhận candidate vào bảng `candidates` bị sót Candidate 1 (chỉ ghi Candidate 2).
2. **Failure Feedback Closed Loop**: **BỊ ĐỨT GÃY TOÀN BỘ**. Khi `browser_simulate` gặp lỗi, Graph nhảy cóc qua `evaluate` và `analyze`. Do đó, `failure_context` = `None`, `reflection_directives` = `[]`, `diagnostic_culprits` = `[]`. Không có thông tin chẩn đoán lỗi nào được đưa vào bộ nhớ phản hồi cho các lượt chạy sau.
3. **Dynamic Universe Escalation**: Chưa được kích hoạt do không có candidate nào vượt qua bước simulation để đi vào evaluation.
4. **ArXiv Pagination & Query Rotation**: **BỊ KẸT BẪY DỮ LIỆU TĨNH**. `research_agent` không nhận chỉ số phân trang động, dẫn đến việc crawl đi crawl lại đúng 3 bài báo ở vị trí `start=0` qua 10 lượt chạy liên tiếp.

---

## 3. Chất lượng Context & Prompt của các LLM Nodes

### 3.1 `research_agent` & `research_manager`
- `research_agent` thu thập bài báo định lượng từ arXiv về *Tin tức tin tưởng/tâm lý trên Russell 2000*, *Topological Data Analysis (TDA)*, và *Asymmetric Return Extrapolation*.
- Tuy nhiên, `research_manager` chọn theme `ANALYST_SENTIMENT` và định hướng sang giả thuyết *"Analyst Consensus Revisions & Estimate Drift"*. Nội dung bài báo nghiên cứu gốc bị bỏ qua hoàn toàn.

### 3.2 `hypothesis_agent`
- Prompt tạo giả thuyết không kế thừa các cơ chế định lượng từ bài báo arXiv. `supporting_claim_ids` được gán bằng `["ffe106a1-270f-4fef-b3e1-c58ea11ff50d"]` - đây là Claim 3 (bài viết RSS từ Quantpedia bàn về trung bình hiệu suất chiến lược), hoàn toàn không liên quan đến bài báo khoa học về tin tức hay dự báo chuyên gia.
- `assumptions` trong hypothesis card fallback về 6 chuỗi đếm lỗi lịch sử tĩnh (`Past Failure Pattern: THRESHOLD_FAILED:sharpe (count=47)`), phản ánh việc thiếu context chẩn đoán thực tế từ các lượt chạy trước.

### 3.3 `planner_agent` & `expression_agent`
- `hypothesis_agent` yêu cầu 2 intent: `analyst_estimates` và `sentiment_score`.
- `planner_agent` thực hiện ánh xạ (field binding):
  - `analyst_estimates` -> `sales_estimate_count_2` (Số lượng chuyên gia dự báo doanh số - một biến số lượng giao dịch/theo dõi, không phản ánh đà thay đổi hay điều chỉnh dự báo).
  - `sentiment_score` -> `snt_buzz_ret` (Lợi nhuận từ lượng thảo luận tin tức mạng xã hội).
- Biểu thức sinh ra bởi LLM: `zscore(add(ts_zscore(sales_estimate_count_2,20),ts_decay_linear(snt_buzz_ret,5)))` là sự kết hợp giữa biến đếm chuyên gia và thảo luận mạng xã hội. Sự trật hướng ngữ nghĩa từ giả thuyết ("Analyst Revision Drift") sang trường dữ liệu làm giảm chất lượng alpha ngay từ bước sinh biểu thức.

---

## 4. Hardcode, Assumption, Bias, Bottleneck & Redundant Work

1. **Trộn lẫn Dữ liệu Nhiễu vào Prompt Sinh Alpha (`selected_prompt_fields`)**:
   In `expression_agent`, 20 trường dữ liệu được đưa vào prompt LLM. Chỉ có 2 trường matching intent (`sales_estimate_count_2`, `snt_buzz_ret`), 18 trường còn lại là các trường tài chính chung chung (`ebitda`, `operating_income`, `return_equity`, `net_income_total_2`, `forward_price_1080`, `equity`). Việc đưa quá nhiều trường nhiễu không liên quan làm phân tâm LLM context (context dilution).
2. **Trường Dữ liệu Không Ánh xạ được (`unresolved_catalog_field`)**:
   Event #7 ghi nhận hai trường quan trọng đối với ý định chuyên gia là `target_price` và `earnings_drift` bị đánh dấu lỗi `unresolved_catalog_field` do không có trong bảng danh mục được phê duyệt.
3. **Giả định Hạn ngạch & Cấu hình Cố định**:
   Falsification criteria bị hardcode cố định trong giả thuyết (`sharpe < 1.25`, `turnover > 0.7`). Simulation settings bị cố định mặc định (`region: USA`, `universe: TOP500`, `delay: 1`, `decay: 10`, `neutralization: SUBINDUSTRY`, `truncation: 0.08`).

---

## 5. Candidate Repetition, Generation Trap & Candidate Queue

1. **Hiệu quả của Bộ Lọc Loại trừ Lịch sử (Historical Exclusion Gate)**:
   Trong lượt chạy này, `expression_agent` nhận danh sách exclusion gồm 245 biểu thức cũ. Bộ lọc đã chặn thành công 2 biểu thức vi phạm `structural_repeat` (trùng cấu trúc cây AST với các alpha lịch sử) và 1 biểu thức vi phạm `hygiene` (lồng ghép quá nhiều toán tử `rank`).
2. **Bẫy Lặp Biểu thức (Generation Trap)**:
   Dù đã chặn được 2 cấu trúc lặp, 2 biểu thức vượt qua gate vẫn chỉ quanh quẩn sử dụng các toán tử kết hợp tuyến tính đơn giản (`add`, `zscore`, `rank`, `ts_decay_linear`) trên cùng 2 trường dữ liệu (`sales_estimate_count_2`, `snt_buzz_ret`).
3. **Bỏ rơi Candidate trong Hàng đợi**:
   Candidate 2 (`zscore(add(ts_zscore(sales_estimate_count_2,20),ts_decay_linear(snt_buzz_ret,5)))`) vượt qua CPU local gate và static validation (`STATIC_VALID`) nhưng bị bỏ rơi hoàn toàn do lượt chạy bị ngừng đột ngột sau khi Candidate 1 thất bại.

---

## 6. Phân tích ĐẶC BIỆT cho `research_agent`

### 6.1 Bằng chứng 100% Trùng lặp Nghiên cứu giữa các Iteration/Run
Truy vấn trực tiếp bảng `research_packets` trên 10 lượt chạy gần đây nhất trong cơ sở dữ liệu xác nhận một thực trạng nghiêm trọng:

```text
Run 1 (run-7f64bde0...): arXiv LLM Small-Cap Trading | FRED UMCSENT 55.2 | Quantpedia Aug 2026
Run 2 (run-dbeb7e5c...): arXiv LLM Small-Cap Trading | FRED UMCSENT 55.2 | Quantpedia Aug 2026
Run 3 (run-3fbdb529...): arXiv LLM Small-Cap Trading | FRED UMCSENT 55.2 | Quantpedia Aug 2026
Run 4 (run-2a611fbb...): arXiv LLM Small-Cap Trading | FRED UMCSENT 55.2 | Quantpedia Aug 2026
Run 5 (run-64fb6e94...): arXiv LLM Small-Cap Trading | FRED UMCSENT 55.2 | Quantpedia Aug 2026
... (Tất cả 10 run đều lưu nội dung packet giống hệt nhau 100%)
```

### 6.2 Nguyên nhân Gốc rễ (Root Cause)
Trong `src/brain_research/agents/research_agent.py` và `src/brain_research/application/thematic_research.py`, hàm `build_thematic_sources` tính toán chỉ số phân trang:
```python
if start_index is not None:
    effective_start = max(0, min(50, int(start_index)))
elif iteration_index is not None:
    effective_start = (int(iteration_index) * 3) % 50
else:
    effective_start = max(0, min(50, int(start)))
```
Khi gọi từ `main.py` hoặc worker mà không truyền `start_index` hay `iteration_index` động, `effective_start` luôn bằng `0`. Kết quả là truy vấn arXiv API luôn gọi chính xác URL:
`https://export.arxiv.org/api/query?search_query=cat:q-fin.PM+AND+(alpha+OR+factor+OR+cross-sectional)&start=0&max_results=3&sortBy=submittedDate&sortOrder=descending`

### 6.3 Tình trạng Bỏ qua Context Nghiên cứu (Downstream Disconnect)
Nội dung thông tin thu thập từ `research_agent` (LLM Small-Cap sentiment, TDA clustering) **hoàn toàn bị loại bỏ và bỏ qua** ở các node tiếp theo (`hypothesis_agent`, `planner_agent`, `expression_agent`). Giả thuyết tự tạo ra một chủ đề riêng (`Analyst Consensus Revisions`), ánh xạ sang các trường không liên quan, và không hề sử dụng tri thức từ bài báo khoa học. `research_agent` hiện tại hoạt động như một bước thừa (redundant pass-through step) tiêu tốn thời gian nhưng không đóng góp giá trị cho alpha.

---

## 7. Bảng Đối soát Thực tế Lượt chạy với Hợp đồng Kỳ vọng (`docs/specs/expected-autonomous-alpha-flow-after-remediation.md`)

| Hạng mục Contract | Kỳ vọng theo Contract (`expected-autonomous-alpha-flow...`) | Thực tế Quan sát được ở Run `run-7f64bde0...` | Đánh giá |
|---|---|---|---|
| **Multi-Hypothesis Funnel** | Sinh 3-6 giả thuyết độc lập, giả thuyết rảnh rỗi lưu `hypothesis_queue` để tiêu thụ dần. | Sinh 1 giả thuyết active và 6 giả thuyết rảnh rỗi trong `hypothesis_queue`. | **Đạt 1 phần**: Sinh đủ queue nhưng run kết thúc sớm nên queue chưa từng được tiêu thụ. |
| **Candidate Queue & Batch Execution** | Sinh $M \in [4, 6]$ candidates, lọc CPU local gate, gửi $K$ candidates vượt qua gate vào simulation lần lượt cho đến khi hết batch. | Sinh 5 candidates (3 bị CPU gate reject), 2 candidates vượt qua gate. Candidate 1 bị simulation fail, Candidate 2 bị bỏ rơi trong state mà không bao giờ được mô phỏng. | **Không đạt**: Hàng đợi candidate batch bị đứt gãy sau khi candidate đầu tiên gặp lỗi simulation. |
| **Data Forwarding & Provenance** | `packet_id`, `hypothesis_id`, `card_hash`, `plan_id` được forward nguyên vẹn qua tất cả các node. | Forward đầy đủ các identifier trong state và audit events. | **Đạt**: Data lineage giữa các node được lưu vết chính xác. |
| **Diagnostic Feedback Loop** | Simulation fail/near-pass tạo `failure_context`, `reflection_directives`, `diagnostic_culprits` truyền tới Planner & Expression agent lượt tiếp. | Simulation fail khiến Graph bypass hoàn toàn `evaluate` & `analyze`. `failure_context` = `None`. State fallback về các mẫu lỗi lịch sử tĩnh. | **Không đạt**: Phản hồi chẩn đoán lỗi bị đứt hoàn toàn khi simulation không trả về metric thành công. |
| **Research Novelty & Ingestion** | Dynamic pagination & seed query rotation thu thập tài liệu mới, không lặp lại bài báo cũ qua các run. | 10 run liên tiếp đều crawl chính xác 3 bài báo/tài liệu giống hệt nhau ở `start=0`. `research_agent` bị bẫy dữ liệu tĩnh. | **Không đạt**: Thu thập nghiên cứu bị lặp lại 100% giữa các run. |
| **Research-to-Hypothesis Alignment** | Giả thuyết kế thừa cơ chế kinh tế và claim IDs định lượng từ bài báo nghiên cứu thu thập được. | Bài báo về Tin tức LLM / TDA / Extrapolation, nhưng Giả thuyết tạo về Analyst Revisions. Claim ID trích dẫn bài viết RSS Quantpedia chung chung. | **Không đạt**: Giả thuyết và minh chứng nghiên cứu bị bất đồng bộ ngữ nghĩa hoàn toàn. |
| **Persistence & Audit Chain** | Mọi sự kiện, candidate, simulation, audit event hash chain đều được lưu đầy đủ vào SQLite. | `runs`, `iterations`, `research_packets`, `research_hypotheses`, `candidates`, `simulations`, `audit_events` được lưu DB đầy đủ. | **Đạt**: Persistence tầng SQLite hoạt động tốt. |

---

## 8. Danh sách Tổng hợp các Findings & Đề xuất Khắc phục Nghiệp vụ

### Finding 1: Luồng xử lý hàng đợi Candidate (Candidate Queue & Batch Execution) bị đứt gãy khi Simulation thất bại

- **Current problem**:
  Trong lượt chạy `run-7f64bde0-907f-486c-88ec-b3e0d8083b23`, node `expression_agent` tạo ra một batch gồm 2 ứng viên alpha hợp lệ (`Candidate 1` và `Candidate 2`). `Candidate 1` được chuyển qua kiểm tra tĩnh và gửi đi mô phỏng nhưng gặp lỗi hệ thống/kết nối (`status: FAILED` sau reconciliation). Do bước mô phỏng thất bại, luồng thực thi bỏ qua hai bước đánh giá và chẩn đoán, nhảy thẳng đến bước lưu trữ bộ nhớ (`persist_memory`). Tại đây, danh sách hàng đợi candidate bị xóa rỗng. Kết quả là `Candidate 2` (dù đã vượt qua mọi kiểm tra tĩnh) bị bỏ rơi hoàn toàn, và lượt chạy bị dừng lại khi mới xử lý 1 candidate.

- **Expected outcome (Expected problem)**:
  Khi một ứng viên trong batch gặp lỗi mô phỏng hoặc không có kết quả, hệ thống phải tiếp tục lấy ứng viên kế tiếp trong hàng đợi của batch hiện tại để tiếp tục mô phỏng cho đến khi hoàn thành toàn bộ batch hoặc hết hạn ngạch. Việc thất bại của một ứng viên đơn lẻ không được phép làm đứt gãy hàng đợi của các ứng viên còn lại trong cùng một giả thuyết.

- **Suggest solution**:
  Bổ sung quy tắc nghiệp vụ điều hướng tại điểm lưu trữ bộ nhớ: Sau khi hoàn tất lưu vết một ứng viên (dù thành công hay thất bại), hệ thống phải kiểm tra hàng đợi ứng viên còn lại trong batch của giả thuyết hiện tại. Nếu hàng đợi vẫn còn ứng viên hợp lệ, hệ thống tự động chuyển tiếp ứng viên tiếp theo sang bước kiểm tra tĩnh và mô phỏng thay vì kết thúc lượt chạy.

---

### Finding 2: Đứt gãy vòng lặp phản hồi chẩn đoán lỗi (Diagnostic Failure Feedback Closed Loop)

- **Current problem**:
  Khi ứng viên alpha gặp lỗi ở bước mô phỏng, luồng xử lý nhảy cóc qua hai bước đánh giá (`evaluate`) và chẩn đoán (`analyze`) để tới thẳng bước lưu trữ bộ nhớ (`persist_memory`). Do đó, hệ thống không ghi nhận được bất kỳ ngữ cảnh thất bại (`failure_context`) hay hướng dẫn điều chỉnh (`reflection_directives`) nào. Ở các bước lập kế hoạch tiếp theo, hệ thống phải sử dụng các thống kê lỗi lịch sử tĩnh cũ thay vì nhận được phản hồi thực tế từ thất bại vừa xảy ra.

- **Expected outcome (Expected problem)**:
  Mọi ứng viên alpha không đạt chuẩn hoặc gặp lỗi mô phỏng phải được đưa qua bộ phận chẩn đoán nguyên nhân (do thiếu trường dữ liệu, do toán tử không phù hợp, hay do cài đặt thời gian). Thông tin chẩn đoán này phải được đóng gói thành bài học kinh nghiệm gửi trực tiếp cho bộ phận lập kế hoạch và sinh biểu thức ở lượt tiếp theo để không lặp lại cùng một sai sót.

- **Suggest solution**:
  Chuẩn hóa quy trình xử lý lỗi mô phỏng: Đảm bảo mọi kết quả mô phỏng không thành công đều được phân loại và ghi nhận nguyên nhân vào hồ sơ chẩn đoán. Đưa hồ sơ chẩn đoán này làm đầu vào bắt buộc cho các bước lập kế hoạch và sinh công thức alpha tiếp theo trong chu trình nghiên cứu.

---

### Finding 3: `research_agent` bị lặp lại 100% dữ liệu nghiên cứu qua tất cả các run (Research Redundancy & Static Fetching Trap)

- **Current problem**:
  Bộ phận thu thập nghiên cứu (`research_agent`) sử dụng chỉ số tìm kiếm tĩnh không thay đổi theo thời gian hoặc theo lượt chạy. Đánh giá dữ liệu trên 10 lượt chạy liên tiếp gần nhất trong cơ sở dữ liệu cho thấy 100% các lượt chạy đều thu thập lại chính xác 3 bài báo/tài liệu giống hệt nhau ở vị trí đầu tiên. Việc thu thập lại cùng một dữ liệu cũ gây lãng phí tài nguyên và làm giảm tính mới (novelty) của hệ thống research.

- **Expected outcome (Expected problem)**:
  Mỗi lượt chạy nghiên cứu tự động phải thu thập các tài liệu mới, khác biệt so với các bài báo đã cào trong lịch sử. Chỉ số tìm kiếm và từ khóa phải được tự động xoay vòng và nâng trang phân trang dựa trên danh sách các tài liệu đã đọc lưu trong cơ sở dữ liệu.

- **Suggest solution**:
  Xây dựng cơ chế xoay vòng truy vấn và phân trang tự động dựa trên lịch sử nghiên cứu. Trước khi thực hiện thu thập thông tin mới, hệ thống phải đối soát danh sách tài liệu đã thu thập trong quá khứ để tự động điều chỉnh từ khóa tìm kiếm và vị trí phân trang, đảm bảo chỉ mang về các tri thức mới chưa từng được phân tích.

---

### Finding 4: Bất đồng bộ ngữ nghĩa giữa Nghiên cứu thu thập (Research Packet) và Giả thuyết Đầu tư (Hypothesis Card)

- **Current problem**:
  Tài liệu nghiên cứu cào về phân tích về chủ đề *Tin tức tâm lý thị trường trên cổ phiếu nhỏ* và *Phân tích cụm dữ liệu*, nhưng bộ phận khởi tạo giả thuyết lại tự tạo ra một giả thuyết về *Chênh lệch điều chỉnh dự báo của chuyên gia phân tích*. Tệ hơn, giả thuyết này lại trích dẫn minh chứng hỗ trợ là một bài viết tổng hợp chung chung trên RSS Feed thay vì trích dẫn các bài báo định lượng đã thu thập.

- **Expected outcome (Expected problem)**:
  Giả thuyết đầu tư phải được trích xuất trực tiếp và phản ánh trung thực cơ chế kinh tế từ tài liệu nghiên cứu vừa thu thập. Các luận điểm hỗ trợ giả thuyết phải liên kết trực tiếp đến các minh chứng định lượng cụ thể trong gói nghiên cứu tương ứng.

- **Suggest solution**:
  Tăng cường tính gắn kết trong chuỗi truyền thông tin: Đảm bảo bước khởi tạo giả thuyết phải đọc và kế thừa trực tiếp cơ chế kinh tế cũng như mã minh chứng từ gói nghiên cứu vừa thu thập. Nghiêm cấm việc khởi tạo các giả thuyết độc lập không có minh chứng hỗ trợ từ tài liệu nghiên cứu đầu vào.

---

### Finding 5: Bất đồng bộ giữa Intent Giả thuyết và Trường dữ liệu được Ánh xạ (Field Mapping Mismatch)

- **Current problem**:
  Giả thuyết đề xuất giao dịch dựa trên *Đà điều chỉnh dự báo chuyên gia (Analyst Revisions)*, nhưng bước lập kế hoạch lại ánh xạ sang trường dữ liệu `sales_estimate_count_2` (Số lượng chuyên gia theo dõi - một biến số lượng) và `snt_buzz_ret` (Thảo luận tin tức mạng xã hội). Việc ánh xạ trật hướng ngữ nghĩa khiến biểu thức alpha tạo ra không phản ánh đúng tư tưởng kinh tế của giả thuyết ban đầu.

- **Expected outcome (Expected problem)**:
  Việc ánh xạ từ ý định kinh tế của giả thuyết sang trường dữ liệu thực tế phải đảm bảo tính tương đồng về mặt ý nghĩa tài chính. Các giả thuyết về điều chỉnh dự báo chuyên gia phải sử dụng các trường dữ liệu phản ánh sự thay đổi giá mục tiêu, đà thay đổi dự báo EPS hoặc khuyến nghị của nhà phân tích.

- **Suggest solution**:
  Thiết lập bộ kiểm duyệt tương thích ngữ nghĩa chặt chẽ trước khi lập kế hoạch: Chỉ cho phép ánh xạ giả thuyết sang các trường dữ liệu đã được xác minh là có tương quan trực tiếp về mặt bản chất kinh tế với ý định của giả thuyết, ngăn chặn việc sử dụng các trường biến đếm hoặc các trường không liên quan làm đại diện.

---

### Finding 6: Trường Dữ liệu Đưa vào Prompt Sinh Alpha (LLM Context Selection) bị Phình to và Trộn lẫn Dữ liệu Không Liên quan

- **Current problem**:
  Bước sinh biểu thức alpha đưa 20 trường dữ liệu vào câu lệnh hướng dẫn cho mô hình ngôn ngữ (LLM). Tuy nhiên, chỉ có 2 trường thực sự liên quan đến mục tiêu của giả thuyết, 18 trường còn lại là các chỉ số kế toán chung (như EBITDA, Lợi nhuận hoạt động, Vốn chủ sở hữu). Việc đưa quá nhiều trường dữ liệu không liên quan làm loãng ngữ cảnh, dẫn đến việc mô hình ngôn ngữ sinh ra các biểu thức trùng lặp cấu trúc cũ (2/5 biểu thức bị từ chối do trùng lặp lịch sử).

- **Expected outcome (Expected problem)**:
  Danh sách trường dữ liệu cung cấp cho mô hình sinh biểu thức phải tập trung tối đa vào các trường liên quan trực tiếp đến giả thuyết hiện tại. Cần loại bỏ các trường tài chính chung không liên quan để tránh làm nhiễu định hướng sinh alpha của mô hình.

- **Suggest solution**:
  Tối ưu hóa bộ lọc chọn trường dữ liệu cho câu lệnh sinh alpha: Ưu tiên lọc và chọn các trường dữ liệu thuộc nhóm ý định chính của giả thuyết và các trường bổ trợ trực tiếp, giới hạn số lượng trường dữ liệu chung không liên quan để giúp mô hình ngôn ngữ tập trung vào việc tạo ra các ý tưởng alpha mới và chất lượng.
